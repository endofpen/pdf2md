"""Optionen einer Umwandlung: Standardwerte, Prüfung, Formular, Speicherung an einer Stelle.

Eine neue Option braucht hier ein Feld, in ``index.html`` ein Eingabefeld mit ``data-option``
und (falls gewünscht) ein Argument in ``cli.py``. Prüfung, Auswertung des Web-Formulars,
Speicherung im Job und das Weglassen des Passworts in Verlauf und Fehlerbericht folgen daraus.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, fields

_TRUE = ("1", "true", "on", "yes")
_INTERNAL = {"internal": True}  # nur serverseitig, nicht über das Formular setzbar
_SECRET = {"secret": True}  # wird nie gespeichert oder angezeigt


def _choices(*values: str) -> dict:
    return {"choices": values}


def _range(lo: int, hi: int, **extra) -> dict:
    return {"range": (lo, hi), **extra}


@dataclass
class Options:
    image_mode: str = field(default="files", metadata=_choices("files", "embed", "none"))
    table_format: str = field(default="markdown", metadata=_choices("markdown", "html"))
    ocr: bool = True
    # Wer liest Scans: eingebaute Texterkennung (offline) oder das Vision-Modell, entweder nur für
    # gescannte Seiten oder für jede Seite (schwierige Layouts, Tabellen, Formeln, Handschrift)
    ocr_engine: str = field(default="builtin", metadata=_choices("builtin", "vision", "vision_all"))
    ocr_language: str = field(default="deu+eng", metadata=_INTERNAL)
    strip_header_footer: bool = False
    page_markers: bool = True
    front_matter: bool = True
    chunks: bool = False
    chunk_size: int = field(default=2000, metadata=_range(300, 20000))
    describe_images: bool = False
    vision_model: str = ""  # Kennung des Vision-Modells für Bildbeschreibung und Seitenerkennung (leer = Standard)
    password: str | None = field(default=None, metadata=_SECRET)
    dpi: int = field(default=150, metadata=_range(72, 600, internal=True))

    def __post_init__(self) -> None:
        for f in fields(self):
            value = getattr(self, f.name)
            choices = f.metadata.get("choices")
            if choices and value not in choices:
                raise ValueError(f"{f.name} muss {', '.join(choices[:-1])} oder {choices[-1]} sein")
            if "range" in f.metadata:
                lo, hi = f.metadata["range"]
                try:
                    value = int(value)
                except (TypeError, ValueError):
                    raise ValueError(f"{f.name} muss eine Zahl sein") from None
                setattr(self, f.name, max(lo, min(hi, value)))
        self.password = self.password or None

    @classmethod
    def from_form(cls, form: Mapping[str, str]) -> Options:
        """Aus Formularfeldern (Strings). Fehlende Felder behalten ihren Standardwert."""
        kw: dict = {}
        for f in fields(cls):
            if f.metadata.get("internal") or form.get(f.name) is None:
                continue
            raw = str(form[f.name])
            if f.type == "bool":
                kw[f.name] = raw.lower() in _TRUE
            elif raw != "" or f.metadata.get("secret"):
                kw[f.name] = raw
        return cls(**kw)

    @classmethod
    def from_public(cls, data: Mapping, password: str | None = None) -> Options:
        """Gegenstück zu :meth:`public` (z. B. aus ``job.json``); unbekannte Schlüssel werden ignoriert."""
        names = {f.name for f in fields(cls) if not f.metadata.get("secret")}
        return cls(**{k: v for k, v in data.items() if k in names}, password=password)

    def public(self) -> dict:
        """Alle Optionen ohne Geheimnisse, zum Speichern und Anzeigen."""
        secret = {f.name for f in fields(self) if f.metadata.get("secret")}
        return {k: v for k, v in asdict(self).items() if k not in secret}
