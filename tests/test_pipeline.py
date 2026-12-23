import pytest

from bench import render
from bench.generate import dev_claims, truth, write_dev_set
from bench.score import Score
from claimshield import exclusions, extract, pipeline, policy, reviewer
from claimshield.exclusions import ExclusionFindings, check_exclusions
from claimshield.extract import ClaimDocuments, load_claim
from claimshield.llm_client import LLMError
from claimshield.policy import load_reference_policy
from claimshield.reviewer import LocatedFindings
from claimshield.schemas import Bill, Confidence


@pytest.fixture
def bill():
    return Bill.model_validate(truth(dev_claims()[0])["bill"])


def answer(monkeypatch, *findings):
    prompts = []

    def fake(prompt, schema):
        prompts.append(prompt)
        return ExclusionFindings(findings=list(findings))

    monkeypatch.setattr(exclusions, "generate", fake)
    return prompts


def finding(line_no=2, clause_no="6.1"):
    return {"line_no": line_no, "clause_no": clause_no, "reason": "Not payable."}


def test_finding_becomes_a_flag_quoting_line_and_clause(bill, monkeypatch):
    prompts = answer(monkeypatch, finding())
    (flag,) = check_exclusions(bill, load_reference_policy())
    assert flag.target == "bill.line.2"
    assert [e.quote for e in flag.evidence] == [
        bill.lines[1].quote,
        "Toiletries and personal hygiene products are not payable.",
    ]
    assert all(line.description in prompts[0] for line in bill.lines)


@pytest.mark.parametrize("bad", [{"line_no": 99}, {"clause_no": "9.9"}])
def test_invented_line_or_clause_goes_to_review(bill, monkeypatch, bad):
    answer(monkeypatch, finding(**bad))
    (flag,) = check_exclusions(bill, load_reference_policy())
    assert flag.missing_field and flag.needs_human_review


def test_same_line_is_reported_once(bill, monkeypatch):
    answer(monkeypatch, finding(), finding(clause_no="6.3"))
    assert len(check_exclusions(bill, load_reference_policy())) == 1


def test_no_findings_means_no_flags(bill, monkeypatch):
    answer(monkeypatch)
    assert check_exclusions(bill, load_reference_policy()) == []


@pytest.fixture
def perfect_llm(tmp_path, monkeypatch):
    """Real PDFs and code from end to end; only the LLM answers are supplied."""
    claims = write_dev_set(tmp_path)
    reference = load_reference_policy()
    policy_pdf = tmp_path / "policy.pdf"
    render.draw_policy(policy_pdf, reference)
    current = {}

    def excluded(prompt, schema):
        return ExclusionFindings(
            findings=[
                finding(int(e.target.split(".")[-1]))
                for e in current["claim"]["label"].errors
                if e.error_type == "excluded_item"
            ]
        )

    def documents(prompt, schema):
        data = truth(current["claim"])
        return ClaimDocuments(
            bill=data["bill"], discharge_summary=data["discharge_summary"]
        )

    monkeypatch.setattr(policy, "generate", lambda prompt, schema: reference)
    monkeypatch.setattr(extract, "generate", documents)
    monkeypatch.setattr(exclusions, "generate", excluded)
    monkeypatch.setattr(
        reviewer, "generate", lambda prompt, schema: LocatedFindings(findings=[])
    )

    def run(claim):
        current["claim"] = claim
        folder = tmp_path / "claims" / claim["claim_id"]
        return pipeline.analyse(load_claim(folder), policy_pdf)

    return claims, run


def test_whole_pipeline_scores_full_marks_with_a_perfect_llm(perfect_llm):
    claims, run = perfect_llm
    score = Score()
    for claim in claims:
        report = run(claim)
        score.add(claim["label"], report.flags)
        for flag in report.flags:
            is_rule = flag.source == "rule"
            assert flag.confidence is (Confidence.HIGH if is_rule else Confidence.MEDIUM)
    assert (score.caught.total(), score.missed.total()) == (28, 0)
    assert (score.false_alarms.total(), score.clean_flagged) == (0, 0)
    assert score.clean == 6


def test_llm_failure_is_raised_not_hidden(perfect_llm, monkeypatch):
    claims, run = perfect_llm

    def fail(prompt, schema):
        raise LLMError("quota")

    monkeypatch.setattr(exclusions, "generate", fail)
    with pytest.raises(LLMError):
        run(claims[0])
