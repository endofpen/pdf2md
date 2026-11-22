"""Schutz der lokalen API vor fremden Webseiten.

* **DNS-Rebinding:** Eine fremde Seite kann ihren Domainnamen auf 127.0.0.1 umbiegen und wäre dann
  „gleicher Ursprung“ wie pdf2md. Deshalb werden nur Anfragen angenommen, deren ``Host`` eine
  IP-Adresse, ``localhost`` oder ein ausdrücklich erlaubter Name (``ALLOWED_HOSTS``) ist.
  Rebinding braucht immer einen Domainnamen – IP-Adressen sind daher unbedenklich und der Zugriff
  per IP im Netzwerk (Docker) funktioniert ohne Einstellung.
* **CSRF:** Ändernde Anfragen (POST, DELETE …) von einer anderen Webseite werden abgelehnt, wenn
  ``Origin`` bzw. ``Referer`` nicht zur eigenen Adresse passen. Werkzeuge wie ``curl`` senden diese
  Kopfzeilen nicht und funktionieren weiter.
"""

from __future__ import annotations

import ipaddress
import os
from urllib.parse import urlsplit

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_LOOPBACK_NAMES = {"localhost"}
_WILDCARDS = {"", "0.0.0.0", "::"}


def _hostname(host_header: str) -> str | None:
    try:
        return urlsplit("//" + host_header.strip()).hostname  # kleingeschrieben, ohne Port/Klammern
    except ValueError:
        return None


def extra_hosts() -> set[str]:
    """Zusätzlich erlaubte Namen aus ALLOWED_HOSTS (kommagetrennt, ``*`` = alle) und HOST."""
    names = {h.strip().lower() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()}
    host = os.getenv("HOST", "").strip().lower()
    if host not in _WILDCARDS:
        names.add(host)
    return names


def host_allowed(host_header: str | None) -> bool:
    if not host_header:
        return False
    name = _hostname(host_header)
    if not name:
        return False
    if name in _LOOPBACK_NAMES or name.endswith(".localhost"):
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    extra = extra_hosts()
    return "*" in extra or name in extra


def same_origin(origin: str | None, host_header: str | None) -> bool:
    """True, wenn ``origin`` (Origin- oder Referer-Wert) auf dieselbe Adresse wie ``Host`` zeigt."""
    if not origin or not host_header:
        return False
    try:
        netloc = urlsplit(origin).netloc.lower()
    except ValueError:
        return False
    return bool(netloc) and netloc == host_header.strip().lower()


def check_request(method: str, headers) -> str | None:
    """Grund für die Ablehnung oder None, wenn die Anfrage in Ordnung ist."""
    host = headers.get("host")
    if not host_allowed(host):
        return (
            f"Unbekannte Adresse „{host}“. pdf2md nimmt nur Anfragen an localhost oder eine IP-Adresse an. "
            "Für den Zugriff über einen Namen ALLOWED_HOSTS setzen (siehe README)."
        )
    if method.upper() not in SAFE_METHODS:
        origin = headers.get("origin") or headers.get("referer")
        if origin is not None and not same_origin(origin, host):
            return "Anfrage von einer fremden Webseite abgelehnt."
    return None
