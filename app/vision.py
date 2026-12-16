"""Bildbeschreibung über Vision-Modelle: gespeicherte Modelle, Aufruf und Verbindungstest.

Ein *Modell* ist eine Zugangs-Konfiguration: Name, Basis-URL, Modellname, optional API-Schlüssel
und Schnittstelle. Zwei Schnittstellen decken praktisch alle Server ab:

* ``openai``: die OpenAI-kompatible Chat-API (``…/v1/chat/completions``). Die sprechen vLLM,
  NVIDIA NIM, LiteLLM, LM Studio, llama.cpp, Open WebUI, Firmen-Gateways und Ollama selbst.
* ``ollama``: die eigene Ollama-API (``/api/chat``).

Woher Modelle kommen:

* das Modell aus Umgebungsvariablen bzw. ``pdf2md.env`` (Kennung ``env``, nur lesbar):
  ``VISION_URL``, ``VISION_MODEL``, ``VISION_API_KEY``, ``VISION_API``, ``VISION_NO_PROXY``. Ohne Angaben ist das
  ein lokales Ollama mit ``qwen2.5vl:7b``.
* in der Oberfläche angelegte Modelle, gespeichert in ``<CONFIG_DIR>/vision-models.json``.

Neben Bildbeschreibungen (:func:`describe_image`) liest ein Modell auf Wunsch ganze, gescannte
Seiten als Markdown (:func:`read_page`).

Für alle gelten ``VISION_PROMPT`` bzw. ``VISION_PAGE_PROMPT``, ``VISION_TIMEOUT`` (Sekunden,
Standard 180, für ganze Seiten mindestens 300) und ``VISION_MAX_TOKENS`` (optional).
API-Schlüssel verlassen dieses Modul nie Richtung Oberfläche.
"""

from __future__ import annotations

import base64
import json
import os
import re
import struct
import threading
import time
import urllib.error
import urllib.request
import uuid
import zlib
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urlparse

from .formats import IMAGE_MEDIA_TYPES
from .settings import config_dir

DEFAULT_PROMPT = (
    "Beschreibe dieses Bild aus einem PDF-Dokument präzise auf Deutsch, damit ein "
    "Sprachmodell ohne Bildzugriff den Inhalt versteht. Gib enthaltenen Text wörtlich "
    "wieder. Bei Diagrammen: Achsen, Werte und Kernaussage. Bei Tabellen: als "
    "Markdown-Tabelle. Keine Einleitung, nur die Beschreibung."
)
APIS = ("auto", "openai", "ollama")
ENV_ID = "env"
_THINK_RE = re.compile(r"<think>.*?</think>\s*", re.S)
_LOCK = threading.Lock()


class VisionError(Exception):
    """Ungültige Eingabe oder unbekanntes Modell (Meldung ist für die Oberfläche gedacht)."""


@dataclass(frozen=True)
class Model:
    id: str
    name: str
    url: str
    model: str
    key: str | None = None
    api: str = "auto"  # auto | openai | ollama
    direct: bool = False  # True: System-/Umgebungs-Proxy umgehen (Server im Firmennetz)

    @property
    def resolved_api(self) -> str:
        """``auto``: OpenAI-kompatibel bei API-Schlüssel oder URL auf /v1, sonst Ollama."""
        if self.api in ("openai", "ollama"):
            return self.api
        return "openai" if self.key or self.url.rstrip("/").endswith("/v1") else "ollama"

    @property
    def editable(self) -> bool:
        return self.id != ENV_ID

    def public(self) -> dict:
        """Für die Oberfläche: alles außer dem Schlüssel, nur ob einer gesetzt ist."""
        host = urlparse(self.url).netloc or self.url
        source = "saved" if self.editable else ("env" if _env_configured() else "builtin")
        return {"id": self.id, "name": self.name, "url": self.url, "host": host, "model": self.model,
                "api": self.api, "resolved_api": self.resolved_api, "key_set": bool(self.key),
                "direct": self.direct, "proxy": system_proxy(self.url),
                "editable": self.editable, "source": source}


