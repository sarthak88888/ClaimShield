from datetime import date, timedelta
from decimal import Decimal

import pytest

from bench import render
from bench.generate import dev_claims, truth
from claimshield.pdf_text import extract_text
from claimshield.policy import load_reference_policy
from claimshield.redact import mask
from claimshield.rules import (
    check_amounts,
    check_dates,
    check_documents,
    check_room_rent,
    room_limit,
    run_rules,
)
from claimshield.schemas import Bill, Confidence, DischargeSummary, DocumentType, Policy
from claimshield.verify import verify_flag

START, END = date(2026, 3, 2), date(2026, 3, 5)


def dated(day):
    return day and {"value": day, "quote": f"Date: {day:%d/%m/%Y}"}


def make_line(no=1, category="room", qty="3", rate="5000", amount="15000", day=START):
    printed = f"{day:%d/%m/%Y}" if day else "-"
    return {
        "line_no": no,
        "description": category,
        "category": category,
        "service_date": day,
        "quantity": qty,
        "unit_price": rate,
        "amount": amount,
        "quote": f"{no} {category} {printed} {qty} {rate} {amount}",
    }


def make_bill(*lines, total="15000", start=START, end=END):
    return Bill(
        admission_date=dated(start),
        discharge_date=dated(end),
        lines=list(lines) or [make_line()],
        total=total and {"value": total, "quote": f"Total: Rs. {total}"},
    )


def make_summary(start=START, end=END, operated=START):
    return DischargeSummary(
        admission_date=dated(start),
        discharge_date=dated(end),
        procedure_date=dated(operated),
    )


def make_policy(quote="Rent up to 1% per day", percent="1", amount=None, insured="500000"):
    return Policy(
        clauses=[{"clause_no": "3.1", "text": quote}],
        sum_insured=insured and {"value": insured, "quote": f"Sum Insured {insured}"},
        room_rent_limit={
            "clause_no": "3.1",
            "quote": quote,
            "percent_of_sum_insured": percent,
            "amount_per_day": amount,
        },
    )


def targets(flags):
    return [(flag.target, flag.missing_field) for flag in flags]


# --- Amounts ---


@pytest.mark.parametrize(
    ("amount", "flagged"),
    [("15000", False), ("15000.01", False), ("15000.02", True), ("14999.98", True)],
)
def test_line_amount_boundary(amount, flagged):
    flags = check_amounts(make_bill(make_line(amount=amount), total=amount))
    assert targets(flags) == ([("bill.line.1", False)] if flagged else [])


def test_paise_rounding_is_allowed():
    line = make_line(qty="2.5", rate="333.33", amount="833.33")
    assert check_amounts(make_bill(line, total="833.33")) == []


@pytest.mark.parametrize(
    ("total", "flagged"),
    [("15000", False), ("15000.01", False), ("15000.02", True), ("14990", True)],
)
def test_total_boundary(total, flagged):
    flags = check_amounts(make_bill(total=total))
    assert targets(flags) == ([("bill.total", False)] if flagged else [])


def test_wrong_line_does_not_also_flag_a_matching_total():
    flags = check_amounts(make_bill(make_line(amount="15500"), total="15500"))
    assert targets(flags) == [("bill.line.1", False)]


@pytest.mark.parametrize("field", ["qty", "rate", "amount"])
def test_missing_number_goes_to_review(field):
    flags = check_amounts(make_bill(make_line(**{field: None})))
    assert targets(flags) == [("bill.line.1", True)]


def test_missing_total_goes_to_review():
    assert targets(check_amounts(make_bill(total=None))) == [("bill.total", True)]


def test_misread_number_goes_to_review_not_to_a_false_mismatch():
    line = make_line() | {"amount": "1500"}  # the quote still says 15000
    assert targets(check_amounts(make_bill(line))) == [("bill.line.1", True)]


# --- Dates ---


def test_matching_dates_pass():
    assert check_dates(make_bill(), make_summary()) == []


@pytest.mark.parametrize(
    ("changes", "target"),
    [
        ({"start": START - timedelta(days=1)}, "bill.admission_date"),
        ({"end": END + timedelta(days=1)}, "bill.discharge_date"),
        ({"operated": END + timedelta(days=1)}, "summary.procedure_date"),
        ({"operated": START - timedelta(days=1)}, "summary.procedure_date"),
    ],
)
def test_summary_conflicts(changes, target):
    assert targets(check_dates(make_bill(), make_summary(**changes))) == [(target, False)]


@pytest.mark.parametrize(
    ("day", "flagged"),
    [
        (START - timedelta(days=1), True),
        (START, False),
        (END, False),
        (END + timedelta(days=1), True),
    ],
)
def test_service_date_boundary(day, flagged):
    flags = check_dates(make_bill(make_line(day=day)), make_summary())
    assert targets(flags) == ([("bill.line.1", False)] if flagged else [])


