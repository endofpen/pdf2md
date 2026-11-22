"""Web-Oberfläche & API für die Umwandlung nach Markdown."""

from __future__ import annotations

import io
import json
import os
import time
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, diagnostics, folders, security, vision
from .converter import Options, chunks_path_for, images_dir_for, safe_stem
from .formats import FILE_TYPES, TYPE_LABELS, file_type
from .jobs import Job, JobManager

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("DATA_DIR", Path(tempfile.gettempdir()) / "pdf2md"))
OUTPUT_DIR = os.getenv("OUTPUT_DIR")  # optional: Upload-Ergebnisse zusätzlich hier ablegen
JOB_TTL = int(os.getenv("JOB_TTL_MINUTES", str(7 * 24 * 60))) * 60
MAX_MB = int(os.getenv("MAX_UPLOAD_MB", "200"))
_ID_RE = re.compile(r"^[a-f0-9]{32}$")

diagnostics.setup_logging(DATA_DIR)
app = FastAPI(title="PDF → Markdown", version=__version__)
manager = JobManager(DATA_DIR / "jobs", JOB_TTL)


@app.middleware("http")
async def guard(request: Request, call_next):
    """DNS-Rebinding und Anfragen fremder Webseiten abwehren (siehe security.py)."""
    reason = security.check_request(request.method, request.headers)
    if reason:
        diagnostics.log.warning("Abgelehnt: %s %s (Host=%s, Origin=%s)", request.method, request.url.path,
                                request.headers.get("host"), request.headers.get("origin"))
        return PlainTextResponse(reason, status_code=403)
    return await call_next(request)


@app.middleware("http")
async def log_errors(request: Request, call_next):
    """Unerwartete Serverfehler ins Protokoll schreiben, damit sie im Fehlerbericht landen."""
    try:
        return await call_next(request)
    except Exception:
        diagnostics.log.exception("Serverfehler bei %s %s", request.method, request.url.path)
        return PlainTextResponse("Interner Fehler. Details stehen im Fehlerbericht (Verlauf).", status_code=500)


# ------------------------------------------------------------------ Hilfen
def _options(form: dict) -> Options:
    def flag(name: str, default: bool) -> bool:
        v = form.get(name)
        return default if v is None else str(v).lower() in ("1", "true", "on", "yes")

    image_mode = form.get("image_mode", "files")
    table_format = form.get("table_format", "markdown")
    if image_mode not in ("files", "embed", "none"):
        raise HTTPException(400, "image_mode muss files, embed oder none sein")
    if table_format not in ("markdown", "html"):
        raise HTTPException(400, "table_format muss markdown oder html sein")
    try:
        chunk_size = max(300, min(20000, int(form.get("chunk_size") or 2000)))
    except ValueError:
        raise HTTPException(400, "chunk_size muss eine Zahl sein")
    return Options(
        image_mode=image_mode,
        table_format=table_format,
        ocr=flag("ocr", True),
        strip_header_footer=flag("strip_header_footer", False),
        page_markers=flag("page_markers", True),
        front_matter=flag("front_matter", True),
        chunks=flag("chunks", False),
        chunk_size=chunk_size,
        describe_images=flag("describe_images", False),
        password=(form.get("password") or None),
    )


def _job(job_id: str) -> Job:
    job = manager.get(job_id) if _ID_RE.match(job_id) else None
    if job is None:
        raise HTTPException(404, "Job abgelaufen oder unbekannt")
    return job


def _item(job: Job, idx: int) -> dict:
    items = job.data["items"]
    if not 0 <= idx < len(items):
        raise HTTPException(404, "Unbekannter Eintrag")
    return items[idx]


def _public_item(job: Job, item: dict) -> dict:
    out = {k: v for k, v in item.items() if k not in ("src", "password", "traceback")}
    md = Path(item["md"])
    out["md_name"] = md.name
    out["images_ref"] = images_dir_for(md).name.replace(" ", "%20").replace("(", "%28").replace(")", "%29")
    if job.data["kind"] == "upload":
        out.pop("md", None)
    return out


# --------------------------------------------------------------------- API
@app.get("/api/info")
def info() -> dict:
    cfg = vision.config()
    return {
        "vision": {"api": cfg["api"], "url": cfg["url"], "model": cfg["model"]},
        "output_dir": OUTPUT_DIR,
        "max_upload_mb": MAX_MB,
        "file_types": [{"id": t, "label": TYPE_LABELS[t], "extensions": FILE_TYPES[t]} for t in FILE_TYPES],
        "folder_mode": folders.folder_mode_enabled(),
        "folder_roots": [str(r) for r in folders.allowed_roots() or []],
    }


