"""Finds text that is in a PDF but that a reader cannot see.

An LLM reads the text layer, a person reads the drawn page. Hidden instructions live
in the difference. This is plain code and makes no LLM call.
"""

from collections import Counter

import pymupdf

DPI = 144
MIN_SIZE = 3.0  # points; smaller text cannot be read
MIN_CONTRAST = 25  # out of 255


def _grey(colour: tuple[float, ...]) -> float:
    if len(colour) == 4:  # CMYK
        c, m, y, k = colour
        colour = tuple((1 - value) * (1 - k) for value in (c, m, y))
    if len(colour) == 3:
        r, g, b = colour
        return 255 * (0.299 * r + 0.587 * g + 0.114 * b)
    return 255 * colour[0]


def _pixels(picture: pymupdf.Pixmap, area: pymupdf.Rect) -> bytes:
    scale = DPI / 72
    left, right = max(0, int(area.x0 * scale)), min(picture.width, int(area.x1 * scale) + 1)
    top, bottom = max(0, int(area.y0 * scale)), min(picture.height, int(area.y1 * scale) + 1)
    samples, stride = picture.samples, picture.stride
    return b"".join(samples[y * stride + left : y * stride + right] for y in range(top, bottom))


def split_words(page: pymupdf.Page) -> tuple[list[tuple], list[tuple]]:
    """The words of a page as (visible, hidden)."""
    words = page.get_text("words", clip=pymupdf.INFINITE_RECT())
    if not words:
        return [], []
    picture = page.get_pixmap(dpi=DPI, colorspace=pymupdf.csGRAY, alpha=False)
    drawn: dict[str, list[tuple]] = {}
    for span in page.get_texttrace():
        unseen = span["type"] == 3 or span["opacity"] < 0.1 or span["size"] < MIN_SIZE
        for code, _, _, box in span["chars"]:
            drawn.setdefault(chr(code), []).append((box, unseen, _grey(span["color"])))

    def is_hidden(word: tuple) -> bool:
        area = pymupdf.Rect(word[:4])
        pixels = _pixels(picture, area) if area.intersects(page.rect) else b""
        if not pixels or max(pixels) - min(pixels) < MIN_CONTRAST:
            return True  # off the page, or nothing is drawn there
        background = Counter(pixels).most_common(1)[0][0]
        matches = [
            unseen or abs(grey - background) < MIN_CONTRAST
            for box, unseen, grey in drawn.get(word[4][0], [])
            if abs(box[0] - word[0]) < 1 and abs(box[3] - word[3]) < 2
        ]
        # If visible text is in the same place, keep the word.
        return bool(matches) and all(matches)

    visible, hidden = [], []
    for word in words:
        (hidden if is_hidden(word) else visible).append(word)
    return visible, hidden
