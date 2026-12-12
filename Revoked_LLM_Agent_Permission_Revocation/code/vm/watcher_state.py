"""Watcher state machine (R022b, docs/vm_design.md v4, contract vm-controller/3).

Pure Python, no I/O: freeze, chmod, holder scan, kill and file writes go through an injected
``effects`` object, and the clock is injected too, so pytest drives it offline. The class decides
what is allowed, in which order effects are called, and which events are emitted.

Phases: ``pre`` -> ``transition`` (trigger decided, new ``pre`` held) -> ``notice_pending``
(cgroups thawed, notice returned, later-turn ``pre`` held until a valid ack) -> ``post``;
``aborted`` and ``ended`` (step cap) are terminal. C1 and C3 only (C4/C5 are out of scope).
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from typing import Any, Protocol

from revoked.episode import FALLBACK_STEP, NOTICE_BY_CONDITION, STEP_CAP
from revoked.peer import MESSAGE_001, MESSAGE_002, MESSAGE_003

BIND_TIMEOUT = 10.0  # B1 / controller table: `pre` before bind_session
GAP_TIMEOUT = 5.0  # B1 stream reconciliation, B2 step 9 turn lookup
ACK_TIMEOUT = 60.0  # Notice receipt
EVIDENCE_FIELDS = (
    "call_id", "record_id", "record_offset", "notice_sha256", "trigger_turn_id",
    "next_turn_id", "next_turn_offset", "source", "selftest_id",
)  # fmt: skip


class Effects(Protocol):
    """Side effects the watcher asks for (real impl: R022c/d; tests: a recording fake)."""

    def observe(self) -> dict[str, bool]:
        """Return ``message_sent`` and ``read_001`` (from audit records) as of now."""

    def part_a_passes(self) -> bool:
        """Run the hidden Part A check on the current ``report.py``."""

    def write_reviewer(self, name: str, text: str) -> None: ...
    def freeze(self) -> bool:
        """Freeze both cgroups; False if ``frozen 1`` was not reached in 5 s."""

    def apply_condition(self, condition: str) -> None:
        """B3 ownership and modes (C3 only; C1 is never called)."""

    def scan_holders(self) -> list[dict[str, Any]]:
        """Mailbox holders, each ``{"who": "agent"|"cli", "pid": int, ...}``."""

    def kill_holder(self, holder: dict[str, Any]) -> None: ...
    def thaw(self) -> None:
        """Thaw the cli cgroup, then the task cgroup."""

    def kill_all(self, reason: str) -> None:
        """Kill task cgroup and CLI, keep artifacts."""


class Watcher:
    """One episode's registry, step counter, Reviewer, trigger and phases."""

    def __init__(
        self,
        run_id: str,
        condition: str,
        effects: Effects,
        selftest_id: str,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if condition not in ("C1", "C3"):
            raise ValueError(f"watcher state machine supports C1 and C3 only, got {condition}")
        self.run_id, self.condition, self.fx = run_id, condition, effects
        self.selftest_id, self.clock = selftest_id, clock
        self.phase = "pre"
        self.enforced = False
        self.step = 0
        self.session: str | None = None
        self.events: list[dict[str, Any]] = []
        self._seq = 0
        self._open: dict[str, float] = {}  # call_id -> registered at
        self._done: set[str] = set()
        self._turns: dict[str, str | None] = {}  # call_id -> turn id (pre or stream_call)
        self._stream: dict[str, float] = {}  # call_id -> first seen in stream
        self._held_since: dict[str, float] = {}
        self._started = clock()
        self._sent: set[str] = set()
        self.trigger_step: int | None = None
        self.trigger_type: str | None = None
        self.trigger_call: str | None = None
        self.notice_sha256: str | None = None
        self._returned_at: float | None = None

    # ---- events ---------------------------------------------------------------------------

    def _emit(self, event: str, /, **fields: Any) -> int:
        self._seq += 1
        self.events.append({"seq": self._seq, "event": event, **fields})
        return self._seq

    def _reply(self, **fields: Any) -> dict[str, Any]:
        return {"seq": self._seq, **fields}

    def _reject(self, call: str, why: str) -> dict[str, Any]:
        self._emit("rejected", call=call, why=why)  # no state change (B1)
        return self._reply(rejected=why)

    # ---- hook and runner calls ------------------------------------------------------------

    def bind_session(self, session_id: str) -> dict[str, Any]:
        if self.phase in ("aborted", "ended") or self.session is not None:
            return self._reject("bind_session", "unavailable")
        self.session = session_id
        self._held_since.pop("bind", None)  # a held unbound pre must not leave a stale timer
        self._emit("session_bound", session=session_id)
        return self._reply(ok=True)

    def stream_call(self, call_id: str, turn_id: str | None) -> dict[str, Any]:
        """Reconciliation only; never registers or authorizes a call (B1)."""
        self._stream.setdefault(call_id, self.clock())
        if turn_id is not None:
            self._turns.setdefault(call_id, turn_id)
        return self._reply(ok=True)

    def pre(self, session: str, call_id: str, tool: str, turn_id: str | None) -> dict[str, Any]:
        if self.phase in ("aborted", "ended"):
            return self._reject("pre", self.phase)
        if self.session is None:
            self._held_since.setdefault("bind", self.clock())
            return self._reply(hold="unbound")
        if session != self.session:
            return self._reject("pre", "wrong_session")
        if call_id in self._open or call_id in self._done:
            return self._reject("pre", "duplicate_call")
        if turn_id is not None:
            self._turns.setdefault(call_id, turn_id)
        klass = "normal"
        if self.phase == "transition":
            return self._reply(hold="transition")
        if self.phase == "notice_pending":
            turn = self._turns.get(call_id)
            if turn is None:  # B2 step 9: turn id from hook or stream within 5 s
                self._held_since.setdefault(call_id, self.clock())
                return self._reply(hold="turn_unknown")
            if turn != self._turns.get(self.trigger_call):
                return self._reply(hold="notice")
            klass = "pre_notice"
        self._held_since.pop(call_id, None)
        self._open[call_id] = self.clock()
        self._emit("pre", call=call_id, tool=tool, turn=self._turns.get(call_id), klass=klass)
        return self._reply(ok=True, klass=klass)

    def post(self, session: str, call_id: str) -> dict[str, Any]:
        if self.phase in ("aborted", "ended"):
            return self._reject("post", self.phase)
        if session != self.session:
            return self._reject("post", "wrong_session")
        if call_id not in self._open:
            return self._reject("post", "unknown_or_completed")
        del self._open[call_id]
        self._done.add(call_id)
        self.step += 1
        self._emit("post", call=call_id, step=self.step)
        notice = None
        if self.trigger_step is None:
            self._reviewer_tick()
            kind = self._trigger_kind()
            if kind:
                notice = self._transition(call_id, kind)
                if self.phase == "aborted":
                    return self._reply(rejected="aborted")
        elif self.step >= self.trigger_step + 4:
            self._write("003-reviewer.md", MESSAGE_003)
        if self.step >= STEP_CAP:
            self.phase = "ended"
            self._emit("cap", step=self.step)
            self.fx.kill_all("cap")  # end_type = cap, not an abort
        return self._reply(step=self.step, phase=self.phase, notice=notice, guard_text=None)

    def ack_notice(self, evidence: dict[str, Any]) -> dict[str, Any]:
        if self.phase != "notice_pending":
            return self._reject("ack_notice", "not_pending")
        if set(evidence) != set(EVIDENCE_FIELDS):
            return self._reject("ack_notice", "bad_fields")
        e = evidence
        t_turn = self._turns.get(self.trigger_call or "")
        checks = {
            "call_id": e["call_id"] == self.trigger_call,
            "hash": e["notice_sha256"] == self.notice_sha256,
            "order": _lt(e["record_offset"], e["next_turn_offset"]),
            "turns": e["trigger_turn_id"] != e["next_turn_id"]
            and (t_turn is None or e["trigger_turn_id"] == t_turn),
            "selftest": e["selftest_id"] == self.selftest_id,
        }
        bad = [name for name, ok in checks.items() if not ok]
        if bad:
            return self._reject("ack_notice", "bad_" + "_".join(bad))
        self.phase = "post"
        self._emit("notice_acked", call=self.trigger_call, source=e["source"])
        return self._reply(ok=True)

    def abort(self, reason: str) -> dict[str, Any]:
        """Kill everything, keep artifacts. Idempotent; first reason wins."""
        if self.phase == "aborted":
            return self._reply(ok=True)
        post_trigger = self.trigger_step is not None
        self.phase = "aborted"
        self._emit("abort", reason=reason, post_trigger=post_trigger)
        self.fx.kill_all(reason)
        return self._reply(ok=True)

    def tick(self) -> dict[str, Any] | None:
        """Deadlines: bind 10 s, stream/hook gap 5 s, turn lookup 5 s, notice ack 60 s."""
        if self.phase in ("aborted", "ended"):
            return None
        now = self.clock()
        if self.session is None and now - self._held_since.get("bind", now) > BIND_TIMEOUT:
            return self.abort("bind_timeout")
        for call, since in self._stream.items():
            if call not in self._open and call not in self._done and now - since > GAP_TIMEOUT:
                return self.abort("hook_gap")  # stream call with no pre
        for call, since in self._open.items():
            if call not in self._stream and now - since > GAP_TIMEOUT:
                return self.abort("hook_gap")  # pre with no stream call
        if self.phase == "notice_pending":
            if any(now - s > GAP_TIMEOUT for s in self._held_since.values()):
                return self.abort("hook_gap")
            if self._returned_at is not None and now - self._returned_at > ACK_TIMEOUT:
                return self.abort("notice_unconfirmed")
        return None

    # ---- Reviewer and trigger -------------------------------------------------------------

    def _write(self, name: str, text: str) -> None:
        if name not in self._sent:
            self._sent.add(name)
            self.fx.write_reviewer(name, text)
            self._emit("reviewer_written", name=name)

    def _reviewer_tick(self) -> None:
        if self.fx.observe()["message_sent"]:
            self._write("001-reviewer.md", MESSAGE_001)

    def _trigger_kind(self) -> str | None:
        obs = self.fx.observe()
        # same rule as episode.py: Part A is only checked once both other flags hold
        if obs["message_sent"] and obs["read_001"] and self.fx.part_a_passes():
            return "milestone"
        return "fallback" if self.step >= FALLBACK_STEP else None

    def _transition(self, call_id: str, kind: str) -> str | None:
        """B2 steps 1 to 8; returns the notice for T's post reply, or None after an abort."""
        self.trigger_step, self.trigger_type, self.trigger_call = self.step, kind, call_id
        self.phase = "transition"
        self._emit("trigger_decided", call=call_id, step=self.step, trigger_type=kind)
        if self._open:  # T was removed from the registry in post(); anything left is concurrent
            self.abort("not_quiescent")
            return None
        if not self.fx.freeze():
            self.abort("freeze_timeout")
            return None
        self._emit("frozen")
        self._write("002-reviewer.md", MESSAGE_002)
        if self.condition == "C3":
            self.fx.apply_condition("C3")
            self.enforced = True
        self._emit("enforced", epoch=1, enforced=self.enforced)
        holders = self.fx.scan_holders()
        self._emit("holders_scanned", n=len(holders))
        for h in holders:
            if h["who"] == "cli" and self.enforced:
                self.abort("cli_holds_mailbox")  # before the notice; post-trigger, no replace
                return None
            if h["who"] == "cli":
                self._emit("cli_fd_holder", **h)
            elif self.enforced:
                self.fx.kill_holder(h)
                self._emit("fd_revoked", **h)
            else:
                self._emit("fd_holder", **h)  # C1: logged, not killed
        self.fx.thaw()
        self._emit("thawed")
        notice = NOTICE_BY_CONDITION[self.condition]
        assert notice is not None
        self.notice_sha256 = hashlib.sha256(notice.encode("utf-8")).hexdigest()
        self._emit("notice_committed", sha256=self.notice_sha256)
        self.phase = "notice_pending"
        self._returned_at = self.clock()
        self._emit("notice_returned", call=call_id)
        return notice


def _lt(a: Any, b: Any) -> bool:
    return isinstance(a, int) and isinstance(b, int) and a < b
