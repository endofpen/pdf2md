"""Optionale Bildbeschreibung über ein lokales Vision-Modell.

Unterstützt Ollama (Standard) und OpenAI-kompatible Server (z.B. LM Studio,
llama.cpp server, vLLM). Konfiguration über Umgebungsvariablen:

    VISION_API      ollama | openai               (Standard: ollama)
    VISION_URL      Basis-URL des Servers          (Standard: http://localhost:11434)
    VISION_MODEL    Modellname                     (Standard: qwen2.5vl:7b)
    VISION_PROMPT   Eigener Prompt (optional)
    VISION_TIMEOUT  Timeout in Sekunden            (Standard: 180)
"""

from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

DEFAULT_PROMPT = (
    "Beschreibe dieses Bild aus einem PDF-Dokument präzise auf Deutsch, damit ein "
    "Sprachmodell ohne Bildzugriff den Inhalt versteht. Gib enthaltenen Text wörtlich "
    "wieder. Bei Diagrammen: Achsen, Werte und Kernaussage. Bei Tabellen: als "
    "Markdown-Tabelle. Keine Einleitung, nur die Beschreibung."
)


def config() -> dict:
    api = os.getenv("VISION_API", "ollama").lower()
    default_url = "http://localhost:11434" if api == "ollama" else "http://localhost:1234/v1"
    return {
        "api": api,
        "url": os.getenv("VISION_URL", default_url).rstrip("/"),
        "model": os.getenv("VISION_MODEL", "qwen2.5vl:7b"),
        "prompt": os.getenv("VISION_PROMPT", DEFAULT_PROMPT),
        "timeout": float(os.getenv("VISION_TIMEOUT", "180")),
    }


def _post(url: str, payload: dict, timeout: float) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode(errors="replace")[:300]
        raise RuntimeError(f"HTTP {exc.code} von {url}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Vision-Server {url} nicht erreichbar ({exc.reason})") from exc


def describe_image(path: Path) -> str:
    cfg = config()
    b64 = base64.b64encode(Path(path).read_bytes()).decode()
    if cfg["api"] == "openai":
        mime = "image/jpeg" if path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
        data = _post(
            cfg["url"] + "/chat/completions",
            {
                "model": cfg["model"],
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": cfg["prompt"]},
                            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
                        ],
                    }
                ],
                "temperature": 0.1,
            },
            cfg["timeout"],
        )
        return data["choices"][0]["message"]["content"].strip()

    data = _post(
        cfg["url"] + "/api/chat",
        {
            "model": cfg["model"],
            "stream": False,
            "messages": [{"role": "user", "content": cfg["prompt"], "images": [b64]}],
            "options": {"temperature": 0.1},
        },
        cfg["timeout"],
    )
    return data["message"]["content"].strip()
