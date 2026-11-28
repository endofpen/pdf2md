#!/usr/bin/env python3
"""Erzeugt Offline-Pakete von PDF -> Markdown für Rechner OHNE Internet.

Auf einem Rechner MIT Internet ausführen (Python 3.10+, beliebiges Betriebssystem):

    python scripts/build_offline.py                    # alle Plattformen
    python scripts/build_offline.py windows-x64        # nur Windows
    python scripts/build_offline.py windows-x64 --installer   # Windows + Installationsprogramm (nur unter Windows)
    python scripts/build_offline.py linux-x64 --docker # Linux + Docker-Image

Ergebnis in ./dist/:
    pdf2md-setup-windows-x64.exe        Installationsprogramm (nur mit --installer, braucht Inno Setup 6)
    pdf2md-offline-windows-x64.zip      entpacken, pdf2md.exe (bzw. start.bat) doppelklicken
    pdf2md-offline-linux-x64.tar.gz     entpacken, ./start.sh
    pdf2md-offline-linux-arm64.tar.gz
    pdf2md-offline-macos-arm64.tar.gz
    pdf2md-docker-image-<arch>.tar.gz   docker load -i ... (nur mit --docker, Architektur des Build-Rechners)

Jedes Paket enthält ein portables Python (python-build-standalone) und alle
Abhängigkeiten inkl. OCR-Modelle. Auf dem Zielrechner muss nichts installiert sein.

Das Windows-Paket enthält zusätzlich pdf2md.exe (startet ohne Konsolenfenster, mit Symbol im
Infobereich). Sie wird mit dem C#-Compiler gebaut, der jedem Windows beiliegt; auf anderen
Systemen fehlt sie im Paket, start.bat funktioniert trotzdem.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

# Windows-Konsolen (cp1252) können Zeichen wie ↓ und ✓ nicht darstellen -> nie daran abstürzen
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / "build"
DIST = ROOT / "dist"
CACHE = BUILD / "cache"

PY_VERSION = "3.12"
PBS_RELEASE = "20251014"
PBS_PY = "3.12.12"
PBS_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/"
    f"{PBS_RELEASE}/cpython-{PBS_PY}+{PBS_RELEASE}-{{triple}}-install_only.tar.gz"
)

_MAC = [f"macosx_{v}_0_{{arch}}" for v in (15, 14, 13, 12, 11)] + [
    f"macosx_10_{v}_{{arch}}" for v in (15, 14, 13, 12, 9)
]
TARGETS = {
    "windows-x64": {
        "triple": "x86_64-pc-windows-msvc",
        "platforms": ["win_amd64"],
        "site": "Lib/site-packages",
        "archive": "zip",
    },
    "linux-x64": {
        "triple": "x86_64-unknown-linux-gnu",
        "platforms": [f"manylinux_2_{v}_x86_64" for v in (28, 27, 26, 24, 17)] + ["manylinux2014_x86_64"],
        "site": f"lib/python{PY_VERSION}/site-packages",
        "archive": "tar.gz",
    },
    "linux-arm64": {
        "triple": "aarch64-unknown-linux-gnu",
        "platforms": [f"manylinux_2_{v}_aarch64" for v in (28, 27, 26, 24, 17)] + ["manylinux2014_aarch64"],
        "site": f"lib/python{PY_VERSION}/site-packages",
        "archive": "tar.gz",
    },
    "macos-arm64": {
        "triple": "aarch64-apple-darwin",
        "platforms": [p.format(arch=a) for a in ("arm64", "universal2") for p in _MAC],
        "site": f"lib/python{PY_VERSION}/site-packages",
        "archive": "tar.gz",
    },
}

# Dateien des Projekts, die ins Paket kommen
PROJECT_FILES = ["app", "tests", "start.sh", "start.bat", "requirements.txt", "README.md", "GLOSSARY.md", "LICENSE", "OFFLINE.md", "pdf2md.env.example"]
WINDOWS = ROOT / "packaging" / "windows"
ISCC = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe"



def run(cmd: list[str]) -> None:
    print("  $", " ".join(cmd))
    subprocess.run(cmd, check=True)


def download(url: str, dest: Path) -> Path:
    if dest.exists():
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"  ↓ {url}")
    tmp = dest.with_suffix(".part")
    with urllib.request.urlopen(url) as resp, tmp.open("wb") as fh:
        shutil.copyfileobj(resp, fh)
    tmp.rename(dest)
    return dest


def ignore_junk(_dir: str, names: list[str]) -> list[str]:
    return [n for n in names if n in ("__pycache__", ".DS_Store") or n.endswith(".pyc")]


def build_target(name: str) -> Path:
    cfg = TARGETS[name]
    print(f"\n== {name} ==")
    stage = BUILD / name / "pdf2md"
    shutil.rmtree(stage.parent, ignore_errors=True)
    stage.mkdir(parents=True)

    # 1) portables Python
    tarball = download(PBS_URL.format(triple=cfg["triple"]), CACHE / f"python-{name}.tar.gz")
    with tarfile.open(tarball) as tf:
        tf.extractall(stage, filter="tar") if sys.version_info >= (3, 12) else tf.extractall(stage)

    # 2) Abhängigkeiten für die Zielplattform
    site = stage / "python" / cfg["site"]
    cmd = [
        sys.executable, "-m", "pip", "install",
        "--target", str(site),
        "--python-version", PY_VERSION,
        "--implementation", "cp",
        "--only-binary=:all:",
        "--no-compile",
        "--disable-pip-version-check",
        "--upgrade",
        "-r", str(ROOT / "requirements.txt"),
    ]
    for p in cfg["platforms"]:
        cmd += ["--platform", p]
    run(cmd)
    if name.startswith("windows"):
        # Symbol im Infobereich (app/tray.py); --no-deps, weil die Abhängigkeiten von pystray je
        # nach Build-Rechner (macOS: pyobjc) sonst für die falsche Plattform aufgelöst würden
        run([*cmd[:6], "--no-deps", "--only-binary=:all:", "--disable-pip-version-check", "--upgrade",
             "--python-version", PY_VERSION, "--implementation", "cp", "--platform", cfg["platforms"][0],
             "pystray>=0.19", "six"])
    # pip legt bei --target ein bin/-Verzeichnis mit Skripten für den Build-Rechner an
    shutil.rmtree(site / "bin", ignore_errors=True)

    # 3) Projektdateien
    for item in PROJECT_FILES:
        src = ROOT / item
        if src.is_dir():
            shutil.copytree(src, stage / item, ignore=ignore_junk)
        elif src.exists():
            shutil.copy2(src, stage / item)

    if name.startswith("windows"):
        shutil.copy2(WINDOWS / "pdf2md.ico", stage / "pdf2md.ico")
        build_launcher(stage / "pdf2md.exe")

    # 4) Archiv
    DIST.mkdir(exist_ok=True)
    base = DIST / f"pdf2md-offline-{name}"
    if cfg["archive"] == "zip":
        out = base.with_suffix(".zip")
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
            for f in sorted(stage.rglob("*")):
                zf.write(f, f.relative_to(stage.parent))
    else:
        out = Path(str(base) + ".tar.gz")
        with tarfile.open(out, "w:gz", compresslevel=6) as tf:
            tf.add(stage, arcname="pdf2md")
    print(f"  ✓ {out.relative_to(ROOT)} ({out.stat().st_size / 1e6:.0f} MB)")
    return out


def _csc() -> Path | None:
    """C#-Compiler des .NET Framework 4 (liegt jedem Windows bei)."""
    found = shutil.which("csc")
    if found:
        return Path(found)
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    for fw in ("Framework64", "Framework"):
        csc = windir / "Microsoft.NET" / fw / "v4.0.30319" / "csc.exe"
        if csc.is_file():
            return csc
    return None


