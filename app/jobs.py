"""Hintergrund-Jobs mit Fortschritt, Abbruch, Wiederholung und Verlauf.

Ein Job besteht aus Einträgen (Dateien). Ein einzelner Worker-Thread arbeitet die
Jobs nacheinander ab, damit der Rechner nicht überlastet wird. Der Zustand jedes
Jobs liegt als ``job.json`` im Job-Ordner und übersteht so auch einen Neustart.
"""

from __future__ import annotations

import json
import queue
import shutil
import threading
import time
import traceback
import uuid
from dataclasses import fields
from pathlib import Path

from .converter import CancelledError, Options, PasswordRequired, convert_file
from .diagnostics import log


class Job:
    def __init__(self, job_dir: Path, data: dict):
        self.dir = job_dir
        self.data = data
        self.cancel_flag = threading.Event()
        self.lock = threading.RLock()
        self._last_save = 0.0

    @property
    def id(self) -> str:
        return self.data["id"]

    def save(self, force: bool = True) -> None:
        now = time.time()
        if not force and now - self._last_save < 1.0:
            return
        with self.lock:
            tmp = self.dir / "job.json.tmp"
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.dir / "job.json")
            self._last_save = now

    def snapshot(self) -> dict:
        with self.lock:
            data = json.loads(json.dumps(self.data))
        data.pop("password", None)
        data.pop("error_trace", None)
        for item in data["items"]:
            item.pop("traceback", None)
            item.pop("src", None) if data["kind"] == "upload" else None
            item.pop("password", None)
        return data

    def summary(self) -> dict:
        with self.lock:
            items = self.data["items"]
            counts: dict[str, int] = {}
            for it in items:
                counts[it["status"]] = counts.get(it["status"], 0) + 1
            return {
                "id": self.id,
                "kind": self.data["kind"],
                "title": self.data.get("title"),
                "created": self.data["created"],
                "state": self.data["state"],
                "total": len(items),
                "counts": counts,
            }


