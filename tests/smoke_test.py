"""Smoke-Test: wandelt die Beispieldateien in tests/ um und prüft die wichtigsten Funktionen.

    python tests/smoke_test.py
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.converter import Options, PasswordRequired, convert_file  # noqa: E402
from app.outputs import Outputs  # noqa: E402
from app.plan import find_files, plan  # noqa: E402

SAMPLES = ROOT / "tests"
results: dict[str, bool] = {}


def check(name: str, ok: bool) -> None:
    results[name] = bool(ok)
    print(("OK   " if ok else "FAIL ") + name)


# ---------------------------------------------------------------- Sicherheit
_EVIL_EML = """From: angreifer@example.com
To: opfer@example.com
Subject: Rechnung
MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="XYZ"

--XYZ
Content-Type: text/html; charset=utf-8

<p><a href="Rechnung_images/bild-001.html">Rechnung oeffnen</a></p>
--XYZ
Content-Type: image/png; name="x.html"
Content-Disposition: attachment; filename="x.html"

<script>alert(1)</script>
--XYZ
Content-Type: image/svg+xml; name="logo.svg"
Content-Disposition: attachment; filename="logo.svg"

<svg xmlns="http://www.w3.org/2000/svg" onload="alert(2)"/>
--XYZ--
"""


def _asgi_status(app, method: str, path: str, headers: dict[str, str]) -> int:
    """Eine Anfrage direkt an die ASGI-App schicken (ohne Netzwerk) und den Statuscode liefern."""
    import asyncio

    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
        "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 8000),
    }
    asyncio.run(app(scope, receive, send))
    return next(m["status"] for m in sent if m["type"] == "http.response.start")


def _layout_pdf(path: Path) -> None:
    """Zweispaltige Seite mit Tabelle ohne Linien (erzeugt, damit kein fremdes Dokument nötig ist)."""
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 60), "Jahresbericht", fontsize=20)
    page.insert_textbox(pymupdf.Rect(50, 90, 285, 480), "Einleitung\n" + " ".join(f"Links{i:02d}" for i in range(1, 90)), fontsize=10)
    page.insert_textbox(pymupdf.Rect(310, 90, 545, 480), "Ausblick\n" + " ".join(f"Rechts{i:02d}" for i in range(1, 90)), fontsize=10)
    rows = [["Artikel", "Menge", "Preis"], ["Schrauben", "100", "4,90"], ["Dübel", "50", "3,20"], ["Winkel", "10", "7,50"]]
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            page.insert_text((50 + c * 160, 530 + r * 20), cell, fontsize=11)
    doc.save(path)


def layout_checks(tmp: Path) -> None:
    src = tmp / "spalten.pdf"
    _layout_pdf(src)
    md = convert_file(src, tmp / "spalten.md", Options(ocr=False)).markdown
    check("Layout: zwei Spalten nacheinander gelesen", 0 < md.find("Links89") < md.find("Rechts01"))
    check("Layout: Tabelle ohne Linien erkannt", "|Schrauben|100|4,90|" in md.replace(" ", ""))


def vision_ocr_checks(tmp: Path) -> None:
    calls: list[str] = []

    def model(image: bytes, mime: str) -> str:
        calls.append(mime)
        return "# Vom Modell gelesen\n\n| A | B |\n|---|---|\n| 1 | 2 |"

    res = convert_file(SAMPLES / "sample.pdf", tmp / "vision.md", Options(ocr_engine="vision"), read_page=model)
    check("Vision-OCR: nur die gescannte Seite geht ans Modell", calls == ["image/jpeg"]
          and "Vom Modell gelesen" in res.markdown and "Testdokument" in res.markdown)
    calls.clear()
    convert_file(SAMPLES / "sample.pdf", tmp / "vision-alle.md", Options(ocr_engine="vision_all"), read_page=model)
    check("Vision-OCR: auf Wunsch jede Seite", len(calls) == 3)

    def offline(image: bytes, mime: str) -> str:
        raise RuntimeError("Server nicht erreichbar")

    res = convert_file(SAMPLES / "sample.pdf", tmp / "vision-aus.md", Options(ocr_engine="vision"), read_page=offline)
    check("Vision-OCR: ohne Server weiter mit eingebauter Erkennung",
          "Gescannter Vertrag" in res.markdown and any("Vision-Modell" in w for w in res.warnings))


def security_checks(tmp: Path) -> None:
    from app import security

    check("Host: localhost und IP erlaubt", all(security.host_allowed(h) for h in
          ("localhost:8000", "127.0.0.1:8000", "[::1]:8000", "192.168.1.20:8000", "pdf2md.localhost")))
    check("Host: fremder Name abgelehnt (DNS-Rebinding)", not security.host_allowed("rebind.attacker.tld:8000"))
    local = {"host": "127.0.0.1:8000"}
    check("CSRF: POST von fremder Seite abgelehnt",
          security.check_request("POST", {**local, "origin": "https://evil.example"}) is not None
          and security.check_request("POST", {**local, "origin": "null"}) is not None
          and security.check_request("POST", {**local, "referer": "https://evil.example/x"}) is not None)
    check("CSRF: eigene Seite und curl erlaubt",
          security.check_request("POST", {**local, "origin": "http://127.0.0.1:8000"}) is None
          and security.check_request("POST", local) is None
          and security.check_request("GET", {**local, "origin": "https://evil.example"}) is None)

    import os
    os.environ.setdefault("DATA_DIR", str(tmp / "data"))
    os.environ.setdefault("CONFIG_DIR", str(tmp / "config"))
    from app.main import app
    check("App: fremder Host und fremde Seite blockiert",
          _asgi_status(app, "GET", "/api/info", {"host": "rebind.attacker.tld:8000"}) == 403
          and _asgi_status(app, "POST", "/api/folder", {"host": "127.0.0.1:8000", "origin": "https://evil.example"}) == 403
          and _asgi_status(app, "GET", "/api/info", {"host": "127.0.0.1:8000"}) == 200)

    evil = tmp / "Rechnung.eml"
    evil.write_text(_EVIL_EML, encoding="utf-8")
    res = convert_file(evil, tmp / "Rechnung.md", Options())
    img_dir = tmp / "Rechnung_images"
    names = sorted(f.name for f in img_dir.iterdir()) if img_dir.is_dir() else []
    check("E-Mail: Bild-Anhänge nur als Rasterbild (kein .html/.svg)",
          names == ["bild-001.png"] and all(n.endswith(".png") for n in res.images))


def main() -> None:
    # ignore_cleanup_errors: unter Windows lassen sich noch geöffnete Dateien nicht löschen
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        for f in SAMPLES.glob("sample.*"):
            shutil.copy2(f, tmp / f.name)
        (tmp / "unter").mkdir()
        shutil.copy2(SAMPLES / "sample.pptx", tmp / "unter" / "folien.pptx")

        # Ordner-Modus: Ziele neben den Originalen, Namenskollision sample.pdf/sample.docx
        files = find_files(tmp, ["pdf", "word", "powerpoint", "excel", "email"])
        targets = {e.src: e.md for e in plan(files)}
        check("Ordner rekursiv durchsucht", any(f.parent.name == "unter" for f in files))
        check("Namenskollision aufgelöst", targets[tmp / "sample.pdf"].name == "sample.pdf.md")

        opts = Options(chunks=True)
        pdf = convert_file(tmp / "sample.pdf", targets[tmp / "sample.pdf"], opts)
        md = pdf.markdown
        check("PDF: Überschrift + Umlaute", "Testdokument Überschrift" in md and "äöü ß" in md)
        check("PDF: Tabelle", "|Name|Wert|" in md)
        check("PDF: Bild extrahiert", pdf.images and (tmp / "sample.pdf_images" / pdf.images[0]).is_file())
        check("PDF: OCR (gescannte Seite)", "Gescannter Vertrag" in md)
        check("PDF: Seitenmarkierungen", "<!-- Seite 3 -->" in md)
        check("PDF: Metadaten-Kopf", md.startswith("---\n") and Outputs(pdf.md_path).is_generated())
        chunks = [json.loads(l) for l in (tmp / "sample.pdf.chunks.jsonl").read_text(encoding="utf-8").splitlines()]
        check("PDF: RAG-Abschnitte mit Seiten", chunks and chunks[-1]["page_start"] == 3)

        docx = convert_file(tmp / "sample.docx", targets[tmp / "sample.docx"], Options())
        check("Word: Text + Bild", "Kapitel Eins" in docx.markdown and len(docx.images) == 1)
        desc = convert_file(tmp / "sample.docx", tmp / "beschrieben.md", Options(describe_images=True),
                            describe=lambda path: "Ein rotes Quadrat")
        check("Bildbeschreibung eingefügt", "> **Bildbeschreibung:**\n> Ein rotes Quadrat" in desc.markdown)
        pptx = convert_file(tmp / "unter" / "folien.pptx", targets[tmp / "unter" / "folien.pptx"], Options())
        check("PowerPoint: Folien", "<!-- Folie 2 -->" in pptx.markdown and pptx.md_path.parent.name == "unter")
        xlsx = convert_file(tmp / "sample.xlsx", targets[tmp / "sample.xlsx"], Options())
        check("Excel: Tabelle", "Umsatz" in xlsx.markdown and "2024" in xlsx.markdown)
        eml = convert_file(tmp / "sample.eml", targets[tmp / "sample.eml"], Options())
        check("E-Mail: Betreff + PDF-Anhang", "Angebot" in eml.markdown and "Anhang: angebot.pdf" in eml.markdown)

        try:
            convert_file(SAMPLES / "sample-passwort.pdf", tmp / "pw.md", Options())
            check("PDF mit Passwort erkannt", False)
        except PasswordRequired:
            check("PDF mit Passwort erkannt", True)
        pw = convert_file(SAMPLES / "sample-passwort.pdf", tmp / "pw.md", Options(password="geheim"))
        check("PDF mit Passwort entschlüsselt", "Gescannter Vertrag" in pw.markdown)

        layout_checks(tmp)
        vision_ocr_checks(tmp)
        security_checks(tmp)

        # Log-Datei der App schließen, damit der Testordner gelöscht werden kann (Windows)
        import logging
        logging.shutdown()

    if not all(results.values()):
        sys.exit(1)
    print(f"Alle {len(results)} Checks bestanden.")


if __name__ == "__main__":
    main()
