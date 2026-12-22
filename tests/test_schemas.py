import json
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from claimshield.schemas import (
    Bill,
    ClaimLabel,
    Confidence,
    DischargeSummary,
    ErrorType,
    Evidence,
    Flag,
    PlantedError,
    Policy,
    line_target,
    parse_date,
    parse_money,
)


def bill_line(**changes):
    return {
        "line_no": 1,
        "description": "Room rent",
        "category": "room",
        "quantity": "3",
        "unit_price": "5,000.00",
        "amount": "15,000.00",
        "quote": "1 Room rent 3 5,000.00 15,000.00",
    } | changes


def make_flag(**changes):
    return Flag(
        **{
            "error_type": "amount_mismatch",
            "source": "rule",
            "target": "bill.total",
            "message": "Lines add up to 15,000 but the total is 16,000.",
            "fix_action": "Correct the total.",
            "evidence": [
                {"document": "bill", "quote": "Total 16,000", "verified": True}
            ],
        }
        | changes
    )


# --- Parsing ---


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("₹ 1,20,000.00", "120000.00"),
        ("Rs. 1,200/-", "1200"),
        ("INR 500", "500"),
        ("120,000", "120000"),
        ("-250.50", "-250.50"),
        ("0", "0"),
        (0.1, "0.1"),
    ],
)
def test_money_is_parsed_exactly(raw, expected):
    assert parse_money(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", ["", "N/A", "1.200,00", "12,50", "5000 per day", "NaN"])
def test_unreadable_money_becomes_none(raw):
    assert parse_money(raw) is None


@pytest.mark.parametrize(
    "raw",
    [
        "2026-12-04",
        "04/12/2026",
        "4.12.2026",
        "04-12-26",
        "04-Dec-2026",
        "4th December 2026",
        "Dec 4, 2026",
        "04/12/2026 10:30 AM",
        "2026-12-04T10:30:00",
    ],
)
def test_date_formats_are_read_day_first(raw):
    assert parse_date(raw) == date(2026, 12, 4)


@pytest.mark.parametrize("raw", ["", "unknown", "31/02/2026", "12/14/2026"])
def test_unreadable_date_becomes_none(raw):
    assert parse_date(raw) is None


# --- Extraction models ---


def test_bill_parses_and_survives_json_round_trip():
    bill = Bill(
        admission_date={"value": "04/12/2026", "quote": "DOA: 04/12/2026"},
        lines=[bill_line()],
        total={"value": "₹15,000.00", "quote": "Total ₹15,000.00"},
    )
    assert bill.lines[0].amount == Decimal("15000")
    assert bill.admission_date.value == date(2026, 12, 4)
    assert Bill.model_validate_json(bill.model_dump_json()) == bill


def test_wrong_arithmetic_is_kept_for_the_rule_engine():
    bill = Bill(lines=[bill_line(amount="99,999")])
    assert bill.lines[0].amount == Decimal("99999")


def test_unreadable_amount_keeps_the_line_and_its_quote():
    line = Bill(lines=[bill_line(amount="illegible")]).lines[0]
    assert line.amount is None
    assert line.quote


def test_bill_rejects_no_lines_and_duplicate_line_numbers():
    with pytest.raises(ValidationError):
        Bill(lines=[])
    with pytest.raises(ValidationError, match="unique"):
        Bill(lines=[bill_line(), bill_line()])


def test_blank_quote_is_rejected():
    with pytest.raises(ValidationError):
        Bill(lines=[bill_line(quote="   ")])


def test_empty_discharge_summary_is_allowed():
    assert DischargeSummary().procedure_date is None


def test_policy_parses_limit_exclusion_and_required_document():
    policy = Policy(
        sum_insured={"value": "5,00,000", "quote": "Sum Insured: 5,00,000"},
        clauses=[{"clause_no": "4.1", "text": "Room rent up to 1% per day."}],
        room_rent_limit={
            "clause_no": "4.1",
            "quote": "Room rent up to 1% per day.",
            "percent_of_sum_insured": "1",
        },
        required_documents=[
            {
                "clause_no": "6.2",
                "quote": "Histopathology charges need the report.",
                "category": "histopathology",
                "document": "histopathology_report",
            }
        ],
        exclusions=[
            {"clause_no": "7.3", "quote": "Toiletries are excluded.", "item": "Toiletries"}
        ],
    )
    assert policy.sum_insured.value == Decimal("500000")
    assert policy.room_rent_limit.percent_of_sum_insured == Decimal("1")
    assert policy.room_rent_limit.amount_per_day is None


def test_llm_schema_asks_for_text_not_numbers():
    line = Bill.model_json_schema()["$defs"]["BillLine"]["properties"]
    for field in ("amount", "quantity", "unit_price", "service_date"):
        assert line[field]["anyOf"] == [{"type": "string"}, {"type": "null"}]


# --- Flags ---


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, Confidence.HIGH),
        ({"source": "llm_clause"}, Confidence.MEDIUM),
        ({"source": "llm_reviewer"}, Confidence.MEDIUM),
        ({"missing_field": True}, Confidence.LOW),
        ({"evidence": []}, Confidence.LOW),
        ({"error_type": "other", "target": None}, Confidence.LOW),
    ],
)
def test_confidence_rules(changes, expected):
    flag = make_flag(**changes)
    assert flag.confidence is expected
    assert flag.needs_human_review is (expected is Confidence.LOW)


