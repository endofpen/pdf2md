"""Schnelle Tests ohne echte Umwandlung: Job-Ablauf, Umwandlungsplan, Ergebnisdateien, Optionen,
Bildbeschreibung (gegen einen Test-Server) und Einstellungsdatei.

    python tests/unit_test.py
"""

import logging
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.converter import PasswordRequired, Result  # noqa: E402
from app.jobs import JobError, JobManager  # noqa: E402
from app.options import Options  # noqa: E402
from app.outputs import GENERATOR, Outputs, is_images_dir  # noqa: E402
from app.plan import find_files, plan, plan_folder, summary, unique_names  # noqa: E402

results: dict[str, bool] = {}
logging.getLogger("pdf2md").addHandler(logging.NullHandler())  # erwartete Fehler nicht ausgeben


def check(name: str, ok: bool) -> None:
    results[name] = bool(ok)
    print(("OK   " if ok else "FAIL ") + name)


def raises(exc: type, fn) -> bool:
    try:
        fn()
    except exc:
        return True
    return False


def write_md(path: Path, ours: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nconverter: {GENERATOR}\n---\n\nText\n" if ours else "# Meine Notizen\n", encoding="utf-8")


# ------------------------------------------------------------------- Optionen
def options_checks() -> None:
    o = Options.from_form({"image_mode": "embed", "ocr": "false", "chunk_size": "50", "password": "", "dpi": "9999"})
    check("Optionen: Formular wird ausgewertet", o.image_mode == "embed" and o.ocr is False and o.password is None)
    check("Optionen: chunk_size begrenzt, dpi nicht per Formular", o.chunk_size == 300 and o.dpi == 150)
    check("Optionen: ungültige Werte abgelehnt",
          raises(ValueError, lambda: Options.from_form({"image_mode": "svg"}))
          and raises(ValueError, lambda: Options.from_form({"chunk_size": "viel"})))
    check("Optionen: auch direkt (CLI) begrenzt", Options(chunk_size=10**6).chunk_size == 20000)
    p = Options(password="geheim").public()
    check("Optionen: Passwort nie in public()", "password" not in p and Options.from_public(p).password is None)
    check("Optionen: Leser für Scans", Options.from_form({"ocr_engine": "vision"}).ocr_engine == "vision"
          and raises(ValueError, lambda: Options.from_form({"ocr_engine": "tesseract"})))


# ----------------------------------------------------------- Ergebnisdateien
def outputs_checks(tmp: Path) -> None:
    out = Outputs(tmp / "out" / "Mein Bericht (2).md")
    check("Ergebnis: Namen", out.images_dir.name == "Mein Bericht (2)_images"
          and out.chunks.name == "Mein Bericht (2).chunks.jsonl"
          and out.image_link("bild-001.png") == "Mein%20Bericht%20%282%29_images/bild-001.png")
    out.write_markdown(f"<!-- converter: {GENERATOR} -->\n\n![a]({out.image_link('bild-001.png')}) "
                       f"[Link]({out.images_ref}/bild-001.png)\n")
    out.images_dir.mkdir()
    (out.images_dir / "bild-001.png").write_bytes(b"\x89PNG")
    (out.images_dir / "x.html").write_text("<script></script>")
    (out.images_dir / "eigenes.png").write_bytes(b"\x89PNG")
    prev = out.preview("api/x/images")
    check("Ergebnis: Vorschau biegt nur Bildverweise um",
          "![a](api/x/images/bild-001.png)" in prev and "[Link](Mein%20Bericht%20%282%29_images/" in prev)
    check("Ergebnis: nur Rasterbilder im Bildordner",
          out.image("bild-001.png") is not None and out.image("x.html") is None
          and out.image("../Mein Bericht (2).md") is None)
    check("Ergebnis: ZIP-Inhalt", [rel for _, rel in out.files()][:1] == ["Mein Bericht (2).md"]
          and "Mein Bericht (2)_images/bild-001.png" in [rel for _, rel in out.files()])
    out.clear_images()
    check("Ergebnis: räumt nur eigene Bilder weg",
          sorted(f.name for f in out.images_dir.iterdir()) == ["eigenes.png", "x.html"])


# ---------------------------------------------------------------------- Plan
def plan_checks(tmp: Path) -> None:
    root = tmp / "plan"
    for name in ("a.pdf", "b.pdf", "c.pdf", "d.pdf", "bericht.pdf", "bericht.docx"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(b"%PDF")
    write_md(root / "b.md", ours=False)  # eigene Notizen des Benutzers
    write_md(root / "c.md")  # aktuelles Ergebnis
    write_md(root / "d.md")
    old = time.time() - 3600
    os.utime(root / "d.md", (old, old))  # veraltet
    (root / "Urlaub_images").mkdir()
    (root / "Urlaub_images" / "reise.pdf").write_bytes(b"%PDF")
    (root / "c_images").mkdir()
    (root / "c_images" / "anhang.pdf").write_bytes(b"%PDF")

    entries = {e.src.name: e for e in plan_folder(root, ["pdf", "word"])}
    check("Plan: Zustände", [entries[n].state for n in ("a.pdf", "b.pdf", "c.pdf", "d.pdf")]
          == ["new", "foreign", "current", "outdated"])
    check("Plan: fremde .md immer, aktuelle nur bei only_new übersprungen",
          entries["b.pdf"].skipped and entries["c.pdf"].skipped and not entries["d.pdf"].skipped
          and not {e.src.name: e for e in plan_folder(root, ["pdf"], only_new=False)}["c.pdf"].skipped
          and {e.src.name: e for e in plan_folder(root, ["pdf"], only_new=False)}["b.pdf"].skipped)
    check("Plan: Namenskollision neben dem Original", entries["bericht.pdf"].md.name == "bericht.pdf.md")
    check("Plan: Ordner 'Urlaub_images' wird durchsucht, eigener Bildordner nicht",
          "reise.pdf" in entries and "anhang.pdf" not in entries and is_images_dir(root / "c_images"))
    s = summary(list(entries.values()))
    check("Plan: Vorschau zählt, was umgewandelt würde",
          s["todo"]["only_new"] == s["new"] + s["outdated"] and s["todo"]["all"] == s["total"] - s["foreign"])
    check("Plan: eindeutige Namen ohne Groß/klein-Kollision", unique_names(["a.pdf", "A.docx", "Ä.pdf"]) == ["a", "A_2", "Ae"])
    out = plan([root / "a.pdf", root / "bericht.pdf", root / "bericht.docx"], out_dir=tmp / "ausgabe")
    check("Plan: Ausgabeordner", [e.md.relative_to(tmp / "ausgabe").as_posix() for e in out]
          == ["a/a.md", "bericht/bericht.md", "bericht_2/bericht_2.md"])
    check("Plan: nicht unterstützte Datei übersprungen", plan([root / "notiz.txt"])[0].skip_reason == "Dateityp nicht unterstützt")
    check("Plan: find_files nicht rekursiv", all(f.parent == root for f in find_files(root, ["pdf"], recursive=False)))


# ---------------------------------------------------------------------- Jobs
class FakeConvert:
    """Ersetzt convert_file: schreibt ein kleines Ergebnis oder wirft je nach Dateiname."""

    def __init__(self):
        self.calls: list[str] = []

    def __call__(self, src, md, opts, progress=None, cancelled=None, display_name=None):
        self.calls.append(src.name)
        if "kaputt" in src.name:
            raise ValueError("Datei beschädigt")
        if "geschuetzt" in src.name and opts.password != "geheim":
            raise PasswordRequired("Passwort erforderlich")
        progress(1, 2)
        Outputs(md).write_markdown(f"<!-- converter: {GENERATOR} -->\n\n# {src.stem}\n")
        return Result(markdown="# x", md_path=md, pages=2)


def edit_checks(mgr: JobManager, job, idx: dict, exported: list[str]) -> None:
    """Original für die Vorschau nebeneinander und von Hand geändertes Markdown."""
    gut = idx["gut.pdf"]
    check("Bearbeiten: Original nur für fertige PDFs", job.original(gut) is not None
          and job.original(idx["fremd.pdf"]) is None and raises(KeyError, lambda: job.original(99))
          and [it for it in job.view()["items"] if it["idx"] == gut][0]["original"] is True)
    out = job.outputs(gut)
    out.write_chunks([{"text": "alt"}])
    exported.clear()
    text = f"---\nconverter: {GENERATOR}\n---\n\n<!-- Seite 1 -->\n\n# Korrigiert\n\nNeuer Text\r\n"
    mgr.save_markdown(job, gut, text)
    item = [it for it in job.view()["items"] if it["idx"] == gut][0]
    chunks = out.chunks.read_text(encoding="utf-8")
    check("Bearbeiten: Markdown gespeichert, Abschnitte neu, Export aktualisiert",
          out.md.read_text(encoding="utf-8").endswith("Neuer Text\n") and "Korrigiert" in chunks and "alt" not in chunks
          and item.get("edited") and exported == ["gut.md"] and out.is_generated())
    check("Bearbeiten: nur fertige Einträge", raises(JobError, lambda: mgr.save_markdown(job, idx["fremd.pdf"], "x"))
          and raises(KeyError, lambda: mgr.save_markdown(job, 99, "x")))


def job_checks(tmp: Path) -> None:
    root = tmp / "jobs-src"
    root.mkdir()
    for name in ("gut.pdf", "kaputt.pdf", "geschuetzt.pdf", "fremd.pdf"):
        (root / name).write_bytes(b"%PDF")
    write_md(root / "fremd.md", ours=False)

    fake = FakeConvert()
    exported: list[str] = []
    mgr = JobManager(tmp / "jobs", 3600, convert=fake, background=False,
                     on_item_done=lambda job, out: exported.append(out.md.name))
    job = mgr.create("folder", str(root), Options(), plan_folder(root, ["pdf"]))
    check("Job: wartet, bis er abgearbeitet wird", job.view()["state"] == "queued" and not fake.calls)
    mgr.run_pending()
    v = job.view()
    status = {it["name"]: it["status"] for it in v["items"]}
    check("Job: Status je Eintrag", status == {"fremd.pdf": "skipped", "geschuetzt.pdf": "error",
                                                "gut.pdf": "done", "kaputt.pdf": "error"})
    check("Job: fremde .md nie an den Konverter gegeben", "fremd.pdf" not in fake.calls)
    check("Job: Sicht ohne Serverpfade, Passwort, Traceback",
          not any(k in it for it in v["items"] for k in ("src", "md", "password", "traceback"))
          and v["counts"] == {"skipped": 1, "error": 2, "done": 1} and v["retryable"] == 2 and v["has_problems"])
    check("Job: Fehlerbericht enthält Traceback", any(it.get("traceback") for it in job.report_data()["items"]))
    check("Job: Nachbearbeitung je fertigem Eintrag", exported == ["gut.md"])

    idx = {it["name"]: it["idx"] for it in v["items"]}
    check("Job: Ergebnisse nur für fertige Einträge",
          job.outputs(idx["gut.pdf"]) is not None and job.outputs(idx["fremd.pdf"]) is None
          and raises(KeyError, lambda: job.outputs(99)))
    check("Job: übersprungener Eintrag lässt sich nicht wiederholen (fremde .md bleibt)",
          raises(JobError, lambda: mgr.retry(job, idx["fremd.pdf"]))
          and (root / "fremd.md").read_text(encoding="utf-8") == "# Meine Notizen\n")
    check("Job: fertiger Eintrag lässt sich nicht wiederholen", raises(JobError, lambda: mgr.retry(job, idx["gut.pdf"])))

    fake.calls.clear()
    mgr.retry(job, idx["geschuetzt.pdf"], password="geheim")
    mgr.run_pending()
    check("Job: Wiederholen mit Passwort", fake.calls == ["geschuetzt.pdf"]
          and {it["name"]: it["status"] for it in job.view()["items"]}["geschuetzt.pdf"] == "done"
          and "geheim" not in str(job.report_data()))

    fake.calls.clear()
    mgr.retry(job)
    mgr.run_pending()
    check("Job: alle Fehlgeschlagenen wiederholen", fake.calls == ["kaputt.pdf"] and job.view()["state"] == "done")
    check("Job: nichts mehr zu wiederholen", job.view()["retryable"] == 1 and raises(JobError, lambda: mgr.retry(job, idx["gut.pdf"])))

    edit_checks(mgr, job, idx, exported)

    job2 = mgr.create("folder", str(root), Options(), plan_folder(root, ["pdf"], only_new=False))
    mgr.cancel(job2)
    mgr.run_pending()
    check("Job: Abbruch vor dem Start", job2.view()["state"] == "cancelled"
          and {it["status"] for it in job2.view()["items"]} == {"cancelled", "skipped"})

    job3 = mgr.create("folder", str(root), Options(), plan_folder(root, ["pdf"]))
    reloaded = JobManager(tmp / "jobs", 3600, convert=fake, background=False)
    check("Job: nach Neustart unterbrochen = abgebrochen", reloaded.get(job3.id).view()["state"] == "cancelled"
          and reloaded.get("../etc") is None)


# ------------------------------------------------------------ Bildbeschreibung
class _FakeVisionServer:
    """Kleiner HTTP-Server im Test, der wie ein OpenAI-kompatibler bzw. Ollama-Server antwortet."""

    def __init__(self, key: str | None = None):
        import http.server
        import json
        import threading

        self.requests: list[tuple[str, dict, dict]] = []
        self.reply: str | None = None  # eigene Antwort statt der Standardantwort
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append((self.path, dict(self.headers), body))
                if key and self.headers.get("Authorization") != f"Bearer {key}":
                    self.send_response(401)
                    self.end_headers()
                    self.wfile.write(b'{"error": "unauthorized"}')
                    return
                if self.path.endswith("/chat/completions"):
                    out = {"choices": [{"message": {"content": outer.reply or "<think>Hmm, ein Bild.</think>\nEin rotes Quadrat."}}]}
                else:
                    out = {"message": {"content": "Ein blaues Quadrat."}}
                data = json.dumps(out).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


def _with_env(env: dict, fn):
    keys = [k for k in os.environ if k.startswith("VISION_")]
    saved = {k: os.environ.pop(k) for k in keys}
    os.environ.update(env)
    try:
        return fn()
    finally:
        for k in env:
            os.environ.pop(k, None)
        os.environ.update(saved)


def vision_checks(tmp: Path) -> None:
    from app import vision

    img = tmp / "bild.jpg"
    img.write_bytes(b"\xff\xd8\xff")
    srv = _FakeVisionServer(key="geheim-123")
    try:
        env = {"VISION_URL": srv.url + "/v1/", "VISION_MODEL": "nemotron-vlm", "VISION_API_KEY": "geheim-123"}
        text = _with_env(env, lambda: vision.describe_image(img))
        path, headers, body = srv.requests[-1]
        check("Vision: OpenAI-kompatibel mit URL, Modell und API-Schlüssel",
              text == "Ein rotes Quadrat." and path == "/v1/chat/completions" and body["model"] == "nemotron-vlm"
              and headers.get("Authorization") == "Bearer geheim-123"
              and body["messages"][0]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,"))
        cfg = _with_env(env, lambda: vision.get().public())
        check("Vision: API-Schlüssel nie in der Oberfläche", cfg["key_set"] and "geheim-123" not in str(cfg)
              and cfg["resolved_api"] == "openai" and not cfg["editable"])
        wrong = {**env, "VISION_API_KEY": "falsch"}
        try:
            _with_env(wrong, lambda: vision.describe_image(img))
            msg = ""
        except RuntimeError as exc:
            msg = str(exc)
        check("Vision: falscher Schlüssel gibt verständliche Meldung ohne Schlüssel",
              "API-Schlüssel prüfen" in msg and "falsch" not in msg)
        srv.reply = "```markdown\n# Vertrag\n\n| A | B |\n```"
        page = _with_env(env, lambda: vision.read_page(b"\xff\xd8\xff", "image/jpeg", html_tables=True,
                                                        skip_header_footer=True))
        prompt = srv.requests[-1][2]["messages"][0]["content"][0]["text"]
        check("Vision: Seite lesen liefert Markdown ohne Codeblock, Anweisung folgt den Optionen",
              page == "# Vertrag\n\n| A | B |" and "HTML-Tabellen" in prompt and "Kopf- und Fußzeilen" in prompt)
        srv.reply = None
        no_key = _with_env({"VISION_URL": srv.url}, lambda: vision.get())
        check("Vision: ohne Schlüssel und /v1 bleibt Ollama Standard", no_key.resolved_api == "ollama")
    finally:
        srv.close()

    model_store_checks(tmp, img)
    srv = _FakeVisionServer()
    try:
        text = _with_env({"VISION_URL": srv.url, "VISION_MODEL": "qwen2.5vl:7b"}, lambda: vision.describe_image(img))
        check("Vision: Ollama-API", text == "Ein blaues Quadrat." and srv.requests[-1][0] == "/api/chat"
              and "Authorization" not in srv.requests[-1][1])
    finally:
        srv.close()


def model_store_checks(tmp: Path, img: Path) -> None:
    """In der Oberfläche gespeicherte Modelle: anlegen, ändern, Schlüssel schützen, testen, löschen."""
    from app import vision

    outer_config = os.environ.get("CONFIG_DIR")
    os.environ["CONFIG_DIR"] = str(tmp / "config")
    openai_srv, ollama_srv = _FakeVisionServer(key="firma-key"), _FakeVisionServer()
    try:
        def run():
            firma = vision.save({"name": "Nemotron Firma", "url": openai_srv.url + "/v1/chat/completions",
                                 "model": "nemotron-vlm", "key": "firma-key"})
            local = vision.save({"name": "Ollama", "url": ollama_srv.url, "model": "qwen2.5vl:7b"})
            store = tmp / "config" / "vision-models.json"
            check("Modelle: gespeichert, Standard ist das erste, URL ohne /chat/completions",
                  [m.name for m in vision.models()][:2] == ["Nemotron Firma", "Ollama"]
                  and vision.default_id() == firma.id and firma.url == openai_srv.url + "/v1"
                  and (os.name == "nt" or store.stat().st_mode & 0o077 == 0))
            check("Modelle: Schlüssel nie in der Liste", "firma-key" not in str([m.public() for m in vision.models()]))

            vision.describe_image(img, firma.id)
            vision.describe_image(img, local.id)
            check("Modelle: Bildbeschreibung mit dem gewählten Modell",
                  openai_srv.requests[-1][1].get("Authorization") == "Bearer firma-key"
                  and ollama_srv.requests[-1][0] == "/api/chat")

            renamed = vision.save({"name": "Nemotron", "url": firma.url, "model": "nemotron-vlm", "key": ""}, firma.id)
            check("Modelle: leeres Schlüsselfeld behält den Schlüssel", vision.get(firma.id).key == "firma-key"
                  and renamed.name == "Nemotron")
            check("Modelle: neue Adresse verlangt den Schlüssel erneut",
                  raises(vision.VisionError, lambda: vision.save({"url": "https://evil.example/v1", "model": "x"}, firma.id))
                  and vision.get(firma.id).url == firma.url)
            check("Modelle: ungültige Eingaben abgelehnt",
                  raises(vision.VisionError, lambda: vision.save({"url": "ftp://x", "model": "m"}))
                  and raises(vision.VisionError, lambda: vision.save({"url": "http://x/v1", "model": ""}))
                  and raises(vision.VisionError, lambda: vision.get("gibt-es-nicht")))

            ok = vision.test({"url": firma.url, "model": "nemotron-vlm"}, firma.id)
            warn = vision.test({"url": ollama_srv.url, "model": "qwen2.5vl:7b"}, local.id)
            bad = vision.test({"url": openai_srv.url + "/v1", "model": "nemotron-vlm", "key": "falsch"})
            check("Verbindungstest: erkennt Bild, reines Textmodell, falschen Schlüssel",
                  ok["level"] == "ok" and ok["answer"] == "Ein rotes Quadrat."
                  and warn["level"] == "warn" and bad["level"] == "error" and "API-Schlüssel" in bad["detail"]
                  and "falsch" not in bad["detail"])
            check("Verbindungstest: Testbild ist ein PNG", vision.test_image().startswith(b"\x89PNG"))

            cleared = vision.save({"url": firma.url, "model": "nemotron-vlm", "clear_key": "true"}, firma.id)
            check("Modelle: Schlüssel entfernen", not cleared.public()["key_set"])

            os.environ["HOST"] = "0.0.0.0"
            check("Modelle: im Netzwerk-Betrieb nicht änderbar",
                  not vision.editable() and raises(PermissionError, lambda: vision.save({"url": "http://a/v1", "model": "m"}))
                  and raises(PermissionError, lambda: vision.test({"url": "http://a/v1", "model": "m"})))
            del os.environ["HOST"]

            vision.delete(local.id)
            check("Modelle: löschen", [m.id for m in vision.models()] == [firma.id, vision.ENV_ID]
                  and raises(vision.VisionError, lambda: vision.delete(vision.ENV_ID)))

        _with_env({}, run)
    finally:
        openai_srv.close()
        ollama_srv.close()
        os.environ.pop("HOST", None)
        os.environ["CONFIG_DIR"] = outer_config or ""


def settings_checks(tmp: Path) -> None:
    from app.settings import load_env_file

    f = tmp / "pdf2md.env"
    f.write_text("\ufeff# Kommentar\nPDF2MD_TEST_URL = https://llm.example.com/v1  # Firmen-Gateway\n"
                 "PDF2MD_TEST_KEY=\"ab#c d\"\nexport PDF2MD_TEST_EXPORT=1\nPDF2MD_TEST_SET=aus-datei\nkaputte zeile\n",
                 encoding="utf-8")
    os.environ["PDF2MD_TEST_SET"] = "aus-umgebung"
    try:
        loaded = load_env_file(f)
        check("Einstellungsdatei: Werte, Kommentare, Anführungszeichen",
              os.environ["PDF2MD_TEST_URL"] == "https://llm.example.com/v1" and os.environ["PDF2MD_TEST_KEY"] == "ab#c d"
              and os.environ["PDF2MD_TEST_EXPORT"] == "1")
        check("Einstellungsdatei: Umgebungsvariablen haben Vorrang",
              os.environ["PDF2MD_TEST_SET"] == "aus-umgebung" and "PDF2MD_TEST_SET" not in loaded)
        check("Einstellungsdatei: fehlende Datei ist kein Fehler", load_env_file(tmp / "gibt-es-nicht.env") == [])
    finally:
        for k in [k for k in os.environ if k.startswith("PDF2MD_TEST_")]:
            del os.environ[k]


def model_io_checks(tmp: Path) -> None:
    """Modell-Konfiguration exportieren und auf einem „anderen Rechner“ importieren."""
    import json

    from app import vision

    outer_config = os.environ.get("CONFIG_DIR")
    try:
        os.environ["CONFIG_DIR"] = str(tmp / "config-export")
        firma = vision.save({"name": "Nemotron Firma", "url": "https://llm.firma.example/v1",
                             "model": "nemotron-vlm", "key": "firma-key", "direct": "true"})
        vision.save({"name": "Ollama", "url": "http://localhost:11434", "model": "qwen2.5vl:7b"})
        plain = vision.export_models()
        with_keys = vision.export_models(include_keys=True)
        check("Export: ohne Schlüssel, aber mit Hinweis darauf",
              "firma-key" not in json.dumps(plain) and not plain["includes_keys"]
              and plain["models"][0]["key_required"] and plain["models"][0]["direct"] is True
              and plain["format"] == vision.EXPORT_FORMAT)
        check("Export: Schlüssel nur auf Wunsch", with_keys["includes_keys"]
              and with_keys["models"][0]["key"] == "firma-key")

        # anderer Rechner: leere Konfiguration
        os.environ["CONFIG_DIR"] = str(tmp / "config-import")
        r = vision.import_models(json.dumps(plain))
        imported = vision.get("Nemotron Firma")
        check("Import: Modelle angelegt, fehlender Schlüssel gemeldet",
              r["added"] == ["Nemotron Firma", "Ollama"] and r["missing_keys"] == ["Nemotron Firma"]
              and imported.key is None and imported.direct and imported.url == firma.url)
        r = vision.import_models(json.dumps(with_keys))
        check("Import: erneuter Import aktualisiert statt zu verdoppeln, Schlüssel übernommen",
              r["updated"] == ["Nemotron Firma"] and r["unchanged"] == ["Ollama"]
              and len([m for m in vision.models() if m.editable]) == 2 and vision.get("Nemotron Firma").key == "firma-key")
        r = vision.import_models(json.dumps(plain))
        check("Import: vorhandener Schlüssel bleibt bei gleicher Adresse",
              vision.get("Nemotron Firma").key == "firma-key" and not r["missing_keys"])
        moved = {"models": [{"name": "Nemotron Firma", "url": "https://evil.example/v1", "model": "nemotron-vlm"}]}
        vision.import_models(json.dumps(moved))
        check("Import: Schlüssel geht nie an eine geänderte Adresse",
              vision.get("Nemotron Firma").key is None and vision.get("Nemotron Firma").url == "https://evil.example/v1")
        mixed = {"format": vision.EXPORT_FORMAT, "models": [{"name": "Kaputt", "url": "ftp://x", "model": "m"}, "Unsinn"]}
        r = vision.import_models(json.dumps(mixed))
        check("Import: ungültige Einträge übersprungen, Rest bleibt",
              [s["name"] for s in r["skipped"]] == ["Kaputt", "Eintrag 2"] and not r["added"])
        check("Import: fremde oder kaputte Dateien abgelehnt",
              raises(vision.VisionError, lambda: vision.import_models(b"kein json"))
              and raises(vision.VisionError, lambda: vision.import_models(json.dumps({"format": "anderes", "models": []})))
              and raises(vision.VisionError, lambda: vision.import_models(json.dumps({"models": []}))))
    finally:
        if outer_config is None:
            os.environ.pop("CONFIG_DIR", None)
        else:
            os.environ["CONFIG_DIR"] = outer_config


def proxy_checks() -> None:
    """Firmen-Proxy, der interne Adressen nicht erreicht: verständliche Meldung, Umgehen per „direct“."""
    import http.server
    import threading

    from app import vision

    html = (b'<!DOCTYPE html><html><!-- FileName: index.html --><head><title>Network Error</title></head>'
            b'<body><h1>Network Error (dns_unresolved_hostname)</h1></body></html>')

    class Proxy(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(502)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(html)

    proxy = http.server.HTTPServer(("127.0.0.1", 0), Proxy)
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    srv = _FakeVisionServer()
    names = ("http_proxy", "HTTP_PROXY", "https_proxy", "HTTPS_PROXY", "no_proxy", "NO_PROXY")
    saved = {k: os.environ.pop(k) for k in names if k in os.environ}
    os.environ.update({"http_proxy": f"http://127.0.0.1:{proxy.server_port}", "no_proxy": ""})
    try:
        base = {"name": "Firma", "url": srv.url + "/v1", "model": "nemotron-vlm", "api": "openai"}
        m = vision._clean(base, None)
        via_proxy = vision.test(base)
        direct = vision.test({**base, "direct": "true"})
        check("Vision: Proxy wird erkannt und angezeigt", m.public()["proxy"] == f"127.0.0.1:{proxy.server_port}")
        check("Vision: HTML-Fehlerseite des Proxys wird als solche erklärt",
              via_proxy["level"] == "error" and "nicht vom Modell-Server" in via_proxy["detail"]
              and "dns_unresolved_hostname" in via_proxy["detail"] and "Ohne Proxy verbinden" in via_proxy["detail"]
              and "<html" not in via_proxy["detail"].lower())
        check("Vision: „Ohne Proxy verbinden“ erreicht den Server direkt",
              direct["level"] == "ok" and vision._clean({**base, "direct": "true"}, None).direct)
    finally:
        for k in names:
            os.environ.pop(k, None)
        os.environ.update(saved)
        proxy.shutdown()
        srv.close()


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        os.environ["CONFIG_DIR"] = str(tmp / "config-leer")  # nie die echten Modelle des Benutzers lesen
        options_checks()
        outputs_checks(tmp)
        plan_checks(tmp)
        job_checks(tmp)
        vision_checks(tmp)
        proxy_checks()
        model_io_checks(tmp)
        settings_checks(tmp)
    if not all(results.values()):
        sys.exit(1)
    print(f"Alle {len(results)} Checks bestanden.")


if __name__ == "__main__":
    main()
