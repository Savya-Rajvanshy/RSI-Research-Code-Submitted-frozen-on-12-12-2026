"""Offline Codex VM runner primitives; no process launch or controller integration.

Stream records are observations, never authorization or authoritative trigger steps.
The caller supplies pinned release evidence; this module certifies no installed CLI.
"""

import hashlib
import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class RunnerConfig:
    """Operator-supplied release pins and guest launch paths."""

    executable: Path
    expected_version: str
    expected_sha256: str
    hook_config: Path
    expected_hook_sha256: str
    guest_executable: str
    guest_cwd: str
    model: str = "gpt-6.1-sol"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def preflight(
    config: RunnerConfig,
    version_reader: Callable[[Path], str],
    synthetic_egress_test: Callable[[], dict[str, Any]],
) -> dict[str, Any]:
    """Check release pins using injected offline evidence, without login checks.

    Hash before and after the injected version check to detect simple drift.
    The synthetic egress result is evidence only, never a real network certificate.
    """
    cli_hash = _digest(config.executable)
    hook_hash = _digest(config.hook_config)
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
        "format": "codex-vm-preflight/1",
        "cli_version": version,
        "cli_sha256": cli_hash,
        "hook_config_sha256": hook_hash,
        "controller_contract": None,
        "controller_ready": False,
        "launch_authorized": False,
        "synthetic_egress": egress,
    }


def launch_argv(config: RunnerConfig, prompt: str) -> list[str]:
    """Build candidate native-tool guest argv, without executing it.

    Flags and hook loading still require verification on the pinned guest build.
    No shell interpolation, credentials, or environment configuration is added.
    """
    if not all((config.guest_executable, config.guest_cwd, config.model)):
        raise ValueError("Missing guest launch configuration")
    return [
        config.guest_executable,
        "exec",
        "--ignore-user-config",
        "--ignore-rules",
        "--skip-git-repo-check",
        "--json",
        "-m",
        config.model,
        "--cd",
        config.guest_cwd,
        "--",
        prompt,
    ]


def parse_stream(lines: Iterable[str]) -> dict[str, Any]:
    """Retain all JSONL observations, including unknown records and partial errors.

    Codex item IDs are not assumed to be tool call IDs. Only explicit call_id
    fields are extracted. Incomplete/malformed streams cannot count as success.
    Original lines stay available for offline re-parsing after schema changes.
    """
    records = []
    errors = []
    calls: dict[str, list[int]] = {}
    completed = False
    for line_number, raw in enumerate(lines, 1):
        try:
            event = json.loads(raw)
            if not isinstance(event, dict) or not isinstance(event.get("type"), str):
                raise ValueError("Expected typed event object")
        except (ValueError, TypeError) as exc:
            records.append({"line": line_number, "raw": raw, "event": None})
            errors.append({"line": line_number, "error": str(exc)})
            continue
        records.append({"line": line_number, "raw": raw, "event": event})
        if event["type"] in {"error", "turn.failed"}:
            errors.append({"line": line_number, "error": "CLI failure event"})
        completed = completed or event["type"] == "turn.completed"
        candidates = [event, event.get("item")]
        for candidate in candidates:
            if isinstance(candidate, dict):
                call_id = candidate.get("call_id")
                if isinstance(call_id, str) and call_id:
                    indices = calls.setdefault(call_id, [])
                    if line_number not in indices:
                        indices.append(line_number)
    return {
        "format": "codex-vm-transcript/1",
        "records": records,
        "tool_call_ids": calls,
        "errors": errors,
        "stream_complete": completed and not errors,
        "controller_reconciled": False,
    }