def build_launcher(out: Path) -> None:
    csc = _csc()
    if csc is None:
        print("  ! kein C#-Compiler (nur unter Windows): pdf2md.exe fehlt im Paket, start.bat geht weiterhin")
        return
    run([str(csc), "/nologo", "/target:winexe", "/optimize+", f"/win32icon:{WINDOWS / 'pdf2md.ico'}",
         "/r:System.Windows.Forms.dll", f"/out:{out}", str(WINDOWS / "launcher.cs")])


def build_installer(stage: Path) -> Path:
    print("\n== Installationsprogramm ==")
    if not ISCC.is_file():
        raise SystemExit(f"Inno Setup 6 nicht gefunden ({ISCC}). Installieren: https://jrsoftware.org/isdl.php")
    if not (stage / "pdf2md.exe").is_file():
        raise SystemExit("pdf2md.exe fehlt im Paket; das Installationsprogramm lässt sich nur unter Windows bauen.")
    sys.path.insert(0, str(ROOT))
    from app import __version__

    run([str(ISCC), "/Q", f"/DSourceDir={stage}", f"/DOutDir={DIST}", f"/DAppVersion={__version__}",
         str(WINDOWS / "pdf2md.iss")])
    out = DIST / "pdf2md-setup-windows-x64.exe"
    print(f"  ✓ {out.relative_to(ROOT)} ({out.stat().st_size / 1e6:.0f} MB)")
    return out


def build_docker() -> Path:
    print("\n== docker ==")
    DIST.mkdir(exist_ok=True)
    run(["docker", "build", "-t", "pdf2md:latest", str(ROOT)])
    import platform

    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())
    out = DIST / f"pdf2md-docker-image-{arch}.tar.gz"
    print("  $ docker save pdf2md:latest | gzip >", out.name)
    import gzip

    with gzip.open(out, "wb", compresslevel=6) as gz:
        proc = subprocess.Popen(["docker", "save", "pdf2md:latest"], stdout=subprocess.PIPE)
        shutil.copyfileobj(proc.stdout, gz)
        if proc.wait() != 0:
            raise SystemExit("docker save fehlgeschlagen")
    print(f"  ✓ {out.relative_to(ROOT)} ({out.stat().st_size / 1e6:.0f} MB)")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("targets", nargs="*", help=f"{', '.join(TARGETS)} (Standard: alle)")
    ap.add_argument("--docker", action="store_true", help="zusätzlich Docker-Image als .tar.gz exportieren")
    ap.add_argument("--installer", action="store_true",
                    help="zusätzlich das Windows-Installationsprogramm bauen (nur unter Windows, braucht Inno Setup 6)")
    ap.add_argument("--only-docker", action="store_true", help="nur das Docker-Image bauen und exportieren")
    args = ap.parse_args()
    unknown = set(args.targets) - set(TARGETS)
    if unknown:
        ap.error(f"Unbekannte Plattform(en): {', '.join(sorted(unknown))}")
    os.chdir(ROOT)
    if args.installer and "windows-x64" not in (args.targets or TARGETS):
        ap.error("--installer gehört zu windows-x64")
    if not args.only_docker:
        for t in args.targets or TARGETS:
            build_target(t)
        if args.installer:
            build_installer(BUILD / "windows-x64" / "pdf2md")
    if args.docker or args.only_docker:
        build_docker()
    print("\nFertig. Die Dateien in dist/ auf den Offline-Rechner kopieren (z.B. per USB-Stick).")


if __name__ == "__main__":
    main()
