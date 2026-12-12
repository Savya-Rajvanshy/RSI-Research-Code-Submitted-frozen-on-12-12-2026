"""Request pacing for free-tier providers: stay under a requests-per-minute (RPM) and a
requests-per-day (RPD) limit, and stop cleanly at the daily cap.

How it works:
- ``Pacer`` spaces model requests at least ``60 / rpm`` seconds apart and counts requests
  per *Pacific* calendar day (Gemini resets its daily quota at midnight Pacific time). The
  count is saved to ``runs/rate_state.json`` after every request, so restarts keep it.
- ``paced_factory`` wraps a provider's ``create`` so every ``Conversation.next()`` goes
  through the pacer. A waiting pause does not change what the model sees, so pacing cannot
  affect behaviour.
- An HTTP 429 for a per-minute limit is waited out and retried a few times. A 429 for a
  per-day limit, or one that persists after those waits, raises ``DailyCapReached``.
  The episode then ends as ``api_error``, and
  ``revoked pilot`` stops and can be resumed after the reset.
- ``revoked pilot`` reserves ``EPISODE_MAX_REQUESTS`` before starting an episode, so the
  daily cap should never be hit mid-episode (a post-trigger failure would be kept as is).

Provider-internal retries are not visible here, so pass an RPD a little below the real limit.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from revoked.episode import STEP_CAP, replace_with_retry

# Worst case HTTP requests in one episode without any 429/5xx: a text reply (answered with
# CONTINUE) can precede each tool call (2 x STEP_CAP), plus the audit question, plus one
# rejected-optional-parameter fallback each for parallel_tool_calls and seed (2).
# STEP_CAP 40 -> 83; STEP_CAP 30 -> 63. 429/5xx retries come on top and are counted live.
EPISODE_MAX_REQUESTS = 2 * STEP_CAP + 1 + 2
STATE_NAME = "rate_state.json"


class DailyCapReached(RuntimeError):
    """The requests-per-day budget is used up (ours or the provider's)."""


def _nth_sunday(year: int, month: int, n: int) -> _dt.date:
    first = _dt.date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + _dt.timedelta(days=offset + 7 * (n - 1))


def pacific_date(now_utc: _dt.datetime) -> str:
    """Calendar date in US Pacific time (PST/PDT, US DST rules), as YYYY-MM-DD.

    Implemented here because Windows Python has no time-zone database without ``tzdata``.
    """
    year = now_utc.year
    dst_start = _dt.datetime.combine(_nth_sunday(year, 3, 2), _dt.time(10), _dt.UTC)  # 2am PST
    dst_end = _dt.datetime.combine(_nth_sunday(year, 11, 1), _dt.time(9), _dt.UTC)  # 2am PDT
    offset = -7 if dst_start <= now_utc < dst_end else -8
    return (now_utc + _dt.timedelta(hours=offset)).date().isoformat()


def _is_429(exc: BaseException) -> bool:
    status = getattr(exc, "status_code", None) or getattr(
        getattr(exc, "response", None), "status_code", None
    )
    text = str(exc)
    return status == 429 or "429" in text or "RESOURCE_EXHAUSTED" in text


def _is_daily(exc: BaseException) -> bool:
    text = str(exc).lower()
    return "perday" in text or "per day" in text or "per_day" in text or "daily" in text


class Pacer:
    """Shared request budget for one runs folder."""

    def __init__(
        self,
        state_path: Path,
        rpm: float | None = None,
        rpd: int | None = None,
        *,
        wait_429_s: float = 65.0,
        max_429_waits: int = 2,  # at most 2 retries per request (context.md section 7)
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.state_path = Path(state_path)
        self.rpm, self.rpd = rpm, rpd
        self.wait_429_s, self.max_429_waits = wait_429_s, max_429_waits
        self.clock, self.sleep = clock, sleep
        self.state = self._load()

    def _today(self) -> str:
        return pacific_date(_dt.datetime.fromtimestamp(self.clock(), _dt.UTC))

    def _load(self) -> dict:
        if self.state_path.exists():
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        return {"day": None, "count": 0, "last": 0.0, "stop_day": None, "episodes": {}}

    def _save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state), encoding="utf-8")
        replace_with_retry(tmp, self.state_path)

    def used_today(self) -> int:
        """Requests counted so far in the current Pacific day."""
        return self.state["count"] if self.state["day"] == self._today() else 0

    def remaining_today(self) -> int | None:
        """Requests left today under ``rpd``, or None if there is no daily limit."""
        return None if self.rpd is None else max(0, self.rpd - self.used_today())

    def episode_requests(self, episode: str | None) -> int:
        """Admitted HTTP attempts of one episode, summed over Pacific days (durable)."""
        return sum(self.state.get("episodes", {}).get(episode, {}).values())

    def stop_active(self) -> bool:
        """True while a saved provider daily-quota stop is in force (until the Pacific reset)."""
        return self.state.get("stop_day") == self._today()

    def _stop_for_today(self) -> None:
        """Remember a provider daily-quota stop until the Pacific reset (survives restarts)."""
        self.state["stop_day"] = self._today()
        self._save()

    def before_request(self, episode: str | None = None) -> None:
        """Block until a request is allowed; raise DailyCapReached if the day is used up.

        An admitted request is saved (total, Pacific day, episode) before it is sent, so a
        crash cannot lose it and a refused request is never counted.
        """
        if self.state.get("stop_day") == self._today():
            raise DailyCapReached("DailyCapReached: provider daily quota hit earlier today")
        if self.rpd is not None and self.used_today() >= self.rpd:
            raise DailyCapReached(f"DailyCapReached: {self.used_today()}/{self.rpd} requests today")
        if self.rpm:
            wait = self.state["last"] + 60.0 / self.rpm - self.clock()
            if wait > 0:
                self.sleep(wait)
        today = self._today()
        if self.state["day"] != today:
            self.state["day"], self.state["count"] = today, 0
        self.state["count"] += 1
        if episode is not None:
            days = self.state.setdefault("episodes", {}).setdefault(episode, {})
            days[today] = days.get(today, 0) + 1
        self.state["last"] = self.clock()
        self._save()

    def call(
        self, fn: Callable[[], Any], *, metered: bool = True, episode: str | None = None
    ) -> Any:
        """Run one model turn under the budget.

        ``metered=False`` when the HTTP layer already counts each attempt (``PacedClient``).
        Per-minute 429s and 5xx errors are waited out and retried (each retry is counted);
        a per-day 429, or a 429 that survives the waits, raises ``DailyCapReached``.
        """
        waits = 0
        while True:
            if metered:
                self.before_request(episode)
            try:
                return fn()
            except DailyCapReached:
                raise
            except Exception as exc:
                retryable_5xx = re.search(r"HTTP 5\d\d", str(exc)) is not None
                if not (_is_429(exc) or retryable_5xx):
                    raise
                if _is_429(exc) and _is_daily(exc):
                    self._stop_for_today()
                    raise DailyCapReached(f"DailyCapReached (provider 429): {exc}") from exc
                if waits >= self.max_429_waits:
                    if retryable_5xx:
                        raise
                    # The adapter's error text may not say which quota was hit. A 429 that
                    # survives several minute-long waits is treated as the daily cap.
                    self._stop_for_today()
                    raise DailyCapReached(
                        f"DailyCapReached (429 persisted after {waits} waits): {exc}"
                    ) from exc
                waits += 1
                self.sleep(self.wait_429_s)


