"""Ordner-Modus: Dateien in einem Ordner (rekursiv) finden und Ziel-Pfade neben den Originalen planen."""

from __future__ import annotations

import os
import string
import sys
from collections import Counter, defaultdict
from pathlib import Path

from .converter import images_dir_for, is_generated
from .formats import FILE_TYPES, file_type

_SKIP_DIRS = {"node_modules", "__pycache__", "$RECYCLE.BIN", "System Volume Information"}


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
                    if entry.name not in _SKIP_DIRS:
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
    convertible = [f for f in paths if file_type(f)]
    targets = plan_targets(convertible)
    states = {f: status_of(f, targets[f]) for f in convertible}
    hidden = {targets[f] for f, s in states.items() if s in ("current", "outdated")}
    hidden_dirs = {images_dir_for(md).name for md in hidden}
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


def find_files(root: Path, types: list[str], recursive: bool = True) -> list[Path]:
    exts = {e for t in types for e in FILE_TYPES.get(t, [])}
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        # versteckte Ordner, eigene Bildordner und Systemordner auslassen
        dirnames[:] = sorted(
            d for d in dirnames if not d.startswith(".") and not d.endswith("_images") and d not in _SKIP_DIRS
        )
        for name in sorted(filenames):
            if name.startswith(("~$", ".")):  # Office-Sperrdateien, versteckte Dateien
                continue
            if Path(name).suffix.lower() in exts:
                found.append(Path(dirpath) / name)
        if not recursive:
            break
    return found


def plan_targets(files: list[Path]) -> dict[Path, Path]:
    """Ziel-.md je Quelldatei; bei gleichem Namen (bericht.pdf + bericht.docx) mit Endung im Namen."""
    groups: dict[tuple[Path, str], list[Path]] = defaultdict(list)
    for f in files:
        groups[(f.parent, f.stem.lower())].append(f)
    targets: dict[Path, Path] = {}
    for (_, _), group in groups.items():
        for f in group:
            targets[f] = f.with_name(f"{f.name}.md") if len(group) > 1 else f.with_suffix(".md")
    return targets


def status_of(src: Path, md: Path) -> str:
    """new | current | outdated | foreign"""
    if not md.exists():
        return "new"
    if not is_generated(md):
        return "foreign"
    try:
        return "current" if md.stat().st_mtime >= src.stat().st_mtime else "outdated"
    except OSError:
        return "outdated"


def scan(path: str, types: list[str], recursive: bool = True) -> dict:
    root = check_path(path)
    files = find_files(root, types, recursive)
    targets = plan_targets(files)
    by_type = Counter(file_type(f) for f in files)
    states = Counter(status_of(f, targets[f]) for f in files)
    return {
        "path": str(root),
        "total": len(files),
        "by_type": dict(by_type),
        "new": states["new"],
        "current": states["current"],
        "outdated": states["outdated"],
        "foreign": states["foreign"],
        "examples": [str(f.relative_to(root)) for f in files[:8]],
    }
