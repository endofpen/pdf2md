"""Umwandlung beliebiger unterstützter Dateien nach Markdown.

Welche Dateien dabei entstehen und wie sie heißen, steht in outputs.py.
"""

from __future__ import annotations

import base64
import json
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import vision
from .chunking import PAGE_MARKER_RE, make_chunks
from .formats import IMAGE_MEDIA_TYPES, CancelledError, PasswordRequired, extract, file_type  # noqa: F401
from .options import Options
from .outputs import GENERATOR, Outputs

_IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
_PIC_TEXT_RE = re.compile(r"<!-- Start of picture text -->\s*(.*?)\s*<!-- End of picture text -->", re.S)


@dataclass
class Result:
    markdown: str
    md_path: Path
    images: list[str] = field(default_factory=list)
    pages: int | None = None
    chunks: int = 0
    warnings: list[str] = field(default_factory=list)


def _yaml(value) -> str:
    return json.dumps(value, ensure_ascii=False) if isinstance(value, str) else str(value)


def _front_matter(meta: dict) -> str:
    lines = ["---"]
    for key, value in meta.items():
        if value not in (None, ""):
            lines.append(f"{key}: {_yaml(value)}")
    lines.append("---")
    return "\n".join(lines) + "\n\n"


def _clean(md: str) -> str:
    def pic_text(m: re.Match) -> str:
        text = re.sub(r"<br\s*/?>", "\n", m.group(1)).strip()
        if sum(c.isalnum() for c in text) < 3:  # OCR-Rauschen aus Grafiken
            return ""
        return "<!-- Text im Bild: -->\n" + text

    md = _PIC_TEXT_RE.sub(pic_text, md)
    md = re.sub(r"<br\s*/?>\s*\|", "|", md)
    md = re.sub(r"[ \t]+\n", "\n", md)
    md = re.sub(r"\n{4,}", "\n\n\n", md)
    return md.strip() + "\n"


def convert_file(src: Path, md_path: Path, opts: Options, progress=None, cancelled=None, display_name: str | None = None,
                 describe: Callable[[Path], str] | None = None,
                 read_page: Callable[[bytes, str], str] | None = None) -> Result:
    """Wandelt ``src`` um und schreibt das Ergebnis nach ``md_path`` (+ Bilder/Abschnitte daneben).

    ``describe`` beschreibt ein Bild (nur bei ``opts.describe_images``), ``read_page`` liest eine
    gescannte Seite als Markdown (nur bei ``opts.ocr_engine`` ``vision``/``vision_all``). Standard
    für beide ist das Vision-Modell ``opts.vision_model``."""
    describe = describe or (lambda path: vision.describe_image(path, opts.vision_model or None))
    read_page = read_page or (lambda image, mime: vision.read_page(
        image, mime, opts.vision_model or None, html_tables=opts.table_format == "html",
        skip_header_footer=opts.strip_header_footer))
    progress = progress or (lambda done, total: None)
    cancelled = cancelled or (lambda: False)
    display_name = display_name or src.name
    out = Outputs(md_path)

    with tempfile.TemporaryDirectory(prefix="pdf2md-") as tmp:
        ex = extract(src, Path(tmp) / "raw", opts, progress, cancelled, read_page)
        warnings = list(ex.warnings)

        # ---- Bildbeschreibungen (lokales Vision-Modell)
        descriptions: dict[str, str] = {}
        used = [name for name in dict.fromkeys(m.group(2) for m in _IMG_RE.finditer(ex.markdown)) if name in ex.images]
        if opts.describe_images and used:
            for name in used:
                if cancelled():
                    raise CancelledError()
                try:
                    descriptions[name] = describe(ex.images[name])
                except Exception as exc:
                    warnings.append(f"Bildbeschreibung fehlgeschlagen: {exc}")
                    break  # Server nicht erreichbar -> nicht für jedes Bild erneut versuchen

        out.clear_images()  # Bilder einer früheren Umwandlung (nur eigene Dateinamen)

        final_names: dict[str, str] = {}
        images: list[str] = []

        def replace(m: re.Match) -> str:
            alt, target = m.group(1), m.group(2)
            src_img = ex.images.get(target)
            if src_img is None:
                return m.group(0)
            if src_img.suffix.lower() not in IMAGE_MEDIA_TYPES:
                return ""  # nur Rasterbilder übernehmen (siehe formats.IMAGE_MIME_EXT)
            desc = descriptions.get(target)
            alt_text = (alt or (desc.splitlines()[0][:120] if desc else "")).replace("]", ")")
            if opts.image_mode == "files":
                if target not in final_names:
                    final_names[target] = out.add_image(src_img, len(final_names) + 1)
                    images.append(final_names[target])
                img_md = f"![{alt_text}]({out.image_link(final_names[target])})"
            elif opts.image_mode == "embed":
                mime = IMAGE_MEDIA_TYPES[src_img.suffix.lower()]
                img_md = f"![{alt_text}](data:{mime};base64,{base64.b64encode(src_img.read_bytes()).decode()})"
            else:
                img_md = ""
            if desc:
                quoted = "\n".join("> " + line if line else ">" for line in desc.strip().splitlines())
                img_md = (img_md + "\n\n" if img_md else "") + f"> **Bildbeschreibung:**\n{quoted}"
            return img_md

        body = _clean(_IMG_RE.sub(replace, ex.markdown))

    # ---- Abschnitte für RAG (benötigen die Seitenmarkierungen)
    chunks = make_chunks(body, display_name, opts.chunk_size) if opts.chunks else None
    out.write_chunks(chunks)

    if not opts.page_markers:
        body = "\n".join(l for l in body.splitlines() if not PAGE_MARKER_RE.match(l))
        body = re.sub(r"\n{4,}", "\n\n\n", body).strip() + "\n"

    meta = ex.meta or {}
    if opts.front_matter:
        head = _front_matter(
            {
                "title": meta.get("title") or Path(display_name).stem,
                "author": meta.get("author"),
                "subject": meta.get("subject"),
                "created": meta.get("created"),
                "source": display_name,
                "source_type": file_type(src),
                "pages": ex.pages,
                "images": len(images) or None,
                "converted": datetime.now().replace(microsecond=0).isoformat(),
                "converter": GENERATOR,
            }
        )
    else:
        head = f"<!-- converter: {GENERATOR} · source: {display_name} -->\n\n"
    markdown = head + body
    out.write_markdown(markdown)
    return Result(markdown=markdown, md_path=md_path, images=images, pages=ex.pages, chunks=len(chunks or []),
                  warnings=warnings)