def test_discharge_before_admission_is_one_flag():
    flags = check_dates(
        make_bill(start=END, end=START), make_summary(start=END, end=START)
    )
    assert targets(flags) == [("bill.discharge_date", False)]


def test_same_day_stay_is_allowed():
    assert check_dates(make_bill(end=START), make_summary(end=START)) == []


@pytest.mark.parametrize(
    ("bill", "summary", "target"),
    [
        ({"start": None}, {}, "bill.admission_date"),
        ({}, {"end": None}, "bill.discharge_date"),
        ({}, {"operated": None}, "summary.procedure_date"),
    ],
)
def test_missing_dates_go_to_review(bill, summary, target):
    flags = check_dates(make_bill(**bill), make_summary(**summary))
    assert targets(flags) == [(target, True)]


def test_missing_service_date_goes_to_review():
    flags = check_dates(make_bill(make_line(day=None)), make_summary())
    assert targets(flags) == [("bill.line.1", True)]


# --- Room rent ---


@pytest.mark.parametrize(
    ("rate", "flagged"),
    [("4999.99", False), ("5000", False), ("5000.01", True), ("8000", True)],
)
def test_room_rent_boundary(rate, flagged):
    flags = check_room_rent(make_bill(make_line(rate=rate)), make_policy())
    assert targets(flags) == ([("bill.line.1", False)] if flagged else [])


def test_room_limit_applies_only_to_room_lines():
    bill = make_bill(make_line(category="nursing", rate="9000"))
    assert check_room_rent(bill, make_policy()) == []


@pytest.mark.parametrize(
    ("policy", "limit"),
    [
        (make_policy(), "5000"),
        (make_policy("Up to 1% or Rs. 4,000", amount="4,000"), "4000"),
        (make_policy("Up to Rs. 6,000", percent=None, amount="6,000"), "6000"),
    ],
)
def test_room_limit_value(policy, limit):
    assert room_limit(policy) == Decimal(limit)


@pytest.mark.parametrize(
    "policy",
    [make_policy(insured=None), make_policy(percent=None), make_policy(percent="2")],
)
def test_unknown_limit_goes_to_review(policy):
    # percent="2" contradicts its own quote, which says 1%
    assert targets(check_room_rent(make_bill(), policy)) == [("bill.line.1", True)]


def test_policy_without_a_limit_raises_no_flag():
    policy = make_policy().model_copy(update={"room_rent_limit": None})
    assert check_room_rent(make_bill(make_line(rate="90000")), policy) == []


# --- Documents ---

ALL = list(DocumentType)


def test_missing_document_is_one_flag_on_the_first_line():
    bill = make_bill(make_line(1, "lab"), make_line(2, "lab"))
    received = [d for d in ALL if d is not DocumentType.LAB_REPORT]
    flags = check_documents(bill, load_reference_policy(), received)
    assert targets(flags) == [("bill.line.1", False)]
    assert flags[0].clause_no == "5.4"
    assert flags[0].documents_received == received


def test_document_is_not_needed_without_a_matching_line():
    assert check_documents(make_bill(), load_reference_policy(), []) == []
    assert check_documents(make_bill(make_line(1, "lab")), load_reference_policy(), ALL) == []


# --- The whole development set, assuming perfect extraction ---


def test_rules_find_exactly_the_labelled_errors_with_verified_quotes(tmp_path):
    policy = load_reference_policy()
    render.draw_policy(tmp_path / "policy.pdf", policy)
    policy_text = extract_text(tmp_path / "policy.pdf")
    for claim in dev_claims():
        render.draw_bill(tmp_path / "bill.pdf", claim)
        render.draw_summary(tmp_path / "summary.pdf", claim)
        texts = {
            DocumentType.BILL: mask(extract_text(tmp_path / "bill.pdf")),
            DocumentType.DISCHARGE_SUMMARY: mask(extract_text(tmp_path / "summary.pdf")),
            DocumentType.POLICY: policy_text,
        }
        data = truth(claim)
        found = run_rules(
            Bill.model_validate(data["bill"]),
            DischargeSummary.model_validate(data["discharge_summary"]),
            policy,
            claim["documents"],
        )
        flags = [verify_flag(flag, texts) for flag in found]
        # Excluded items need the LLM check, which does not exist yet.
        expected = {
            (e.error_type, e.target)
            for e in claim["label"].errors
            if e.error_type != "excluded_item"
        }
        assert {(f.error_type, f.target) for f in flags} == expected, claim["claim_id"]
        assert len(flags) == len(expected)
        assert all(f.confidence is Confidence.HIGH for f in flags)
