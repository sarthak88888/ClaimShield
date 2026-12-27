from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from claimshield import extract
from claimshield.llm_client import LLMError

APP = str(Path(__file__).resolve().parent.parent / "app.py")


def check(claim_id):
    app = AppTest.from_file(APP, default_timeout=30).run()
    app.sidebar.selectbox[0].select(claim_id).run()
    app.sidebar.button[0].click().run()
    assert not app.exception
    return app


@pytest.mark.parametrize(
    ("claim_id", "titles"),
    [
        ("dev-022", ["Date conflict", "Excluded item"]),
        ("dev-001", ["Missing document"]),
        ("dev-004", ["Room rent above limit"]),
        ("dev-008", ["Amount mismatch"]),
    ],
)
def test_flags_are_shown_with_evidence(stub_llm, claim_id, titles):
    stub_llm(claim_id)
    app = check(claim_id)
    shown = " ".join(item.value for item in app.markdown)
    assert all(title in shown for title in titles)
    assert f"{len(titles)} possible problem" in app.subheader[0].value
    assert len(app.code) >= len(titles)
    assert not any("NOT found" in caption.value for caption in app.caption)


def test_clean_claim_is_not_called_approved(stub_llm):
    stub_llm("dev-003")
    app = check("dev-003")
    assert app.subheader[0].value == "No problems found by these checks"
    assert "not an approval" in app.info[0].value


def test_llm_failure_is_not_shown_as_a_clean_result(stub_llm, monkeypatch):
    stub_llm("dev-003")

    def fail(prompt, schema):
        raise LLMError("quota")

    monkeypatch.setattr(extract, "generate", fail)
    app = check("dev-003")
    assert "not a clean result" in app.error[0].value
    assert not app.subheader


def test_changing_the_claim_hides_the_old_result(stub_llm):
    stub_llm("dev-001")
    app = check("dev-001")
    app.sidebar.selectbox[0].select("dev-003").run()
    assert not app.subheader
    assert "Check claim" in app.info[0].value


def test_upload_is_hidden_without_a_key(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    app = AppTest.from_file(APP, default_timeout=30).run()
    assert app.sidebar.radio[0].options == ["Example claims"]
    assert any("Demo mode" in caption.value for caption in app.sidebar.caption)


def test_upload_mode_waits_for_files(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    app = AppTest.from_file(APP, default_timeout=30).run()
    app.sidebar.radio[0].set_value("Upload PDFs").run()
    assert not app.exception
    assert "Upload a bill" in app.info[0].value


def test_each_policy_quote_shows_its_own_clause(stub_llm):
    stub_llm("dev-004")
    app = check("dev-004")
    captions = [caption.value for caption in app.caption]
    assert "Policy, clause 3.1 (found in document)" in captions
    assert "Policy, clause 1.2 (found in document)" in captions
