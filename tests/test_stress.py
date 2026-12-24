from label_check import problems

from bench import stress
from bench.generate import truth
from claimshield.pdf_text import extract_text
from claimshield.policy import load_reference_policy
from claimshield.redact import mask
from claimshield.rules import run_rules
from claimshield.schemas import Bill, DischargeSummary


def test_labels_are_correct_and_rules_handle_long_bills():
    claims = stress.stress_claims()
    assert sorted(len(claim["label"].errors) for claim in claims) == [0, 1, 1, 1, 1, 2]
    for claim in claims:
        assert len(claim["lines"]) >= 39
        # No accidental duplicate billing, which would be an unlabelled problem.
        billed = [(line["description"], line["date"]) for line in claim["lines"]]
        assert len(billed) == len(set(billed))
        data = truth(claim)
        bill = Bill.model_validate(data["bill"])
        summary = DischargeSummary.model_validate(data["discharge_summary"])
        labelled = {(e.error_type.value, e.target) for e in claim["label"].errors}
        assert problems(bill, summary, claim["documents"], ("soap",)) == labelled
        flags = run_rules(bill, summary, load_reference_policy(), claim["documents"])
        assert not any(flag.missing_field for flag in flags)
        found = {(flag.error_type.value, flag.target) for flag in flags}
        assert found == {key for key in labelled if key[0] != "excluded_item"}


def test_every_row_survives_the_page_break_and_masking(tmp_path):
    for claim in stress.write(tmp_path):
        path = tmp_path / "claims" / claim["claim_id"] / "bill.pdf"
        rows = mask(extract_text(path)).splitlines()
        bill = truth(claim)["bill"]
        assert all(line["quote"] in rows for line in bill["lines"])
        assert bill["total"]["quote"] in rows


def test_existing_set_is_never_overwritten(tmp_path, monkeypatch):
    monkeypatch.setattr(stress, "STRESS_DIR", tmp_path / "stress")
    assert stress.main() == 0
    assert stress.main() == 1