# ------------------------------------------------------------------ Speicher
def _store() -> Path:
    return config_dir() / "vision-models.json"


def _load_saved() -> list[Model]:
    try:
        data = json.loads(_store().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    fields = Model.__dataclass_fields__
    return [Model(**{k: v for k, v in m.items() if k in fields}) for m in data.get("models", [])]


def _write_saved(models: list[Model]) -> None:
    path = _store()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    # Datei enthält API-Schlüssel: nur für den eigenen Benutzer lesbar
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump({"models": [asdict(m) for m in models]}, fh, ensure_ascii=False, indent=1)
    tmp.replace(path)


def _env_model() -> Model:
    url = os.getenv("VISION_URL", "").strip().rstrip("/")
    key = os.getenv("VISION_API_KEY", "").strip() or None
    api = os.getenv("VISION_API", "").strip().lower()
    api = api if api in ("openai", "ollama") else "auto"
    configured = bool(url or os.getenv("VISION_MODEL", "").strip() or key)
    if not url:
        url = "http://localhost:1234/v1" if api == "openai" else "http://localhost:11434"
    direct = os.getenv("VISION_NO_PROXY", "").strip().lower() in ("1", "true", "on", "yes")
    return Model(id=ENV_ID, name="Aus pdf2md.env" if configured else "Ollama auf diesem Rechner",
                 url=url, model=os.getenv("VISION_MODEL", "").strip() or "qwen2.5vl:7b", key=key, api=api,
                 direct=direct)


def _env_configured() -> bool:
    return any(os.getenv(k, "").strip() for k in ("VISION_URL", "VISION_MODEL", "VISION_API_KEY"))


def models() -> list[Model]:
    """Alle Modelle, das Standardmodell zuerst."""
    saved = _load_saved()
    env = _env_model()
    return [env, *saved] if _env_configured() or not saved else [*saved, env]


def default_id() -> str:
    return models()[0].id


def get(model_id: str | None = None) -> Model:
    if not model_id:
        return models()[0]
    for m in models():
        if m.id == model_id or m.name.lower() == model_id.lower():
            return m
    raise VisionError(f"Modell {model_id} gibt es nicht mehr. Bitte unter Optionen ein anderes wählen.")


def editable() -> bool:
    """Modelle anlegen, ändern und testen nur, wenn pdf2md lokal läuft (oder VISION_SETTINGS=on).
    Sonst könnte jeder im Netz Bilder an einen eigenen Server umleiten."""
    if os.getenv("VISION_SETTINGS", "").lower() in ("1", "on", "true", "yes"):
        return True
    return os.getenv("HOST", "127.0.0.1") in ("127.0.0.1", "localhost", "::1")


def _check_editable() -> None:
    if not editable():
        raise PermissionError("Modelle lassen sich nur an dem Rechner ändern, auf dem pdf2md läuft (VISION_SETTINGS=on erlaubt es).")


def _clean(fields: dict, current: Model | None) -> Model:
    name = str(fields.get("name") or "").strip()
    url = str(fields.get("url") or "").strip().rstrip("/")
    model = str(fields.get("model") or "").strip()
    api = str(fields.get("api") or "auto").strip().lower()
    if url.endswith("/chat/completions"):
        url = url[: -len("/chat/completions")]
    if urlparse(url).scheme not in ("http", "https") or not urlparse(url).netloc:
        raise VisionError("Bitte eine Adresse mit http:// oder https:// angeben, z. B. https://llm.example.com/v1")
    if not model:
        raise VisionError("Bitte den Modellnamen angeben, so wie der Server ihn führt.")
    if api not in APIS:
        raise VisionError("Schnittstelle muss auto, openai oder ollama sein.")
    key = str(fields.get("key") or "").strip() or None
    if key is None and current is not None and not fields.get("clear_key"):
        # Gespeicherten Schlüssel nur an dieselbe Adresse weitergeben, nie an eine neue
        if current.url == url:
            key = current.key
        elif current.key:
            raise VisionError("Die Adresse wurde geändert. Bitte den API-Schlüssel erneut eingeben.")
    direct = str(fields.get("direct") or "").strip().lower() in ("1", "true", "on", "yes")
    return Model(id=current.id if current else uuid.uuid4().hex[:12], name=name or model, url=url,
                 model=model, key=key, api=api, direct=direct)


def save(fields: dict, model_id: str | None = None) -> Model:
    """Neues Modell anlegen (ohne ``model_id``) oder ein gespeichertes ändern. Ein leeres
    Schlüsselfeld behält den gespeicherten Schlüssel, ``clear_key`` entfernt ihn."""
    _check_editable()
    with _LOCK:
        saved = _load_saved()
        current = next((m for m in saved if m.id == model_id), None) if model_id else None
        if model_id and current is None:
            raise VisionError("Dieses Modell kann hier nicht geändert werden.")
        new = _clean(fields, current)
        _write_saved([new if m.id == new.id else m for m in saved] if current else [*saved, new])
    return new


def delete(model_id: str) -> None:
    _check_editable()
    with _LOCK:
        saved = _load_saved()
        if not any(m.id == model_id for m in saved):
            raise VisionError("Dieses Modell kann hier nicht gelöscht werden.")
        _write_saved([m for m in saved if m.id != model_id])


# ------------------------------------------------------------------ Export / Import
EXPORT_FORMAT = "pdf2md-vision-models"
_IMPORT_MAX_BYTES = 1_000_000
_IMPORT_MAX_MODELS = 200


def export_models(include_keys: bool = False) -> dict:
    """Alle Modelle als übertragbare Konfiguration. API-Schlüssel nur auf ausdrücklichen Wunsch;
    sonst steht bei Modellen mit Schlüssel ``key_required``, damit der Import daran erinnert.
    Das Modell aus pdf2md.env wird wie ein normales Modell exportiert, die bloße Voreinstellung
    (lokales Ollama ohne Angaben) nicht."""
    _check_editable()
    from . import __version__

    entries = []
    for m in models():
        if m.id == ENV_ID and not _env_configured():
            continue
        entry = {"name": m.name if m.editable else m.model, "url": m.url, "model": m.model,
                 "api": m.api, "direct": m.direct}
        if m.key and include_keys:
            entry["key"] = m.key
        elif m.key:
            entry["key_required"] = True
        entries.append(entry)
    return {
        "format": EXPORT_FORMAT,
        "version": 1,
        "app": f"pdf2md {__version__}",
        "exported": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "includes_keys": any("key" in e for e in entries),
        "models": entries,
    }


def import_models(raw: bytes | str) -> dict:
    """Modelle aus einer Exportdatei übernehmen. Gleicher Name (ohne Groß/klein) = aktualisieren,
    sonst neu anlegen. Ein gespeicherter Schlüssel bleibt, wenn die Datei keinen enthält und die
    Adresse gleich bleibt; an eine geänderte Adresse wird er nie weitergegeben.

    Ergebnis: Namen je Kategorie ``added``, ``updated``, ``unchanged``, ``missing_keys`` und
    ``skipped`` (Liste mit ``name`` und ``reason``)."""
    _check_editable()
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if len(raw) > _IMPORT_MAX_BYTES:
        raise VisionError("Die Datei ist zu groß für eine Modell-Konfiguration.")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError):
        raise VisionError("Die Datei ist kein gültiges JSON. Bitte eine mit pdf2md exportierte Datei wählen.")
    if isinstance(data, dict) and data.get("format") not in (None, EXPORT_FORMAT):
        raise VisionError("Die Datei ist keine pdf2md-Modell-Konfiguration.")
    entries = data.get("models") if isinstance(data, dict) else data
    if not isinstance(entries, list) or not entries:
        raise VisionError("Die Datei enthält keine Modelle.")
    if len(entries) > _IMPORT_MAX_MODELS:
        raise VisionError(f"Die Datei enthält mehr als {_IMPORT_MAX_MODELS} Modelle.")

    result: dict = {"added": [], "updated": [], "unchanged": [], "missing_keys": [], "skipped": []}
    with _LOCK:
        saved = _load_saved()
        for i, entry in enumerate(entries, 1):
            label = str(entry.get("name") or entry.get("model") or f"Eintrag {i}") if isinstance(entry, dict) else f"Eintrag {i}"
            if not isinstance(entry, dict):
                result["skipped"].append({"name": label, "reason": "kein gültiger Eintrag"})
                continue
            fields = {k: entry.get(k) for k in ("name", "url", "model", "api")}
            fields["direct"] = "true" if entry.get("direct") is True or str(entry.get("direct")).lower() == "true" else ""
            try:
                new = _clean({**fields, "key": entry.get("key")}, None)
            except VisionError as exc:
                result["skipped"].append({"name": label, "reason": str(exc)})
                continue
            current = next((m for m in saved if m.name.lower() == new.name.lower()), None)
            key = new.key or (current.key if current and current.url == new.url else None)
            new = Model(**{**asdict(new), "id": current.id if current else new.id, "key": key})
            if entry.get("key_required") and not key:
                result["missing_keys"].append(new.name)
            if current is None:
                saved.append(new)
                result["added"].append(new.name)
            elif current == new:
                result["unchanged"].append(new.name)
            else:
                saved = [new if m.id == current.id else m for m in saved]
                result["updated"].append(new.name)
        if result["added"] or result["updated"]:
            _write_saved(saved)
    return result


