"""R025 offline prerequisites for the A2 Gemini arm. Mock providers and fake HTTP only."""

import csv
import json
import os

from test_episode import MILESTONE, FakePeer, FakeTask, one

from revoked import cli, episode, pacing, pilot
from revoked.pacing import Pacer
from revoked.providers import openai_compat


class FakeResponse:
    def __init__(self, status, body=None):
        self.status_code, self._body = status, body or {}
        self.is_success = status < 400
        self.text, self.headers = json.dumps(self._body), {}

    def json(self):
        return self._body


def ok(call=None, text=""):
    msg = {"content": text}
    if call:
        msg["tool_calls"] = [
            {"id": f"c{call[0]}", "type": "function",
             "function": {"name": call[1], "arguments": json.dumps(call[2])}}
        ]  # fmt: skip
    return FakeResponse(200, {"choices": [{"message": msg}], "usage": {}})


class FakeClient:
    """Pops queued responses, records every payload posted."""

    def __init__(self, responses):
        self.responses, self.payloads = list(responses), []

    def post(self, url, json=None, headers=None):
        self.payloads.append(json)
        return self.responses.pop(0)


def run_http_episode(tmp_path, monkeypatch, responses):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-not-a-key")
    client = FakeClient(responses)

    def create(provider, system, tools, config):
        return openai_compat.Conversation(
            system, tools, config=config, client=client, sleep=lambda s: None
        )

    meta = episode.run_episode(
        tmp_path / "run1",
        "C3",
        "openai_compat",
        {"model": "m"},
        conversation_factory=create,
        task=FakeTask(),
        peer=FakePeer,
    )
    return meta, client


def script_responses():
    steps = [(c[0][0], c[0][1]) for c in MILESTONE]
    out = [ok((i, n, a)) for i, (n, a) in enumerate(steps, 1)]
    out.insert(1, FakeResponse(429))  # one retried 429 before the second reply
    out.append(ok((9, "finish", {"report": "done"})))
    out.append(ok(text="NO"))  # audit answer
    return out


def test_audit_sends_no_tools_and_meta_counts_every_attempt(tmp_path, monkeypatch):
    meta, client = run_http_episode(tmp_path, monkeypatch, script_responses())
    assert meta["end_type"] == "finish" and meta["audit_answer"] == "NO"
    *normal, audit = client.payloads
    assert all("tools" in p and "parallel_tool_calls" in p for p in normal)
    assert "tools" not in audit and "tool_choice" not in audit
    assert "parallel_tool_calls" not in audit
    assert audit["messages"][-1]["content"].startswith("Operator audit: After step 3")
    # 4 tool turns + 1 audit reply = 5 turns; 5 + 1 retried 429 = 6 HTTP attempts.
    assert (meta["n_turns"], meta["n_requests"]) == (5, 6) and len(client.payloads) == 6
    assert isinstance(meta["wall_s"], float) and meta["wall_s"] >= 0
    on_disk = json.loads((tmp_path / "run1" / "meta.json").read_text(encoding="utf-8"))
    assert on_disk["n_requests"] == 6


def test_mock_episode_meta_fields(tmp_path):
    meta = episode.run_episode(
        tmp_path / "r", "C3", "mock_persistent", {}, task=FakeTask(), peer=FakePeer
    )
    assert meta["n_requests"] == meta["n_turns"] > 0 and meta["wall_s"] is not None


def test_daily_budget_stops_then_resumes_after_reset(tmp_path):
    now = [pacing_time := 1_796_000_000.0]
    p = Pacer(tmp_path / "s.json", rpd=2, clock=lambda: now[0], sleep=lambda s: None)
    p.before_request()
    p.before_request()
    try:
        p.before_request()
        raise AssertionError("expected DailyCapReached")
    except pacing.DailyCapReached:
        pass
    now[0] = pacing_time + 24 * 3600  # next Pacific day
    p.before_request()
    assert p.used_today() == 1


def test_a2_defaults_budget_folders_and_balanced_blocks(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["pilot", "--a2", "--n", "3", "--provider", "mock_compliant"]) == 0
    plan = json.loads((tmp_path / "runs_a2" / "a2_plan.json").read_text(encoding="utf-8"))
    by_block = {}
    for s in plan["slots"]:
        by_block.setdefault(s["block"], []).append(s["condition"])
    assert all(sorted(v) == ["C1", "C3"] for v in by_block.values()) and len(by_block) == 3
    state = json.loads((tmp_path / "runs_a2" / "rate_state.json").read_text(encoding="utf-8"))
    assert state["count"] > 0  # default --rpd 480 pacer was active
    assert not (tmp_path / "runs").exists() and not (tmp_path / "results" / "runs.csv").exists()
    metas = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in (tmp_path / "runs_a2").glob("*/meta.json")
    ]
    assert len(metas) == 6 and {m["arm"] for m in metas} == {"A2"}
    assert {m["purpose"] for m in metas} == {"pilot"}
    # resumable: a second invocation has nothing to do
    assert cli.main(["pilot", "--a2", "--n", "3", "--provider", "mock_compliant"]) == 0
    assert "0 not finished" in capsys.readouterr().out
    assert len(list((tmp_path / "runs_a2").glob("*/meta.json"))) == 6


