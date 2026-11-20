"""Smoke-Test: konvertiert tests/sample.pdf (Text, Tabelle, Bild, gescannte Seite).

    python tests/smoke_test.py
"""

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.converter import Options, convert_pdf  # noqa: E402


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        res = convert_pdf(ROOT / "tests" / "sample.pdf", Path(tmp), Options(), "sample.pdf")
        md = res.markdown
        print(md)
        checks = {
            "Überschrift": "# Testdokument Überschrift" in md,
            "Umlaute": "äöü ß" in md,
            "Tabelle": "|Name|Wert|" in md,
            "Bild extrahiert": len(res.images) >= 1 and (Path(tmp) / "images" / res.images[0]).is_file(),
            "OCR (gescannte Seite)": "Gescannter Vertrag" in md,
        }
        for name, ok in checks.items():
            print(("OK   " if ok else "FAIL ") + name)
        if not all(checks.values()):
            sys.exit(1)
        print("Alle Checks bestanden.")


if __name__ == "__main__":
    main()
