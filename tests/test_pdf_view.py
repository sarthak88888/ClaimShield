import pytest

from claimshield.pdf_view import matching_rows, page_images
from claimshield.pipeline import POLICY_PDF

ROWS = ["3.1 Room rent is payable up to 1% of", "the Sum Insured per day.", "3.2 Nursing"]


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        ("3.2 Nursing", [2]),
        ("payable up to 1% of the Sum Insured", [0, 1]),
        ("the Sum Insured per day.", [1]),
        ("not in the document", []),
        ("", []),
    ],
)
def test_matching_rows(quote, expected):
    assert matching_rows(ROWS, quote) == expected


def test_highlight_changes_the_picture_but_not_the_file():
    before = POLICY_PDF.read_bytes()
    plain = page_images(POLICY_PDF, [])
    marked = page_images(before, ["Room rent is payable up to 1% of the Sum Insured"])
    assert plain[0].startswith(b"\x89PNG")
    assert plain != marked
    assert POLICY_PDF.read_bytes() == before
