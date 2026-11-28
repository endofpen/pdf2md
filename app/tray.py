"""Start als Desktop-Anwendung (``pdf2md.exe``, Startmenü): ohne Konsolenfenster.

Startet den Webserver im Hintergrund, öffnet den Browser und legt ein Symbol in den Infobereich
der Taskleiste mit „pdf2md öffnen“ und „Beenden“. Läuft pdf2md schon, wird nur der Browser
geöffnet. Ist der Port von einem anderen Programm belegt, wird der nächste freie genommen.

Ohne ``pystray`` (nur im Windows-Paket enthalten) oder ohne Infobereich läuft der Server einfach
weiter, bis der Prozess beendet wird.

    python -m app.tray
"""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from .settings import load_env_file

ICON = Path(__file__).resolve().parent / "static" / "icon-192.png"


def _quiet_streams() -> None:
    """pythonw.exe hat keine Konsole: sys.stdout/sys.stderr sind None und würden beim ersten print
    oder Logeintrag abstürzen."""
    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))


def _is_pdf2md(url: str) -> bool:
    try:
        with urllib.request.urlopen(url + "/healthz", timeout=1.5) as resp:
            return json.loads(resp.read()).get("ok") is True
    except Exception:
        return False


def _port_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET) as s:
        try:
            s.bind((host, port))
        except OSError:
            return False
    return True


def _url(host: str, port: int) -> str:
    return f"http://{'localhost' if host in ('0.0.0.0', '127.0.0.1', '::1') else host}:{port}"


def main() -> None:
    _quiet_streams()
    load_env_file()
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    open_browser = os.getenv("NO_BROWSER", "") == ""

    if _is_pdf2md(_url(host, port)):  # läuft schon: nur den Browser öffnen
        if open_browser:
            webbrowser.open(_url(host, port))
        return
    for candidate in range(port, port + 20):
        if _port_free(host, candidate):
            port = candidate
            break
    url = _url(host, port)
    os.environ["PORT"] = str(port)

    import uvicorn

    server = uvicorn.Server(uvicorn.Config("app.main:app", host=host, port=port, log_level="warning", log_config=None))
    thread = threading.Thread(target=server.run, name="pdf2md-server", daemon=True)
    thread.start()
    for _ in range(300):  # bis zu 30 s auf den Start warten (erster Start lädt die Modelle)
        if server.started or not thread.is_alive():
            break
        time.sleep(.1)
    if not server.started:
        sys.exit(1)
    if open_browser:
        webbrowser.open(url)

    try:
        _tray(url, server)
    except Exception:
        thread.join()  # kein Infobereich (z. B. ohne Desktop): Server läuft einfach weiter
    server.should_exit = True
    thread.join(timeout=10)


def _tray(url: str, server) -> None:
    import pystray
    from PIL import Image

    def quit_app(icon, _item) -> None:
        server.should_exit = True
        icon.stop()

    icon = pystray.Icon(
        "pdf2md", Image.open(ICON), f"pdf2md läuft auf {url}",
        menu=pystray.Menu(
            pystray.MenuItem("pdf2md öffnen", lambda _icon, _item: webbrowser.open(url), default=True),
            pystray.MenuItem("Beenden", quit_app),
        ),
    )
    icon.run()


if __name__ == "__main__":
    main()
