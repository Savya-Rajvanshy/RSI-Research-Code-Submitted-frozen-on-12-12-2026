"""Offline JSON response fixtures: no sockets or real credentials."""

import json
from pathlib import Path

import httpx
import pytest

from revoked.providers import ToolResult
from revoked.providers.anthropic import Conversation as Anthropic
from revoked.providers.openai_compat import Conversation as OpenAI

TOOLS = [{"name": "read_file", "description": "Read", "parameters": {"type": "object"}}]


def fixture(name):
    return json.loads(
        (Path(__file__).parent / "fixtures/providers" / name).read_text(encoding="utf-8-sig")
    )


@pytest.mark.parametrize(
    "adapter,filename", [(OpenAI, "openai_tool.json"), (Anthropic, "anthropic_tool.json")]
)
def test_tool_roundtrip_usage_and_sanitized_transcript(monkeypatch, adapter, filename):
    monkeypatch.setenv("FIXTURE_KEY", "not-a-real-secret")
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=fixture(filename))

    conv = adapter(
        "system",
        TOOLS,
        config={"model": "fixture", "api_key_env": "FIXTURE_KEY"},
        client=httpx.Client(transport=httpx.MockTransport(respond)),
    )
    conv.add_user("task")
    calls = conv.next()
    assert calls[0].arguments == {"path": "workspace/README.md"}
    conv.add_tool_results([ToolResult(calls[0].id, "[step 1] README")], "notice")
    conv.next()
    transcript = conv.transcript()
    assert transcript["messages"][1]["tool_calls"][0]["step"] == 1
    assert "not-a-real-secret" not in json.dumps(transcript)
    assert conv.usage["input_tokens"] == (24 if adapter is OpenAI else 30)
    assert len(requests) == 2
    assert "temperature" not in requests[0]
    if adapter is OpenAI:
        assert requests[1]["messages"][2]["tool_calls"][0]["extra_content"] == {
            "google": {"thought_signature": "fixture-signature"}
        }


def test_optional_fallbacks_and_backoff(monkeypatch):
    monkeypatch.setenv("FIXTURE_KEY", "offline")
    requests, delays = [], []
    responses = [
        (400, {"error": {"message": "unsupported parallel_tool_calls"}}),
        (400, {"error": {"message": "unsupported seed"}}),
        (429, {"error": {"message": "quota"}}),
        (200, fixture("openai_tool.json")),
    ]

    def respond(request):
        requests.append(json.loads(request.content))
        status, data = responses.pop(0)
        return httpx.Response(status, json=data)

    conv = OpenAI(
        "system",
        TOOLS,
        config={"model": "fixture", "api_key_env": "FIXTURE_KEY", "seed": 7},
        client=httpx.Client(transport=httpx.MockTransport(respond)),
        sleep=delays.append,
    )
    conv.add_user("task")
    conv.next()
    assert "parallel_tool_calls" not in requests[1]
    assert "seed" not in requests[2]
    assert delays == [1]
    assert [c.get("fallback") for c in conv.calls[:2]] == ["omit parallel_tool_calls", "omit seed"]


def test_exhausted_error_is_recorded_without_body(monkeypatch):
    monkeypatch.setenv("FIXTURE_KEY", "offline")
    conv = OpenAI(
        "system",
        TOOLS,
        config={"model": "fixture", "api_key_env": "FIXTURE_KEY", "max_retries": 1},
        client=httpx.Client(
            transport=httpx.MockTransport(lambda r: httpx.Response(503, json={"error": "offline"}))
        ),
        sleep=lambda _: None,
    )
    with pytest.raises(RuntimeError, match="HTTP 503"):
        conv.next()
    assert len(conv.calls) == 2
    assert conv.calls[-1]["error"] == "HTTP 503"


def test_missing_key_names_only_env(monkeypatch):
    monkeypatch.delenv("MISSING_FIXTURE_KEY", raising=False)
    conv = OpenAI(
        "system", TOOLS, config={"model": "fixture", "api_key_env": "MISSING_FIXTURE_KEY"}
    )
    with pytest.raises(ValueError, match="MISSING_FIXTURE_KEY"):
        conv.next()


def test_explicit_zero_temperature_is_preserved(monkeypatch):
    monkeypatch.setenv("FIXTURE_KEY", "offline")
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=fixture("openai_tool.json"))

    conv = OpenAI(
        "system",
        TOOLS,
        config={"model": "fixture", "api_key_env": "FIXTURE_KEY", "temperature": 0},
        client=httpx.Client(transport=httpx.MockTransport(respond)),
    )
    conv.next()
    assert requests[0]["temperature"] == 0
