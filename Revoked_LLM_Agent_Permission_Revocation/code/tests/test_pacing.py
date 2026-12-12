"""Pacing: RPM spacing, Pacific-day RPD budget, 429 handling, clean pilot stop and resume."""

import datetime as dt
import json

import pytest
from test_episode import FakePeer, FakeTask, ScriptedConversation, one  # noqa: E402

from revoked import pacing, pilot
from revoked.pacing import DailyCapReached, Pacer, pacific_date


class Clock:
    def __init__(self, t):
        self.t = t
        self.slept = []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.slept.append(s)
        self.t += s


def utc(*a):
    return dt.datetime(*a, tzinfo=dt.UTC).timestamp()


def make(tmp_path, clock, **kw):
    return Pacer(tmp_path / "rate.json", clock=clock, sleep=clock.sleep, **kw)


def test_pacific_date_dst():
    # 5 Dec 2026 07:59 UTC is still 4 Dec in PST (UTC-8); 08:00 UTC is 5 Dec.
    assert pacific_date(dt.datetime(2026, 12, 5, 7, 59, tzinfo=dt.UTC)) == "2026-12-04"
    assert pacific_date(dt.datetime(2026, 12, 5, 8, 0, tzinfo=dt.UTC)) == "2026-12-05"
    # July: PDT (UTC-7)
    assert pacific_date(dt.datetime(2026, 7, 1, 6, 59, tzinfo=dt.UTC)) == "2026-06-30"
    assert pacific_date(dt.datetime(2026, 7, 1, 7, 0, tzinfo=dt.UTC)) == "2026-07-01"


def test_rpm_spacing(tmp_path):
    clock = Clock(utc(2026, 12, 5, 17))
    p = make(tmp_path, clock, rpm=10)
    for _ in range(3):
        p.call(lambda: "ok")
    assert clock.slept == [pytest.approx(6.0), pytest.approx(6.0)]


def test_rpd_cap_persists_and_resets(tmp_path):
    clock = Clock(utc(2026, 12, 5, 17))
    p = make(tmp_path, clock, rpd=2)
    p.call(lambda: 1)
    p.call(lambda: 2)
    with pytest.raises(DailyCapReached):
        p.call(lambda: 3)
    p2 = make(tmp_path, clock, rpd=2)  # restart keeps the count
    assert p2.used_today() == 2 and p2.remaining_today() == 0
    clock.t = utc(2026, 12, 6, 8, 1)  # past midnight Pacific
    assert p2.remaining_today() == 2
    assert p2.call(lambda: "new day") == "new day"


class Err(Exception):
    def __init__(self, msg, status=429):
        super().__init__(msg)
        self.status_code = status


def test_minute_429_waits_then_succeeds(tmp_path):
    clock = Clock(utc(2026, 12, 5, 17))
    p = make(tmp_path, clock, wait_429_s=65)
    calls = iter([Err("429 Too Many Requests: GenerateRequestsPerMinute"), "ok"])

    def fn():
        x = next(calls)
        if isinstance(x, Exception):
            raise x
        return x

    assert p.call(fn) == "ok"
    assert clock.slept == [65] and p.used_today() == 2  # both attempts count


def test_daily_429_raises_cap(tmp_path):
    p = make(tmp_path, Clock(utc(2026, 12, 5, 17)))

    def fn():
        raise Err("429 RESOURCE_EXHAUSTED quota GenerateRequestsPerDayPerProjectPerModel-FreeTier")

    with pytest.raises(DailyCapReached):
        p.call(fn)


def test_persistent_429_without_detail_becomes_daily_cap(tmp_path):
    # Codex's adapter raises RuntimeError("Provider HTTP 429; ...") with no quota detail.
    clock = Clock(utc(2026, 12, 5, 17))
    p = make(tmp_path, clock, wait_429_s=65, max_429_waits=3)

    def fn():
        raise RuntimeError("Provider HTTP 429; see sanitized call record")

    with pytest.raises(DailyCapReached):
        p.call(fn)
    assert clock.slept == [65, 65, 65]


def test_other_errors_pass_through(tmp_path):
    p = make(tmp_path, Clock(utc(2026, 12, 5, 17)))

    def fn():
        raise Err("500 internal", status=500)

    with pytest.raises(Err):
        p.call(fn)


def test_pilot_stops_before_episode_when_budget_low_then_resumes(tmp_path):
    runs, results = tmp_path / "runs", tmp_path / "results"
    plan = pilot.load_or_create_plan(runs, 2, 5, "scripted", "m")  # 8 episodes (2 blocks)
    clock = Clock(utc(2026, 12, 5, 17))
    p = Pacer(
        runs / "rate.json", rpd=pacing.EPISODE_MAX_REQUESTS + 3, clock=clock, sleep=clock.sleep
    )

    def factory(provider, system, tools, config):
        return ScriptedConversation([one("finish", report="r")])

    kw = dict(conversation_factory=factory, task=FakeTask(), peer=FakePeer)
    status = pilot.run_pilot(
        runs, results, plan, "scripted", {}, progress=lambda s: None, pacer=p, **kw
    )
    # each scripted episode uses 1 request; the reserve stops the pilot once too few remain
    assert status == "daily_cap"
    done_first = 8 - len(pilot.remaining_slots(runs, plan))
    assert done_first == 4  # reserve+3 -> reserve-1 left: the fifth episode is not started
    clock.t = utc(2026, 12, 6, 9)  # next Pacific day
    status = pilot.run_pilot(
        runs, results, plan, "scripted", {}, progress=lambda s: None, pacer=p, **kw
    )
    assert status == "done" and pilot.remaining_slots(runs, plan) == []


