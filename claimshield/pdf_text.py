"""Local text extraction. One printed row becomes one line of text."""

import re
from pathlib import Path

import pymupdf

from claimshield.hidden_text import split_words

ROW_TOLERANCE = 3.0  # points; words this close vertically share a row


class NoTextError(ValueError):
    """The PDF has no text layer, for example a scan."""


class UnreadablePdfError(ValueError):
    """The file is damaged, password-protected or not a PDF."""


def squash(text: str) -> str:
    """Collapse whitespace, so a quote can be found across line breaks."""
    return re.sub(r"\s+", " ", text).strip()


def page_rows(page: pymupdf.Page) -> list[tuple[str, pymupdf.Rect]]:
    """Each printed row as (text, area on the page), top to bottom. Visible text only."""
    return _rows(split_words(page)[0])


def _rows(words: list[tuple]) -> list[tuple[str, pymupdf.Rect]]:
    # Table cells come out as separate blocks, so rebuild rows from positions.
    words = sorted(words, key=lambda w: (w[3], w[0]))
    rows: list[list[tuple]] = []
    for word in words:
        if rows and abs(word[3] - rows[-1][0][3]) <= ROW_TOLERANCE:
            rows[-1].append(word)
        else:
            rows.append([word])
    result = []
    for row in rows:
        row.sort(key=lambda w: w[0])
        area = pymupdf.Rect(row[0][:4])
        for word in row[1:]:
            area |= pymupdf.Rect(word[:4])
        result.append((" ".join(w[4] for w in row), area))
    return result


def extract_text(source: Path | bytes) -> str:
    """The text a reader can see, from a path or from uploaded bytes."""
    return read_pdf(source)[0]


def read_pdf(source: Path | bytes) -> tuple[str, list[str]]:
    """The visible text, and the rows of text that a reader cannot see."""
    try:
        if isinstance(source, bytes):
            document = pymupdf.open(stream=source, filetype="pdf")
        else:
            document = pymupdf.open(source)
    except pymupdf.FileDataError as exc:
        raise UnreadablePdfError("the file is damaged or is not a PDF") from exc
    with document:
        if document.needs_pass:
            raise UnreadablePdfError("the PDF is password-protected")
        words = [split_words(page) for page in document]
    text = "\n".join(row for visible, _ in words for row, _ in _rows(visible))
    hidden = [row for _, unseen in words for row, _ in _rows(unseen)]
    if not text.strip():
        raise NoTextError("no text layer found; scanned PDFs are not supported")
    return text, hidden