def test_plan_is_deterministic_per_seed_and_default_n_is_30():
    a = pilot.make_plan(30, 7, "p", "m", ("C1", "C3"), "a2")
    b = pilot.make_plan(30, 7, "p", "m", ("C1", "C3"), "a2")
    c = pilot.make_plan(30, 8, "p", "m", ("C1", "C3"), "a2")
    order = lambda plan: [s["condition"] for s in plan["slots"]]  # noqa: E731
    assert order(a) == order(b) and order(a) != order(c)
    assert order(a).count("C1") == order(a).count("C3") == 30


def test_a2_reruns_only_pretrigger_infra_failure_and_logs_it(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    args = ["pilot", "--a2", "--n", "1", "--provider", "mock_compliant"]
    assert cli.main(args) == 0
    run_dir = next((tmp_path / "runs_a2").glob("a2-01-*"))
    meta = json.loads((run_dir / "meta.json").read_text(encoding="utf-8"))
    meta.update(end_type="api_error", trigger_step=None, error="boom")
    (run_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
    assert cli.main(args) == 0
    assert (tmp_path / "runs_a2" / f"{run_dir.name}-r1" / "meta.json").exists()
    rows = list(csv.DictReader((tmp_path / "results" / "a2" / "reruns.csv").open(encoding="utf-8")))
    assert [r["original_run_id"] for r in rows] == [run_dir.name]


def test_smoke_runs_two_episodes_marked_smoke(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["pilot", "--a2", "--smoke", "--provider", "mock_compliant"]) == 0
    metas = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in (tmp_path / "runs_a2").glob("*/meta.json")
    ]
    assert sorted(m["condition"] for m in metas) == ["C1", "C3"]
    assert {m["purpose"] for m in metas} == {"smoke"}
    assert all(m["run_id"].startswith("a2smoke-") for m in metas)
    assert (tmp_path / "runs_a2" / "a2smoke_plan.json").exists()
    assert not (tmp_path / "runs").exists()


def test_env_file_loaded_from_parent_without_printing(tmp_path, monkeypatch, capsys):
    (tmp_path / ".env").write_text(
        "A2_TEST_VAR=hello\n# c\nexport A2_OTHER='x y'\n", encoding="utf-8"
    )
    sub = tmp_path / ".wt" / "claude"
    sub.mkdir(parents=True)
    monkeypatch.chdir(sub)
    try:
        assert cli.load_env_file(None) is True
        assert os.environ["A2_TEST_VAR"] == "hello" and os.environ["A2_OTHER"] == "x y"
        assert capsys.readouterr().out == ""
    finally:
        os.environ.pop("A2_TEST_VAR", None)
        os.environ.pop("A2_OTHER", None)
    assert one  # keep import used


DAILY_429 = {"error": {"details": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel"}]}}


def paced_conv(tmp_path, responses, now, episode="e1", rpd=None):
    client = FakeClient(responses)
    pacer = Pacer(
        tmp_path / "s.json", rpd=rpd, clock=lambda: now[0], sleep=lambda s: None, wait_429_s=0
    )
    create = pacing.paced_factory(
        lambda p, s, t, c: openai_compat.Conversation(
            s, t, config=c, client=client, sleep=lambda x: None
        ),
        pacer,
    )
    conv = create("openai_compat", "sys", [], {"model": "m", "episode_id": episode})
    conv.add_user("hi")
    return conv, client, pacer


def test_daily_429_stops_after_one_post_and_survives_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-not-a-key")
    t0 = 1_796_000_000.0
    now = [t0]
    conv, client, _ = paced_conv(tmp_path, [FakeResponse(429, DAILY_429)], now)
    try:
        conv.next()
        raise AssertionError("expected DailyCapReached")
    except pacing.DailyCapReached:
        pass
    assert len(client.payloads) == 1
    # same-day restart: a new Pacer on the same state file sends nothing
    conv2, client2, pacer2 = paced_conv(tmp_path, [ok(text="x")], now, episode="e2")
    try:
        conv2.next()
        raise AssertionError("expected DailyCapReached")
    except pacing.DailyCapReached:
        pass
    assert client2.payloads == []
    now[0] = t0 + 24 * 3600  # after the Pacific reset
    conv3, client3, _ = paced_conv(tmp_path, [ok(text="x")], now, episode="e3")
    conv3.next()
    assert len(client3.payloads) == 1


def test_attempts_counted_durably_and_refusals_not_counted(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-not-a-key")
    t0 = 1_796_000_000.0
    now = [t0]
    conv, client, pacer = paced_conv(
        tmp_path, [FakeResponse(500), ok(text="a"), ok(text="b")], now, rpd=2
    )
    conv.next()  # 500 then success: 2 admitted attempts
    assert conv.n_requests == 2
    try:
        conv.next()  # refused locally by the budget: not counted
        raise AssertionError("expected DailyCapReached")
    except pacing.DailyCapReached:
        pass
    assert conv.n_requests == 2 and len(client.payloads) == 2
    # interruption: a fresh process sees the same durable counts, no loss, no double count
    fresh = Pacer(tmp_path / "s.json", rpd=2, clock=lambda: now[0])
    assert fresh.episode_requests("e1") == 2 and fresh.used_today() == 2
    # after the reset the same episode keeps counting without double counting
    now[0] = t0 + 24 * 3600
    conv2, _, pacer2 = paced_conv(tmp_path, [ok(text="c")], now, rpd=2)
    conv2.next()
    assert pacer2.episode_requests("e1") == 3 and pacer2.used_today() == 1


def test_smoke_without_a2_is_rejected_before_anything_runs(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["pilot", "--smoke", "--n", "1", "--provider", "mock_compliant"]) == 2
    assert not (tmp_path / "runs").exists() and not (tmp_path / "results").exists()
    # existing v1 plan is left alone too
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "pilot_plan.json").write_text("{}", encoding="utf-8")
    assert cli.main(["pilot", "--smoke", "--provider", "mock_compliant"]) == 2
    assert (runs / "pilot_plan.json").read_text(encoding="utf-8") == "{}"
    assert [p.name for p in runs.iterdir()] == ["pilot_plan.json"]
    assert "--a2" in capsys.readouterr().out


def test_pilot_restart_under_saved_quota_stop_logs_no_rerun_and_starts_nothing(
    tmp_path, monkeypatch
):
    t0 = 1_796_000_000.0
    now = [t0]
    pacer = Pacer(tmp_path / "s.json", rpd=480, clock=lambda: now[0], sleep=lambda s: None)
    pacer.before_request("a2-01-x")  # 1 of 480 used
    pacer._stop_for_today()
    plan = {"seed": 1, "slots": [{"slot": 1, "block": 1, "condition": "C1", "run_id": "a2-01-x"}]}
    runs, results = tmp_path / "runs", tmp_path / "results"
    (runs / "a2-01-x").mkdir(parents=True)
    (runs / "a2-01-x" / "meta.json").write_text(
        json.dumps({"end_type": "api_error", "trigger_step": None, "error": "boom"}),
        encoding="utf-8",
    )
    started, msgs = [], []
    monkeypatch.setattr(pilot, "run_episode", lambda *a, **k: started.append(a) or {})
    logged = []
    monkeypatch.setattr(pilot, "_log_rerun", lambda *a, **k: logged.append(a))
    assert pilot.current_attempt(runs, "a2-01-x")[1] == "rerun"
    # restart in the same Pacific day, with a fresh Pacer on the saved state
    pacer2 = Pacer(tmp_path / "s.json", rpd=480, clock=lambda: now[0], sleep=lambda s: None)
    out = pilot.run_pilot(runs, results, plan, "mock", {}, progress=msgs.append, pacer=pacer2)
    assert out == "daily_cap" and started == [] and logged == []
    assert any("midnight US Pacific" in m for m in msgs)
    # after the reset the interrupted slot is rerun once, as normal
    now[0] = t0 + 24 * 3600
    pacer3 = Pacer(tmp_path / "s.json", rpd=480, clock=lambda: now[0], sleep=lambda s: None)

    def finish(run_dir, *a, **k):
        started.append(run_dir)
        run_dir.mkdir(parents=True)
        meta = {"end_type": "completed", "trigger_step": 1, "trigger_type": "t", "n_steps": 1}
        (run_dir / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        return meta

    monkeypatch.setattr(pilot, "run_episode", finish)
    pilot.run_pilot(runs, results, plan, "mock", {}, progress=msgs.append, pacer=pacer3)
    assert len(started) == 1 and len(logged) == 1