@app.post("/api/upload")
async def upload(request: Request, files: list[UploadFile] = File(...)) -> dict:
    form = dict((await request.form()).items())
    form.pop("files", None)
    opts = _options({k: v for k, v in form.items() if isinstance(v, str)})
    items, used = [], set()
    staging = Path(tempfile.mkdtemp(prefix="upload-", dir=DATA_DIR))
    try:
        for up in files:
            name = Path(up.filename or "dokument.pdf").name
            if file_type(Path(name)) is None:
                raise HTTPException(400, f"Nicht unterstützter Dateityp: {name}")
            stem = safe_stem(name)
            doc, n = stem, 2
            while doc.lower() in used:
                doc, n = f"{stem}_{n}", n + 1
            used.add(doc.lower())
            src = staging / doc / f"source{Path(name).suffix.lower()}"
            src.parent.mkdir(parents=True)
            size = 0
            with src.open("wb") as fh:
                while chunk := await up.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_MB * 1024 * 1024:
                        raise HTTPException(413, f"{name} ist größer als {MAX_MB} MB")
                    fh.write(chunk)
            items.append({"id": doc, "filename": name, "src": str(src), "md": f"{doc}/{doc}.md"})
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    title = items[0]["filename"] if len(items) == 1 else f"{len(items)} Dateien"
    reserved = manager.reserve()
    job_dir = reserved[1]
    for it in items:  # Dateien in den Job-Ordner verschieben
        doc_dir = job_dir / it["id"]
        shutil.move(str(Path(it["src"]).parent), doc_dir)
        it["src"] = str(doc_dir / Path(it["src"]).name)
        it["md"] = str(doc_dir / f"{it['id']}.md")
    shutil.rmtree(staging, ignore_errors=True)
    job = manager.create("upload", title, opts, items, reserved=reserved)
    return {"job_id": job.id}


@app.get("/api/fs")
def fs(path: str | None = None) -> dict:
    try:
        if not path:
            return {"path": None, "parent": None, "dirs": [], "files": [], "files_total": 0, "locations": folders.start_locations()}
        out = folders.list_dirs(path)
        out["locations"] = folders.start_locations()
        return out
    except (PermissionError, FileNotFoundError, ValueError) as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/scan")
def scan(path: str, types: str = "pdf", recursive: bool = True) -> dict:
    type_list = [t for t in types.split(",") if t in FILE_TYPES]
    if not type_list:
        raise HTTPException(400, "Bitte mindestens einen Dateityp wählen")
    try:
        return folders.scan(path, type_list, recursive)
    except (PermissionError, FileNotFoundError, ValueError) as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/folder")
async def folder(request: Request) -> dict:
    form = {k: v for k, v in (await request.form()).items() if isinstance(v, str)}
    opts = _options(form)
    type_list = [t for t in form.get("types", "pdf").split(",") if t in FILE_TYPES]
    if not type_list:
        raise HTTPException(400, "Bitte mindestens einen Dateityp wählen")
    recursive = form.get("recursive", "true").lower() in ("1", "true", "on", "yes")
    only_new = form.get("only_new", "true").lower() in ("1", "true", "on", "yes")
    try:
        root = folders.check_path(form.get("path", ""))
    except (PermissionError, FileNotFoundError, ValueError) as exc:
        raise HTTPException(400, str(exc))

    files = folders.find_files(root, type_list, recursive)
    if not files:
        raise HTTPException(400, "Keine passenden Dateien in diesem Ordner gefunden")
    targets = folders.plan_targets(files)
    items = []
    for f in files:
        md = targets[f]
        state = folders.status_of(f, md)
        item = {"filename": str(f.relative_to(root)), "src": str(f), "md": str(md)}
        if state == "foreign":
            item.update(status="skipped", reason=f"{md.name} existiert bereits und stammt nicht von pdf2md – nicht überschrieben")
        elif state == "current" and only_new:
            item.update(status="skipped", reason="bereits aktuell")
        items.append(item)

    job = manager.create("folder", str(root), opts, items, extra={"root": str(root), "types": type_list})
    return {"job_id": job.id}


@app.get("/api/jobs")
def jobs() -> list[dict]:
    return manager.list()


@app.get("/api/jobs/{job_id}")
def job_detail(job_id: str) -> dict:
    job = _job(job_id)
    data = job.snapshot()
    with job.lock:
        data["items"] = [_public_item(job, it) for it in job.data["items"]]
    return data


@app.post("/api/jobs/{job_id}/cancel")
def job_cancel(job_id: str) -> dict:
    manager.cancel(_job(job_id))
    return {"ok": True}


@app.delete("/api/jobs/{job_id}")
def job_delete(job_id: str) -> dict:
    manager.delete(_job(job_id))
    return {"ok": True}


@app.post("/api/jobs/{job_id}/retry")
def job_retry(job_id: str, idx: int | None = Form(None), password: str | None = Form(None)) -> dict:
    try:
        manager.retry(_job(job_id), idx, password)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}


@app.get("/api/jobs/{job_id}/items/{idx}/markdown")
def item_markdown(job_id: str, idx: int, download: bool = False):
    job = _job(job_id)
    item = _item(job, idx)
    md = Path(item["md"])
    # Nur selbst erzeugte Ergebnisse ausliefern, keine übersprungenen (ggf. fremden) .md-Dateien
    if item.get("status") != "done" or not md.is_file():
        raise HTTPException(404, "Markdown nicht gefunden")
    return FileResponse(md, media_type="text/markdown; charset=utf-8", filename=md.name if download else None)


