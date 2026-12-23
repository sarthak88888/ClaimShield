import pytest

from bench import baseline, run
from bench.generate import dev_claims, truth, write_dev_set
from claimshield import reviewer
from claimshield.extract import load_claim
from claimshield.policy import load_reference_policy, policy_text
from claimshield.reviewer import LocatedFindings, review, to_flags
from claimshield.schemas import Confidence, Flag, FlagSource

POLICY = policy_text(load_reference_policy())


@pytest.fixture
def example(tmp_path):
    write_dev_set(tmp_path)
    raw = dev_claims()[0]
    return raw, load_claim(tmp_path / "claims" / raw["claim_id"])


def finding(**changes):
    return {
        "error_type": "amount_mismatch",
        "location": "bill_total",
        "line_no": None,
        "clause_no": None,
        "problem": "The total is wrong.",
        "fix_action": "Correct it.",
        "quotes": [],
    } | changes


def as_flags(**changes):
    found = LocatedFindings(findings=[finding(**changes)])
    return to_flags(found, FlagSource.LLM_REVIEWER, [])


@pytest.mark.parametrize(
    ("changes", "target"),
    [
        ({}, "bill.total"),
        ({"location": "bill_line", "line_no": 3}, "bill.line.3"),
        (
            {"error_type": "date_conflict", "location": "bill_admission_date"},
            "bill.admission_date",
        ),
        (
            {"error_type": "date_conflict", "location": "summary_procedure_date"},
            "summary.procedure_date",
        ),
        ({"error_type": "other", "location": "elsewhere"}, None),
    ],
)
def test_locations_become_targets(changes, target):
    assert as_flags(**changes)[0].target == target


@pytest.mark.parametrize(
    "changes",
    [
        {"location": "bill_line", "line_no": None},
        {"error_type": "room_rent_limit", "location": "bill_total"},
        {"location": "bill_line", "line_no": -2},
    ],
)
def test_impossible_location_goes_to_review(changes):
    (flag,) = as_flags(**changes)
    assert flag.target is None
    assert flag.needs_human_review


def test_missing_document_keeps_the_received_list():
    changes = {"error_type": "missing_document", "location": "bill_line", "line_no": 5}
    assert as_flags(**changes)[0].documents_received == []


def test_reviewer_sees_earlier_flags_and_repeats_are_dropped(example, monkeypatch):
    raw, claim = example
    prompts = []

    def fake(prompt, schema):
        prompts.append(prompt)
        new = finding(location="bill_line", line_no=2)
        return LocatedFindings(findings=[finding(), new])

    monkeypatch.setattr(reviewer, "generate", fake)
    earlier = Flag(
        error_type="amount_mismatch",
        source="rule",
        target="bill.total",
        message="Lines do not add up.",
        fix_action="f",
    )
    assert [flag.target for flag in review(claim, POLICY, [earlier])] == ["bill.line.2"]
    assert "Lines do not add up." in prompts[0]
    for secret in [*raw["patient"]["name"].split(), raw["patient"]["id"]]:
        assert secret not in prompts[0]


def test_baseline_verifies_quotes_and_is_capped_at_medium(example, monkeypatch):
    raw, claim = example
    real = truth(raw)["bill"]["total"]["quote"]
    found = [
        finding(quotes=[{"document": "bill", "text": real}]),
        finding(
            location="bill_line",
            line_no=1,
            quotes=[{"document": "bill", "text": "an invented row"}],
        ),
    ]
    monkeypatch.setattr(
        baseline, "generate", lambda prompt, schema: LocatedFindings(findings=found)
    )
    flags = baseline.run_baseline(claim, POLICY)
    assert [flag.confidence for flag in flags] == [Confidence.MEDIUM, Confidence.LOW]


def test_systems_b_and_c_differ_only_by_the_reviewer(monkeypatch):
    calls = []

    class Report:
        flags = []

    def fake(claim, with_reviewer):
        calls.append(with_reviewer)
        return Report

    monkeypatch.setattr(run, "analyse", fake)
    monkeypatch.setattr(run, "load_claim", lambda folder: None)
    run.run_system("B", "dev-001")
    run.run_system("C", "dev-001")
    assert calls == [False, True]
