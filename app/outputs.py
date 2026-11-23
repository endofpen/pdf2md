"""Ergebnisdateien eines Dokuments.

Für ``bericht.md`` gehören dazu::

    bericht.md               Markdown (mit Kennung ``converter: pdf2md``)
    bericht_images/          Bilder ``bild-001.png`` …, im Markdown als ``bericht_images/bild-001.png`` verlinkt
    bericht.chunks.jsonl     Abschnitte für RAG (optional)

Hier steht an einer Stelle, wie diese Dateien heißen, wie Bilder verlinkt werden, woran pdf2md
seine eigenen Dateien erkennt und welche Bilder ausgeliefert werden dürfen. Alle anderen Module
(Umwandlung, Ordner-Modus, Web-Server, Export) fragen nur noch :class:`Outputs`.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from .formats import IMAGE_MEDIA_TYPES

GENERATOR = "pdf2md"
_OUR_IMAGE_RE = re.compile(r"^bild-\d{3,}\.\w+$")
_GENERATED_RE = re.compile(rf"converter:\s*\"?{GENERATOR}\b")
_IMAGES_SUFFIX = "_images"


@dataclass(frozen=True)
class Outputs:
    md: Path

    # ----------------------------------------------------------------- Namen
    @property
    def images_dir(self) -> Path:
        return self.md.parent / f"{self.md.stem}{_IMAGES_SUFFIX}"

    @property
    def chunks(self) -> Path:
        return self.md.parent / f"{self.md.stem}.chunks.jsonl"

    @property
    def images_ref(self) -> str:
        """Ordnername, wie er im Markdown steht. Nur Leerzeichen und Klammern werden kodiert,
        Umlaute bleiben für Mensch und LLM lesbar."""
        return self.images_dir.name.replace(" ", "%20").replace("(", "%28").replace(")", "%29")

    def image_link(self, name: str) -> str:
        return f"{self.images_ref}/{name}"

    @staticmethod
    def image_name(n: int, suffix: str) -> str:
        """Name des n-ten Bildes (ab 1); nur so benannte Dateien räumt pdf2md wieder weg."""
        return f"bild-{n:03d}{suffix.lower()}"

    # ------------------------------------------------------------ Erkennung
    def is_generated(self) -> bool:
        """True, wenn die .md-Datei von pdf2md stammt (und damit überschrieben werden darf)."""
        try:
            with self.md.open("r", encoding="utf-8", errors="ignore") as fh:
                head = fh.read(800)
        except OSError:
            return False
        return _GENERATED_RE.search(head) is not None

    # ------------------------------------------------------------- Schreiben
    def clear_images(self) -> None:
        """Bilder einer früheren Umwandlung entfernen, aber nur Dateien mit pdf2md-Namen."""
        if not self.images_dir.is_dir():
            return
        for old in self.images_dir.iterdir():
            if old.is_file() and _OUR_IMAGE_RE.match(old.name):
                old.unlink()
        try:
            self.images_dir.rmdir()
        except OSError:
            pass

    def add_image(self, src: Path, n: int) -> str:
        """Bild als n-tes Bild ablegen; liefert den Dateinamen."""
        name = self.image_name(n, src.suffix)
        self.images_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, self.images_dir / name)
        return name

    def write_chunks(self, chunks: list[dict] | None) -> None:
        """Abschnitte schreiben; ``None`` entfernt eine alte Abschnittsdatei."""
        if chunks is None:
            self.chunks.unlink(missing_ok=True)
            return
        with self.chunks.open("w", encoding="utf-8") as fh:
            for c in chunks:
                fh.write(json.dumps(c, ensure_ascii=False) + "\n")

    def write_markdown(self, text: str) -> None:
        self.md.parent.mkdir(parents=True, exist_ok=True)
        self.md.write_text(text, encoding="utf-8")

    # --------------------------------------------------------------- Lesen
    def files(self) -> Iterator[tuple[Path, str]]:
        """Vorhandene Ergebnisdateien als (Pfad, relativer Name), z. B. für ZIP oder Export."""
        if not self.md.is_file():
            return
        yield self.md, self.md.name
        if self.images_dir.is_dir():
            for img in sorted(self.images_dir.iterdir()):
                if img.is_file():
                    yield img, f"{self.images_dir.name}/{img.name}"
        if self.chunks.is_file():
            yield self.chunks, self.chunks.name

    def copy_to(self, target_dir: Path) -> None:
        for path, rel in self.files():
            dest = target_dir / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)

    def image(self, name: str) -> tuple[Path, str] | None:
        """Bild aus dem Bildordner als (Pfad, Medientyp); None für alles, was kein Rasterbild
        direkt in diesem Ordner ist (kein ``..``, kein SVG/HTML)."""
        img_dir = self.images_dir.resolve()
        path = (img_dir / name).resolve()
        media_type = IMAGE_MEDIA_TYPES.get(path.suffix.lower())
        if path.parent != img_dir or media_type is None or not path.is_file():
            return None
        return path, media_type

    def preview(self, image_base: str) -> str:
        """Markdown für die Vorschau im Browser: nur Bildverweise ``![…](bericht_images/…)``
        zeigen auf ``image_base/…``, normale Links bleiben unverändert."""
        text = self.md.read_text(encoding="utf-8")
        pattern = re.compile(rf"(!\[[^\]]*\]\(){re.escape(self.images_ref)}/")
        return pattern.sub(lambda m: f"{m.group(1)}{image_base.rstrip('/')}/", text)


def is_images_dir(path: Path) -> bool:
    """True für einen Bildordner, den pdf2md neben einer eigenen .md-Datei angelegt hat.
    Ein Ordner des Benutzers, der zufällig auf ``_images`` endet, zählt nicht dazu."""
    if not path.name.endswith(_IMAGES_SUFFIX):
        return False
    md = path.with_name(path.name[: -len(_IMAGES_SUFFIX)] + ".md")
    return Outputs(md).is_generated()
