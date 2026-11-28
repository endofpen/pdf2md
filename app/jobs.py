"""Hintergrund-Jobs mit Fortschritt, Abbruch, Wiederholung und Verlauf.

Ein Job besteht aus Einträgen (Dateien). Ein einzelner Worker-Thread arbeitet die Jobs
nacheinander ab, damit der Rechner nicht überlastet wird. Der Zustand jedes Jobs liegt als
``job.json`` im Job-Ordner und übersteht so auch einen Neustart.

Nur dieses Modul ändert den Zustand von Jobs und Einträgen. Erlaubte Übergänge:

    Job:      queued → running → done | cancelled | error,  queued → cancelled,
              done | cancelled | error → queued (wiederholen)
    Eintrag:  pending → running → done | error | cancelled,  pending → cancelled,
              error | cancelled → pending (wiederholen);  done und skipped bleiben, wie sie sind

Nach außen gibt es Sichten (:meth:`Job.view`, :meth:`Job.summary`, :meth:`Job.report_data`),
die Ergebnisdateien fertiger Einträge (:meth:`Job.outputs`) und deren Original-PDF für die
Vorschau nebeneinander (:meth:`Job.original`), aber keinen Zugriff auf die Rohdaten. Von Hand
geändertes Markdown speichert :meth:`JobManager.save_markdown`.

Hochgeladene PDFs bleiben bis zum Ablauf des Jobs liegen (für die Vorschau nebeneinander), alle
anderen hochgeladenen Originale werden nach der Umwandlung gelöscht.
"""

from __future__ import annotations

import copy
import json
import queue
import re
import shutil
import threading
import time
import traceback
import uuid
from collections import Counter
from collections.abc import Callable
from pathlib import Path

from .chunking import make_chunks
from .converter import CancelledError, PasswordRequired, convert_file
from .diagnostics import log
from .formats import file_type
from .options import Options
from .outputs import Outputs
from .plan import Entry

ACTIVE = ("queued", "running")
RETRYABLE = ("error", "cancelled")
_ITEM_TRANSITIONS = {
    "pending": {"running", "cancelled"},
    "running": {"done", "error", "cancelled"},
    "error": {"pending"},
    "cancelled": {"pending"},
    "done": set(),
    "skipped": set(),
}
_JOB_TRANSITIONS = {
    "queued": {"running", "cancelled"},
    "running": {"done", "cancelled", "error"},
    "done": {"queued"},
    "cancelled": {"queued"},
    "error": {"queued"},
}
_ID_RE = re.compile(r"^[a-f0-9]{32}$")
_PRIVATE_ITEM_KEYS = ("src", "md", "password", "traceback", "size")


class JobError(Exception):
    """Aktion passt nicht zum Zustand des Jobs (z. B. Wiederholen, während er läuft)."""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


