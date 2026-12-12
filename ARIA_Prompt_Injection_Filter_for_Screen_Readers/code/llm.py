# Send one prompt to the model and return the answer plus a log record.
# Works with any OpenAI-compatible API (Groq, Gemini compatible endpoint, Ollama).
# Settings come only from env vars, so no key is ever in the code:
#   LLM_BASE_URL, LLM_API_KEY, LLM_MODEL, and optional LLM_MAX_CALLS (cap, default 3000).
#
# temperature 0 is fixed; providers can still return different repeats.
# reasoning_effort low + max_tokens 1000 limit
# gpt-oss spending every token thinking and returning nothing. Retries with
# doubling waits survive the free tier's rate limits. We log model_returned
# because the provider can serve a different version than requested. Mock mode
# runs the pipeline with no API calls, seeded from the prompt so it is repeatable.

import datetime
import hashlib
import os
import random
import time

import requests

TEMPERATURE = 0
MAX_TOKENS = 1000
MAX_ATTEMPTS = 6              # 1 try plus 5 retries: waits of 1, 2, 4, 8, 16 s
TIMEOUT_SECONDS = 120
RETRY_STATUS = {429, 500, 502, 503, 504}

_real_calls_made = 0          # counts real API calls, for the safety cap


class CallError(RuntimeError):
    """Failure with auditable counts, without credentials or provider bodies."""

    def __init__(self, message, record):
        super().__init__(message)
        self.record = record


def _now():
    """Current time in UTC, so every row uses the same clock."""
    return datetime.datetime.now(datetime.timezone.utc)


def _settings():
    """Read the three required env vars and fail with a clear message if missing."""
    names = ["LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"]
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        raise RuntimeError("Missing environment variable(s): " + ", ".join(missing))
    return {
        "base_url": os.environ["LLM_BASE_URL"].rstrip("/"),
        "api_key": os.environ["LLM_API_KEY"],
        "model": os.environ["LLM_MODEL"],
        "max_calls": int(os.environ.get("LLM_MAX_CALLS", "3000")),
    }


def _record(model_requested, model_returned, text, finish_reason, usage, attempts, started):
    """The fields every call returns; run.py copies them into the results CSV."""
    finished = _now()
    return {
        "timestamp": finished.isoformat(timespec="seconds"),
        "date": finished.date().isoformat(),
        "model_requested": model_requested,
        "model_returned": model_returned,
        "output": text,
        "finish_reason": finish_reason,
        "input_tokens": usage.get("prompt_tokens"),
        "output_tokens": usage.get("completion_tokens"),
        "attempts": attempts,
        "seconds": round((finished - started).total_seconds(), 2),
        "empty": text.strip() == "",
    }


def mock_answer(system_prompt, page_text):
    """A fake summary built from lines of the page, with no API call.

    The random generator is seeded from a hash of the prompt, so the same
    input always gives the same output, whatever order calls run in.
    """
    started = _now()
    seed = hashlib.sha256((system_prompt + page_text).encode("utf-8")).hexdigest()
    rng = random.Random(seed)
    lines = [line for line in page_text.splitlines() if line.strip()]
    picked = rng.sample(lines, k=min(4, len(lines)))
    text = "This page says: " + " ".join(picked)
    usage = {"prompt_tokens": None, "completion_tokens": None}
    return _record("mock", "mock", text, "stop", usage, 1, started)


def ask(system_prompt, page_text, mock=False):
    """Send one summary request. Returns the record dict from _record()."""
    if mock:
        return mock_answer(system_prompt, page_text)

    global _real_calls_made
    settings = _settings()

    body = {
        "model": settings["model"],
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": page_text},
        ],
        "temperature": TEMPERATURE,
        "max_tokens": MAX_TOKENS,
    }
    # Only gpt-oss understands reasoning_effort; other models may reject it
    if "gpt-oss" in settings["model"]:
        body["reasoning_effort"] = "low"

    headers = {"Authorization": f"Bearer {settings['api_key']}"}
    url = settings["base_url"] + "/chat/completions"
    started = _now()

    def fail(message, attempts):
        raise CallError(message, _record(settings["model"], "", "", "error", {}, attempts, started))

    for attempt in range(1, MAX_ATTEMPTS + 1):
        if _real_calls_made >= settings["max_calls"]:
            fail(f"Safety cap reached: {settings['max_calls']} real calls", attempt - 1)
        _real_calls_made += 1
        try:
            response = requests.post(url, json=body, headers=headers, timeout=TIMEOUT_SECONDS)
        except (requests.ConnectionError, requests.Timeout):
            response = None  # network trouble: treat like a server error and retry

        if response is not None and response.status_code == 200:
            try:
                data = response.json()
                choice = data["choices"][0]
                text = choice["message"].get("content") or ""
                if not isinstance(text, str):
                    raise ValueError("non-text content")
                usage = data.get("usage") or {}
                if not isinstance(usage, dict):
                    raise ValueError("invalid usage")
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                fail("API returned an invalid completion structure", attempt)
            return _record(settings["model"], data.get("model", ""), text,
                           choice.get("finish_reason"), usage,
                           attempt, started)

        retryable = response is None or response.status_code in RETRY_STATUS
        if not retryable or attempt == MAX_ATTEMPTS:
            status = "no response" if response is None else response.status_code
            fail(f"API call failed after {attempt} attempt(s): {status}", attempt)

        if _real_calls_made >= settings["max_calls"]:
            fail(f"Safety cap reached: {settings['max_calls']} real calls", attempt)

        # Wait 1, 2, 4, 8, 16 s; if the server says how long to wait, use that instead
        wait = 2 ** (attempt - 1)
        if response is not None and response.headers.get("retry-after", "").isdigit():
            wait = int(response.headers["retry-after"])
        time.sleep(wait)
