"""Umwandlung beliebiger unterstützter Dateien nach Markdown.

Ausgabe für ``bericht.pdf`` → ``bericht.md``:
    bericht.md               Markdown (optional mit Metadaten-Kopf)
    bericht_images/          extrahierte Bilder (bei image_mode == "files")
    bericht.chunks.jsonl     Abschnitte für RAG (optional)
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import tempfile
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from . import vision
from .chunking import PAGE_MARKER_RE, make_chunks
from .formats import SAFE_IMAGE_SUFFIXES, CancelledError, PasswordRequired, extract, file_type  # noqa: F401

GENERATOR = "pdf2md"
_IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
_OUR_IMAGE_RE = re.compile(r"^bild-\d{3,}\.\w+$")
_PIC_TEXT_RE = re.compile(r"<!-- Start of picture text -->\s*(.*?)\s*<!-- End of picture text -->", re.S)
_TRANSLIT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


@dataclass
class Options:
    image_mode: str = "files"  # files | embed | none
    table_format: str = "markdown"  # markdown | html
    ocr: bool = True
    ocr_language: str = "deu+eng"
    strip_header_footer: bool = False
    page_markers: bool = True
    front_matter: bool = True
    chunks: bool = False
    chunk_size: int = 2000
    describe_images: bool = False
    password: str | None = None
    dpi: int = 150

    def public(self) -> dict:
        d = asdict(self)
        d.pop("password", None)
        return d


@dataclass
class Result:
    markdown: str
    md_path: Path
    images: list[str] = field(default_factory=list)
    pages: int | None = None
    chunks: int = 0
    warnings: list[str] = field(default_factory=list)


def safe_stem(name: str) -> str:
    """ASCII-sicherer Dateiname ohne Endung."""
    stem = unicodedata.normalize("NFKD", Path(name).stem.translate(_TRANSLIT))
    stem = stem.encode("ascii", "ignore").decode()
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("._")
    return stem[:80] or "dokument"


def images_dir_for(md_path: Path) -> Path:
    return md_path.parent / f"{md_path.stem}_images"


def chunks_path_for(md_path: Path) -> Path:
    return md_path.parent / f"{md_path.stem}.chunks.jsonl"


def is_generated(md_path: Path) -> bool:
    """True, wenn die .md-Datei von diesem Programm erzeugt wurde (darf überschrieben werden)."""
    try:
        with md_path.open("r", encoding="utf-8", errors="ignore") as fh:
            head = fh.read(800)
    except OSError:
        return False
    return re.search(rf"converter:\s*\"?{GENERATOR}\b", head) is not None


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


def convert_file(src: Path, md_path: Path, opts: Options, progress=None, cancelled=None, display_name: str | None = None) -> Result:
    """Wandelt ``src`` um und schreibt das Ergebnis nach ``md_path`` (+ Bilder/Abschnitte daneben)."""
    progress = progress or (lambda done, total: None)
    cancelled = cancelled or (lambda: False)
    display_name = display_name or src.name
    img_dir = images_dir_for(md_path)
    # nur Leerzeichen/Klammern kodieren – Umlaute bleiben für Mensch und LLM lesbar
    img_ref = img_dir.name.replace(" ", "%20").replace("(", "%28").replace(")", "%29")

    with tempfile.TemporaryDirectory(prefix="pdf2md-") as tmp:
        ex = extract(src, Path(tmp) / "raw", opts, progress, cancelled)
        warnings = list(ex.warnings)

        # ---- Bildbeschreibungen (lokales Vision-Modell)
        descriptions: dict[str, str] = {}
        used = [name for name in dict.fromkeys(m.group(2) for m in _IMG_RE.finditer(ex.markdown)) if name in ex.images]
        if opts.describe_images and used:
            for name in used:
                if cancelled():
                    raise CancelledError()
                try:
                    descriptions[name] = vision.describe_image(ex.images[name])
                except Exception as exc:
                    warnings.append(f"Bildbeschreibung fehlgeschlagen: {exc}")
                    break  # Server nicht erreichbar -> nicht für jedes Bild erneut versuchen

        # ---- alte, von uns erzeugte Bilder entfernen (nur eigene Dateinamen!)
        if img_dir.is_dir():
            for old in img_dir.iterdir():
                if old.is_file() and _OUR_IMAGE_RE.match(old.name):
                    old.unlink()
            try:
                img_dir.rmdir()
            except OSError:
                pass

        final_names: dict[str, str] = {}
        images: list[str] = []

        def replace(m: re.Match) -> str:
            alt, target = m.group(1), m.group(2)
            src_img = ex.images.get(target)
            if src_img is None:
                return m.group(0)
            if src_img.suffix.lower() not in SAFE_IMAGE_SUFFIXES:
                return ""  # nur Rasterbilder übernehmen (siehe formats.IMAGE_MIME_EXT)
            desc = descriptions.get(target)
            alt_text = (alt or (desc.splitlines()[0][:120] if desc else "")).replace("]", ")")
            if opts.image_mode == "files":
                if target not in final_names:
                    name = f"bild-{len(final_names) + 1:03d}{src_img.suffix.lower()}"
                    img_dir.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_img, img_dir / name)
                    final_names[target] = name
                    images.append(name)
                img_md = f"![{alt_text}]({img_ref}/{final_names[target]})"
            elif opts.image_mode == "embed":
                ext = src_img.suffix.lower().lstrip(".")
                mime = "image/" + ("jpeg" if ext in ("jpg", "jpeg") else ext)
                img_md = f"![{alt_text}](data:{mime};base64,{base64.b64encode(src_img.read_bytes()).decode()})"
            else:
                img_md = ""
            if desc:
                quoted = "\n".join("> " + line if line else ">" for line in desc.strip().splitlines())
                img_md = (img_md + "\n\n" if img_md else "") + f"> **Bildbeschreibung:**\n{quoted}"
            return img_md

        body = _clean(_IMG_RE.sub(replace, ex.markdown))

    # ---- Abschnitte für RAG (benötigen die Seitenmarkierungen)
    n_chunks = 0
    cpath = chunks_path_for(md_path)
    if opts.chunks:
        chunks = make_chunks(body, display_name, opts.chunk_size)
        with cpath.open("w", encoding="utf-8") as fh:
            for c in chunks:
                fh.write(json.dumps(c, ensure_ascii=False) + "\n")
        n_chunks = len(chunks)
    elif cpath.exists():
        cpath.unlink()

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
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(markdown, encoding="utf-8")
    return Result(markdown=markdown, md_path=md_path, images=images, pages=ex.pages, chunks=n_chunks, warnings=warnings)
