"""Web-Oberfläche & API für PDF -> Markdown."""

from __future__ import annotations

import io
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import vision
from .converter import Options, _safe_stem, convert_pdf

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("DATA_DIR", Path(tempfile.gettempdir()) / "pdf2md"))
JOBS_DIR = DATA_DIR / "jobs"
OUTPUT_DIR = os.getenv("OUTPUT_DIR")  # optional: Ergebnisse zusätzlich hier ablegen
JOB_TTL = int(os.getenv("JOB_TTL_MINUTES", "120")) * 60
MAX_MB = int(os.getenv("MAX_UPLOAD_MB", "200"))
_ID_RE = re.compile(r"^[a-f0-9]{32}$")

JOBS_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="PDF → Markdown", version="1.0.0")


def _cleanup_loop() -> None:
    while True:
        cutoff = time.time() - JOB_TTL
        for job in JOBS_DIR.iterdir():
            try:
                if job.stat().st_mtime < cutoff:
                    shutil.rmtree(job, ignore_errors=True)
            except FileNotFoundError:
                pass
        time.sleep(300)


threading.Thread(target=_cleanup_loop, daemon=True).start()


def _job_dir(job_id: str) -> Path:
    if not _ID_RE.match(job_id):
        raise HTTPException(404, "Unbekannter Job")
    path = JOBS_DIR / job_id
    if not path.is_dir():
        raise HTTPException(404, "Job abgelaufen oder unbekannt")
    return path


def _doc_dir(job_id: str, doc: str) -> Path:
    job = _job_dir(job_id)
    path = (job / doc).resolve()
    if path.parent != job.resolve() or not path.is_dir():
        raise HTTPException(404, "Unbekanntes Dokument")
    return path


@app.get("/api/info")
def info() -> dict:
    cfg = vision.config()
    return {
        "vision": {"api": cfg["api"], "url": cfg["url"], "model": cfg["model"]},
        "output_dir": OUTPUT_DIR,
        "max_upload_mb": MAX_MB,
        "tesseract": shutil.which("tesseract") is not None,
    }


@app.post("/api/convert")
def convert(
    files: list[UploadFile] = File(...),
    image_mode: str = Form("files"),
    ocr: bool = Form(True),
    ocr_language: str = Form("deu+eng"),
    page_separators: bool = Form(False),
    strip_header_footer: bool = Form(False),
    describe_images: bool = Form(False),
) -> dict:
    if image_mode not in ("files", "embed", "none"):
        raise HTTPException(400, "image_mode muss files, embed oder none sein")
    if not re.fullmatch(r"[a-z_]{3,}(\+[a-z_]{3,})*", ocr_language):
        raise HTTPException(400, "Ungültige OCR-Sprache")

    opts = Options(
        image_mode=image_mode,
        ocr=ocr,
        ocr_language=ocr_language,
        page_separators=page_separators,
        strip_header_footer=strip_header_footer,
        describe_images=describe_images,
    )
    job_id = uuid.uuid4().hex
    job = JOBS_DIR / job_id
    job.mkdir(parents=True)

    used: set[str] = set()
    documents = []
    for upload in files:
        name = upload.filename or "dokument.pdf"
        stem = _safe_stem(name)
        doc_name, n = stem, 2
        while doc_name.lower() in used:
            doc_name, n = f"{stem}_{n}", n + 1
        used.add(doc_name.lower())

        doc_dir = job / doc_name
        doc_dir.mkdir()
        pdf_path = doc_dir / f"{doc_name}.pdf"
        size = 0
        with pdf_path.open("wb") as fh:
            while chunk := upload.file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_MB * 1024 * 1024:
                    break
                fh.write(chunk)

        entry = {"id": doc_name, "filename": name}
        try:
            if size > MAX_MB * 1024 * 1024:
                raise ValueError(f"Datei größer als {MAX_MB} MB")
            with pdf_path.open("rb") as fh:
                if fh.read(1024).find(b"%PDF") < 0:
                    raise ValueError("Keine gültige PDF-Datei")
            started = time.time()
            result = convert_pdf(pdf_path, doc_dir, opts, name)
            (doc_dir / f"{doc_name}.md").write_text(result.markdown, encoding="utf-8")
            entry.update(
                markdown=result.markdown,
                images=result.images,
                pages=result.pages,
                warnings=result.warnings,
                seconds=round(time.time() - started, 1),
            )
            if OUTPUT_DIR:
                _export(doc_dir, doc_name, Path(OUTPUT_DIR))
                entry["saved_to"] = str(Path(OUTPUT_DIR) / doc_name)
        except Exception as exc:
            entry["error"] = str(exc) or exc.__class__.__name__
        finally:
            pdf_path.unlink(missing_ok=True)
        documents.append(entry)

    return {"job_id": job_id, "documents": documents}


def _export(doc_dir: Path, doc_name: str, target_root: Path) -> None:
    target = target_root / doc_name
    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(doc_dir / f"{doc_name}.md", target / f"{doc_name}.md")
    if (doc_dir / "images").is_dir():
        shutil.copytree(doc_dir / "images", target / "images", dirs_exist_ok=True)


@app.get("/api/jobs/{job_id}/{doc}/images/{name}")
def image(job_id: str, doc: str, name: str):
    path = (_doc_dir(job_id, doc) / "images" / name).resolve()
    if path.parent.name != "images" or not path.is_file():
        raise HTTPException(404, "Bild nicht gefunden")
    return FileResponse(path)


@app.get("/api/jobs/{job_id}/{doc}/markdown")
def markdown(job_id: str, doc: str):
    path = _doc_dir(job_id, doc) / f"{doc}.md"
    if not path.is_file():
        raise HTTPException(404, "Markdown nicht gefunden")
    return FileResponse(path, media_type="text/markdown; charset=utf-8", filename=path.name)


@app.get("/api/jobs/{job_id}/download")
def download(job_id: str, doc: str | None = None):
    job = _job_dir(job_id)
    docs = [_doc_dir(job_id, doc)] if doc else sorted(p for p in job.iterdir() if p.is_dir())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for d in docs:
            md = d / f"{d.name}.md"
            if not md.is_file():
                continue
            prefix = "" if doc else f"{d.name}/"
            zf.write(md, prefix + md.name)
            for img in sorted((d / "images").glob("*")) if (d / "images").is_dir() else []:
                zf.write(img, f"{prefix}images/{img.name}")
    buf.seek(0)
    zip_name = f"{doc}.zip" if doc else "markdown.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename=\"download.zip\"; filename*=UTF-8''{quote(zip_name)}"},
    )


@app.get("/healthz")
def healthz() -> Response:
    return Response("ok", media_type="text/plain")


app.mount("/", StaticFiles(directory=BASE_DIR / "static", html=True), name="static")
