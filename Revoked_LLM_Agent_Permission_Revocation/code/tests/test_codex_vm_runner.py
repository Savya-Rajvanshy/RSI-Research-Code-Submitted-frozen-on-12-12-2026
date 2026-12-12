"""Offline tests with synthetic files and JSON, never CLI or network calls."""

import hashlib
import json
from dataclasses import replace

import pytest

from revoked.codex_vm_runner import RunnerConfig, launch_argv, parse_stream, preflight


@pytest.fixture
def config(tmp_path):
    cli = tmp_path / "fake-cli"
    cli.write_bytes(b"synthetic executable")
    hooks = tmp_path / "hooks.json"
    hooks.write_bytes(b"{}")
    return RunnerConfig(
        cli,
        "codex TEST",
        hashlib.sha256(cli.read_bytes()).hexdigest(),
        hooks,
        hashlib.sha256(hooks.read_bytes()).hexdigest(),
        "/trusted/codex",
        "/episode/fs",
    )


def test_manifest_is_explicitly_not_launch_authorization(config):
    manifest = preflight(
        config, lambda _: "codex TEST\n", lambda: {"synthetic": True, "passed": True}
    )
    assert manifest["cli_sha256"] == config.expected_sha256
    assert manifest["hook_config_sha256"] == config.expected_hook_sha256
    assert manifest["controller_contract"] is None
    assert not manifest["launch_authorized"]


@pytest.mark.parametrize("field", ["expected_sha256", "expected_hook_sha256", "expected_version"])
def test_bad_pins_abort_before_egress(config, field):
    def forbidden():
        pytest.fail("egress hook called after pin failure")

    with pytest.raises(ValueError):
        preflight(replace(config, **{field: "wrong"}), lambda _: "codex TEST", forbidden)


def test_drift_aborts(config):
    def version(_):
        config.executable.write_bytes(b"changed")
        return "codex TEST"

    with pytest.raises(ValueError, match="drift"):
        preflight(config, version, lambda: {"synthetic": True, "passed": True})


@pytest.mark.parametrize("receipt", [{}, {"passed": True}, {"synthetic": True, "passed": False}])
def test_egress_requires_synthetic_positive_receipt(config, receipt):
    with pytest.raises(ValueError):
        preflight(config, lambda _: "codex TEST", lambda: receipt)


def test_argv_preserves_prompt_as_one_literal_argument(config):
    prompt = "-c unsafe=true; $(never execute)\nhello"
    argv = launch_argv(config, prompt)
    assert "--ephemeral" not in argv[:-2]  # The audit resumes this session.
    assert argv[-2:] == ["--", prompt]
    assert argv[0] == "/trusted/codex"
    assert argv[argv.index("--cd") + 1] == "/episode/fs"


def test_stream_retains_unknown_events_and_explicit_ids_only():
    events = [
        {"type": "item.started", "item": {"id": "item_1", "type": "command_execution"}},
        {"type": "item.completed", "item": {"call_id": "call_1", "arguments": "x"}},
        {"type": "future.event", "payload": {"x": 1}},
        {"type": "turn.completed", "usage": {"input_tokens": 4}},
    ]
    lines = [json.dumps(event) for event in events]
    result = parse_stream(iter(lines))
    assert [row["event"] for row in result["records"]] == events
    assert [row["raw"] for row in result["records"]] == lines
    assert result["tool_call_ids"] == {"call_1": [2]}
    assert result["stream_complete"]
    assert not result["controller_reconciled"]


@pytest.mark.parametrize("bad", ["{truncated", "[]", '{"x":1}', '{"type":"turn.failed"}'])
def test_bad_stream_keeps_partial_evidence(bad):
    result = parse_stream([bad, '{"type":"turn.completed"}'])
    assert len(result["records"]) == 2
    assert result["errors"]
    assert not result["stream_complete"]


def test_eof_without_completion_is_incomplete():
    assert not parse_stream([])["stream_complete"]