class Job:
    def __init__(self, job_dir: Path, data: dict):
        self.dir = job_dir
        self._data = data
        self._cancel = threading.Event()
        self._lock = threading.RLock()
        self._last_save = 0.0

    # ------------------------------------------------------------ Eckdaten
    @property
    def id(self) -> str:
        return self._data["id"]

    @property
    def kind(self) -> str:
        return self._data["kind"]

    @property
    def state(self) -> str:
        return self._data["state"]

    @property
    def created(self) -> str:
        return self._data["created"]

    # ------------------------------------------------------------- Sichten
    def summary(self) -> dict:
        with self._lock:
            return {
                "id": self.id,
                "kind": self.kind,
                "title": self._data.get("title"),
                "created": self.created,
                "state": self.state,
                "total": len(self._data["items"]),
                "counts": self._counts(),
            }

    def view(self) -> dict:
        """Alles, was die Oberfläche braucht, ohne Passwörter, Tracebacks und Serverpfade."""
        with self._lock:
            data = {k: copy.deepcopy(v) for k, v in self._data.items() if k not in ("password", "error_trace", "items")}
            items = [self._public_item(it) for it in self._data["items"]]
            counts = self._counts()
            data["counts"] = counts
            data["retryable"] = sum(counts.get(s, 0) for s in RETRYABLE)
            data["has_problems"] = bool(self._data.get("error_trace")) or any(
                it["status"] == "error" or it.get("warnings") for it in self._data["items"])
            data["progress"] = self._progress()
        data["items"] = items
        return data

    def report_data(self) -> dict:
        """Rohdaten für den Fehlerbericht (mit Tracebacks, ohne Passwörter)."""
        with self._lock:
            data = copy.deepcopy(self._data)
        data.pop("password", None)
        for it in data["items"]:
            it.pop("password", None)
        return data

    def outputs(self, idx: int) -> Outputs | None:
        """Ergebnisdateien eines fertigen Eintrags; None, solange (oder wenn) er nicht fertig ist,
        damit nie eine übersprungene, fremde .md-Datei ausgeliefert wird. KeyError bei unbekanntem Eintrag."""
        with self._lock:
            items = self._data["items"]
            if not 0 <= idx < len(items):
                raise KeyError(idx)
            item = items[idx]
            return Outputs(Path(item["md"])) if item["status"] == "done" else None

    def original(self, idx: int) -> Path | None:
        """Original-PDF eines fertigen Eintrags für die Vorschau nebeneinander; None, wenn es keins
        (mehr) gibt (andere Dateitypen, verschoben, gelöscht). KeyError bei unbekanntem Eintrag."""
        with self._lock:
            items = self._data["items"]
            if not 0 <= idx < len(items):
                raise KeyError(idx)
            item = items[idx]
            if item["status"] != "done" or file_type(Path(item["filename"])) != "pdf":
                return None
            src = Path(item["src"])
        return src if src.is_file() else None

    def finished_outputs(self) -> list[Outputs]:
        with self._lock:
            return [Outputs(Path(it["md"])) for it in self._data["items"] if it["status"] == "done"]

    def _counts(self) -> dict[str, int]:
        return dict(Counter(it["status"] for it in self._data["items"]))

    def _progress(self) -> dict:
        items = self._data["items"]
        todo = sum(1 for it in items if it["status"] != "skipped")
        finished = sum(1 for it in items if it["status"] in ("done", "error", "cancelled"))
        frac = finished / todo if todo else 1.0
        current = None
        for it in items:
            if it["status"] == "running":
                done, total = it["progress"]
                if total:
                    frac += done / total / max(todo, 1)
                current = {"name": it["filename"], "page": min(done + 1, total), "pages": total}
        return {"finished": finished, "todo": todo, "pct": min(100, round(frac * 100)), "current": current}

    def _public_item(self, item: dict) -> dict:
        out = {k: copy.deepcopy(v) for k, v in item.items() if k not in _PRIVATE_ITEM_KEYS}
        label = Path(item["filename"])
        md = Path(item["md"])
        out["name"] = label.name
        out["type"] = file_type(label)
        out["md_name"] = md.name
        out["target"] = str(label.parent / md.name) if self.kind == "folder" else md.name
        out["original"] = item["status"] == "done" and out["type"] == "pdf" and Path(item["src"]).is_file()
        return out

    # -------------------------------------------------------- Übergänge
    def _set_state(self, state: str) -> None:
        if state not in _JOB_TRANSITIONS[self._data["state"]]:
            raise JobError(f"Job kann nicht von {self._data['state']} nach {state} wechseln")
        self._data["state"] = state

    @staticmethod
    def _set_item(item: dict, status: str, **fields) -> None:
        if status not in _ITEM_TRANSITIONS[item["status"]]:
            raise JobError(f"Eintrag kann nicht von {item['status']} nach {status} wechseln")
        item["status"] = status
        item.update(fields)

    def _cancel_open_items(self) -> None:
        for it in self._data["items"]:
            if it["status"] in ("pending", "running"):
                self._set_item(it, "cancelled")

    # ---------------------------------------------------------- Speichern
    def _save(self, force: bool = True) -> None:
        now = time.time()
        if not force and now - self._last_save < 1.0:
            return
        with self._lock:
            tmp = self.dir / "job.json.tmp"
            tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.dir / "job.json")
            self._last_save = now


Convert = Callable[..., object]
ItemDone = Callable[[Job, Outputs], None]


