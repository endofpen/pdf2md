"""Extraktion der Rohinhalte je Dateiformat.

Jeder Extraktor liefert Markdown, in dem
  * Seiten/Folien mit ``<!-- Seite N -->`` bzw. ``<!-- Folie N -->`` markiert sind,
  * Bilder als ``![alt](<rohname>)`` auf Dateien in ``raw_dir`` verweisen.
Bildbehandlung, Metadaten-Kopf und Abschnitte erledigt ``converter.py``.
"""

from __future__ import annotations

import base64
import email
import email.policy
import re
import tempfile
import threading
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from xml.etree import ElementTree

import pymupdf
import pymupdf4llm

# Dateitypen, die umgewandelt werden können (Gruppe -> Endungen)
FILE_TYPES: dict[str, list[str]] = {
    "pdf": [".pdf"],
    "word": [".docx"],
    "powerpoint": [".pptx"],
    "excel": [".xlsx", ".xls"],
    "html": [".html", ".htm"],
    "email": [".eml", ".msg"],
}
TYPE_LABELS = {
    "pdf": "PDF",
    "word": "Word",
    "powerpoint": "PowerPoint",
    "excel": "Excel",
    "html": "HTML",
    "email": "E-Mail",
}
EXT_TO_TYPE = {ext: t for t, exts in FILE_TYPES.items() for ext in exts}

# Nur Rasterbilder übernehmen. Endungen nie aus fremden Dateinamen ableiten: eine „Bild“-Datei
# namens x.html oder x.svg würde sonst später als aktive Webseite ausgeliefert.
IMAGE_MIME_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/pjpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/x-ms-bmp": ".bmp",
    "image/tiff": ".tif",
}
# Rasterbilder, die übernommen und ausgeliefert werden (Endung -> Medientyp)
IMAGE_MEDIA_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".bmp": "image/bmp", ".tif": "image/tiff", ".tiff": "image/tiff",
}
SAFE_IMAGE_SUFFIXES = set(IMAGE_MEDIA_TYPES)

Progress = Callable[[int, int], None]
Cancelled = Callable[[], bool]
ReadPage = Callable[[bytes, str], str]  # (Bilddaten, Medientyp) -> Markdown der Seite


class PasswordRequired(Exception):
    """PDF ist verschlüsselt und das Passwort fehlt oder ist falsch."""


class CancelledError(Exception):
    pass


@dataclass
class Extracted:
    markdown: str
    images: dict[str, Path] = field(default_factory=dict)  # Rohname -> Datei
    pages: int | None = None
    meta: dict = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def file_type(path: Path) -> str | None:
    return EXT_TO_TYPE.get(path.suffix.lower())


def extract(path: Path, raw_dir: Path, opts, progress: Progress, cancelled: Cancelled,
            read_page: ReadPage | None = None) -> Extracted:
    """``read_page`` liest eine gerenderte Seite als Markdown (Vision-Modell), nur für PDFs mit
    ``opts.ocr_engine`` ``vision`` oder ``vision_all``."""
    kind = file_type(path)
    raw_dir.mkdir(parents=True, exist_ok=True)
    if kind == "pdf":
        return extract_pdf(path, raw_dir, opts, progress, cancelled, read_page)
    if kind == "email" and path.suffix.lower() == ".eml":
        return extract_eml(path, raw_dir, opts, progress, cancelled, read_page)
    if kind is None:
        raise ValueError(f"Dateityp {path.suffix or '(ohne Endung)'} wird nicht unterstützt")
    return extract_markitdown(path, raw_dir, kind)


# --------------------------------------------------------------------------- PDF

_PDF_BATCH = 4  # Seiten pro Durchlauf (für Fortschrittsanzeige)


def _pdf_date(value: str) -> str | None:
    m = re.match(r"D:(\d{4})(\d{2})?(\d{2})?", value or "")
    if not m:
        return None
    return "-".join(p for p in m.groups() if p)


