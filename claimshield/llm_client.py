"""The only file that talks to an LLM provider.

    generate(prompt, Schema) -> validated Schema instance

Cache first: a cached call needs no API key and no network, which is what makes
the demo safe and benchmark runs repeatable. To add a provider, write one
function like _call_gemini and register it in _PROVIDERS.
"""

import hashlib
import importlib
import json
import os
import random
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeVar

from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = ROOT / "cache"
# The model behind the committed cache, so a fresh clone runs the demo without .env.
DEFAULT_MODEL = "gemini-4-hydrogen"
MAX_ATTEMPTS = 4
TIMEOUT_MS = 120_000

load_dotenv(ROOT / ".env")
_last_call = 0.0


class LLMError(RuntimeError):
    """No usable answer: the API failed and nothing was cached."""


class RetryableError(Exception):
    """Rate limit, timeout or server error. Worth another attempt."""


def _setting(name: str, default: str | None = None) -> str:
    value = os.getenv(name) or default
    if not value:
        raise LLMError(f"{name} is not set in .env")
    return value


def model_name() -> str:
    return _setting("LLM_MODEL", DEFAULT_MODEL)


def has_key() -> bool:
    """Without a key, only claims that are already cached can be checked."""
    return bool(os.getenv("GEMINI_API_KEY"))


def _network_errors() -> tuple[type[Exception], ...]:
    """Timeouts and dropped connections. The SDK uses httpx2, or httpx if present."""
    found = []
    for name in ("httpx2", "httpx"):
        try:
            found.append(importlib.import_module(name).TransportError)
        except ImportError:
            continue
    return tuple(found)


def _call_gemini(prompt: str, schema: dict, model: str) -> tuple[str, dict]:
    from google import genai
    from google.genai import errors, types

    client = genai.Client(
        api_key=_setting("GEMINI_API_KEY"),
        http_options=types.HttpOptions(timeout=TIMEOUT_MS),
    )
    # No temperature: Gemini 4 Hydrogen fixes it at 1.0 and ignores other values.
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_json_schema=schema,
        thinking_config=types.ThinkingConfig(
            thinking_level=_setting("LLM_THINKING_LEVEL", "LOW")
        ),
    )
    try:
        response = client.models.generate_content(
            model=model, contents=prompt, config=config
        )
    except errors.APIError as exc:
        if exc.code == 429 and "per day" in (exc.message or "").lower():
            raise LLMError("Daily Gemini quota is used up. Resume after it resets.") from exc
        if exc.code in (408, 429) or exc.code >= 500:
            raise RetryableError(f"{exc.code}: {exc.message}") from exc
        raise LLMError(f"Gemini rejected the request: {exc}") from exc
    except _network_errors() as exc:
        raise RetryableError(repr(exc)) from exc

    usage = response.usage_metadata
    tokens = {
        "input": (usage.prompt_token_count or 0) if usage else 0,
        "output": (
            (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)
            if usage
            else 0
        ),
    }
    return response.text or "", tokens


_PROVIDERS: dict[str, Callable[[str, dict, str], tuple[str, dict]]] = {
    "gemini": _call_gemini,
}


def _cache_path(provider: str, model: str, prompt: str, schema: dict) -> Path:
    # Thinking level and schema change the answer, so they are part of the key.
    parts = [provider, model, _setting("LLM_THINKING_LEVEL", "LOW"), schema, prompt]
    if run_id := os.getenv("LLM_RUN_ID"):
        parts.append(run_id)  # a repeat run asks again and has its own cache entries
    key = json.dumps(parts, sort_keys=True)
    return CACHE_DIR / f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.json"


def _wait_for_slot() -> None:
    global _last_call
    interval = float(_setting("LLM_MIN_INTERVAL_SECONDS", "13"))
    remaining = _last_call + interval - time.monotonic()
    if _last_call and remaining > 0:
        time.sleep(remaining)
    _last_call = time.monotonic()


def generate(prompt: str, schema: type[T]) -> T:
    """Return a validated `schema` instance, from cache when possible."""
    provider = _setting("LLM_PROVIDER", "gemini")
    model = model_name()
    if provider not in _PROVIDERS:
        raise LLMError(f"unknown LLM_PROVIDER '{provider}'")
    json_schema = schema.model_json_schema()
    path = _cache_path(provider, model, prompt, json_schema)

    if path.exists():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            return schema.model_validate_json(saved["response"])
        except (ValueError, KeyError, TypeError):
            pass  # damaged entry: fetch it again

    problem = ""
    for attempt in range(MAX_ATTEMPTS):
        _wait_for_slot()
        try:
            text, tokens = _PROVIDERS[provider](prompt, json_schema, model)
            result = schema.model_validate_json(text)
        except RetryableError as exc:
            problem = str(exc)
            if attempt < MAX_ATTEMPTS - 1:
                time.sleep(2 ** (attempt + 1) + random.random())
            continue
        except ValidationError as exc:
            problem = f"response did not match {schema.__name__}: {exc}"
            continue

        CACHE_DIR.mkdir(exist_ok=True)
        entry = {
            "model": model,
            "schema": schema.__name__,
            "created": datetime.now(UTC).isoformat(timespec="seconds"),
            "tokens": tokens,
            "response": text,
        }
        temp = path.with_suffix(".tmp")
        temp.write_text(
            json.dumps(entry, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        temp.replace(path)
        return result
    raise LLMError(f"no answer after {MAX_ATTEMPTS} attempts. Last problem: {problem}")