# ------------------------------------------------------------------ Aufruf
def _settings() -> dict:
    max_tokens = os.getenv("VISION_MAX_TOKENS", "").strip()
    return {
        "prompt": os.getenv("VISION_PROMPT") or DEFAULT_PROMPT,
        "timeout": float(os.getenv("VISION_TIMEOUT") or 180),
        "max_tokens": int(max_tokens) if max_tokens else None,
    }


def system_proxy(url: str) -> str | None:
    """Proxy, den Python für diese Adresse nehmen würde (Umgebungsvariablen bzw. Systemeinstellungen
    unter macOS/Windows), oder None. Zugangsdaten im Proxy werden nicht angezeigt."""
    parsed = urlparse(url)
    if not parsed.hostname:
        return None
    try:
        if urllib.request.proxy_bypass(parsed.hostname):
            return None
        proxy = urllib.request.getproxies().get(parsed.scheme)
    except Exception:
        return None
    if not proxy:
        return None
    p = urlparse(proxy if "://" in proxy else "http://" + proxy)
    return f"{p.hostname}:{p.port}" if p.port else (p.hostname or proxy)


def _html_summary(body: str) -> str:
    """Kurztext aus einer HTML-Fehlerseite: Titel bzw. sichtbarer Text statt Quelltext."""
    m = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
    title = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
    text = re.sub(r"<(script|style)\b.*?</\1>|<!--.*?-->|<[^>]+>", " ", body, flags=re.S | re.I)
    text = re.sub(r"\s+", " ", text).strip()
    if title and text.startswith(title):
        text = text[len(title):].strip()
    return (f"{title} – {text}" if title and text else title or text)[:220].rstrip(" .")


