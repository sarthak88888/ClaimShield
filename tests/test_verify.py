from datetime import date
from decimal import Decimal

import pytest

from claimshield.schemas import Confidence, DocumentType, Flag
from claimshield.verify import quote_exists, trusted, verify_flag


@pytest.mark.parametrize(
    ("quote", "expected"),
    [
        ("Room rent is payable", True),
        ("Room  rent\nis payable", True),
        ("Room rent is not payable", False),
        ("room rent is payable", False),
        ("Rs.", False),  # too short to prove anything
        ("", False),
    ],
)
def test_quote_exists(quote, expected):
    assert quote_exists(quote, "3.1 Room rent is\npayable. Rs. 500") is expected


def make_flag(quote):
    return Flag(
        error_type="amount_mismatch",
        source="rule",
        target="bill.total",
        message="m",
        fix_action="f",
        evidence=[{"document": "bill", "quote": quote}],
    )


def test_verified_flag_becomes_high_and_invented_quote_goes_to_review():
    texts = {DocumentType.BILL: "Total: Rs. 500.00"}
    assert verify_flag(make_flag("Total: Rs. 500.00"), texts).confidence is Confidence.HIGH
    assert verify_flag(make_flag("Total: Rs. 900.00"), texts).needs_human_review
    assert verify_flag(make_flag("Total: Rs. 500.00"), {}).needs_human_review


@pytest.mark.parametrize(
    ("value", "quote", "ok"),
    [
        (Decimal("5000"), "1 Room rent 3 5,000.00 15,000.00", True),
        (Decimal("500"), "1 Room rent 3 5,000.00 15,000.00", False),
        (Decimal("1"), "payable up to 1% of the Sum Insured", True),
        (Decimal("500000"), "The Sum Insured is Rs. 5,00,000 per year.", True),
        (Decimal("88625"), "Grand Total: Rs. 88,625.00", True),
        (date(2026, 12, 4), "Admission Date: 04/12/2026", True),
        (date(2026, 12, 4), "Admitted on 4 December 2026, 10 am", True),
        (date(2026, 4, 12), "Admission Date: 04/12/2026", False),
    ],
)
def test_value_must_be_printed_in_its_quote(value, quote, ok):
    assert trusted(value, quote) == (value if ok else None)


def test_missing_value_stays_missing():
    assert trusted(None, "anything") is None
