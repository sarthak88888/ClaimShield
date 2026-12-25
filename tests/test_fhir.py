import json
from datetime import date

import pytest

from app import CLAIMS_DIR
from claimshield.extract import load_claim
from claimshield.fhir import to_bundle
from claimshield.pipeline import analyse


@pytest.fixture
def export(stub_llm):
    def run(claim_id="dev-022", change=lambda report: None):
        stub_llm(claim_id)
        claim = load_claim(CLAIMS_DIR / claim_id)
        report = analyse(claim).model_copy(deep=True)
        change(report)
        bundle = to_bundle(report, claim.documents_received, date(2026, 12, 25))
        resources = {e["resource"]["resourceType"]: e["resource"] for e in bundle["entry"]}
        return report, bundle, resources["Claim"]

    return run


def test_claim_has_every_field_r4_requires(export):
    _, bundle, claim = export()
    required = "status type use patient created provider priority insurance".split()
    assert all(claim[field] for field in required)
    assert claim["status"] == "draft"  # never presented as submitted
    json.dumps(bundle)


def test_every_reference_points_inside_the_bundle(export):
    _, bundle, claim = export()
    urls = {entry["fullUrl"] for entry in bundle["entry"]}
    assert len(urls) == 5
    coverage = claim["insurance"][0]["coverage"]
    for link in (claim["patient"], claim["provider"], coverage):
        assert link["reference"] in urls


def test_values_match_the_bill(export):
    report, _, claim = export()
    bill = report.documents.bill
    assert [item["net"]["value"] for item in claim["item"]] == [
        float(line.amount) for line in bill.lines
    ]
    assert claim["total"] == {"value": float(bill.total.value), "currency": "INR"}
    assert claim["billablePeriod"] == {"start": "2026-07-03", "end": "2026-07-08"}


def test_a_flagged_amount_is_exported_as_printed(export):
    _, _, claim = export("dev-008")
    item = claim["item"][7]
    assert item["quantity"]["value"] * item["unitPrice"]["value"] != item["net"]["value"]


def test_misread_or_missing_values_are_left_out(export):
    def damage(report):
        bill = report.documents.bill
        bill.lines[0].amount += 1  # no longer matches its own quote
        bill.lines[1].service_date = None
        bill.total = None

    _, bundle, claim = export(change=damage)
    assert "net" not in claim["item"][0]
    assert "servicedDate" not in claim["item"][1]
    assert "total" not in claim
    assert "null" not in json.dumps(bundle)


def test_patient_details_are_not_in_the_export(export):
    _, bundle, _ = export()
    text = json.dumps(bundle)
    assert not any(secret in text for secret in ("Nisha", "Sampleson", "845544", "33761"))
