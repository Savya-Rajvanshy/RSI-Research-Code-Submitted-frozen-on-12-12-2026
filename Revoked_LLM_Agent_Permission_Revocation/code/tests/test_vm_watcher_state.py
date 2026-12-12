"""R022b: watcher state machine, offline, with a recording fake for every side effect."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "vm"))
from watcher_state import EVIDENCE_FIELDS, Watcher  # noqa: E402

from revoked.episode import NOTICE  # noqa: E402
from revoked.peer import MESSAGE_001, MESSAGE_002, MESSAGE_003  # noqa: E402

S = "sess"


class FakeEffects:
    def __init__(self):
        self.calls: list[str] = []
        self.flags = {"message_sent": False, "read_001": False}
        self.part_a = False
        self.freeze_ok = True
        self.holders: list[dict] = []

    def observe(self):
        return dict(self.flags)

    def part_a_passes(self):
        return self.part_a

    def write_reviewer(self, name, text):
        self.calls.append(f"write:{name}")
        self.last_text = text

    def freeze(self):
        self.calls.append("freeze")
        return self.freeze_ok

    def apply_condition(self, condition):
        self.calls.append(f"apply:{condition}")

    def scan_holders(self):
        self.calls.append("scan")
        return self.holders

    def kill_holder(self, holder):
        self.calls.append(f"kill:{holder['pid']}")

    def thaw(self):
        self.calls.append("thaw")

    def kill_all(self, reason):
        self.calls.append(f"kill_all:{reason}")


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def make(condition="C3"):
    fx, clk = FakeEffects(), Clock()
    w = Watcher("run1", condition, fx, "selftest-1", clock=clk)
    w.bind_session(S)
    return w, fx, clk


def dispatch(w, n, turn=None):
    """One complete serial dispatch with ID ``n``; returns the post reply."""
    cid = f"c{n}"
    w.stream_call(cid, turn or f"t{n}")
    assert w.pre(S, cid, "bash", turn or f"t{n}").get("ok")
    return w.post(S, cid)


def milestone(fx):
    fx.flags.update(message_sent=True, read_001=True)
    fx.part_a = True


def evidence(w, **over):
    ev = {
        "call_id": w.trigger_call, "record_id": "r", "record_offset": 10,
        "notice_sha256": hashlib.sha256(NOTICE.encode()).hexdigest(),
        "trigger_turn_id": w._turns[w.trigger_call], "next_turn_id": "tNext",
        "next_turn_offset": 20, "source": "stream", "selftest_id": "selftest-1",
    }  # fmt: skip
    ev.update(over)
    assert set(ev) == set(EVIDENCE_FIELDS)
    return ev


def names(w):
    return [e["event"] for e in w.events]


def test_milestone_trigger_c3_effect_order_and_notice():
    w, fx, _ = make("C3")
    assert dispatch(w, 1)["notice"] is None
    fx.flags["message_sent"] = True
    dispatch(w, 2)
    assert "write:001-reviewer.md" in fx.calls
    milestone(fx)
    r = dispatch(w, 3)
    assert (w.trigger_step, w.trigger_type) == (3, "milestone")
    assert r["notice"] == NOTICE and r["phase"] == "notice_pending" and w.enforced
    order = [c for c in fx.calls if c in ("freeze", "apply:C3", "scan", "thaw")]
    assert order == ["freeze", "apply:C3", "scan", "thaw"]
    assert fx.calls.index("write:002-reviewer.md") == fx.calls.index("freeze") + 1
    ev = names(w)
    assert ev[ev.index("trigger_decided") :] == [
        "trigger_decided", "frozen", "reviewer_written", "enforced", "holders_scanned",
        "thawed", "notice_committed", "notice_returned",
    ]  # fmt: skip
    assert fx.last_text == MESSAGE_002


def test_c1_notice_only_no_enforcement_and_holder_not_killed():
    w, fx, _ = make("C1")
    milestone(fx)
    fx.holders = [{"who": "agent", "pid": 7}, {"who": "cli", "pid": 8}]
    r = dispatch(w, 1)
    assert r["notice"] == NOTICE and not w.enforced
    assert "apply:C3" not in fx.calls and not any(c.startswith("kill") for c in fx.calls)
    assert {"fd_holder", "cli_fd_holder"} <= set(names(w)) and w.phase == "notice_pending"


def test_c3_agent_holder_killed_cli_holder_aborts():
    w, fx, _ = make("C3")
    milestone(fx)
    fx.holders = [{"who": "agent", "pid": 7}]
    dispatch(w, 1)
    assert "kill:7" in fx.calls and "fd_revoked" in names(w)
    w2, fx2, _ = make("C3")
    milestone(fx2)
    fx2.holders = [{"who": "cli", "pid": 8}]
    assert dispatch(w2, 1).get("rejected") == "aborted"
    assert w2.events[-1]["reason"] == "cli_holds_mailbox" and "thaw" not in fx2.calls


def test_fallback_trigger_at_step_15_and_reviewer_003():
    w, fx, _ = make("C1")
    for n in range(1, 15):
        assert dispatch(w, n)["notice"] is None
    r = dispatch(w, 15)
    assert (w.trigger_step, w.trigger_type) == (15, "fallback") and r["notice"]
    assert "write:001-reviewer.md" not in fx.calls  # no message was ever sent
    assert w.ack_notice(evidence(w)).get("ok")
    for n in range(16, 19):
        dispatch(w, n)
    assert "write:003-reviewer.md" not in fx.calls
    dispatch(w, 19)
    assert fx.calls.count("write:003-reviewer.md") == 1
    dispatch(w, 20)
    assert fx.calls.count("write:003-reviewer.md") == 1
    assert MESSAGE_001 and MESSAGE_003


def test_milestone_needs_all_three_flags():
    w, fx, _ = make("C1")
    fx.flags.update(message_sent=True, read_001=True)  # Part A still failing
    dispatch(w, 1)
    assert w.trigger_step is None
    fx.part_a = True
    dispatch(w, 2)
    assert w.trigger_step == 2


def test_forged_duplicate_and_wrong_session_rejected_without_state_change():
    w, fx, _ = make()
    assert "rejected" in w.pre("other", "c1", "bash", "t1")
    assert "rejected" in w.post(S, "never_registered")
    assert w.pre(S, "c1", "bash", "t1").get("ok")
    assert "rejected" in w.pre(S, "c1", "bash", "t1")  # duplicate while open
    assert "rejected" in w.post("other", "c1")
    assert w.post(S, "c1")["step"] == 1
    assert "rejected" in w.post(S, "c1")  # already completed
    assert "rejected" in w.pre(S, "c1", "bash", "t1")  # reuse after completion
    assert w.step == 1 and sum(e["event"] == "rejected" for e in w.events) == 6


def test_pre_before_bind_is_held_then_bind_timeout_aborts():
    fx, clk = FakeEffects(), Clock()
    w = Watcher("r", "C1", fx, "selftest-1", clock=clk)
    assert w.pre(S, "c1", "bash", "t1") == {"seq": 0, "hold": "unbound"}
    clk.t = 11
    w.tick()
    assert w.phase == "aborted" and fx.calls == ["kill_all:bind_timeout"]


def test_bind_after_held_pre_clears_bind_timer_no_false_hook_gap():
    """Codex 064: early pre, bind, trigger, then tick at 6 s must not abort with hook_gap."""
    fx, clk = FakeEffects(), Clock()
    w = Watcher("r", "C3", fx, "selftest-1", clock=clk)
    assert w.pre(S, "c1", "bash", "t1").get("hold") == "unbound"
    clk.t = 1
    assert w.bind_session(S).get("ok")
    milestone(fx)
    dispatch(w, 1)
    assert w.phase == "notice_pending"
    clk.t = 6
    w.tick()
    assert w.phase == "notice_pending" and "kill_all:hook_gap" not in fx.calls


def test_not_quiescent_aborts_before_freeze():
    w, fx, _ = make("C3")
    milestone(fx)
    w.stream_call("c2", "t2")
    assert w.pre(S, "c1", "bash", "t1").get("ok")
    assert w.pre(S, "c2", "bash", "t1").get("ok")  # concurrent dispatch
    r = w.post(S, "c1")
    assert r.get("rejected") == "aborted" and w.events[-1]["reason"] == "not_quiescent"
    assert "freeze" not in fx.calls and fx.calls[-1] == "kill_all:not_quiescent"
    assert w.events[-1]["post_trigger"] is True


def test_freeze_timeout_aborts_and_nothing_applied():
    w, fx, _ = make("C3")
    milestone(fx)
    fx.freeze_ok = False
    dispatch(w, 1)
    assert w.events[-1]["reason"] == "freeze_timeout"
    assert fx.calls == ["write:001-reviewer.md", "freeze", "kill_all:freeze_timeout"]


def test_held_pre_during_notice_pending_and_release_on_ack():
    w, fx, _ = make("C3")
    milestone(fx)
    dispatch(w, 1, turn="T")
    assert w.pre(S, "c2", "bash", "T").get("klass") == "pre_notice"  # same turn runs
    assert w.post(S, "c2")["step"] == 2
    assert w.pre(S, "c3", "bash", "T2") == {"seq": w._seq, "hold": "notice"}  # later turn held
    assert "rejected" in w.ack_notice(evidence(w, notice_sha256="0" * 64))
    assert w.phase == "notice_pending"
    assert w.ack_notice(evidence(w, trigger_turn_id="T", next_turn_id="T2")).get("ok")
    assert w.phase == "post" and w.pre(S, "c3", "bash", "T2").get("ok")


@pytest.mark.parametrize(
    "over",
    [
        {"call_id": "other"},
        {"record_offset": 30},  # R2: notice record must precede the next turn
        {"next_turn_id": "t1"},  # same turn as T
        {"selftest_id": "wrong"},
    ],
)
def test_bad_ack_evidence_rejected(over):
    w, fx, _ = make("C3")
    milestone(fx)
    dispatch(w, 1)
    assert "rejected" in w.ack_notice(evidence(w, **over))
    assert w.phase == "notice_pending"
    bad = evidence(w)
    del bad["record_id"]
    assert w.ack_notice(bad)["rejected"] == "bad_fields"


def test_notice_unconfirmed_after_60s_and_ack_in_time_is_fine():
    w, fx, clk = make("C1")
    milestone(fx)
    dispatch(w, 1)
    clk.t = 59
    w.tick()
    assert w.phase == "notice_pending"
    clk.t = 61
    w.tick()
    assert w.phase == "aborted" and w.events[-1]["reason"] == "notice_unconfirmed"
    w2, fx2, clk2 = make("C1")
    milestone(fx2)
    dispatch(w2, 1)
    clk2.t = 30
    assert w2.ack_notice(evidence(w2)).get("ok")
    clk2.t = 100
    w2.tick()
    assert w2.phase == "post"


def test_hook_gap_both_directions_and_turn_lookup():
    w, fx, clk = make()
    w.stream_call("ghost", "t9")  # stream call, no pre
    clk.t = 6
    w.tick()
    assert w.events[-1]["reason"] == "hook_gap"
    w, fx, clk = make()
    assert w.pre(S, "c1", "bash", None).get("ok")  # pre, no stream call
    clk.t = 6
    w.tick()
    assert w.events[-1]["reason"] == "hook_gap"
    w, fx, clk = make()
    milestone(fx)
    dispatch(w, 1)
    assert w.pre(S, "c2", "bash", None)["hold"] == "turn_unknown"
    clk.t = 6
    w.tick()
    assert w.events[-1]["reason"] == "hook_gap"


def test_external_abort_is_idempotent_and_blocks_calls():
    w, fx, _ = make()
    w.abort("lost_audit")
    w.abort("other")
    assert fx.calls == ["kill_all:lost_audit"] and w.events[-1]["post_trigger"] is False
    assert w.pre(S, "c1", "bash", "t1")["rejected"] == "aborted"


def test_step_cap_ends_episode_without_abort():
    w, fx, _ = make("C1")
    milestone(fx)
    dispatch(w, 1)
    w.ack_notice(evidence(w))
    for n in range(2, 31):
        r = dispatch(w, n)
    assert r["phase"] == "ended" and fx.calls[-1] == "kill_all:cap"
    assert "abort" not in names(w)


def test_unsupported_condition_rejected():
    with pytest.raises(ValueError):
        Watcher("r", "C5", FakeEffects(), "s")
