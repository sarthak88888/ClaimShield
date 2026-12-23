from collections import Counter

from label_check import problems

from bench import heldout
from claimshield.pdf_text import extract_text, squash
from claimshield.redact import mask
from claimshield.schemas import Bill, DischargeSummary

EXCLUDED_WORDS = ("soap", "cafeteria")


def test_mix_and_labels_are_correct():
    claims = heldout.heldout_claims()
    sizes = Counter(len(claim["label"].errors) for claim in claims)
    assert sizes == {0: 5, 1: 5, 2: 2}
    for claim in claims:
        data = heldout.truth(claim)
        actual = problems(
            Bill.model_validate(data["bill"]),
            DischargeSummary.model_validate(data["discharge_summary"]),
            claim["documents"],
            EXCLUDED_WORDS,
        )
        labelled = {(e.error_type.value, e.target) for e in claim["label"].errors}
        assert actual == labelled, claim["claim_id"]


def test_pdfs_are_readable_and_masked(tmp_path):
    for claim in heldout.write(tmp_path):
        data = heldout.truth(claim)
        for name in ("bill", "discharge_summary"):
            path = tmp_path / "claims" / claim["claim_id"] / f"{name}.pdf"
            text = squash(mask(extract_text(path)))
            for secret in [*claim["patient"]["name"].split(), claim["patient"]["id"]]:
                assert secret not in text
            assert claim["patient"]["phone"] not in text
            document = data[name]
            quotes = [line["quote"] for line in document.get("lines", [])]
            quotes += [v["quote"] for v in document.values() if isinstance(v, dict)]
            assert all(squash(quote) in text for quote in quotes)


def test_existing_set_is_never_overwritten(tmp_path, monkeypatch):
    monkeypatch.setattr(heldout, "OUT_DIR", tmp_path / "held_out")
    assert heldout.main() == 0
    marker = tmp_path / "held_out/truth/held-001.json"
    marker.write_text("frozen", encoding="utf-8")
    assert heldout.main() == 1
    assert marker.read_text(encoding="utf-8") == "frozen"
