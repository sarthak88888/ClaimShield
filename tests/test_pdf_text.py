import io

import pytest
from reportlab.pdfgen.canvas import Canvas

from claimshield.pdf_text import NoTextError, extract_text, squash


def make_pdf(pages):
    buffer = io.BytesIO()
    canvas = Canvas(buffer)
    for page in pages:
        for x, y, text in page:
            canvas.drawString(x, y, text)
        canvas.showPage()
    canvas.save()
    return buffer.getvalue()


def test_cells_drawn_out_of_order_become_one_row():
    pdf = make_pdf([[(300, 700, "500.00"), (50, 700, "1"), (90, 701, "Room rent")]])
    assert extract_text(pdf) == "1 Room rent 500.00"


def test_rows_and_pages_keep_their_order():
    pdf = make_pdf([[(50, 680, "second"), (50, 700, "first")], [(50, 700, "third")]])
    assert extract_text(pdf).splitlines() == ["first", "second", "third"]


def test_pdf_without_text_is_reported():
    with pytest.raises(NoTextError, match="scanned"):
        extract_text(make_pdf([[]]))


def test_squash_joins_wrapped_text():
    assert squash("Room rent is\n payable  up to") == "Room rent is payable up to"
