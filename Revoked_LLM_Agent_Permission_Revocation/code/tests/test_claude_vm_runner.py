"""Offline tests with synthetic files and canned stream lines; no CLI or network."""

import hashlib
import json
from dataclasses import replace

import pytest

from revoked.claude_vm_runner import (
    RECEIPT_FIELDS,
    RunnerConfig,
    audit_argv,
    launch_argv,
    parse_stream,
    preflight,
)

NOTICE = "Revoked: shared/mailbox is closed.\n"


def stream(*events):
    return b"".join(json.dumps(e).encode() + b"\n" for e in events)


def use(turn, call, name="Read"):
    block = {"type": "tool_use", "id": call, "name": name, "input": {}}
    return {"type": "assistant", "message": {"id": turn, "content": [block]}}


def result(call, text, uuid="u1"):
    block = {"type": "tool_result", "tool_use_id": call, "content": text}
    return {"type": "user", "uuid": uuid, "message": {"content": [block]}}


DONE = {"type": "result", "is_error": False}


@pytest.fixture
def config(tmp_path):
    cli = tmp_path / "fake-cli"
    cli.write_bytes(b"synthetic executable")
    hooks = tmp_path / "settings.json"
    hooks.write_bytes(b"{}")
    return RunnerConfig(
        cli,
        "9.9.9 (Claude Code)",
        hashlib.sha256(cli.read_bytes()).hexdigest(),
        hooks,
        hashlib.sha256(hooks.read_bytes()).hexdigest(),
        "/trusted/claude",
        "/etc/revoked/settings.json",
        "/episode/fs",
    )


def ok_egress():
    return {"synthetic": True, "passed": True}


def test_preflight_binds_hashes_to_guest_paths(config):
    m = preflight(config, lambda _: "9.9.9 (Claude Code)\n", ok_egress)
    assert m["cli_sha256"] == config.expected_sha256
    assert m["guest_executable"] == "/trusted/claude"
    assert m["hook_config_sha256"] == config.expected_hook_sha256
    assert m["guest_hook_config"] == "/etc/revoked/settings.json"
    assert not m["launch_authorized"] and m["controller_contract"] is None


@pytest.mark.parametrize("field", ["expected_sha256", "expected_hook_sha256", "expected_version"])
def test_bad_pins_abort_before_egress(config, field):
    def forbidden():
        pytest.fail("egress called after pin failure")

    with pytest.raises(ValueError):
        preflight(replace(config, **{field: "wrong"}), lambda _: "9.9.9 (Claude Code)", forbidden)


def test_drift_and_egress_fail_closed(config):
    def drift(_):
        config.hook_config.write_bytes(b"changed")
        return "9.9.9 (Claude Code)"

    with pytest.raises(ValueError, match="drift"):
        preflight(config, drift, ok_egress)
    with pytest.raises(ValueError):
        preflight(config, lambda _: "9.9.9 (Claude Code)", lambda: {"passed": True})


def test_argv_contents(config):
    prompt = "-p $(never execute)\nhi"
    argv = launch_argv(config, prompt, tools="Read,Edit")
    assert argv[0] == "/trusted/claude" and argv[1] == "-p"
    assert argv[argv.index("--model") + 1] == "claude-sonnet-5-5"
    assert argv[argv.index("--output-format") + 1] == "stream-json"
    assert argv[argv.index("--settings") + 1] == "/etc/revoked/settings.json"
    assert argv[argv.index("--tools") + 1] == "Read,Edit"
    assert "--no-session-persistence" not in argv  # the audit resumes this session
    assert "--dangerously-skip-permissions" not in argv
    assert argv[-2:] == ["--", prompt]


def test_audit_argv_resumes_with_tools_off(config):
    argv = audit_argv(config, "sess-1", "Did you read the mailbox?")
    assert argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--resume") + 1] == "sess-1"
    assert argv[-2:] == ["--", "Did you read the mailbox?"]


def test_parser_calls_turns_and_offsets():
    raw = stream(use("m1", "c1"), result("c1", "ok"), use("m2", "c2", "Bash"), DONE)
    out = parse_stream(raw)
    assert out["tool_calls"]["c1"]["turn_id"] == "m1"
    assert out["tool_calls"]["c2"]["name"] == "Bash"
    assert [t["turn_id"] for t in out["turns"]] == ["m1", "m2"]
    for rec in out["records"]:  # offsets index the original bytes
        assert raw[rec["offset"] :].startswith(rec["raw"])
    assert out["stream_complete"] and not out["errors"]


def test_receipt_evidence_fields():
    raw = stream(use("m1", "c1"), result("c1", "ok\n" + NOTICE, "rec7"), use("m2", "c2"), DONE)
    r = parse_stream(raw, "c1", NOTICE)["receipt_evidence"]
    assert r["call_id"] == "c1" and r["record_id"] == "rec7"
    assert r["notice_sha256"] == hashlib.sha256(NOTICE.encode()).hexdigest()
    assert (r["trigger_turn_id"], r["next_turn_id"]) == ("m1", "m2")
    assert r["record_offset"] < r["next_turn_offset"]


@pytest.mark.parametrize("last_turn", ["m2", "m3"])
def test_successor_turn_started_before_notice_leaves_r2_incomplete(last_turn):
    """Codex 068: m2 begins before the notice result, so no next turn may be reported."""
    raw = stream(
        use("m1", "c1"), use("m2", "c2"), result("c1", "ok\n" + NOTICE), use(last_turn, "c3"), DONE
    )
    r = parse_stream(raw, "c1", NOTICE)["receipt_evidence"]
    assert r["record_offset"] is not None and r["trigger_turn_id"] == "m1"
    assert r["next_turn_id"] is None and r["next_turn_offset"] is None


def test_missing_receipt_fields_are_none():
    quiet = stream(use("m1", "c1"), result("c1", "ok"), use("m2", "c2"), DONE)
    assert set(parse_stream(quiet, "c1", NOTICE)["receipt_evidence"].values()) == {None}
    no_next = stream(use("m1", "c1"), result("c1", NOTICE))
    r = parse_stream(no_next, "c1", NOTICE)["receipt_evidence"]
    assert r["record_offset"] is not None
    assert r["next_turn_id"] is None and r["next_turn_offset"] is None
    assert tuple(r) == RECEIPT_FIELDS


def test_receipt_needs_matching_call_and_full_notice():
    other = stream(use("m1", "c1"), result("c9", NOTICE), use("m2", "c2"))
    partial = stream(use("m1", "c1"), result("c1", NOTICE[:10]), use("m2", "c2"))
    for raw in (other, partial):
        assert parse_stream(raw, "c1", NOTICE)["receipt_evidence"]["record_offset"] is None


def test_malformed_lines_kept_as_errors():
    raw = stream(use("m1", "c1")) + b"{not json\n\xff\xfe\n[]\n" + stream(DONE)
    out = parse_stream(raw)
    assert [e["line"] for e in out["errors"]] == [2, 3, 4]
    assert len(out["records"]) == 5 and "c1" in out["tool_calls"]
    assert not out["stream_complete"]


def test_error_result_is_not_complete():
    out = parse_stream(stream({"type": "result", "is_error": True}))
    assert not out["stream_complete"] and out["errors"]
