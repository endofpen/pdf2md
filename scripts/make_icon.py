#!/usr/bin/env python3
"""Erzeugt aus packaging/icon.svg die Icon-Dateien:

    app/static/icon-192.png        für Browser und „Zum Startbildschirm hinzufügen“
    packaging/icon-256.png         große Fassung (z. B. für GitHub)

Nur nötig, wenn sich das Icon ändert; die Ergebnisse liegen im Repository. Gezeichnet wird mit
einem installierten Chrome/Chromium (headless), weil nur ein Browser die SVG-Verläufe vollständig
kann; zugeschnitten wird mit Pillow.

    python scripts/make_icon.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
CHROMES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome", "chromium", "chromium-browser", "chrome", "msedge",
)


def chrome() -> str:
    for c in CHROMES:
        found = shutil.which(c) or (c if Path(c).is_file() else None)
        if found:
            return found
    sys.exit("Kein Chrome/Chromium gefunden.")


def render(svg: Path, size: int, out: Path, browser: str, tmp: Path) -> None:
    page = tmp / f"icon-{size}.html"
    page.write_text(
        "<!doctype html><html><body style='margin:0;background:transparent'>"
        f"<img src='{svg.as_uri()}' width='{size}' height='{size}' style='display:block'></body></html>",
        encoding="utf-8",
    )
    subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    f"--user-data-dir={tmp / 'profile'}", "--default-background-color=00000000",
                    f"--window-size={size},{size}", f"--screenshot={out}", page.as_uri()],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)


def main() -> None:
    browser = chrome()
    svg = ROOT / "packaging" / "icon.svg"
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        for size, dest in ((192, ROOT / "app" / "static" / "icon-192.png"), (256, ROOT / "packaging" / "icon-256.png")):
            render(svg, size, tmp / f"{size}.png", browser, tmp)
            Image.open(tmp / f"{size}.png").convert("RGBA").crop((0, 0, size, size)).save(dest, optimize=True)
    print("ok: app/static/icon-192.png, packaging/icon-256.png")

if __name__ == "__main__":
    main()