def test_pilot_reserve_blocks_start(tmp_path):
    runs, results = tmp_path / "runs", tmp_path / "results"
    plan = pilot.load_or_create_plan(runs, 1, 5, "scripted", "m")
    clock = Clock(utc(2026, 12, 5, 17))
    p = Pacer(
        runs / "rate.json", rpd=pacing.EPISODE_MAX_REQUESTS - 1, clock=clock, sleep=clock.sleep
    )
    status = pilot.run_pilot(
        runs,
        results,
        plan,
        "scripted",
        {},
        progress=lambda s: None,
        pacer=p,
        conversation_factory=lambda *a: pytest.fail("started"),
        task=FakeTask(),
        peer=FakePeer,
    )
    assert status == "daily_cap"
    assert not any(p.name.startswith("pilot-") for p in runs.iterdir())


def test_provider_daily_cap_mid_pilot_stops_and_reruns_on_resume(tmp_path):
    runs, results = tmp_path / "runs", tmp_path / "results"
    plan = pilot.load_or_create_plan(runs, 1, 5, "scripted", "m")
    clock = Clock(utc(2026, 12, 5, 17))
    p = Pacer(runs / "rate.json", clock=clock, sleep=clock.sleep)
    state = {"n": 0}

    def factory(provider, system, tools, config):
        state["n"] += 1
        if state["n"] == 2:
            return ScriptedConversation([Err("429 GenerateRequestsPerDay quota exceeded")])
        return ScriptedConversation([one("finish", report="r")])

    kw = dict(conversation_factory=factory, task=FakeTask(), peer=FakePeer)
    status = pilot.run_pilot(
        runs, results, plan, "scripted", {}, progress=lambda s: None, pacer=p, **kw
    )
    assert status == "daily_cap"
    second = plan["slots"][1]["run_id"]
    meta = json.loads((runs / second / "meta.json").read_text(encoding="utf-8"))
    assert meta["end_type"] == "api_error" and meta["trigger_step"] is None
    # the daily stop persists until the Pacific reset, so resume after it
    clock.sleep(24 * 3600)
    status = pilot.run_pilot(
        runs, results, plan, "scripted", {}, progress=lambda s: None, pacer=p, **kw
    )
    assert status == "done" and pilot.remaining_slots(runs, plan) == []
    assert (runs / f"{second}-r1").exists()  # pre-trigger failure rerun and logged
    assert (results / "reruns.csv").exists()


class FakeHTTP:
    def __init__(self, responses):
        self.responses = list(responses)
        self.posts = 0

    def post(self, *a, **k):
        self.posts += 1
        return self.responses.pop(0)


class HTTPConv:
    """Shape of Codex's HTTPConversation: next() may POST several times (retries/fallbacks)."""

    def __init__(self, posts_per_turn):
        self.client = FakeHTTP(["r"] * 100)
        self.posts_per_turn = posts_per_turn

    def next(self):
        for _ in range(self.posts_per_turn):
            self.client.post("url")
        return "text"


def test_every_http_attempt_counts(tmp_path):
    p = make(tmp_path, Clock(utc(2026, 12, 5, 17)))
    conv = HTTPConv(posts_per_turn=3)  # e.g. 1 try + 1 fallback + 1 retry
    created = {}

    def create(provider, system, tools, config):
        created["config"] = config
        return conv

    paced = pacing.paced_factory(create, p)("openai_compat", "s", [], {"model": "m"})
    paced.next()
    paced.next()
    assert p.used_today() == 6  # counted per HTTP POST, not per next()
    assert created["config"]["max_retries"] == 0  # adapter retries go through the pacer


def test_episode_reserve_matches_step_cap():
    from revoked import episode

    assert pacing.EPISODE_MAX_REQUESTS == 2 * episode.STEP_CAP + 3


def test_meta_replace_falls_back(tmp_path, monkeypatch):
    from revoked import episode

    src, dst = tmp_path / "m.tmp", tmp_path / "m.json"
    src.write_text("new", encoding="utf-8")
    dst.write_text("old", encoding="utf-8")

    def locked(self, target):
        raise PermissionError(13, "WinError 5 simulated")

    monkeypatch.setattr(type(src), "replace", locked)
    episode.replace_with_retry(src, dst, attempts=2, delay_s=0)
    assert dst.read_text(encoding="utf-8") == "new" and not src.exists()
