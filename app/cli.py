"""Kommandozeile für Stapelverarbeitung ohne Browser.

    python -m app.cli datei.pdf [weitere.pdf | ordner/] -o ausgabe/ [--embed|--no-images] [--no-ocr]
"""

import argparse
import sys
from pathlib import Path

from .converter import Options, _safe_stem, convert_pdf


def main() -> int:
    ap = argparse.ArgumentParser(description="PDF -> Markdown (für lokale LLMs)")
    ap.add_argument("inputs", nargs="+", type=Path, help="PDF-Dateien oder Ordner")
    ap.add_argument("-o", "--output", type=Path, default=Path("output"), help="Zielordner (Standard: ./output)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--embed", action="store_true", help="Bilder als Base64 einbetten")
    g.add_argument("--no-images", action="store_true", help="Bilder weglassen")
    ap.add_argument("--no-ocr", action="store_true", help="OCR deaktivieren")
    ap.add_argument("--lang", default="deu+eng", help="OCR-Sprache(n), z.B. deu+eng")
    ap.add_argument("--page-separators", action="store_true", help="Seitentrenner einfügen")
    ap.add_argument("--strip-header-footer", action="store_true", help="Kopf-/Fußzeilen entfernen")
    ap.add_argument("--describe-images", action="store_true", help="Bilder per lokalem Vision-Modell beschreiben")
    args = ap.parse_args()

    pdfs: list[Path] = []
    for p in args.inputs:
        pdfs += sorted(p.rglob("*.pdf")) if p.is_dir() else [p]

    opts = Options(
        image_mode="embed" if args.embed else "none" if args.no_images else "files",
        ocr=not args.no_ocr,
        ocr_language=args.lang,
        page_separators=args.page_separators,
        strip_header_footer=args.strip_header_footer,
        describe_images=args.describe_images,
    )
    failed = 0
    for pdf in pdfs:
        target = args.output / _safe_stem(pdf.name)
        target.mkdir(parents=True, exist_ok=True)
        try:
            res = convert_pdf(pdf, target, opts, pdf.name)
            (target / f"{target.name}.md").write_text(res.markdown, encoding="utf-8")
            print(f"✓ {pdf} -> {target / (target.name + '.md')} ({res.pages} Seiten, {len(res.images)} Bilder)")
            for w in res.warnings:
                print(f"  ! {w}")
        except Exception as exc:
            failed += 1
            print(f"✗ {pdf}: {exc}", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
