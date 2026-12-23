import pytest

from bench import extraction
from bench.generate import dev_claims, truth, write_dev_set
from claimshield import extract
from claimshield.extract import ClaimDocuments, extract_claim, load_claim


@pytest.fixture
def example(tmp_path):
    write_dev_set(tmp_path)
    claim = dev_claims()[0]
    data = truth(claim)
    expected = ClaimDocuments(
        bill=data["bill"], discharge_summary=data["discharge_summary"]
    )
    return claim, load_claim(tmp_path / "claims" / claim["claim_id"]), expected


def test_prompt_has_the_documents_but_no_patient_details(example, monkeypatch):
    raw, claim, expected = example
    prompts = []

    def fake_generate(prompt, schema):
        prompts.append(prompt)
        assert schema is ClaimDocuments
        return expected

    monkeypatch.setattr(extract, "generate", fake_generate)
    assert extract_claim(claim) == expected
    assert all(line.quote in prompts[0] for line in expected.bill.lines)
    patient = raw["patient"]
    for secret in [*patient["name"].split(), patient["id"], patient["phone"]]:
        assert secret not in prompts[0]


def test_perfect_reading_scores_full_marks(example):
    _, claim, expected = example
    results = extraction.compare(expected, expected, claim.texts)
    assert results and all(ok for _, ok, _ in results)


def test_each_kind_of_mistake_is_reported(example):
    _, claim, expected = example
    actual = expected.model_copy(deep=True)
    actual.bill.lines[0].amount += 1
    actual.bill.lines[1].quote = "this row is invented"
    actual.bill.lines.pop()
    actual.discharge_summary.procedure_date = None
    wrong = {f for f, ok, _ in extraction.compare(actual, expected, claim.texts) if not ok}
    assert wrong == {
        "amount",
        "quote",
        "line found",
        "discharge_summary.procedure_date",
    }
