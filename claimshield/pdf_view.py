"""Draws PDF pages with the rows that contain a quote highlighted."""

from pathlib import Path

import pymupdf

from claimshield.pdf_text import page_rows, squash

YELLOW = (1, 0.85, 0.2)


def matching_rows(rows: list[str], quote: str) -> list[int]:
    """Indexes of the rows a quote covers. A quote may wrap over several rows."""
    quote = squash(quote)
    if not quote:
        return []
    text = ""
    spans = []
    for row in rows:
        start = len(text)
        text += squash(row) + " "
        spans.append((start, len(text) - 1))
    found = text.find(quote)
    if found < 0:
        return []
    end = found + len(quote)
    return [i for i, (a, b) in enumerate(spans) if a < end and b > found]


def page_images(source: Path | bytes, quotes: list[str], dpi: int = 110) -> list[bytes]:
    """One PNG per page. The original file is never changed."""
    if isinstance(source, bytes):
        document = pymupdf.open(stream=source, filetype="pdf")
    else:
        document = pymupdf.open(source)
    images = []
    with document:
        for page in document:
            rows = page_rows(page)
            marked = {
                index
                for quote in quotes
                for index in matching_rows([text for text, _ in rows], quote)
            }
            for index in marked:
                area = rows[index][1] + (-4, -2, 4, 2)
                page.draw_rect(area, color=None, fill=YELLOW, fill_opacity=0.35)
            images.append(page.get_pixmap(dpi=dpi).tobytes("png"))
    return images
