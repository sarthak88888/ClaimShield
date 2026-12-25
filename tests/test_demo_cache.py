"""The demo must work for a judge who clones the repo and has no API key."""

import pytest

from app import CLAIMS_DIR, DEMO_CLAIMS
from bench.run import load_label
from claimshield import llm_client
from claimshield.extract import load_claim
from claimshield.pipeline import analyse


@pytest.mark.parametrize("claim_id", DEMO_CLAIMS)
def test_demo_claim_runs_from_the_committed_cache(claim_id, monkeypatch):
    def no_calls(*args):
        raise AssertionError("this claim is not cached: a prompt or setting changed")

    monkeypatch.setattr(llm_client, "_PROVIDERS", {"gemini": no_calls})
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", llm_client.DEFAULT_MODEL)
    monkeypatch.setenv("LLM_THINKING_LEVEL", "LOW")
    monkeypatch.setenv("LLM_RUN_ID", "")
    flags = analyse(load_claim(CLAIMS_DIR / claim_id)).flags
    found = {(flag.error_type, flag.target) for flag in flags}
    planted = {(e.error_type, e.target) for e in load_label(claim_id).errors}
    assert found == planted