def _vision_pages(doc, engine: str) -> list[int]:
    """Seiten für das Vision-Modell: alle (``vision_all``) oder nur gescannte Seiten.

    Gescannt heißt: pymupdf4llm würde die Seite per OCR lesen, und sie hat kaum echten Text, ist
    größtenteils ein Bild oder ihr Text ist unlesbar. Eine normale Seite mit einem kleinen Bild, in
    dem Text steht, bleibt beim bisherigen Weg (Text, Bild und eingebaute OCR für das Bild)."""
    if engine == "vision_all":
        return list(range(doc.page_count))
    from pymupdf4llm.helpers import utils

    found = []
    for pno in range(doc.page_count):
        try:
            a = utils.analyze_page(doc[pno])
        except Exception:
            continue
        scanned = a.get("chars_total", 0) < 40 or a.get("img_area", 0) >= .6 or a.get("bad_areas", 0) >= .3
        if a.get("needs_ocr") and scanned:
            found.append(pno)
    return found


def page_image(page, longest: int = 1800) -> tuple[bytes, str]:
    """Seite als JPEG, längste Seite etwa ``longest`` Pixel (lesbar für Vision-Modelle, nicht zu groß)."""
    long_pt = max(page.rect.width, page.rect.height) or 842
    dpi = int(max(72, min(300, longest / (long_pt / 72))))
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
    return pix.tobytes("jpeg", jpg_quality=88), "image/jpeg"


class PdfLocked(Exception):
    """PDF ist verschlüsselt; ohne Passwort lassen sich keine Seiten zeigen."""


def pdf_page_sizes(path: Path) -> list[tuple[float, float]]:
    """Seitengrößen in Punkten (für die Vorschau nebeneinander, damit Platzhalter stimmen)."""
    with pymupdf.open(path) as doc:
        if doc.needs_pass:
            raise PdfLocked()
        return [(round(p.rect.width, 1), round(p.rect.height, 1)) for p in doc]


def pdf_page_png(path: Path, number: int, width: int) -> bytes:
    """Seite ``number`` (ab 1) als PNG, ``width`` Pixel breit (200 bis 2000). IndexError, wenn es
    die Seite nicht gibt."""
    width = max(200, min(2000, int(width)))
    with pymupdf.open(path) as doc:
        if doc.needs_pass:
            raise PdfLocked()
        if not 1 <= number <= doc.page_count:
            raise IndexError(number)
        page = doc[number - 1]
        zoom = width / (page.rect.width or 595)
        return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")