class JobManager:
    def __init__(self, jobs_dir: Path, ttl_seconds: int):
        self.jobs_dir = jobs_dir
        self.ttl = ttl_seconds
        self.jobs: dict[str, Job] = {}
        self.queue: queue.Queue[str] = queue.Queue()
        self.lock = threading.Lock()
        jobs_dir.mkdir(parents=True, exist_ok=True)
        self._load()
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
            # nach Neustart: unterbrochene Jobs als abgebrochen markieren
            if data["state"] in ("queued", "running"):
                data["state"] = "cancelled"
                for it in data["items"]:
                    if it["status"] in ("pending", "running"):
                        it["status"] = "cancelled"
                job.save()
            self.jobs[job.id] = job

    def reserve(self) -> tuple[str, Path]:
        """Job-ID und -Ordner anlegen (z.B. um Uploads vorab dort abzulegen)."""
        job_id = uuid.uuid4().hex
        job_dir = self.jobs_dir / job_id
        job_dir.mkdir(parents=True)
        return job_id, job_dir

    def create(self, kind: str, title: str, options: Options, items: list[dict], extra: dict | None = None,
               reserved: tuple[str, Path] | None = None) -> Job:
        job_id, job_dir = reserved or self.reserve()
        data = {
            "id": job_id,
            "kind": kind,
            "title": title,
            "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "state": "queued",
            "options": options.public(),
            "password": options.password,
            "current": None,
            "items": [
                {"status": "pending", "progress": [0, 0], "warnings": [], **it, "idx": i}
                for i, it in enumerate(items)
            ],
            **(extra or {}),
        }
        if not any(it["status"] == "pending" for it in data["items"]):
            data["state"] = "done"
        job = Job(job_dir, data)
        job.save()
        with self.lock:
            self.jobs[job_id] = job
        if data["state"] == "queued":
            self.queue.put(job_id)
        return job

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def list(self, limit: int = 50) -> list[dict]:
        jobs = sorted(self.jobs.values(), key=lambda j: j.data["created"], reverse=True)
        return [j.summary() for j in jobs[:limit]]

    def cancel(self, job: Job) -> None:
        job.cancel_flag.set()
        with job.lock:
            if job.data["state"] == "queued":
                job.data["state"] = "cancelled"
                for it in job.data["items"]:
                    if it["status"] == "pending":
                        it["status"] = "cancelled"
        job.save()

    def retry(self, job: Job, idx: int | None, password: str | None) -> None:
        with job.lock:
            if job.data["state"] in ("queued", "running"):
                raise RuntimeError("Job läuft noch")
            for it in job.data["items"]:
                if (idx is None and it["status"] in ("error", "cancelled")) or it["idx"] == idx:
                    it.update(status="pending", error=None, warnings=[], progress=[0, 0], needs_password=False, traceback=None)
                    if password:
                        it["password"] = password
            job.data["state"] = "queued"
        job.cancel_flag.clear()
        job.save()
        self.queue.put(job.id)

    def delete(self, job: Job) -> None:
        self.cancel(job)
        with self.lock:
            self.jobs.pop(job.id, None)
        shutil.rmtree(job.dir, ignore_errors=True)

    # ---------------------------------------------------------------- Worker
    def _worker(self) -> None:
        while True:
            job_id = self.queue.get()
            job = self.jobs.get(job_id)
            if job is None or job.data["state"] != "queued":
                continue
            try:
                self._run(job)
            except Exception:
                log.exception("Job %s abgebrochen", job_id[:8])
                with job.lock:
                    job.data["state"] = "error"
                    job.data["error_trace"] = traceback.format_exc()
                job.save()

    def _run(self, job: Job) -> None:
        with job.lock:
            job.data["state"] = "running"
            opts_data = {f.name: job.data["options"][f.name] for f in fields(Options) if f.name in job.data["options"]}
        job.save()
        log.info("Job %s gestartet (%s, %d Dateien)", job.id[:8], job.data["kind"], len(job.data["items"]))

        for item in job.data["items"]:
            if item["status"] != "pending":
                continue
            if job.cancel_flag.is_set():
                break
            opts = Options(**opts_data)
            opts.password = item.get("password") or job.data.get("password")
            with job.lock:
                item["status"] = "running"
                job.data["current"] = item["idx"]
            job.save()
            started = time.time()

            def progress(done: int, total: int, item=item) -> None:
                with job.lock:
                    item["progress"] = [done, total]
                job.save(force=False)

            try:
                res = convert_file(
                    Path(item["src"]),
                    Path(item["md"]),
                    opts,
                    progress=progress,
                    cancelled=job.cancel_flag.is_set,
                    display_name=Path(item["filename"]).name,
                )
                with job.lock:
                    item.update(
                        status="done",
                        pages=res.pages,
                        images=len(res.images),
                        chunks=res.chunks,
                        chars=len(res.markdown),
                        warnings=res.warnings,
                        seconds=round(time.time() - started, 1),
                    )
                    item.pop("password", None)
                if job.data["kind"] == "upload":
                    Path(item["src"]).unlink(missing_ok=True)
            except CancelledError:
                with job.lock:
                    item["status"] = "cancelled"
            except PasswordRequired as exc:
                with job.lock:
                    item.update(status="error", error=str(exc), needs_password=True)
            except Exception as exc:
                log.exception("Job %s: Fehler bei %s", job.id[:8], Path(item["filename"]).name)
                try:
                    size = Path(item["src"]).stat().st_size
                except OSError:
                    size = None
                with job.lock:
                    item.update(status="error", error=str(exc) or exc.__class__.__name__,
                                traceback=traceback.format_exc(), size=size)
            job.save()

        with job.lock:
            if job.cancel_flag.is_set():
                for it in job.data["items"]:
                    if it["status"] in ("pending", "running"):
                        it["status"] = "cancelled"
                job.data["state"] = "cancelled"
            else:
                job.data["state"] = "done"
            job.data["current"] = None
            job.data["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            counts: dict[str, int] = {}
            for it in job.data["items"]:
                counts[it["status"]] = counts.get(it["status"], 0) + 1
        log.info("Job %s beendet: %s", job.id[:8], counts)
        job.save()

    def _cleanup_loop(self) -> None:
        while True:
            cutoff = time.time() - self.ttl
            for job in list(self.jobs.values()):
                try:
                    if job.data["state"] not in ("queued", "running") and (job.dir / "job.json").stat().st_mtime < cutoff:
                        self.delete(job)
                except FileNotFoundError:
                    pass
            time.sleep(600)