@app.get("/api/jobs/{job_id}/items/{idx}/chunks")
def item_chunks(job_id: str, idx: int):
    job = _job(job_id)
    item = _item(job, idx)
    path = chunks_path_for(Path(item["md"]))
    if item.get("status") != "done" or not path.is_file():
        raise HTTPException(404, "Keine Abschnitte vorhanden")
    return FileResponse(path, media_type="application/x-ndjson; charset=utf-8", filename=path.name)


_IMAGE_MEDIA_TYPES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif",
    ".webp": "image/webp", ".bmp": "image/bmp", ".tif": "image/tiff", ".tiff": "image/tiff",
}


@app.get("/api/jobs/{job_id}/items/{idx}/images/{name}")
def item_image(job_id: str, idx: int, name: str):
    job = _job(job_id)
    img_dir = images_dir_for(Path(_item(job, idx)["md"])).resolve()
    path = (img_dir / name).resolve()
    media_type = _IMAGE_MEDIA_TYPES.get(path.suffix.lower())
    if path.parent != img_dir or media_type is None or not path.is_file():
        raise HTTPException(404, "Bild nicht gefunden")
    # Nur als Bild ausliefern, nie als Webseite – auch wenn der Inhalt etwas anderes ist
    return FileResponse(path, media_type=media_type, headers={
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    })


def _zip_item(zf: zipfile.ZipFile, md: Path, prefix: str) -> None:
    if not md.is_file():
        return
    zf.write(md, prefix + md.name)
    img_dir = images_dir_for(md)
    if img_dir.is_dir():
        for img in sorted(img_dir.iterdir()):
            zf.write(img, f"{prefix}{img_dir.name}/{img.name}")
    cpath = chunks_path_for(md)
    if cpath.is_file():
        zf.write(cpath, prefix + cpath.name)


@app.get("/api/jobs/{job_id}/download")
def download(job_id: str, idx: int | None = None):
    job = _job(job_id)
    if job.data["kind"] != "upload":
        raise HTTPException(400, "Ergebnisse liegen bereits neben den Originaldateien")
    items = [_item(job, idx)] if idx is not None else [it for it in job.data["items"] if it["status"] == "done"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for it in items:
            _zip_item(zf, Path(it["md"]), "")
    buf.seek(0)
    name = f"{Path(items[0]['md']).stem}.zip" if idx is not None else "markdown.zip"
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename=\"download.zip\"; filename*=UTF-8''{quote(name)}"},
    )


def _report_response(jobs: list[dict], name: str) -> Response:
    text = diagnostics.build_report(jobs)
    stamp = time.strftime("%Y%m%d-%H%M")
    return Response(
        text,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="pdf2md-fehlerbericht-{name}-{stamp}.md"'},
    )


@app.get("/api/jobs/{job_id}/report")
def job_report(job_id: str):
    job = _job(job_id)
    with job.lock:
        data = json.loads(json.dumps(job.data))
    return _report_response([data], job.id[:8])


@app.get("/api/report")
def full_report():
    jobs = []
    with manager.lock:
        all_jobs = list(manager.jobs.values())
    for job in all_jobs:
        with job.lock:
            jobs.append(json.loads(json.dumps(job.data)))
    jobs.sort(key=lambda j: j.get("created", ""), reverse=True)
    return _report_response(jobs[:50], "alle")


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


# Upload-Ergebnisse optional in OUTPUT_DIR spiegeln
def _export_finished() -> None:  # pragma: no cover - einfacher Hintergrund-Thread
    import threading
    import time

    exported: set[tuple[str, int]] = set()

    def loop() -> None:
        while True:
            for job in list(manager.jobs.values()):
                if job.data["kind"] != "upload":
                    continue
                for it in job.data["items"]:
                    key = (job.id, it["idx"])
                    if it["status"] == "done" and key not in exported:
                        md = Path(it["md"])
                        target = Path(OUTPUT_DIR) / md.stem
                        target.mkdir(parents=True, exist_ok=True)
                        if md.is_file():
                            shutil.copy2(md, target / md.name)
                        img_dir = images_dir_for(md)
                        if img_dir.is_dir():
                            shutil.copytree(img_dir, target / img_dir.name, dirs_exist_ok=True)
                        cpath = chunks_path_for(md)
                        if cpath.is_file():
                            shutil.copy2(cpath, target / cpath.name)
                        exported.add(key)
            time.sleep(2)

    # bereits fertige Jobs beim Start nicht erneut exportieren
    for job in manager.jobs.values():
        for it in job.data["items"]:
            if it["status"] == "done":
                exported.add((job.id, it["idx"]))
    threading.Thread(target=loop, daemon=True).start()


if OUTPUT_DIR:
    _export_finished()

app.mount("/", StaticFiles(directory=BASE_DIR / "static", html=True), name="static")
