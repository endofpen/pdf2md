"""Einstellungen aus der Datei ``pdf2md.env`` neben start.bat/start.sh.

Gleiches Format wie eine .env-Datei: eine Einstellung pro Zeile als ``NAME=Wert``, ``#`` beginnt
einen Kommentar. Echte Umgebungsvariablen haben Vorrang. So trägt man z. B. den Zugang zu einem
Vision-Modell (URL, Modellname, API-Schlüssel) einmal ein, ohne start.bat zu ändern.
Eine andere Datei lässt sich über die Umgebungsvariable ``PDF2MD_ENV`` angeben.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent.parent / "pdf2md.env"


def config_dir() -> Path:
    """Ordner für Einstellungen, die in der Oberfläche gespeichert werden (z. B. Vision-Modelle).
    Liegt außerhalb des Programmordners, damit ein neues Offline-Paket sie übernimmt.
    ``CONFIG_DIR`` überschreibt den Standard."""
    if os.getenv("CONFIG_DIR"):
        return Path(os.environ["CONFIG_DIR"]).expanduser()
    if sys.platform == "win32":
        return Path(os.getenv("APPDATA") or Path.home() / "AppData" / "Roaming") / "pdf2md"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "pdf2md"
    return Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "pdf2md"


def load_env_file(path: Path | None = None) -> list[str]:
    """Liest die Datei (falls vorhanden) und liefert die Namen der übernommenen Einstellungen."""
    path = path or Path(os.getenv("PDF2MD_ENV") or ENV_FILE)
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()  # -sig: BOM vom Windows-Editor
    except OSError:
        return []
    loaded = []
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = (part.strip() for part in line.split("=", 1))
        name = name.removeprefix("export ").strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            value = value.split(" #", 1)[0].strip()  # Kommentar am Zeilenende
        if name and name not in os.environ:
            os.environ[name] = value
            loaded.append(name)
    return loaded
