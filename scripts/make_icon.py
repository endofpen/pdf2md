#!/usr/bin/env python3
"""Erzeugt aus packaging/icon.svg (und icon-small.svg für 16 bis 32 px) die Icon-Dateien:

    packaging/windows/pdf2md.ico   für die Exe, Verknüpfungen und das Installationsprogramm
    app/static/icon-192.png        für Browser und „Zum Startbildschirm hinzufügen“

Nur nötig, wenn sich das Icon ändert; die Ergebnisse liegen im Repository. Gezeichnet wird mit
einem installierten Chrome/Chromium (headless), weil nur ein Browser die SVG-Verläufe vollständig
kann; zusammengesetzt wird die .ico mit Pillow.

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
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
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
    big, small = ROOT / "packaging" / "icon.svg", ROOT / "packaging" / "icon-small.svg"
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        images = []
        for size in SIZES:
            out = tmp / f"{size}.png"
            render(small if size <= 32 else big, size, out, browser, tmp)
            images.append(Image.open(out).convert("RGBA").crop((0, 0, size, size)))
        ico = ROOT / "packaging" / "windows" / "pdf2md.ico"
        ico.parent.mkdir(parents=True, exist_ok=True)
        images[-1].save(ico, format="ICO", sizes=[(s, s) for s in SIZES], append_images=images[:-1])
        render(big, 192, tmp / "192.png", browser, tmp)
        Image.open(tmp / "192.png").convert("RGBA").crop((0, 0, 192, 192)).save(ROOT / "app" / "static" / "icon-192.png", optimize=True)
        images[-1].save(ROOT / "packaging" / "icon-256.png", optimize=True)
    print(f"ok: {ico.relative_to(ROOT)}, app/static/icon-192.png, packaging/icon-256.png")


if __name__ == "__main__":
    main()