def _post(url: str, payload: dict, timeout: float, key: str | None, direct: bool = False) -> dict:
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
    # direct: ohne Proxy (leerer ProxyHandler), sonst wie Python es von sich aus macht
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({})) if direct else urllib.request.build_opener()
    proxy = None if direct else system_proxy(url)
    via = f" (über den Proxy {proxy})" if proxy else ""
    bypass_hint = (" Liegt der Server im Firmen- oder Heimnetz, beim Modell „Ohne Proxy verbinden“ einschalten."
                   if proxy else "")
    try:
        with opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403) and not proxy:
            hint = "API-Schlüssel prüfen" if key else "Server verlangt einen API-Schlüssel"
            raise RuntimeError(f"Zugriff verweigert (HTTP {exc.code}) von {url}: {hint}") from exc
        raw = exc.read().decode(errors="replace")
        is_html = bool(re.search(r"<!doctype html|<html", raw[:2000], re.I))
        if exc.code == 407:
            raise RuntimeError(f"Der Proxy {proxy or ''} verlangt eine Anmeldung (HTTP 407).{bypass_hint}") from exc
        if is_html and (proxy or exc.code in (502, 503, 504)):
            # HTML statt JSON: die Antwort stammt von einem Proxy/Gateway, nicht vom Modell-Server
            source = f"vom Proxy {proxy}" if proxy else "von einem Gateway oder Proxy vor dem Server"
            summary = _html_summary(raw)
            raise RuntimeError(
                f"HTTP {exc.code} {source}, nicht vom Modell-Server{': ' + summary if summary else ''}."
                + (bypass_hint or " Läuft der Modell-Server? Stimmt die Adresse?")) from exc
        body = (_html_summary(raw) if is_html else raw)[:300]
        if exc.code == 404:
            body += " (Adresse und Modellname prüfen; OpenAI-kompatible Server enden meist auf /v1)"
        raise RuntimeError(f"HTTP {exc.code} von {url}{via}: {body}") from exc
    except urllib.error.URLError as exc:
        hint = bypass_hint or (" Falls der Server nur über einen Proxy erreichbar ist, „Ohne Proxy verbinden“ ausschalten."
                               if direct else "")
        raise RuntimeError(f"Server {url} nicht erreichbar{via} ({exc.reason}).{hint}") from exc
    except TimeoutError as exc:
        raise RuntimeError(f"Keine Antwort von {url}{via} innerhalb von {timeout:.0f} s") from exc
    except ValueError as exc:
        raise RuntimeError(f"Antwort von {url}{via} ist kein JSON. Ist die Adresse richtig?{bypass_hint}") from exc


