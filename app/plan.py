"""Umwandlungsplan: welche Quelldatei wird wohin umgewandelt, und welche wird übersprungen.

Ordner-Modus, Ordner-Browser, Upload und Kommandozeile fragen alle hier. Deshalb gibt es die
Regeln nur einmal:

* Ziel neben dem Original (``bericht.pdf`` → ``bericht.md``; bei ``bericht.pdf`` und
  ``bericht.docx`` im selben Ordner ``bericht.pdf.md`` und ``bericht.docx.md``) oder in einem
  Ausgabeordner (``ausgabe/bericht/bericht.md``, gleiche Namen werden durchnummeriert).
* Zustand des Ziels: ``new``, ``current``, ``outdated`` oder ``foreign`` (eine .md-Datei, die nicht
  von pdf2md stammt).
* Übersprungen wird eine fremde .md-Datei immer, eine aktuelle nur bei „nur neue oder geänderte“.
"""

from __future__ import annotations

import os
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from .formats import FILE_TYPES, file_type
from .outputs import Outputs, is_images_dir

STATES = ("new", "current", "outdated", "foreign")
SKIP_DIRS = {"node_modules", "__pycache__", "$RECYCLE.BIN", "System Volume Information"}
_TRANSLIT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


@dataclass(frozen=True)
class Entry:
    src: Path
    md: Path
    label: str  # Anzeigename, im Ordner-Modus relativ zum gewählten Ordner
    state: str  # new | current | outdated | foreign | unsupported
    skip_reason: str | None = None

    @property
    def skipped(self) -> bool:
        return self.skip_reason is not None


# ------------------------------------------------------------------ Regeln
def state_of(src: Path, md: Path) -> str:
    if file_type(src) is None:
        return "unsupported"
    if not md.exists():
        return "new"
    if not Outputs(md).is_generated():
        return "foreign"
    try:
        return "current" if md.stat().st_mtime >= src.stat().st_mtime else "outdated"
    except OSError:
        return "outdated"


def skip_reason(state: str, md: Path, only_new: bool) -> str | None:
    if state == "unsupported":
        return "Dateityp nicht unterstützt"
    if state == "foreign":
        return f"{md.name} existiert bereits und stammt nicht von pdf2md – nicht überschrieben"
    if state == "current" and only_new:
        return "bereits aktuell"
    return None


def safe_stem(name: str) -> str:
    """ASCII-sicherer Dateiname ohne Endung."""
    stem = unicodedata.normalize("NFKD", Path(name).stem.translate(_TRANSLIT))
    stem = stem.encode("ascii", "ignore").decode()
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", stem).strip("._")
    return stem[:80] or "dokument"


def unique_names(names: list[str]) -> list[str]:
    """Sichere, eindeutige Dokumentnamen (ohne Endung). Groß/klein zählt als gleich, damit
    nichts auf Dateisystemen wie macOS oder Windows kollidiert: ``a.pdf``, ``A.docx`` → ``a``, ``A_2``."""
    used: set[str] = set()
    out = []
    for name in names:
        stem = safe_stem(name)
        doc, n = stem, 2
        while doc.lower() in used:
            doc, n = f"{stem}_{n}", n + 1
        used.add(doc.lower())
        out.append(doc)
    return out


def _beside(files: list[Path]) -> dict[Path, Path]:
    groups: dict[tuple[Path, str], list[Path]] = defaultdict(list)
    for f in files:
        groups[(f.parent, f.stem.lower())].append(f)
    return {
        f: f.with_name(f"{f.name}.md") if len(group) > 1 else f.with_suffix(".md")
        for group in groups.values()
        for f in group
    }


# ------------------------------------------------------------------- Planen
def plan(sources: list[Path], *, out_dir: Path | None = None, only_new: bool = True,
         root: Path | None = None) -> list[Entry]:
    """Plan für die Quelldateien: Ziel neben dem Original oder (mit ``out_dir``) im Ausgabeordner."""
    if out_dir is None:
        targets = _beside(sources)
    else:
        targets = {s: out_dir / doc / f"{doc}.md" for s, doc in zip(sources, unique_names([s.name for s in sources]))}
    entries = []
    for src in sources:
        md = targets[src]
        state = state_of(src, md)
        label = str(src.relative_to(root)) if root else str(src)
        entries.append(Entry(src, md, label, state, skip_reason(state, md, only_new)))
    return entries


def find_files(root: Path, types: list[str], recursive: bool = True) -> list[Path]:
    exts = {e for t in types for e in FILE_TYPES.get(t, [])}
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        # versteckte Ordner, Systemordner und eigene Bildordner auslassen
        here = Path(dirpath)
        dirnames[:] = sorted(
            d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS and not is_images_dir(here / d)
        )
        for name in sorted(filenames):
            if name.startswith(("~$", ".")):  # Office-Sperrdateien, versteckte Dateien
                continue
            if Path(name).suffix.lower() in exts:
                found.append(here / name)
        if not recursive:
            break
    return found


def plan_folder(root: Path, types: list[str], recursive: bool = True, only_new: bool = True) -> list[Entry]:
    return plan(find_files(root, types, recursive), only_new=only_new, root=root)


def summary(entries: list[Entry]) -> dict:
    """Zahlen für die Vorschau im Ordner-Modus, inkl. wie viele umgewandelt würden."""
    states = Counter(e.state for e in entries)
    return {
        "total": len(entries),
        "by_type": dict(Counter(file_type(e.src) for e in entries)),
        **{s: states[s] for s in STATES},
        "todo": {
            "only_new": sum(1 for e in entries if skip_reason(e.state, e.md, True) is None),
            "all": sum(1 for e in entries if skip_reason(e.state, e.md, False) is None),
        },
    }