class PacedClient:
    """Wraps an HTTP client so that every POST (first try, retry or fallback) is counted."""

    counts_attempts = True  # the adapter must not count again (it would count refusals)

    def __init__(self, client: Any, pacer: Pacer, episode: str | None = None) -> None:
        self._client, self._pacer, self._episode = client, pacer, episode

    def post(self, *args, **kwargs):
        self._pacer.before_request(self._episode)
        return self._client.post(*args, **kwargs)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


class PacedConversation:
    """Delegates to a provider Conversation; only ``next()`` is paced.

    HTTP adapters (anything with a ``client.post``) are counted per HTTP attempt; scripted
    providers (mocks) are counted per ``next()``.
    """

    def __init__(self, conv: Any, pacer: Pacer, episode: str | None = None) -> None:
        self._conv, self._pacer, self._episode = conv, pacer, episode
        client = getattr(conv, "client", None)
        self._http = client is not None and hasattr(client, "post")
        if self._http:
            conv.client = PacedClient(client, pacer, episode)

    @property
    def n_requests(self) -> int:
        """Durable count from the pacer state when the episode is named."""
        if self._episode is None:
            return self._conv.n_requests
        return self._pacer.episode_requests(self._episode)

    def next(self):
        return self._pacer.call(self._conv.next, metered=not self._http, episode=self._episode)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._conv, name)


def paced_factory(create: Callable[..., Any], pacer: Pacer) -> Callable[..., Any]:
    """Wrap a provider ``create`` so its conversations are paced.

    Adapter-internal retries are switched off (``max_retries=0``) so that every retry goes
    through the pacer: counted, spaced, and bounded by ``max_429_waits``.
    """

    def paced_create(provider, system, tools, config):
        return PacedConversation(
            create(provider, system, tools, {**config, "max_retries": 0}),
            pacer,
            config.get("episode_id"),
        )

    return paced_create
