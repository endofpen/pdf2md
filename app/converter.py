"""PDF -> Markdown Konvertierung auf Basis von PyMuPDF4LLM."""

from __future__ import annotations

import base64
import os
import re
import shutil
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
import pymupdf4llm

from . import vision

IMAGE_DIR = "images"
_IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
_PAGE_SEP_RE = re.compile(r"^--- end of page\.page_number=(\d+) ---$", re.M)


@dataclass
class Options:
    image_mode: str = "files"  # files | embed | none
    ocr: bool = True
    ocr_language: str = "deu+eng"
    page_separators: bool = False
    strip_header_footer: bool = False
    describe_images: bool = False
    dpi: int = 150


@dataclass
class Result:
    markdown: str
    images: list[str] = field(default_factory=list)
    pages: int = 0
    warnings: list[str] = field(default_factory=list)


_TRANSLIT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


def _safe_stem(name: str) -> str:
    """ASCII-sicherer Dateiname ohne Endung (MuPDF mag keine Sonderzeichen in Pfaden)."""
    stem = unicodedata.normalize("NFKD", Path(name).stem.translate(_TRANSLIT))
    stem = stem.encode("ascii", "ignore").decode()
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("._")
    return stem[:80] or "dokument"


_PIC_TEXT_RE = re.compile(r"<!-- Start of picture text -->\s*(.*?)\s*<!-- End of picture text -->", re.S)


def _clean(md: str) -> str:
    """Kleinere OCR-Artefakte entfernen, damit das Markdown LLM-freundlich bleibt."""

    def pic_text(m: re.Match) -> str:
        text = re.sub(r"<br\s*/?>", "\n", m.group(1)).strip()
        # OCR-Rauschen aus Grafiken (z.B. "_—") verwerfen
        if sum(c.isalnum() for c in text) < 3:
            return ""
        return "<!-- Text im Bild: -->\n" + text

    md = _PIC_TEXT_RE.sub(pic_text, md)
    md = re.sub(r"<br\s*/?>\s*\|", "|", md)  # "<br>" am Ende von Tabellenzellen
    md = re.sub(r"[ \t]+\n", "\n", md)
    md = re.sub(r"\n{4,}", "\n\n\n", md)
    return md.strip() + "\n"


def convert_pdf(pdf_path: Path, out_dir: Path, opts: Options, original_name: str) -> Result:
    """Konvertiert ``pdf_path`` nach Markdown.

    Bilder werden (bei image_mode == "files") nach ``out_dir/images`` geschrieben
    und im Markdown relativ als ``images/<datei>`` referenziert.
    """
    stem = _safe_stem(original_name)
    img_dir = out_dir / IMAGE_DIR
    tmp_img_dir = out_dir / ".raw_images"
    warnings: list[str] = []

    with pymupdf.open(pdf_path) as doc:
        if doc.needs_pass:
            raise ValueError("Das PDF ist passwortgeschützt.")
        page_count = doc.page_count

        want_images = opts.image_mode != "none" or opts.describe_images
        kwargs = dict(
            filename=stem + ".pdf",
            dpi=opts.dpi,
            page_separators=opts.page_separators,
            use_ocr=opts.ocr,
            ocr_language=opts.ocr_language,
            header=not opts.strip_header_footer,
            footer=not opts.strip_header_footer,
        )
        if want_images:
            tmp_img_dir.mkdir(parents=True, exist_ok=True)
            kwargs.update(write_images=True, image_path=str(tmp_img_dir))
        else:
            kwargs.update(ignore_images=True)

        try:
            md = pymupdf4llm.to_markdown(doc, **kwargs)
        except Exception as exc:  # OCR-Probleme (z.B. fehlende Sprachdaten) abfangen
            if not opts.ocr:
                raise
            warnings.append(f"OCR fehlgeschlagen ({exc}); Konvertierung ohne OCR wiederholt.")
            kwargs["use_ocr"] = False
            md = pymupdf4llm.to_markdown(doc, **kwargs)

    written = sorted(p for p in tmp_img_dir.glob("*") if p.is_file()) if tmp_img_dir.exists() else []
    by_name = {p.name: p for p in written}
    images: list[str] = []
    descriptions: dict[str, str] = {}

    if opts.describe_images and written:
        for p in written:
            try:
                descriptions[p.name] = vision.describe_image(p)
            except Exception as exc:
                warnings.append(f"Bildbeschreibung für {p.name} fehlgeschlagen: {exc}")
                break  # Server nicht erreichbar -> nicht für jedes Bild erneut versuchen

    if opts.image_mode == "files" and written:
        img_dir.mkdir(parents=True, exist_ok=True)

    def replace(match: re.Match) -> str:
        alt, target = match.group(1), match.group(2)
        name = os.path.basename(target)
        src = by_name.get(name)
        if src is None:
            return match.group(0)
        desc = descriptions.get(name)
        alt_text = alt or (desc.splitlines()[0][:120] if desc else name)
        if opts.image_mode == "files":
            if not (img_dir / name).exists():
                shutil.copy2(src, img_dir / name)
                images.append(name)
            img_md = f"![{alt_text}]({IMAGE_DIR}/{name})"
        elif opts.image_mode == "embed":
            mime = "image/" + ("jpeg" if src.suffix.lower() in (".jpg", ".jpeg") else src.suffix.lstrip(".").lower())
            data = base64.b64encode(src.read_bytes()).decode()
            img_md = f"![{alt_text}](data:{mime};base64,{data})"
        else:
            img_md = ""
        if desc:
            quoted = "\n".join("> " + line if line else ">" for line in desc.strip().splitlines())
            img_md = (img_md + "\n\n" if img_md else "") + f"> **Bildbeschreibung:**\n{quoted}"
        return img_md

    md = _IMG_RE.sub(replace, md)
    md = _PAGE_SEP_RE.sub(lambda m: f"\n---\n<!-- Ende Seite {m.group(1)} -->\n", md)
    md = _clean(md)

    shutil.rmtree(tmp_img_dir, ignore_errors=True)
    return Result(markdown=md, images=images, pages=page_count, warnings=warnings)