def test_one_unverified_quote_sends_flag_to_review():
    quotes = [
        Evidence(document="bill", quote="Total 16,000", verified=True),
        Evidence(document="policy", quote="made-up clause"),
    ]
    assert make_flag(evidence=quotes).needs_human_review


def test_confidence_cannot_be_supplied_from_outside():
    flag = make_flag(evidence=[], confidence="high", needs_human_review=False)
    assert flag.confidence is Confidence.LOW
    assert flag.needs_human_review


def test_flag_json_contains_confidence_and_round_trips():
    flag = make_flag()
    assert json.loads(flag.model_dump_json())["confidence"] == "high"
    assert Flag.model_validate_json(flag.model_dump_json()) == flag


def test_missing_document_flag_needs_documents_received():
    changes = {"error_type": "missing_document", "target": line_target(4)}
    with pytest.raises(ValidationError, match="documents received"):
        make_flag(**changes)
    assert make_flag(**changes, documents_received=["bill", "discharge_summary"])


# --- Ground truth ---


@pytest.mark.parametrize(
    ("error_type", "target"),
    [
        ("amount_mismatch", "bill.total"),
        ("amount_mismatch", "bill.line.2"),
        ("date_conflict", "bill.discharge_date"),
        ("date_conflict", "summary.procedure_date"),
        ("room_rent_limit", "bill.line.1"),
        ("missing_document", "bill.line.4"),
        ("excluded_item", "bill.line.9"),
    ],
)
def test_valid_targets(error_type, target):
    assert PlantedError(error_type=error_type, target=target).target == target


@pytest.mark.parametrize(
    ("error_type", "target"),
    [
        ("room_rent_limit", "bill.total"),
        ("date_conflict", "summary.admission_date"),  # must use the bill's field
        ("excluded_item", "bill.line.0"),
        ("amount_mismatch", "bill.line.2.extra"),
        ("other", "bill.line.1"),
    ],
)
def test_invalid_targets_are_rejected(error_type, target):
    with pytest.raises(ValidationError):
        PlantedError(error_type=error_type, target=target)


def test_clean_and_two_error_labels():
    room = {"error_type": "room_rent_limit", "target": "bill.line.1"}
    total = {"error_type": "amount_mismatch", "target": "bill.total"}
    base = {"claim_id": "dev-001", "split": "dev", "seed": 1}

    assert ClaimLabel(**base, errors=[]).is_clean
    label = ClaimLabel(**base, errors=[room, total])
    assert [e.error_type for e in label.errors] == [
        ErrorType.ROOM_RENT_LIMIT,
        ErrorType.AMOUNT_MISMATCH,
    ]
    with pytest.raises(ValidationError, match="twice"):
        ClaimLabel(**base, errors=[room, room])
    with pytest.raises(ValidationError):
        ClaimLabel(**base)  # a forgotten errors list must not count as clean
    with pytest.raises(ValidationError):
        ClaimLabel(**base, errors=[], sed=2)  # typo in a field name
