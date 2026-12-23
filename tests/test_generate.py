import json
from collections import Counter
from decimal import Decimal

import pytest

from bench import render
from bench.generate import dev_claims, truth, write_dev_set
from claimshield.pdf_text import extract_text, squash
from claimshield.policy import load_reference_policy, policy_text
from claimshield.schemas import Bill, DischargeSummary

EXCLUDED_WORDS = (
    "toiletries", "attendant", "television", "registration", "laundry", "file",
)  # fmt: skip


@pytest.fixture(scope="module")
def dev_set(tmp_path_factory):
    folder = tmp_path_factory.mktemp("dev")
    return folder, write_dev_set(folder)


def problems(bill, summary, documents):
    """An independent check of the labels, written without the generator's logic."""
    found = set()
    start, end = bill.admission_date.value, bill.discharge_date.value
    needed = {
        "operation_theatre": "operation_notes",
        "histopathology": "histopathology_report",
        "imaging": "imaging_report",
        "lab": "lab_report",
    }
    for line in bill.lines:
        target = f"bill.line.{line.line_no}"
        if line.quantity * line.unit_price != line.amount:
            found.add(("amount_mismatch", target))
        if not start <= line.service_date <= end:
            found.add(("date_conflict", target))
        if line.category == "room" and line.unit_price > Decimal("5000"):
            found.add(("room_rent_limit", target))
        if line.category in needed and needed[line.category] not in documents:
            found.add(("missing_document", target))
        if any(word in line.description.lower() for word in EXCLUDED_WORDS):
            found.add(("excluded_item", target))
    if sum(line.amount for line in bill.lines) != bill.total.value:
        found.add(("amount_mismatch", "bill.total"))
    if summary.admission_date.value != start:
        found.add(("date_conflict", "bill.admission_date"))
    if summary.discharge_date.value != end:
        found.add(("date_conflict", "bill.discharge_date"))
    if not start <= summary.procedure_date.value <= end:
        found.add(("date_conflict", "summary.procedure_date"))
    return found


def test_set_has_the_agreed_mix():
    labels = [claim["label"] for claim in dev_claims()]
    assert Counter(len(label.errors) for label in labels) == {1: 20, 2: 4, 0: 6}
    single = Counter(x.errors[0].error_type for x in labels if len(x.errors) == 1)
    assert set(single.values()) == {4} and len(single) == 5


def test_every_claim_contains_exactly_its_labelled_errors():
    for claim in dev_claims():
        data = truth(claim)
        actual = problems(
            Bill.model_validate(data["bill"]),
            DischargeSummary.model_validate(data["discharge_summary"]),
            claim["documents"],
        )
        labelled = {(e.error_type.value, e.target) for e in claim["label"].errors}
        assert actual == labelled, claim["claim_id"]


def test_same_seed_gives_the_same_content():
    assert [truth(c) for c in dev_claims()] == [truth(c) for c in dev_claims()]


def test_every_truth_quote_is_in_the_pdf_text(dev_set):
    folder, claims = dev_set
    for claim in claims:
        data = truth(claim)
        for name in ("bill", "discharge_summary"):
            path = folder / "claims" / claim["claim_id"] / f"{name}.pdf"
            rows = extract_text(path).splitlines()
            document = data[name]
            for line in document.get("lines", []):
                assert line["quote"] in rows  # the whole row, not just part of it
            for value in document.values():
                if isinstance(value, dict):
                    assert any(value["quote"] in row for row in rows)


def test_product_input_contains_no_answers(dev_set):
    folder, claims = dev_set
    for claim in claims:
        inputs = folder / "claims" / claim["claim_id"]
        assert sorted(p.name for p in inputs.iterdir()) == [
            "bill.pdf",
            "claim.json",
            "discharge_summary.pdf",
        ]
        data = json.loads((inputs / "claim.json").read_text(encoding="utf-8"))
        assert set(data) == {"claim_id", "documents_received"}


def test_policy_pdf_contains_every_clause(tmp_path):
    policy = load_reference_policy()
    render.draw_policy(tmp_path / "policy.pdf", policy)
    text = squash(extract_text(tmp_path / "policy.pdf"))
    assert squash(policy_text(policy)) in text


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (0, "0.00"),
        (999, "999.00"),
        (1000, "1,000.00"),
        (123456, "1,23,456.00"),
        (12345678, "1,23,45,678.00"),
        (Decimal("-1500.5"), "-1,500.50"),
    ],
)
def test_indian_number_format(value, text):
    assert render.inr(value) == text
