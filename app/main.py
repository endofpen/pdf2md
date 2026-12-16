"""Web-Oberfläche & API für die Umwandlung nach Markdown."""

from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles

from . import __version__, diagnostics, folders, security, settings, vision
from .formats import FILE_TYPES, TYPE_LABELS, PdfLocked, file_type, pdf_page_png, pdf_page_sizes
from .jobs import Job, JobError, JobManager
from .options import Options
from .outputs import Outputs
from .plan import Entry, plan_folder, unique_names

_from_env_file = settings.load_env_file()  # vor allen Einstellungen lesen
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.getenv("DATA_DIR", Path(tempfile.gettempdir()) / "pdf2md"))
OUTPUT_DIR = os.getenv("OUTPUT_DIR")  # optional: Upload-Ergebnisse zusätzlich hier ablegen
JOB_TTL = int(os.getenv("JOB_TTL_MINUTES", str(7 * 24 * 60))) * 60
MAX_MB = int(os.getenv("MAX_UPLOAD_MB", "200"))
MAX_EDIT_MB = 20  # Obergrenze für von Hand geändertes Markdown


def _export(job: Job, out: Outputs) -> None:
    """Upload-Ergebnisse zusätzlich in OUTPUT_DIR ablegen (``OUTPUT_DIR/bericht/bericht.md`` …)."""
    if job.kind == "upload":
        out.copy_to(Path(OUTPUT_DIR) / out.md.stem)


diagnostics.setup_logging(DATA_DIR)
if _from_env_file:  # nur Namen protokollieren, nie Werte (API-Schlüssel)
    diagnostics.log.info("Einstellungen aus pdf2md.env: %s", ", ".join(_from_env_file))
app = FastAPI(title="PDF → Markdown", version=__version__)
manager = JobManager(DATA_DIR / "jobs", JOB_TTL, on_item_done=_export if OUTPUT_DIR else None)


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
    try:
        return Options.from_form(form)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


def _job(job_id: str) -> Job:
    job = manager.get(job_id)
    if job is None:
        raise HTTPException(404, "Job abgelaufen oder unbekannt")
    return job


def _outputs(job_id: str, idx: int) -> Outputs:
    """Ergebnisdateien eines fertigen Eintrags, sonst 404."""
    try:
        out = _job(job_id).outputs(idx)
    except KeyError:
        raise HTTPException(404, "Unbekannter Eintrag")
    if out is None or not out.md.is_file():
        raise HTTPException(404, "Markdown nicht gefunden")
    return out


# --------------------------------------------------------------------- API
@app.get("/api/info")
def info() -> dict:
    return {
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
    names = [Path(up.filename or "dokument.pdf").name for up in files]
    for name in names:
        if file_type(Path(name)) is None:
            raise HTTPException(400, f"Nicht unterstützter Dateityp: {name}")

    reserved = manager.reserve()
    job_dir = reserved[1]
    entries = []
    try:
        for up, name, doc in zip(files, names, unique_names(names)):
            src = job_dir / doc / f"source{Path(name).suffix.lower()}"
            src.parent.mkdir(parents=True)
            size = 0
            with src.open("wb") as fh:
                while chunk := await up.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_MB * 1024 * 1024:
                        raise HTTPException(413, f"{name} ist größer als {MAX_MB} MB")
                    fh.write(chunk)
            entries.append(Entry(src, job_dir / doc / f"{doc}.md", name, "new"))
    except Exception:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise

    title = names[0] if len(names) == 1 else f"{len(names)} Dateien"
    job = manager.create("upload", title, opts, entries, reserved=reserved)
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

    entries = plan_folder(root, type_list, recursive, only_new)
    if not entries:
        raise HTTPException(400, "Keine passenden Dateien in diesem Ordner gefunden")
    job = manager.create("folder", str(root), opts, entries, extra={"root": str(root), "types": type_list})
    return {"job_id": job.id}


@app.get("/api/jobs")
def jobs() -> list[dict]:
    return manager.list()


@app.get("/api/jobs/{job_id}")
def job_detail(job_id: str) -> dict:
    return _job(job_id).view()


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
    except JobError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}


@app.get("/api/jobs/{job_id}/items/{idx}/markdown")
def item_markdown(job_id: str, idx: int, download: bool = False):
    md = _outputs(job_id, idx).md
    return FileResponse(md, media_type="text/markdown; charset=utf-8", filename=md.name if download else None)


@app.put("/api/jobs/{job_id}/items/{idx}/markdown")
async def item_markdown_save(job_id: str, idx: int, request: Request) -> dict:
    """Von Hand geändertes Markdown speichern (Rohtext im Body)."""
    job = _job(job_id)
    body = await request.body()
    if len(body) > MAX_EDIT_MB * 1024 * 1024:
        raise HTTPException(413, f"Das Markdown ist größer als {MAX_EDIT_MB} MB")
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(400, "Das Markdown muss UTF-8 sein")
    try:
        await run_in_threadpool(manager.save_markdown, job, idx, text)
    except KeyError:
        raise HTTPException(404, "Unbekannter Eintrag")
    except JobError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True, "chars": len(text)}


def _original(job_id: str, idx: int) -> Path:
    try:
        src = _job(job_id).original(idx)
    except KeyError:
        raise HTTPException(404, "Unbekannter Eintrag")
    if src is None:
        raise HTTPException(404, "Das Original-PDF ist nicht mehr da")
    return src


@app.get("/api/jobs/{job_id}/items/{idx}/pages")
def item_pages(job_id: str, idx: int) -> dict:
    """Seitengrößen des Original-PDFs für die Vorschau nebeneinander."""
    try:
        sizes = pdf_page_sizes(_original(job_id, idx))
    except PdfLocked:
        return {"locked": True, "pages": []}
    return {"locked": False, "pages": [{"w": w, "h": h} for w, h in sizes]}