def _text(content) -> str:
    """Antworttext: manche Server liefern eine Liste von Teilen statt eines Strings;
    Denk-Abschnitte von Reasoning-Modellen (<think>…</think>) werden entfernt."""
    if isinstance(content, list):
        content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
    return _THINK_RE.sub("", content or "").strip()


def _ask(m: Model, image: bytes, mime: str, prompt: str, timeout: float, max_tokens: int | None) -> str:
    b64 = base64.b64encode(image).decode()
    if m.resolved_api == "openai":
        payload = {
            "model": m.model,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
            ]}],
            "temperature": 0.1,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        data = _post(m.url + "/chat/completions", payload, timeout, m.key, m.direct)
        try:
            return _text(data["choices"][0]["message"].get("content"))
        except (KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("Antwort hat nicht das OpenAI-Format. Schnittstelle prüfen.") from exc

    options = {"temperature": 0.1}
    if max_tokens:
        options["num_predict"] = max_tokens
    data = _post(m.url + "/api/chat", {
        "model": m.model, "stream": False, "options": options,
        "messages": [{"role": "user", "content": prompt, "images": [b64]}],
    }, timeout, m.key, m.direct)
    try:
        return _text(data["message"]["content"])
    except (KeyError, TypeError) as exc:
        raise RuntimeError("Antwort hat nicht das Ollama-Format. Schnittstelle prüfen.") from exc


def describe_image(path: Path, model_id: str | None = None) -> str:
    path = Path(path)
    s = _settings()
    mime = IMAGE_MEDIA_TYPES.get(path.suffix.lower(), "image/png")
    return _ask(get(model_id), path.read_bytes(), mime, s["prompt"], s["timeout"], s["max_tokens"])


# ------------------------------------------------------------------ Seiten lesen (OCR)
PAGE_PROMPT = (
    "Lies diese Dokumentseite vollständig ab und gib ihren Inhalt als Markdown wieder.\n"
    "- Text wörtlich, in der Sprache der Seite, nichts zusammenfassen, nichts ergänzen.\n"
    "- Lesereihenfolge wie ein Mensch: bei mehreren Spalten erst die linke Spalte ganz, dann die nächste.\n"
    "- Überschriften mit #, Listen mit -, Hervorhebungen mit **.\n"
    "- Tabellen als {tables}, jede Zeile vollständig, verbundene Zellen wiederholen.\n"
    "- Formeln als LaTeX in $…$.\n"
    "- Abbildungen und Fotos kurz als [Abbildung: …] beschreiben.\n"
    "{header_footer}"
    "Antworte nur mit dem Markdown der Seite, ohne Einleitung, ohne Erklärung, ohne Codeblock drumherum."
)
_FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*\n(.*)\n```\s*$", re.S)


def read_page(image: bytes, mime: str = "image/png", model_id: str | None = None, *,
              html_tables: bool = False, skip_header_footer: bool = False) -> str:
    """Eine gerenderte Dokumentseite vom Vision-Modell als Markdown ablesen lassen.

    Eigene Anweisung über ``VISION_PAGE_PROMPT``; ganze Seiten brauchen länger als ein Bild, daher
    mindestens 300 s Zeit. Ein um die Antwort gelegter Codeblock wird entfernt."""
    s = _settings()
    prompt = os.getenv("VISION_PAGE_PROMPT") or PAGE_PROMPT.format(
        tables="HTML-Tabellen (<table>)" if html_tables else "Markdown-Tabellen",
        header_footer="- Kopf- und Fußzeilen sowie Seitenzahlen weglassen.\n" if skip_header_footer else "",
    )
    text = _ask(get(model_id), image, mime, prompt, max(s["timeout"], 300), s["max_tokens"])
    m = _FENCE_RE.match(text.strip())
    return (m.group(1) if m else text).strip()


# ------------------------------------------------------------------ Verbindungstest
_TEST_PROMPT = "Welche Farbe hat der Kreis auf diesem Bild? Antworte nur mit der Farbe, in einem Wort."
_TEST_COLORS = ("rot", "red", "rouge", "rojo", "rosso")


def test_image() -> bytes:
    """Testbild: roter Kreis auf weißem Grund (96 × 96 PNG, ohne Bildbibliothek erzeugt)."""
    size, r = 96, 34
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            inside = (x - size / 2 + .5) ** 2 + (y - size / 2 + .5) ** 2 <= r * r
            row += bytes((214, 40, 40) if inside else (255, 255, 255))
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(b"".join(rows))) + chunk(b"IEND", b"")


def test(fields: dict, model_id: str | None = None) -> dict:
    """Schickt das Testbild mit den angegebenen (auch ungespeicherten) Einstellungen.

    Ergebnis ``level``: ``ok`` (Modell erkennt das Bild), ``warn`` (Antwort kommt, aber ohne
    die richtige Farbe: oft ein reines Textmodell) oder ``error`` (mit Hinweis zur Behebung)."""
    _check_editable()
    if model_id == ENV_ID:
        m = _env_model()
    else:
        current = next((x for x in _load_saved() if x.id == model_id), None) if model_id else None
        m = _clean(fields, current)
    s = _settings()
    started = time.monotonic()
    try:
        answer = _ask(m, test_image(), "image/png", _TEST_PROMPT, min(s["timeout"], 120), s["max_tokens"] or 64)
    except RuntimeError as exc:
        return {"level": "error", "title": "Keine Verbindung", "detail": str(exc), "answer": None,
                "seconds": round(time.monotonic() - started, 1), "api": m.resolved_api}
    seconds = round(time.monotonic() - started, 1)
    words = re.findall(r"\w+", answer.lower())
    if any(w in _TEST_COLORS or w.startswith("rot") for w in words):
        return {"level": "ok", "title": "Modell erkennt Bilder", "detail": "Adresse, Schlüssel und Modellname stimmen.",
                "answer": answer[:200], "seconds": seconds, "api": m.resolved_api}
    detail = ("Der Server antwortet, aber das Modell hat den roten Kreis nicht erkannt. "
              "Vielleicht kann es keine Bilder lesen, dann ein Vision-Modell wählen.") if answer else \
             "Der Server antwortet, aber die Antwort ist leer. VISION_MAX_TOKENS erhöhen oder ein anderes Modell wählen."
    return {"level": "warn", "title": "Antwort ohne Bilderkennung", "detail": detail, "answer": answer[:200],
            "seconds": seconds, "api": m.resolved_api}

