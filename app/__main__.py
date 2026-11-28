"""Startpunkt: ``python -m app`` startet den Webserver und öffnet den Browser."""

import os
import threading
import webbrowser

import uvicorn

from .settings import load_env_file


def main() -> None:
    load_env_file()
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", "8000"))
    url = f"http://{'localhost' if host in ('0.0.0.0', '127.0.0.1') else host}:{port}"
    if os.getenv("NO_BROWSER", "") == "":
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"\n  PDF → Markdown läuft auf {url}  (Beenden mit Strg+C)\n", flush=True)
    uvicorn.run("app.main:app", host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
