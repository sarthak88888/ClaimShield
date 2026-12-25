from pathlib import Path

import pymupdf
import pytest
from label_check import problems
from streamlit.testing.v1 import AppTest

from bench.generate import truth
from bench.live_demo import live_claim, write
from claimshield import exclusions, extract, policy, reviewer
from claimshield.exclusions import ExclusionFindings
from claimshield.extract import ClaimDocuments
from claimshield.policy import load_reference_policy
from claimshield.reviewer import LocatedFindings
from claimshield.schemas import Bill, DischargeSummary

APP = str(Path(__file__).resolve().parent.parent / "app.py")
ALL_EXTRA = [
    "Operation notes",
    "Histopathology report",
    "Lab report",
    "Imaging report",
]


@pytest.fixture
def files(tmp_path):
    write(tmp_path)
    return {
        name: (tmp_path / f"{name}.pdf").read_bytes()
        for name in ("bill", "discharge_summary")
    }


@pytest.fixture
def upload(monkeypatch, files):
    """Uploads two files and presses the button, with a perfect LLM behind it."""
    data = truth(live_claim())
    line = int(live_claim()["label"].errors[1].target.split(".")[-1])
    found = [{"line_no": line, "clause_no": "6.1", "reason": "Not payable."}]
    answers = {
        policy: load_reference_policy(),
        extract: ClaimDocuments(
            bill=data["bill"], discharge_summary=data["discharge_summary"]
        ),
        exclusions: ExclusionFindings(findings=found),
        reviewer: LocatedFindings(findings=[]),
    }
    for module, result in answers.items():
        monkeypatch.setattr(module, "generate", lambda p, s, result=result: result)
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")

    def run(bill=files["bill"], extra=ALL_EXTRA):
        app = AppTest.from_file(APP, default_timeout=30).run()
        app.sidebar.radio[0].set_value("Upload PDFs").run()
        app.sidebar.file_uploader[0].upload("bill.pdf", bill, "application/pdf")
        app.sidebar.file_uploader[1].upload(
            "summary.pdf", files["discharge_summary"], "application/pdf"
        )
        app.sidebar.multiselect[0].set_value(extra)
        app.run()
        app.sidebar.button[0].click().run()
        assert not app.exception
        return app

    return run


def test_live_claim_contains_exactly_its_planted_errors():
    claim = live_claim()
    data = truth(claim)
    actual = problems(
        Bill.model_validate(data["bill"]),
        DischargeSummary.model_validate(data["discharge_summary"]),
        claim["documents"],
        ("shampoo",),
    )
    assert actual == {(e.error_type.value, e.target) for e in claim["label"].errors}
    assert len(actual) == 2


def test_uploaded_claim_shows_its_problems(upload):
    assert upload().subheader[0].value == "2 possible problems"


def test_unticked_document_is_reported_as_missing(upload):
    app = upload(extra=ALL_EXTRA[:-1])
    assert app.subheader[0].value == "3 possible problems"
    assert any("Missing document" in item.value for item in app.markdown)


def scanned():
    document = pymupdf.open()
    document.new_page()
    return document.tobytes()


def locked():
    document = pymupdf.open()
    document.new_page().insert_text((50, 50), "Room rent")
    return document.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="a", user_pw="b"
    )


@pytest.mark.parametrize(
    ("bill", "message"),
    [
        (b"this is not a pdf", "damaged or is not a PDF"),
        (b"%PDF-1.4 cut off", "damaged or is not a PDF"),
        (scanned(), "Scanned documents are not supported"),
        (locked(), "password-protected"),
    ],
)
def test_bad_file_gives_a_clear_message_and_no_result(upload, bill, message):
    app = upload(bill=bill)
    assert message in app.error[0].value
    assert not app.subheader
