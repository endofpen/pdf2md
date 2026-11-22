"""Aufteilung des Markdowns in Abschnitte für RAG (Retrieval Augmented Generation).

Geteilt wird an Überschriften; zu lange Abschnitte werden an Absätzen weiter geteilt.
Jeder Abschnitt kennt seine Überschriften-Hierarchie und die Seiten/Folien, aus denen er stammt.
"""

from __future__ import annotations

import re

PAGE_MARKER_RE = re.compile(r"^<!-- (Seite|Folie) (\d+) -->\s*$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


def _clean_heading(text: str) -> str:
    return re.sub(r"[*_`]+", "", text).strip()


def _split_long(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    paragraphs = re.split(r"\n\s*\n", text)
    out: list[str] = []
    buf = ""
    for para in paragraphs:
        while len(para) > max_chars:  # einzelner Riesenabsatz -> an Satzenden teilen
            cut = max(para.rfind(". ", 0, max_chars), para.rfind("\n", 0, max_chars))
            cut = cut + 1 if cut > max_chars // 3 else max_chars
            if buf:
                out.append(buf)
                buf = ""
            out.append(para[:cut].strip())
            para = para[cut:].strip()
        if buf and len(buf) + len(para) + 2 > max_chars:
            out.append(buf)
            buf = para
        else:
            buf = f"{buf}\n\n{para}" if buf else para
    if buf.strip():
        out.append(buf)
    return [c.strip() for c in out if c.strip()]


def make_chunks(markdown: str, source: str, max_chars: int = 2000) -> list[dict]:
    sections: list[dict] = []
    headings: list[tuple[int, str]] = []
    page: int | None = None
    current = {"headings": [], "lines": [], "pages": set()}

    def flush() -> None:
        text = "\n".join(current["lines"]).strip()
        if text:
            sections.append({"headings": current["headings"], "text": text, "pages": sorted(current["pages"])})

    for line in markdown.splitlines():
        m = PAGE_MARKER_RE.match(line)
        if m:
            page = int(m.group(2))
            continue
        h = _HEADING_RE.match(line)
        if h:
            flush()
            level = len(h.group(1))
            headings = [x for x in headings if x[0] < level] + [(level, _clean_heading(h.group(2)))]
            current = {"headings": [t for _, t in headings], "lines": [line], "pages": set()}
            if page is not None:
                current["pages"].add(page)
            continue
        if line.strip() and page is not None:
            current["pages"].add(page)
        current["lines"].append(line)
    flush()

    chunks: list[dict] = []
    for sec in sections:
        # eingebettete Bilder (Base64) gehören nicht in RAG-Abschnitte
        sec["text"] = re.sub(r"!\[([^\]]*)\]\(data:[^)]+\)", r"[Bild: \1]", sec["text"])
        for part in _split_long(sec["text"], max_chars):
            # reine Überschrift ohne Inhalt überspringen
            if _HEADING_RE.match(part) and "\n" not in part:
                continue
            pages = sec["pages"]
            chunks.append(
                {
                    "id": f"{source}#{len(chunks) + 1}",
                    "source": source,
                    "chunk": len(chunks) + 1,
                    "headings": sec["headings"],
                    "page_start": pages[0] if pages else None,
                    "page_end": pages[-1] if pages else None,
                    "text": part,
                }
            )
    return chunks
