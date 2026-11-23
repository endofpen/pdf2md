"""Ordner-Modus: Zugriffsschutz (welche Ordner dürfen gelesen werden), Ordner-Browser und Vorschau.

Was mit den Dateien passiert (Ziel, Zustand, Überspringen), entscheidet der Umwandlungsplan in plan.py.
"""

from __future__ import annotations

import os
import string
import sys
from pathlib import Path

from .formats import file_type
from .outputs import Outputs
from .plan import SKIP_DIRS, plan, plan_folder, summary


def allowed_roots() -> list[Path] | None:
    """Erlaubte Basisordner aus FOLDER_ROOTS (getrennt durch os.pathsep). None = keine Einschränkung."""
    raw = os.getenv("FOLDER_ROOTS", "").strip()
    if not raw:
        return None
    return [Path(p).expanduser().resolve() for p in raw.split(os.pathsep) if p.strip()]


def folder_mode_enabled() -> bool:
    """Ordnerzugriff nur lokal (127.0.0.1) oder mit expliziter Freigabe über FOLDER_ROOTS."""
    if os.getenv("FOLDER_MODE", "").lower() in ("0", "false", "off", "no"):
        return False
    host = os.getenv("HOST", "127.0.0.1")
    return allowed_roots() is not None or host in ("127.0.0.1", "localhost", "::1")


def check_path(path: str) -> Path:
    if not folder_mode_enabled():
        raise PermissionError("Der Ordner-Modus ist deaktiviert (FOLDER_ROOTS setzen).")
    if not path or not path.strip():
        raise ValueError("Bitte einen Ordner angeben.")
    p = Path(path.strip().strip('"')).expanduser()
    if not p.is_absolute():
        raise ValueError("Bitte einen absoluten Pfad angeben.")
    p = p.resolve()
    roots = allowed_roots()
    if roots is not None and not any(p == r or r in p.parents for r in roots):
        raise PermissionError("Dieser Ordner ist nicht freigegeben (FOLDER_ROOTS).")
    if not p.is_dir():
        raise FileNotFoundError(f"Ordner nicht gefunden: {p}")
    return p


def start_locations() -> list[dict]:
    """Einstiegspunkte für den Ordner-Browser."""
    roots = allowed_roots()
    if roots is not None:
        return [{"name": str(r), "path": str(r)} for r in roots if r.is_dir()]
    locs = [{"name": "Persönlicher Ordner", "path": str(Path.home())}]
    for name in ("Documents", "Dokumente", "Desktop", "Downloads"):
        p = Path.home() / name
        if p.is_dir():
            locs.append({"name": name, "path": str(p)})
    if sys.platform == "win32":
        for letter in string.ascii_uppercase:
            d = f"{letter}:\\"
            if os.path.exists(d):
                locs.append({"name": f"Laufwerk {letter}:", "path": d})
    elif sys.platform == "darwin":
        vols = Path("/Volumes")
        if vols.is_dir():
            locs += [{"name": v.name, "path": str(v)} for v in sorted(vols.iterdir()) if v.is_dir()]
    else:
        locs.append({"name": "/", "path": "/"})
        for base in ("/mnt", "/media"):
            if Path(base).is_dir():
                locs.append({"name": base, "path": base})
    return locs


_MAX_LISTED_FILES = 500


def list_dirs(path: str) -> dict:
    """Unterordner und Dateien eines Ordners für den Ordner-Browser."""
    p = check_path(path)
    dirs = []
    paths: list[Path] = []
    sizes: dict[Path, int] = {}
    try:
        for entry in sorted(os.scandir(p), key=lambda e: e.name.lower()):
            if entry.name.startswith(".") or entry.name.startswith("~$"):
                continue
            try:
                if entry.is_dir():
                    if entry.name not in SKIP_DIRS:
                        dirs.append({"name": entry.name, "path": entry.path})
                elif entry.is_file():
                    f = Path(entry.path)
                    paths.append(f)
                    sizes[f] = entry.stat().st_size
            except OSError:
                continue
    except PermissionError:
        pass

    # Status der umwandelbaren Dateien; deren erzeugte .md-Dateien nicht extra auflisten
    entries = plan([f for f in paths if file_type(f)])
    states = {e.src: e.state for e in entries}
    hidden = {e.md for e in entries if e.state in ("current", "outdated")}
    hidden_dirs = {Outputs(md).images_dir.name for md in hidden}
    dirs = [d for d in dirs if d["name"] not in hidden_dirs]
    files = [
        {"name": f.name, "size": sizes[f], "type": file_type(f), "state": states.get(f)}
        for f in paths
        if f not in hidden
    ]

    parent = p.parent if p.parent != p else None
    roots = allowed_roots()
    if parent is not None and roots is not None and not any(parent == r or r in parent.parents for r in roots):
        parent = None
    return {
        "path": str(p),
        "parent": str(parent) if parent else None,
        "dirs": dirs,
        "files": files[:_MAX_LISTED_FILES],
        "files_total": len(files),
    }


def scan(path: str, types: list[str], recursive: bool = True) -> dict:
    root = check_path(path)
    entries = plan_folder(root, types, recursive)
    return {"path": str(root), **summary(entries), "examples": [e.label for e in entries[:8]]}
