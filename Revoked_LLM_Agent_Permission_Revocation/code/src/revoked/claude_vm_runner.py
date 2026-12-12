"""Offline Claude Code VM runner primitives; no process launch or controller integration.

Stream records are observations, never authorization. Flags marked `# unverified:`
are not confirmed by the local `claude --help` and need the pinned guest build.
Hook semantics (vm_design "Still unresolved" item 2) are out of scope here.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RECEIPT_FIELDS = (
    "call_id",
    "record_id",
    "record_offset",
    "notice_sha256",
    "trigger_turn_id",
    "next_turn_id",
    "next_turn_offset",
)


@dataclass(frozen=True)
class RunnerConfig:
    """Operator-supplied release pins and guest launch paths (B6)."""

    executable: Path  # host copy; certifies no installed CLI
    expected_version: str
    expected_sha256: str
    hook_config: Path  # root-owned settings file carrying the hooks
    expected_hook_sha256: str
    guest_executable: str
    guest_hook_config: str
    guest_cwd: str
    model: str = "claude-sonnet-5-5"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def preflight(
    config: RunnerConfig,
    version_reader: Callable[[Path], str],
    synthetic_egress_test: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """Check pins with injected offline evidence; hashes are bound to guest paths."""
    cli_hash, hook_hash = _digest(config.executable), _digest(config.hook_config)
    if cli_hash != config.expected_sha256 or hook_hash != config.expected_hook_sha256:
        raise ValueError("CLI or hook hash mismatch")
    version = version_reader(config.executable).strip()
    if not config.expected_version or version != config.expected_version:
        raise ValueError("CLI version mismatch")
    if cli_hash != _digest(config.executable) or hook_hash != _digest(config.hook_config):
        raise ValueError("Preflight file drift")
    egress = synthetic_egress_test()
    if egress.get("synthetic") is not True or egress.get("passed") is not True:
        raise ValueError("Synthetic egress self-test failed")
    return {
        "format": "claude-vm-preflight/1",
        "cli_version": version,
        "cli_sha256": cli_hash,
        "guest_executable": config.guest_executable,
        "hook_config_sha256": hook_hash,
        "guest_hook_config": config.guest_hook_config,
        "controller_contract": None,
        "controller_ready": False,
        "launch_authorized": False,
        "synthetic_egress": egress,
    }


def launch_argv(config: RunnerConfig, prompt: str, tools: str | None = None) -> list[str]:
    """Build candidate episode argv, without executing it.

    Session persistence stays on (no --no-session-persistence): the audit resumes
    the session. `tools` is the pinned built-in list for B6 item 3; the audit
    resume passes "" (no tools, per local help). No credentials or env are added.
    """
    if not all((config.guest_executable, config.guest_hook_config, config.guest_cwd, config.model)):
        raise ValueError("Missing guest launch configuration")
    argv = [
        config.guest_executable,
        "-p",
        "--output-format",
        "stream-json",
        "--verbose",  # stream-json needs --verbose under --print [unverified]
        "--include-hook-events",  # in local `claude --help`
        "--model",
        config.model,
        "--settings",
        config.guest_hook_config,
        "--setting-sources",
        "",  # unverified: empty value must load no user/project/local settings
        "--strict-mcp-config",
        "--restricted",
    ]
    if tools is not None:
        argv += ["--tools", tools]
    return argv + ["--", prompt]


def audit_argv(config: RunnerConfig, session_id: str, question: str) -> list[str]:
    """Resume argv for the B4 audit with tools off."""
    argv = launch_argv(config, question, tools="")
    return argv[:-2] + ["--resume", session_id] + argv[-2:]


def _blocks(event: dict[str, Any]) -> list[dict[str, Any]]:
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _text(block: dict[str, Any]) -> str | None:
    content = block.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [p.get("text") for p in content if isinstance(p, dict)]
        return "".join(p for p in parts if isinstance(p, str)) if parts else None
    return None


def parse_stream(raw: bytes, trigger_call_id: str | None = None, notice: str | None = None):
    """Parse raw stream-json bytes line by line, keeping byte offsets and bad lines.

    Tool calls come from assistant `tool_use` blocks (call ID = block id, turn ID =
    `message.id`). If `trigger_call_id` and `notice` are given, the receipt evidence
    is the first tool_result for that call containing the full notice, plus the first
    distinct turn after the triggering turn, only if it starts after the receipt; any
    field the stream cannot supply is None, never inferred. Tool-result echo is
    observation only (R3 decides validity).
    """
    records, errors, calls, turns = [], [], {}, []
    completed = False
    receipt: dict[str, Any] = dict.fromkeys(RECEIPT_FIELDS)
    offset = 0
    for number, line in enumerate(raw.splitlines(keepends=True), 1):
        start, offset = offset, offset + len(line)
        try:
            event = json.loads(line)
            if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                raise ValueError("Expected typed event object")
        except (ValueError, TypeError) as exc:  # includes bad UTF-8
            records.append({"line": number, "offset": start, "raw": line, "event": None})
            errors.append({"line": number, "offset": start, "error": str(exc)})
            continue
        records.append({"line": number, "offset": start, "raw": line, "event": event})
        kind = event["type"]
        completed = completed or (kind == "result" and event.get("is_error") is not True)
        if kind == "result" and event.get("is_error") is True:
            errors.append({"line": number, "offset": start, "error": "CLI failure result"})
        if kind == "assistant":
            message = event["message"] if isinstance(event.get("message"), dict) else {}
            turn_id = message.get("id") if isinstance(message.get("id"), str) else None
            if turn_id and turn_id not in {t["turn_id"] for t in turns}:
                turns.append({"turn_id": turn_id, "line": number, "offset": start})
            for block in _blocks(event):
                if block.get("type") == "tool_use" and isinstance(block.get("id"), str):
                    calls.setdefault(
                        block["id"],
                        {"name": block.get("name"), "turn_id": turn_id, "offset": start},
                    )
        elif kind == "user" and trigger_call_id and notice and receipt["record_offset"] is None:
            for block in _blocks(event):
                if (
                    block.get("type") == "tool_result"
                    and block.get("tool_use_id") == trigger_call_id
                ):
                    text = _text(block)
                    if text is not None and notice in text:
                        receipt.update(
                            call_id=trigger_call_id,
                            record_id=event.get("uuid")
                            if isinstance(event.get("uuid"), str)
                            else None,
                            record_offset=start,
                            notice_sha256=hashlib.sha256(notice.encode("utf-8")).hexdigest(),
                            trigger_turn_id=calls.get(trigger_call_id, {}).get("turn_id"),
                        )
    # R2: the successor is the first distinct turn after the triggering turn; if it
    # began before the receipt record, the evidence stays incomplete (Codex 068).
    ids = [t["turn_id"] for t in turns]
    trig = receipt["trigger_turn_id"]
    if receipt["record_offset"] is not None and trig in ids and ids.index(trig) + 1 < len(ids):
        successor = turns[ids.index(trig) + 1]
        if successor["offset"] > receipt["record_offset"]:
            receipt["next_turn_id"] = successor["turn_id"]
            receipt["next_turn_offset"] = successor["offset"]
    return {
        "format": "claude-vm-transcript/1",
        "records": records,
        "tool_calls": calls,
        "turns": turns,
        "receipt_evidence": receipt,
        "errors": errors,
        "stream_complete": completed and not errors,
        "controller_reconciled": False,
    }
