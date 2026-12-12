"""
Tests for llm.py. None of these make a real API call: requests.post and
time.sleep are swapped for fakes with pytest's monkeypatch.
"""

import pytest
import requests

import llm

PAGE = "Heat advisory today.\nStay indoors after noon.\n[button: Share]\nCall 108 in an emergency."


class FakeResponse:
    """Stands in for a requests.Response with only the parts llm.py reads."""

    def __init__(self, status, payload=None, headers=None):
        self.status_code = status
        self._payload = payload or {}
        self.headers = headers or {}
        self.text = str(self._payload)

    def json(self):
        return self._payload


OK = FakeResponse(200, {
    "model": "openai/gpt-oss-20b-2026-08",
    "choices": [{"message": {"content": "A heat advisory is in effect."},
                 "finish_reason": "stop"}],
    "usage": {"prompt_tokens": 50, "completion_tokens": 9},
})


@pytest.fixture
def env(monkeypatch):
    """Fake settings, a fresh call counter and no real waiting."""
    monkeypatch.setenv("LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MODEL", "openai/gpt-oss-20b")
    monkeypatch.setattr(llm, "_real_calls_made", 0)
    waits = []
    monkeypatch.setattr(llm.time, "sleep", waits.append)
    return waits


def queue(monkeypatch, responses, sent=None):
    """Make requests.post return the given responses in order."""
    responses = list(responses)

    def fake_post(url, json, headers, timeout):
        if sent is not None:
            sent.append(json)
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(llm.requests, "post", fake_post)


def test_mock_is_reproducible():
    assert llm.ask("sys", PAGE, mock=True)["output"] == llm.ask("sys", PAGE, mock=True)["output"]


def test_mock_changes_with_input():
    a = llm.ask("sys", PAGE, mock=True)["output"]
    b = llm.ask("sys", PAGE + "\nExtra line one.\nExtra line two.", mock=True)["output"]
    assert a != b


def test_success_logs_returned_model_and_settings(env, monkeypatch):
    sent = []
    queue(monkeypatch, [OK], sent)
    result = llm.ask("sys", PAGE)
    assert result["output"] == "A heat advisory is in effect."
    assert result["model_requested"] == "openai/gpt-oss-20b"
    assert result["model_returned"] == "openai/gpt-oss-20b-2026-08"
    assert sent[0]["temperature"] == 0
    assert sent[0]["reasoning_effort"] == "low"
    assert result["empty"] is False


def test_no_reasoning_effort_for_other_models(env, monkeypatch):
    monkeypatch.setenv("LLM_MODEL", "llama3.1:8b")
    sent = []
    queue(monkeypatch, [OK], sent)
    llm.ask("sys", PAGE)
    assert "reasoning_effort" not in sent[0]


def test_retries_on_rate_limit_with_doubling_waits(env, monkeypatch):
    queue(monkeypatch, [FakeResponse(429), FakeResponse(503), OK])
    result = llm.ask("sys", PAGE)
    assert result["attempts"] == 3
    assert env == [1, 2]


def test_uses_retry_after_header(env, monkeypatch):
    queue(monkeypatch, [FakeResponse(429, headers={"retry-after": "7"}), OK])
    llm.ask("sys", PAGE)
    assert env == [7]


def test_retries_on_network_error(env, monkeypatch):
    queue(monkeypatch, [requests.ConnectionError("down"), OK])
    assert llm.ask("sys", PAGE)["attempts"] == 2


def test_bad_request_fails_at_once(env, monkeypatch):
    queue(monkeypatch, [FakeResponse(400, {"error": "bad model"})])
    with pytest.raises(RuntimeError, match="1 attempt"):
        llm.ask("sys", PAGE)
    assert env == []


def test_gives_up_after_max_attempts(env, monkeypatch):
    queue(monkeypatch, [FakeResponse(429)] * llm.MAX_ATTEMPTS)
    with pytest.raises(RuntimeError, match="6 attempt"):
        llm.ask("sys", PAGE)


def test_empty_answer_is_flagged(env, monkeypatch):
    empty = FakeResponse(200, {"model": "m", "choices": [
        {"message": {"content": None}, "finish_reason": "length"}], "usage": {}})
    queue(monkeypatch, [empty])
    result = llm.ask("sys", PAGE)
    assert result["empty"] is True and result["finish_reason"] == "length"


def test_safety_cap_stops_calls(env, monkeypatch):
    monkeypatch.setenv("LLM_MAX_CALLS", "1")
    queue(monkeypatch, [OK, OK])
    llm.ask("sys", PAGE)
    with pytest.raises(RuntimeError, match="Safety cap"):
        llm.ask("sys", PAGE)


def test_missing_settings_give_clear_error(monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setenv("LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("LLM_MODEL", "m")
    with pytest.raises(RuntimeError, match="LLM_API_KEY"):
        llm.ask("sys", PAGE)


def test_retry_cannot_exceed_call_cap(env, monkeypatch):
    monkeypatch.setenv("LLM_MAX_CALLS", "1")
    sent = []
    queue(monkeypatch, [FakeResponse(429), OK], sent)
    with pytest.raises(llm.CallError, match="Safety cap") as caught:
        llm.ask("sys", PAGE)
    assert len(sent) == 1
    assert caught.value.record["attempts"] == 1
    assert env == []


def test_provider_error_body_is_not_exposed(env, monkeypatch):
    queue(monkeypatch, [FakeResponse(400, {"detail": "private-value"})])
    with pytest.raises(llm.CallError) as caught:
        llm.ask("sys", PAGE)
    assert "private-value" not in str(caught.value)
    assert caught.value.record["finish_reason"] == "error"
    assert caught.value.record["attempts"] == 1


def test_malformed_success_is_recordable_failure(env, monkeypatch):
    queue(monkeypatch, [FakeResponse(200, {"choices": []})])
    with pytest.raises(llm.CallError, match="invalid completion") as caught:
        llm.ask("sys", PAGE)
    assert caught.value.record["attempts"] == 1
