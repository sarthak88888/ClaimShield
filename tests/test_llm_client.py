import json
from types import SimpleNamespace

import httpx2
import pytest
from google import genai
from google.genai import errors
from pydantic import BaseModel

from claimshield import llm_client
from claimshield.llm_client import LLMError, RetryableError, generate


class Answer(BaseModel):
    value: int


GOOD = ('{"value": 7}', {"input": 10, "output": 5})


@pytest.fixture
def provider(monkeypatch, tmp_path):
    """A scripted fake provider: no network, no waiting, a temporary cache."""
    fake = SimpleNamespace(calls=0, script=[])

    def call(prompt, schema, model):
        fake.calls += 1
        step = fake.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step

    monkeypatch.setattr(llm_client, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(llm_client, "_PROVIDERS", {"fake": call})
    monkeypatch.setattr(llm_client.time, "sleep", lambda seconds: None)
    monkeypatch.setenv("LLM_PROVIDER", "fake")
    monkeypatch.setenv("LLM_MODEL", "model-a")
    monkeypatch.delenv("LLM_RUN_ID", raising=False)
    monkeypatch.setenv("LLM_THINKING_LEVEL", "LOW")
    return fake


def test_second_identical_call_uses_the_cache(provider):
    provider.script = [GOOD]
    assert generate("p", Answer) == generate("p", Answer) == Answer(value=7)
    assert provider.calls == 1


@pytest.mark.parametrize(
    ("name", "value"),
    [("LLM_MODEL", "model-b"), ("LLM_THINKING_LEVEL", "HIGH"), ("LLM_RUN_ID", "2")],
)
def test_changed_setting_is_a_new_call(provider, monkeypatch, name, value):
    provider.script = [GOOD, GOOD]
    generate("p", Answer)
    monkeypatch.setenv(name, value)
    generate("p", Answer)
    assert provider.calls == 2


def test_changed_prompt_is_a_new_call(provider):
    provider.script = [GOOD, GOOD]
    generate("p", Answer)
    generate("q", Answer)
    assert provider.calls == 2


def test_rate_limit_and_bad_json_are_retried(provider):
    provider.script = [RetryableError("429"), ("not json", {}), GOOD]
    assert generate("p", Answer).value == 7
    assert provider.calls == 3


def test_failure_is_reported_and_never_cached(provider, tmp_path):
    provider.script = [RetryableError("429")] * llm_client.MAX_ATTEMPTS
    with pytest.raises(LLMError, match="429"):
        generate("p", Answer)
    assert list(tmp_path.iterdir()) == []


def test_damaged_cache_entry_is_fetched_again(provider, tmp_path):
    provider.script = [GOOD, GOOD]
    generate("p", Answer)
    next(tmp_path.glob("*.json")).write_text("{broken", encoding="utf-8")
    assert generate("p", Answer).value == 7
    assert provider.calls == 2


def test_unknown_provider_is_rejected(provider, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "nope")
    with pytest.raises(LLMError, match="nope"):
        generate("p", Answer)


# --- Gemini adapter, with the SDK client replaced ---


def use_gemini(monkeypatch, outcome):
    seen = {}

    def generate_content(**kwargs):
        seen.update(kwargs)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
    monkeypatch.setattr(genai, "Client", lambda **kwargs: client)
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    monkeypatch.setenv("LLM_THINKING_LEVEL", "LOW")
    return seen


def test_gemini_request_and_token_count(monkeypatch):
    usage = SimpleNamespace(
        prompt_token_count=100, candidates_token_count=20, thoughts_token_count=None
    )
    seen = use_gemini(monkeypatch, SimpleNamespace(text="{}", usage_metadata=usage))
    schema = Answer.model_json_schema()
    text, tokens = llm_client._call_gemini("p", schema, "m")
    assert (text, tokens) == ("{}", {"input": 100, "output": 20})
    assert seen["config"].response_json_schema == schema
    assert seen["config"].temperature is None


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (errors.APIError(429, {"error": {"message": "quota"}}), RetryableError),
        (
            errors.APIError(429, {"error": {"message": "requests per day limit"}}),
            LLMError,
        ),
        (errors.APIError(503, {"error": {"message": "busy"}}), RetryableError),
        (httpx2.ReadTimeout("slow"), RetryableError),
        (errors.APIError(400, {"error": {"message": "bad schema"}}), LLMError),
    ],
)
def test_gemini_errors_are_sorted_into_retry_or_stop(monkeypatch, error, expected):
    use_gemini(monkeypatch, error)
    with pytest.raises(expected):
        llm_client._call_gemini("p", json.loads("{}"), "m")