@app.get("/api/jobs/{job_id}/items/{idx}/pages/{number}.png")
def item_page_image(job_id: str, idx: int, number: int, w: int = 900):
    try:
        png = pdf_page_png(_original(job_id, idx), number, w)
    except PdfLocked:
        raise HTTPException(409, "Das PDF ist passwortgeschützt")
    except IndexError:
        raise HTTPException(404, "Seite gibt es nicht")
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=600",
                                                         "X-Content-Type-Options": "nosniff"})


@app.get("/api/jobs/{job_id}/items/{idx}/preview")
def item_preview(job_id: str, idx: int):
    """Markdown für die Vorschau: Bildverweise zeigen auf den Bild-Endpunkt dieses Eintrags."""
    out = _outputs(job_id, idx)
    return PlainTextResponse(out.preview(f"api/jobs/{job_id}/items/{idx}/images"),
                             media_type="text/markdown; charset=utf-8")


@app.get("/api/jobs/{job_id}/items/{idx}/chunks")
def item_chunks(job_id: str, idx: int):
    path = _outputs(job_id, idx).chunks
    if not path.is_file():
        raise HTTPException(404, "Keine Abschnitte vorhanden")
    return FileResponse(path, media_type="application/x-ndjson; charset=utf-8", filename=path.name)


@app.get("/api/jobs/{job_id}/items/{idx}/images/{name}")
def item_image(job_id: str, idx: int, name: str):
    found = _outputs(job_id, idx).image(name)
    if found is None:
        raise HTTPException(404, "Bild nicht gefunden")
    path, media_type = found
    # Nur als Bild ausliefern, nie als Webseite – auch wenn der Inhalt etwas anderes ist
    return FileResponse(path, media_type=media_type, headers={
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
    })


@app.get("/api/jobs/{job_id}/download")
def download(job_id: str, idx: int | None = None):
    job = _job(job_id)
    if job.kind != "upload":
        raise HTTPException(400, "Ergebnisse liegen bereits neben den Originaldateien")
    outputs = [_outputs(job_id, idx)] if idx is not None else job.finished_outputs()
    if not outputs:
        raise HTTPException(404, "Noch keine fertigen Ergebnisse")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for out in outputs:
            for path, rel in out.files():
                zf.write(path, rel)
    buf.seek(0)
    name = f"{outputs[0].md.stem}.zip" if idx is not None else "markdown.zip"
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
    return _report_response([job.report_data()], job.id[:8])


@app.get("/api/report")
def full_report():
    return _report_response(manager.report_data(50), "alle")


# ------------------------------------------------------------ Vision-Modelle
def _vision_call(fn, *args):
    try:
        return fn(*args)
    except vision.VisionError as exc:
        raise HTTPException(400, str(exc))
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


async def _vision_form(request: Request) -> dict:
    return {k: v for k, v in (await request.form()).items() if isinstance(v, str)}


@app.get("/api/vision/models")
def vision_models() -> dict:
    return {"editable": vision.editable(), "default": vision.default_id(),
            "models": [m.public() for m in vision.models()]}


@app.post("/api/vision/models")
async def vision_create(request: Request) -> dict:
    return _vision_call(vision.save, await _vision_form(request)).public()


@app.put("/api/vision/models/{model_id}")
async def vision_update(model_id: str, request: Request) -> dict:
    return _vision_call(vision.save, await _vision_form(request), model_id).public()


@app.delete("/api/vision/models/{model_id}")
def vision_delete(model_id: str) -> dict:
    _vision_call(vision.delete, model_id)
    return {"ok": True}


@app.post("/api/vision/export")
async def vision_export(request: Request) -> Response:
    """Modell-Konfiguration als JSON-Datei. POST (nicht GET), weil sie API-Schlüssel enthalten kann:
    so greift der Schutz gegen Anfragen fremder Seiten."""
    form = await _vision_form(request)
    keys = form.get("keys", "").lower() in ("1", "true", "on", "yes")
    data = _vision_call(vision.export_models, keys)
    name = f"pdf2md-modelle-{time.strftime('%Y-%m-%d')}{'-mit-schluesseln' if data['includes_keys'] else ''}.json"
    return Response(json.dumps(data, ensure_ascii=False, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@app.post("/api/vision/import")
async def vision_import(file: UploadFile = File(...)) -> dict:
    raw = await file.read(vision._IMPORT_MAX_BYTES + 1)
    result = _vision_call(vision.import_models, raw)
    diagnostics.log.info("Modell-Konfiguration importiert: %d neu, %d aktualisiert, %d übersprungen",
                         len(result["added"]), len(result["updated"]), len(result["skipped"]))
    return result


@app.post("/api/vision/test")
async def vision_test(request: Request) -> dict:
    """Testbild mit den Eingaben aus dem Formular senden (auch ungespeichert)."""
    form = await _vision_form(request)
    return await run_in_threadpool(_vision_call, vision.test, form, form.get("id") or None)


@app.get("/api/vision/test-image.png")
def vision_test_image() -> Response:
    return Response(vision.test_image(), media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


class _Static(StaticFiles):
    def file_response(self, *args, **kwargs):
        resp = super().file_response(*args, **kwargs)
        # Browser fragt jedes Mal nach (meist 304): nach einem Update nie mehr alte app.js/net.js/style.css
        resp.headers.setdefault("Cache-Control", "no-cache")
        return resp


app.mount("/", _Static(directory=BASE_DIR / "static", html=True), name="static")