def extract_pdf(path: Path, raw_dir: Path, opts, progress: Progress, cancelled: Cancelled,
                read_page: ReadPage | None = None) -> Extracted:
    warnings: list[str] = []
    with pymupdf.open(path) as doc:
        if doc.needs_pass:
            if not opts.password:
                raise PasswordRequired("Das PDF ist passwortgeschützt – bitte Passwort angeben.")
            if not doc.authenticate(opts.password):
                raise PasswordRequired("Falsches Passwort für dieses PDF.")
        n = doc.page_count
        meta = doc.metadata or {}
        info = {
            "title": (meta.get("title") or "").strip() or None,
            "author": (meta.get("author") or "").strip() or None,
            "subject": (meta.get("subject") or "").strip() or None,
            "created": _pdf_date(meta.get("creationDate", "")),
        }
        want_images = opts.image_mode != "none" or opts.describe_images
        kwargs = dict(
            filename="img",
            dpi=opts.dpi,
            page_chunks=True,
            use_ocr=opts.ocr,
            ocr_language=opts.ocr_language,
            header=not opts.strip_header_footer,
            footer=not opts.strip_header_footer,
        )
        if opts.table_format == "html":
            kwargs["table_output"] = "html"
        if want_images:
            kwargs.update(write_images=True, image_path=str(raw_dir))
        else:
            kwargs.update(ignore_images=True)

        # Seiten, die das Vision-Modell liest; alle anderen laufen über pymupdf4llm (Layout-Erkennung
        # für Spalten und Tabellen, eingebaute Texterkennung)
        by_model: set[int] = set()
        if opts.ocr and getattr(opts, "ocr_engine", "builtin") != "builtin" and read_page is not None:
            by_model = set(_vision_pages(doc, opts.ocr_engine))

        texts: dict[int, str] = {}  # Seitenindex -> Markdown
        done = 0
        progress(0, n)

        def layout_pages(pages: list[int]) -> None:
            nonlocal done
            try:
                chunks = pymupdf4llm.to_markdown(doc, pages=pages, **kwargs)
            except Exception as exc:
                if not kwargs.get("use_ocr"):
                    raise
                warnings.append(f"OCR fehlgeschlagen ({exc}); ohne OCR fortgesetzt.")
                kwargs["use_ocr"] = False
                chunks = pymupdf4llm.to_markdown(doc, pages=pages, **kwargs)
            for i, chunk in enumerate(chunks):
                page_no = chunk.get("metadata", {}).get("page_number") or pages[i] + 1
                texts[page_no - 1] = chunk["text"].strip()
            done += len(pages)
            progress(done, n)

        batch: list[int] = []
        for pno in range(n):
            if cancelled():
                raise CancelledError()
            if pno not in by_model:
                batch.append(pno)
                if len(batch) == _PDF_BATCH:
                    layout_pages(batch)
                    batch = []
                continue
            if batch:  # Reihenfolge der Fortschrittsanzeige einhalten
                layout_pages(batch)
                batch = []
            try:
                texts[pno] = read_page(*page_image(doc[pno])).strip()
                done += 1
                progress(done, n)
            except Exception as exc:
                # Modell nicht erreichbar o. Ä.: diese und alle weiteren Seiten wie bisher lesen
                warnings.append(f"Vision-Modell konnte Seite {pno + 1} nicht lesen ({exc}); "
                                "diese und weitere Seiten mit der eingebauten Texterkennung gelesen.")
                by_model = set()
                batch.append(pno)
        if batch:
            layout_pages(batch)
        parts = [f"<!-- Seite {pno + 1} -->\n\n{texts.get(pno, '')}\n" for pno in range(n)]

    images = {p.name: p for p in raw_dir.iterdir() if p.is_file()}
    md = "\n\n".join(parts)
    # pymupdf4llm schreibt Bildpfade relativ zum Arbeitsverzeichnis -> auf Rohnamen kürzen
    md = re.sub(r"!\[([^\]]*)\]\(([^)\s]*?)([^/\\)\s]+)\)", lambda m: f"![{m.group(1)}]({m.group(3)})" if m.group(3) in images else m.group(0), md)
    return Extracted(markdown=md, images=images, pages=n, meta=info, warnings=warnings)


# ----------------------------------------------------------- Office / HTML / MSG

_md_lock = threading.Lock()
_markitdown = None


def _get_markitdown():
    global _markitdown
    with _md_lock:
        if _markitdown is None:
            from markitdown import MarkItDown

            _markitdown = MarkItDown()
        return _markitdown


_DATA_URI_RE = re.compile(r"!\[([^\]]*)\]\(data:(image/[\w.+-]+);base64,([A-Za-z0-9+/=\s]+)\)")


def _extract_data_uris(md: str, raw_dir: Path, prefix: str = "img") -> tuple[str, dict[str, Path]]:
    images: dict[str, Path] = {}

    def repl(m: re.Match) -> str:
        alt, mime, data = m.group(1), m.group(2), m.group(3)
        ext = IMAGE_MIME_EXT.get(mime.lower())
        if ext is None:  # z. B. SVG: nicht als Datei übernehmen
            return f"[Bild: {alt}]" if alt else ""
        name = f"{prefix}-{len(images) + 1:04d}{ext}"
        try:
            (raw_dir / name).write_bytes(base64.b64decode(re.sub(r"\s+", "", data)))
        except Exception:
            return ""
        images[name] = raw_dir / name
        return f"![{alt}]({name})"

    return _DATA_URI_RE.sub(repl, md), images


def _office_meta(path: Path) -> dict:
    """Titel/Autor/Datum aus docProps/core.xml (docx, pptx, xlsx)."""
    try:
        with zipfile.ZipFile(path) as zf:
            root = ElementTree.fromstring(zf.read("docProps/core.xml"))
    except Exception:
        return {}
    ns = {
        "dc": "http://purl.org/dc/elements/1.1/",
        "dcterms": "http://purl.org/dc/terms/",
    }

    def get(tag: str) -> str | None:
        el = root.find(tag, ns)
        return el.text.strip() if el is not None and el.text and el.text.strip() else None

    created = get("dcterms:created")
    return {
        "title": get("dc:title"),
        "author": get("dc:creator"),
        "subject": get("dc:subject"),
        "created": created[:10] if created else None,
    }


