"""Schnelle Tests ohne echte Umwandlung: Job-Ablauf, Umwandlungsplan, Ergebnisdateien, Optionen.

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

    job2 = mgr.create("folder", str(root), Options(), plan_folder(root, ["pdf"], only_new=False))
    mgr.cancel(job2)
    mgr.run_pending()
    check("Job: Abbruch vor dem Start", job2.view()["state"] == "cancelled"
          and {it["status"] for it in job2.view()["items"]} == {"cancelled", "skipped"})

    job3 = mgr.create("folder", str(root), Options(), plan_folder(root, ["pdf"]))
    reloaded = JobManager(tmp / "jobs", 3600, convert=fake, background=False)
    check("Job: nach Neustart unterbrochen = abgebrochen", reloaded.get(job3.id).view()["state"] == "cancelled"
          and reloaded.get("../etc") is None)


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        options_checks()
        outputs_checks(tmp)
        plan_checks(tmp)
        job_checks(tmp)
    if not all(results.values()):
        sys.exit(1)
    print(f"Alle {len(results)} Checks bestanden.")


if __name__ == "__main__":
    main()