class JobManager:
    def __init__(self, jobs_dir: Path, ttl_seconds: int, *, convert: Convert = convert_file,
                 on_item_done: ItemDone | None = None, background: bool = True):
        """``convert`` wandelt eine Datei um (Signatur wie :func:`convert_file`), ``on_item_done``
        wird nach jedem fertigen Eintrag aufgerufen. Mit ``background=False`` laufen keine Threads;
        :meth:`run_pending` arbeitet die Warteschlange dann sofort ab (für Tests)."""
        self.jobs_dir = jobs_dir
        self.ttl = ttl_seconds
        self._convert = convert
        self._on_item_done = on_item_done
        self._jobs: dict[str, Job] = {}
        self._queue: queue.Queue[str] = queue.Queue()
        self._lock = threading.Lock()
        jobs_dir.mkdir(parents=True, exist_ok=True)
        self._load()
        if background:
            threading.Thread(target=self._worker, daemon=True, name="pdf2md-worker").start()
            threading.Thread(target=self._cleanup_loop, daemon=True, name="pdf2md-cleanup").start()

    # ------------------------------------------------------------ Verwaltung
    def _load(self) -> None:
        for d in self.jobs_dir.iterdir():
            f = d / "job.json"
            if not f.is_file():
                continue
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
            except Exception:
                continue
            job = Job(d, data)
            if job.state in ACTIVE:  # nach Neustart: unterbrochene Jobs als abgebrochen markieren
                job._set_state("cancelled")
                job._cancel_open_items()
                job._save()
            self._jobs[job.id] = job

    def reserve(self) -> tuple[str, Path]:
        """Job-ID und -Ordner anlegen (z. B. um Uploads vorab dort abzulegen)."""
        job_id = uuid.uuid4().hex
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True)
        return job_id, job_dir

    def create(self, kind: str, title: str, options: Options, entries: list[Entry], extra: dict | None = None,
               reserved: tuple[str, Path] | None = None) -> Job:
        """Job aus einem Umwandlungsplan anlegen; übersprungene Einträge werden nicht umgewandelt."""
        job_id, job_dir = reserved or self.reserve()
        items = [
            {"idx": i, "filename": e.label, "src": str(e.src), "md": str(e.md), "progress": [0, 0], "warnings": [],
             **({"status": "skipped", "reason": e.skip_reason} if e.skipped else {"status": "pending"})}
            for i, e in enumerate(entries)
        ]
        pending = any(it["status"] == "pending" for it in items)
        data = {
            "id": job_id,
            "kind": kind,
            "title": title,
            "created": _now(),
            "state": "queued" if pending else "done",
            "options": options.public(),
            "password": options.password,
            "current": None,
            "items": items,
            **(extra or {}),
        }
        job = Job(job_dir, data)
        job._save()
        with self._lock:
            self._jobs[job_id] = job
        if pending:
            self._queue.put(job_id)
        return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id) if _ID_RE.match(job_id) else None

    def _all(self) -> list[Job]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda j: j.created, reverse=True)

    def list(self, limit: int = 50) -> list[dict]:
        return [j.summary() for j in self._all()[:limit]]

    def report_data(self, limit: int = 50) -> list[dict]:
        return [j.report_data() for j in self._all()[:limit]]

    def cancel(self, job: Job) -> None:
        job._cancel.set()
        with job._lock:
            if job.state == "queued":
                job._set_state("cancelled")
                job._cancel_open_items()
        job._save()

    def retry(self, job: Job, idx: int | None = None, password: str | None = None) -> None:
        """Fehlgeschlagene oder abgebrochene Einträge erneut einreihen (alle oder nur ``idx``).
        Übersprungene und fertige Einträge bleiben unberührt, damit nie eine fremde .md-Datei
        überschrieben wird."""
        with job._lock:
            if job.state in ACTIVE:
                raise JobError("Job läuft noch")
            items = job._data["items"]
            if idx is None:
                chosen = [it for it in items if it["status"] in RETRYABLE]
            elif 0 <= idx < len(items) and items[idx]["status"] in RETRYABLE:
                chosen = [items[idx]]
            else:
                chosen = []
            if not chosen:
                raise JobError("Nichts zu wiederholen")
            for it in chosen:
                job._set_item(it, "pending", error=None, warnings=[], progress=[0, 0], needs_password=False,
                              traceback=None)
                if password:
                    it["password"] = password
            job._set_state("queued")
            job._data.pop("error_trace", None)
        job._cancel.clear()
        job._save()
        self._queue.put(job.id)

    def save_markdown(self, job: Job, idx: int, text: str) -> None:
        """Von Hand geändertes Markdown eines fertigen Eintrags speichern. Vorhandene RAG-Abschnitte
        werden aus dem neuen Text neu erzeugt, ein Export (OUTPUT_DIR) wird aktualisiert.

        KeyError bei unbekanntem Eintrag, JobError, wenn der Eintrag nicht fertig ist."""
        out = job.outputs(idx)
        if out is None:
            raise JobError("Nur fertig umgewandelte Dateien lassen sich bearbeiten.")
        text = text.replace("\r\n", "\n")
        with job._lock:
            item = job._data["items"][idx]
            source = Path(item["filename"]).name
            chunk_size = Options.from_public(job._data.get("options") or {}).chunk_size
        out.write_markdown(text)
        if out.chunks.is_file():
            body = re.sub(r"\A---\n.*?\n---\n", "", text, count=1, flags=re.S)
            out.write_chunks(make_chunks(body, source, chunk_size))
        with job._lock:
            item["edited"] = _now()
            item["chars"] = len(text)
        job._save()
        log.info("Job %s: Eintrag %d von Hand geändert", job.id[:8], idx)
        if self._on_item_done:
            try:
                self._on_item_done(job, out)
            except Exception:
                log.exception("Job %s: Export nach dem Bearbeiten fehlgeschlagen", job.id[:8])

    def delete(self, job: Job) -> None:
        self.cancel(job)
        with self._lock:
            self._jobs.pop(job.id, None)
        shutil.rmtree(job.dir, ignore_errors=True)

    def run_pending(self) -> None:
        """Warteschlange im aufrufenden Thread abarbeiten (ohne Worker-Thread, für Tests)."""
        while True:
            try:
                job_id = self._queue.get_nowait()
            except queue.Empty:
                return
            self._run_one(job_id)

    # ---------------------------------------------------------------- Worker
    def _worker(self) -> None:
        while True:
            self._run_one(self._queue.get())

    def _run_one(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        if job is None:
            return
        try:
            self._run(job)
        except Exception:
            log.exception("Job %s abgebrochen", job_id[:8])
            with job._lock:
                job._data["state"] = "error"  # aus jedem Zustand erlaubt: der Worker selbst ist gescheitert
                job._data["error_trace"] = traceback.format_exc()
                job._data["current"] = None
                job._cancel_open_items()
            job._save()

    def _run(self, job: Job) -> None:
        with job._lock:
            if job.state != "queued":  # inzwischen abgebrochen
                return
            job._set_state("running")
            base = Options.from_public(job._data["options"])
        job._save()
        log.info("Job %s gestartet (%s, %d Dateien)", job.id[:8], job.kind, len(job._data["items"]))

        for item in job._data["items"]:
            if item["status"] != "pending":
                continue
            if job._cancel.is_set():
                break
            self._run_item(job, item, base)

        with job._lock:
            if job._cancel.is_set():
                job._cancel_open_items()
                job._set_state("cancelled")
            else:
                job._set_state("done")
            job._data["current"] = None
            job._data["finished"] = _now()
            counts = job._counts()
        log.info("Job %s beendet: %s", job.id[:8], counts)
        job._save()

    def _run_item(self, job: Job, item: dict, base: Options) -> None:
        opts = copy.copy(base)
        opts.password = item.get("password") or job._data.get("password")
        with job._lock:
            job._set_item(item, "running")
            job._data["current"] = item["idx"]
        job._save()
        started = time.time()

        def progress(done: int, total: int) -> None:
            with job._lock:
                item["progress"] = [done, total]
            job._save(force=False)

        src, md = Path(item["src"]), Path(item["md"])
        try:
            res = self._convert(src, md, opts, progress=progress, cancelled=job._cancel.is_set,
                                display_name=Path(item["filename"]).name)
        except CancelledError:
            with job._lock:
                job._set_item(item, "cancelled")
        except PasswordRequired as exc:
            with job._lock:
                job._set_item(item, "error", error=str(exc), needs_password=True)
        except Exception as exc:
            log.exception("Job %s: Fehler bei %s", job.id[:8], src.name)
            try:
                size = src.stat().st_size
            except OSError:
                size = None
            with job._lock:
                job._set_item(item, "error", error=str(exc) or exc.__class__.__name__,
                              traceback=traceback.format_exc(), size=size)
        else:
            with job._lock:
                job._set_item(item, "done", pages=res.pages, images=len(res.images), chunks=res.chunks,
                              chars=len(res.markdown), warnings=res.warnings,
                              seconds=round(time.time() - started, 1))
                item.pop("password", None)
            if job.kind == "upload" and file_type(src) != "pdf":  # PDFs bleiben für die Vorschau
                src.unlink(missing_ok=True)
            if self._on_item_done:
                try:
                    self._on_item_done(job, Outputs(md))
                except Exception:
                    log.exception("Job %s: Nachbearbeitung von %s fehlgeschlagen", job.id[:8], src.name)
        job._save()

    def _cleanup_loop(self) -> None:
        while True:
            cutoff = time.time() - self.ttl
            for job in self._all():
                try:
                    if job.state not in ACTIVE and (job.dir / "job.json").stat().st_mtime < cutoff:
                        self.delete(job)
                except FileNotFoundError:
                    pass
            time.sleep(600)