def extract_markitdown(path: Path, raw_dir: Path, kind: str) -> Extracted:
    result = _get_markitdown().convert(str(path), keep_data_uris=True)
    md = result.markdown or ""
    md, images = _extract_data_uris(md, raw_dir)
    pages = None
    if kind == "powerpoint":
        md, pages = re.subn(r"<!-- Slide number: (\d+) -->", r"<!-- Folie \1 -->", md)
    meta = _office_meta(path) if path.suffix.lower() in (".docx", ".pptx", ".xlsx") else {}
    if not meta.get("title") and result.title:
        meta["title"] = result.title.strip()
    return Extracted(markdown=md, images=images, pages=pages or None, meta=meta)


# ------------------------------------------------------------------------ E-Mail


def extract_eml(path: Path, raw_dir: Path, opts, progress: Progress, cancelled: Cancelled,
                read_page: ReadPage | None = None) -> Extracted:
    from markdownify import markdownify

    msg = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    subject = str(msg.get("subject", "") or "").strip()
    lines = [f"# {subject or '(ohne Betreff)'}", ""]
    for label, key in (("Von", "from"), ("An", "to"), ("Cc", "cc"), ("Datum", "date")):
        if msg.get(key):
            lines.append(f"- **{label}:** {msg.get(key)}")
    lines.append("")

    body = msg.get_body(preferencelist=("html", "plain"))
    if body is not None:
        content = body.get_content()
        if body.get_content_type() == "text/html":
            content = markdownify(content, heading_style="ATX", strip=["script", "style"])
        lines.append(re.sub(r"\n{3,}", "\n\n", content).strip())

    images: dict[str, Path] = {}
    warnings: list[str] = []
    attachments = [p for p in msg.iter_attachments()]
    if attachments:
        lines += ["", "## Anhänge", ""]
    for part in attachments:
        name = part.get_filename() or "anhang"
        ctype = part.get_content_type()
        payload = part.get_payload(decode=True) or b""
        lines.append(f"- {name} ({ctype}, {len(payload) // 1024} KB)")
    for idx, part in enumerate(attachments, 1):
        if cancelled():
            raise CancelledError()
        name = part.get_filename() or f"anhang-{idx}"
        payload = part.get_payload(decode=True) or b""
        ext = IMAGE_MIME_EXT.get(part.get_content_type())
        if ext is not None:
            raw = f"img-mail-{idx:03d}{ext}"
            (raw_dir / raw).write_bytes(payload)
            images[raw] = raw_dir / raw
            lines += ["", f"### Anhang: {name}", "", f"![{name}]({raw})"]
            continue
        if file_type(Path(name)) and Path(name).suffix.lower() != ".eml":
            # Anhang (PDF, Word, …) mit umwandeln
            with tempfile.TemporaryDirectory() as tmp:
                src = Path(tmp) / f"anhang{Path(name).suffix.lower()}"
                src.write_bytes(payload)
                try:
                    sub = extract(src, raw_dir / f"att{idx}", opts, lambda *_: None, cancelled, read_page)
                except Exception as exc:
                    warnings.append(f"Anhang {name} nicht umgewandelt: {exc}")
                    continue
            sub_md = sub.markdown
            for raw_name, p in sub.images.items():
                new = f"img-att{idx}-{raw_name}"
                p.rename(raw_dir / new)
                images[new] = raw_dir / new
                sub_md = sub_md.replace(f"]({raw_name})", f"]({new})")
            sub_md = re.sub(r"^(#{1,4}) ", r"#\1 ", sub_md, flags=re.M)  # Überschriften eine Ebene tiefer
            lines += ["", f"## Anhang: {name}", "", sub_md]
            warnings += [f"Anhang {name}: {w}" for w in sub.warnings]
    progress(1, 1)
    meta = {"title": subject or None, "author": str(msg.get("from") or "") or None}
    try:
        meta["created"] = msg["date"].datetime.date().isoformat() if msg.get("date") else None
    except Exception:
        pass
    return Extracted(markdown="\n".join(lines), images=images, meta=meta, warnings=warnings)
