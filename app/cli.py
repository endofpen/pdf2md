"""Kommandozeile für Stapelverarbeitung ohne Browser.

Beispiele:
    # Ordner (rekursiv), Markdown neben die Originale legen
    python -m app.cli ~/Dokumente --types pdf,word,powerpoint

    # Einzelne Dateien in einen Ausgabeordner
    python -m app.cli bericht.pdf folien.pptx -o ausgabe/
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .converter import Options, PasswordRequired, convert_file, safe_stem
from .folders import find_files, plan_targets, status_of
from .formats import FILE_TYPES, file_type


def main() -> int:
    ap = argparse.ArgumentParser(description="PDF/Office/HTML/E-Mail -> Markdown (für lokale LLMs)")
    ap.add_argument("inputs", nargs="+", type=Path, help="Dateien oder Ordner")
    ap.add_argument("-o", "--output", type=Path, help="Zielordner. Ohne Angabe: Markdown neben die Originaldatei")
    ap.add_argument("--types", default="pdf,word,powerpoint",
                    help=f"Dateitypen bei Ordnern, kommagetrennt: {','.join(FILE_TYPES)} oder all (Standard: pdf,word,powerpoint)")
    ap.add_argument("--no-recursive", action="store_true", help="Unterordner nicht einbeziehen")
    ap.add_argument("--force", action="store_true", help="auch bereits aktuelle Dateien neu umwandeln")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--embed", action="store_true", help="Bilder als Base64 einbetten")
    g.add_argument("--no-images", action="store_true", help="Bilder weglassen")
    ap.add_argument("--html-tables", action="store_true", help="Tabellen als HTML ausgeben")
    ap.add_argument("--no-ocr", action="store_true", help="OCR deaktivieren")
    ap.add_argument("--no-front-matter", action="store_true", help="keinen Metadaten-Kopf schreiben")
    ap.add_argument("--no-page-markers", action="store_true", help="keine Seitenmarkierungen")
    ap.add_argument("--chunks", action="store_true", help="Abschnitte für RAG als .chunks.jsonl erzeugen")
    ap.add_argument("--chunk-size", type=int, default=2000, help="max. Zeichen pro Abschnitt (Standard 2000)")
    ap.add_argument("--strip-header-footer", action="store_true", help="Kopf-/Fußzeilen entfernen (PDF)")
    ap.add_argument("--describe-images", action="store_true", help="Bilder per lokalem Vision-Modell beschreiben")
    ap.add_argument("--password", help="Passwort für verschlüsselte PDFs")
    args = ap.parse_args()

    types = list(FILE_TYPES) if args.types == "all" else [t.strip() for t in args.types.split(",") if t.strip()]
    unknown = [t for t in types if t not in FILE_TYPES]
    if unknown:
        ap.error(f"Unbekannte Dateitypen: {', '.join(unknown)}")

    sources: list[Path] = []
    for p in args.inputs:
        if p.is_dir():
            sources += find_files(p.resolve(), types, recursive=not args.no_recursive)
        elif p.is_file():
            sources.append(p.resolve())
        else:
            print(f"✗ nicht gefunden: {p}", file=sys.stderr)

    if args.output:
        targets = {}
        for s in sources:
            name = safe_stem(s.name)
            target = args.output / name / f"{name}.md"
            n = 2
            while target in targets.values():
                target = args.output / f"{name}_{n}" / f"{name}_{n}.md"
                n += 1
            targets[s] = target
    else:
        targets = plan_targets(sources)

    opts = Options(
        image_mode="embed" if args.embed else "none" if args.no_images else "files",
        table_format="html" if args.html_tables else "markdown",
        ocr=not args.no_ocr,
        front_matter=not args.no_front_matter,
        page_markers=not args.no_page_markers,
        chunks=args.chunks,
        chunk_size=args.chunk_size,
        strip_header_footer=args.strip_header_footer,
        describe_images=args.describe_images,
        password=args.password,
    )

    failed = done = skipped = 0
    for i, src in enumerate(sources, 1):
        md = targets[src]
        prefix = f"[{i}/{len(sources)}]"
        if file_type(src) is None:
            print(f"{prefix} – {src}: Dateityp nicht unterstützt")
            skipped += 1
            continue
        state = status_of(src, md)
        if state == "foreign":
            print(f"{prefix} – {src}: {md.name} existiert und stammt nicht von pdf2md – übersprungen")
            skipped += 1
            continue
        if state == "current" and not args.force:
            print(f"{prefix} – {src}: bereits aktuell")
            skipped += 1
            continue
        try:
            res = convert_file(src, md, opts)
            details = [f"{res.pages} Seiten" if res.pages else None, f"{len(res.images)} Bilder" if res.images else None,
                       f"{res.chunks} Abschnitte" if res.chunks else None]
            print(f"{prefix} ✓ {src} -> {md} ({', '.join(d for d in details if d) or 'ok'})")
            for w in res.warnings:
                print(f"      ! {w}")
            done += 1
        except PasswordRequired as exc:
            failed += 1
            print(f"{prefix} ✗ {src}: {exc} (--password angeben)", file=sys.stderr)
        except Exception as exc:
            failed += 1
            print(f"{prefix} ✗ {src}: {exc}", file=sys.stderr)
    print(f"\nFertig: {done} umgewandelt, {skipped} übersprungen, {failed} fehlgeschlagen.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
