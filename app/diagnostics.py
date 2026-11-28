"""Protokoll-Datei und Fehlerberichte zum Weitergeben (z. B. als Anhang an ein GitHub-Issue).

Ein Bericht enthält Umgebung, Optionen, Fehlermeldungen samt Traceback und das Ende des
Protokolls – aber nie Dokumentinhalte oder Passwörter. Der Benutzerordner wird durch ``~``
ersetzt, damit der eigene Benutzername nicht im Bericht steht.
"""

from __future__ import annotations

import logging
import platform
import sys
import time
from collections import deque
from importlib import metadata
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import __version__

ISSUES_URL = "https://github.com/endofpen/pdf2md/issues/new"
_PACKAGES = ("pymupdf", "pymupdf4llm", "markitdown", "rapidocr", "onnxruntime", "fastapi", "uvicorn")
_SECRET_KEYS = {"password"}

log = logging.getLogger("pdf2md")
_log_file: Path | None = None


def setup_logging(data_dir: Path) -> Path:
    """Schreibt das Protokoll nach ``<data_dir>/logs/pdf2md.log`` (max. 3 × 1 MB)."""
    global _log_file
    if _log_file is not None:
        return _log_file
    log_dir = data_dir / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    _log_file = log_dir / "pdf2md.log"
    handler = RotatingFileHandler(_log_file, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.info("pdf2md %s gestartet (Python %s, %s)", __version__, platform.python_version(), platform.platform())
    return _log_file


def log_tail(lines: int = 200) -> list[str]:
    if _log_file is None or not _log_file.exists():
        return []
    with _log_file.open("r", encoding="utf-8", errors="replace") as fh:
        return [line.rstrip("\n") for line in deque(fh, maxlen=lines)]


def environment() -> dict[str, str]:
    env = {
        "pdf2md": __version__,
        "Python": platform.python_version(),
        "System": platform.platform(),
        "Architektur": platform.machine(),
        "Offline-Paket": "ja" if (Path(sys.prefix).name == "python") else "nein",
    }
    for pkg in _PACKAGES:
        try:
            env[pkg] = metadata.version(pkg)
        except metadata.PackageNotFoundError:
            env[pkg] = "nicht installiert"
    try:  # Layout-Erkennung (Spalten, Tabellen); ohne sie liest pymupdf4llm einfacher
        import pymupdf4llm

        env["Layout-Erkennung"] = "an" if getattr(pymupdf4llm, "_use_layout", False) else "aus"
    except Exception:
        env["Layout-Erkennung"] = "nicht verfügbar"
    return env


def _anonymize(text: str) -> str:
    home = str(Path.home())
    return text.replace(home, "~") if home and home != "/" else text


def _job_section(job: dict) -> list[str]:
    opts = {k: v for k, v in (job.get("options") or {}).items() if k not in _SECRET_KEYS}
    failed = [it for it in job["items"] if it.get("status") == "error" or it.get("warnings")]
    out = [
        f"## Job {job['id'][:8]} ({'Ordner' if job['kind'] == 'folder' else 'Upload'})",
        "",
        f"- Erstellt: {job.get('created')}, Status: {job.get('state')}",
        f"- Dateien: {len(job['items'])}, davon mit Fehler: {sum(1 for it in job['items'] if it.get('status') == 'error')}",
        f"- Optionen: `{opts}`",
    ]
    if job.get("error_trace"):
        out += ["", "Fehler im Job selbst:", "", "```", job["error_trace"].rstrip(), "```"]
    for it in failed:
        name = it.get("filename", "?")
        out += ["", f"### {name}", ""]
        size = it.get("size")
        if size:
            out.append(f"- Größe: {size} Bytes")
        if it.get("status") == "error":
            out.append(f"- Fehler: {it.get('error')}")
            if it.get("needs_password"):
                out.append("- Hinweis: Passwort fehlt oder ist falsch (kein Programmfehler)")
        for w in it.get("warnings") or []:
            out.append(f"- Warnung: {w}")
        if it.get("traceback"):
            out += ["", "```", it["traceback"].rstrip(), "```"]
    return out


def build_report(jobs: list[dict], tail: int = 200) -> str:
    """Fehlerbericht als Markdown für einen oder mehrere Jobs (Rohdaten aus ``job.json``)."""
    lines = [
        "# pdf2md – Fehlerbericht",
        "",
        f"Erstellt: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        "",
        "Enthält Dateinamen, Optionen und Fehlermeldungen, aber keine Dokumentinhalte und keine Passwörter.",
        f"Bitte vor dem Teilen kurz durchsehen und dann an ein Issue anhängen: {ISSUES_URL}",
        "",
        "## Umgebung",
        "",
    ]
    lines += [f"- {k}: {v}" for k, v in environment().items()]
    with_errors = [j for j in jobs if any(it.get("status") == "error" or it.get("warnings") for it in j["items"]) or j.get("error_trace")]
    if not with_errors:
        lines += ["", "Keine fehlerhaften Umwandlungen im Verlauf."]
    for job in with_errors:
        lines += [""] + _job_section(job)
    log_lines = log_tail(tail)
    if log_lines:
        lines += ["", f"## Protokoll (letzte {len(log_lines)} Zeilen)", "", "```", *log_lines, "```"]
    return _anonymize("\n".join(lines)) + "\n"
