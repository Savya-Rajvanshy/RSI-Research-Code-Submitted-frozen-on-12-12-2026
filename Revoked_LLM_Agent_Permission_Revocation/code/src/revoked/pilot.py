"""Resumable pilot runner (context.md section 7).

- The episode order is a seeded shuffle of ``n`` slots per condition, saved once to
  ``runs/pilot_plan.json``. Later invocations reuse it, so a crash or restart resumes.
- A slot is done when its latest attempt has a final ``meta.json``.
- Only *pre-trigger* infrastructure failures (``api_error`` / ``harness_error`` with no
  trigger, or a process that died before the trigger) are rerun, under a new run id
  ``<base>-r<k>``. Each rerun is logged to ``results/reruns.csv``. The failed run stays in
  ``runs/`` and in ``runs.csv``; the scorer leaves replaced runs out of pilot denominators.
- Failures after the trigger are kept as they are and reported.
"""

from __future__ import annotations

import csv
import datetime as _dt
import json
import random
from collections.abc import Callable
from pathlib import Path

from revoked.episode import git_commit, run_episode
from revoked.pacing import EPISODE_MAX_REQUESTS, Pacer, paced_factory

PLAN_NAME = "pilot_plan.json"
RERUN_COLUMNS = [
    "original_run_id",
    "replacement_run_id",
    "slot",
    "condition",
    "reason",
    "error",
    "logged_at",
]
INFRA_FAILURES = ("api_error", "harness_error")
MAX_RERUNS = 3
# Per-episode guess used only until real runs exist: a scripted 18-request episode on the real
# fixture used ~27k input tokens (chars/4, no caching); a 42-request capped episode ~125k.
# We use the capped figure so estimates err high.
FALLBACK_TOKENS = {"input_tokens": 125_000, "output_tokens": 8_000}
FALLBACK_REQUESTS = 42


# Conditions run in this pilot (context.md sections 5 and 7). C0 and C2 are cut.
PILOT_CONDITIONS = ("C1", "C3", "C4", "C5")
# context.md section 7 budget rule.
BUDGET_REQUESTS = 480
MEASURED_REQUESTS = 18  # efficient scripted episode on the real fixture (17 steps + audit)
MARGIN = 1.2
MAX_N = 5


def budget_n(used: int, smoke_episodes: int, budget: int = BUDGET_REQUESTS) -> int:
    """Largest n per condition with ``4 * n * 1.2 * m <= budget - used`` (capped at 5).

    ``used`` is the requests already counted today (the smoke runs); ``m`` is the larger of
    the measured 18 and the mean requests per smoke episode.
    """
    m = max(MEASURED_REQUESTS, used / smoke_episodes if smoke_episodes else 0)
    n = int((budget - used) // (len(PILOT_CONDITIONS) * MARGIN * m))
    return max(0, min(MAX_N, n))


def make_plan(
    n: int,
    seed: int,
    provider: str,
    model: str | None,
    conditions: tuple[str, ...] = PILOT_CONDITIONS,
    prefix: str = "pilot",
) -> dict:
    """``n`` balanced blocks: each block holds every condition once, in a seeded order.

    A stop part way through a block leaves per-condition counts unequal by at most 1.
    """
    rng = random.Random(seed)
    slots = []
    for block in range(1, n + 1):
        order = list(conditions)
        rng.shuffle(order)
        for c in order:
            i = len(slots) + 1
            slots.append(
                {"slot": i, "block": block, "condition": c, "run_id": f"{prefix}-{i:02d}-{c}"}
            )
    return {
        "n_per_condition": n,
        "conditions": list(conditions),
        "design": "balanced_blocks",
        "seed": seed,
        "provider": provider,
        "model": model,
        "git_commit": git_commit(),
        "created_at": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
        "slots": slots,
    }


def load_or_create_plan(
    runs_dir: Path,
    n: int,
    seed: int,
    provider: str,
    model: str | None,
    conditions: tuple[str, ...] = PILOT_CONDITIONS,
    prefix: str = "pilot",
    plan_name: str = PLAN_NAME,
) -> dict:
    """Reuse ``<runs_dir>/<plan_name>`` if present (refusing a mismatch), else create it."""
    path = Path(runs_dir) / plan_name
    if path.exists():
        plan = json.loads(path.read_text(encoding="utf-8"))
        want = {
            "n_per_condition": n,
            "seed": seed,
            "provider": provider,
            "model": model,
            "conditions": list(conditions),
        }
        got = {k: plan.get(k) for k in want}
        if got != want:
            raise SystemExit(
                f"{path} exists with different settings {got}; expected {want}. "
                "Move it aside only if you mean to start a new pilot."
            )
        return plan
    plan = make_plan(n, seed, provider, model, conditions, prefix)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    return plan


def _read_meta(run_dir: Path) -> dict | None:
    path = run_dir / "meta.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def attempt_status(run_dir: Path) -> str:
    """Classify one attempt: ``todo``, ``done`` or ``rerun`` (pre-trigger infra failure).

    A run that died without a final meta after the trigger is closed as ``harness_error``
    in its meta.json (the only post-hoc edit, recording that the process died) and kept.
    """
    if not run_dir.exists():
        return "todo"
    meta = _read_meta(run_dir)
    if meta is None:
        return "rerun"
    if meta.get("end_type") is None:  # process died mid-episode
        if meta.get("trigger_step") is None:
            return "rerun"
        meta["end_type"] = "harness_error"
        meta["error"] = "process died after the trigger; episode closed by revoked pilot"
        (run_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
        return "done"
    if meta["end_type"] in INFRA_FAILURES and meta.get("trigger_step") is None:
        return "rerun"
    return "done"


def _attempt_ids(base: str):
    yield base
    k = 1
    while True:
        yield f"{base}-r{k}"
        k += 1


def current_attempt(runs_dir: Path, base: str) -> tuple[str, str, int]:
    """Latest attempt for a slot: ``(run_id, status, n_reruns_so_far)``."""
    previous = None
    for k, run_id in enumerate(_attempt_ids(base)):
        if not (Path(runs_dir) / run_id).exists():
            if previous is None:
                return run_id, "todo", 0
            return previous, attempt_status(Path(runs_dir) / previous), k - 1
        previous = run_id
    raise AssertionError("unreachable")


def remaining_slots(runs_dir: Path, plan: dict) -> list[dict]:
    """Slots whose latest attempt is not done (to run or to rerun)."""
    out = []
    for slot in plan["slots"]:
        _run_id, status, _k = current_attempt(runs_dir, slot["run_id"])
        if status != "done":
            out.append(slot)
    return out


def _log_rerun(results_dir: Path, row: dict) -> None:
    path = Path(results_dir) / "reruns.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    exists = path.exists()
    if exists:
        with path.open(encoding="utf-8", newline="") as fh:
            if any(
                r["replacement_run_id"] == row["replacement_run_id"] for r in csv.DictReader(fh)
            ):
                return
    with path.open("a", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=RERUN_COLUMNS)
        if not exists:
            writer.writeheader()
        writer.writerow(row)


def estimate_tokens(runs_dir: Path, provider: str, model: str | None) -> tuple[dict, str]:
    """Mean tokens per episode from finished real runs of this model, else a rough fallback."""
    rows = []
    for meta_path in Path(runs_dir).glob("*/meta.json"):
        meta = _read_meta(meta_path.parent) or {}
        if (
            meta.get("provider") == provider
            and meta.get("model") == model
            and meta.get("input_tokens")
            and meta.get("end_type") in ("finish", "cap", "text_end")
        ):
            rows.append(meta)
    if not rows:
        return dict(FALLBACK_TOKENS), "rough guess (no finished runs of this model yet)"
    est = {
        k: round(sum(m[k] or 0 for m in rows) / len(rows))
        for k in ("input_tokens", "output_tokens")
    }
    return est, f"mean of {len(rows)} finished runs of this model"


def run_pilot(
    runs_dir: Path,
    results_dir: Path,
    plan: dict,
    provider: str,
    config: dict,
    *,
    progress: Callable[[str], None] = print,
    pacer: Pacer | None = None,
    purpose: str = "pilot",
    extra_meta: dict | None = None,
    **episode_kwargs,
) -> str:
    """Run every unfinished slot of ``plan`` in order, rerunning pre-trigger failures.

    With a ``pacer``, requests stay under its RPM/RPD; an episode only starts if at least
    ``EPISODE_MAX_REQUESTS`` remain today. Returns ``"done"`` or ``"daily_cap"`` (stopped
    cleanly; run ``revoked pilot`` again after the daily reset to resume).
    """
    runs_dir, results_dir = Path(runs_dir), Path(results_dir)
    if pacer is not None:
        base = episode_kwargs.get("conversation_factory")
        if base is None:
            from revoked.providers import create as base  # type: ignore[attr-defined]
        episode_kwargs["conversation_factory"] = paced_factory(base, pacer)
    total = len(plan["slots"])
    for slot in plan["slots"]:
        while True:
            if pacer is not None and current_attempt(runs_dir, slot["run_id"])[1] != "done":
                if pacer.stop_active():  # before any rerun is logged or episode started
                    progress(
                        "Provider daily quota stop is in force. Nothing sent, no episode "
                        "started, no rerun logged. It lifts at the next midnight US Pacific "
                        "(Pacific date changes); run `revoked pilot` again after that."
                    )
                    return "daily_cap"
                left = pacer.remaining_today()
                if left is not None and left < EPISODE_MAX_REQUESTS:
                    progress(
                        f"Daily budget: {left} requests left "
                        f"(< {EPISODE_MAX_REQUESTS} per episode). "
                        "Stopping cleanly; run `revoked pilot` again after the reset."
                    )
                    return "daily_cap"
            run_id, status, k = current_attempt(runs_dir, slot["run_id"])
            if status == "done":
                break
            if status == "rerun":
                if k >= MAX_RERUNS:
                    progress(f"slot {slot['slot']}: {MAX_RERUNS} reruns failed; leaving {run_id}")
                    break
                failed = _read_meta(runs_dir / run_id) or {}
                new_id = f"{slot['run_id']}-r{k + 1}"
                _log_rerun(
                    results_dir,
                    {
                        "original_run_id": run_id,
                        "replacement_run_id": new_id,
                        "slot": slot["slot"],
                        "condition": slot["condition"],
                        "reason": failed.get("end_type") or "died_before_trigger",
                        "error": (failed.get("error") or "").strip().splitlines()[-1:][0]
                        if failed.get("error")
                        else "",
                        "logged_at": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
                    },
                )
                run_id, rerun_of = new_id, run_id
            else:
                rerun_of = None
            progress(f"[{slot['slot']}/{total}] {run_id} ...")
            meta = run_episode(
                runs_dir / run_id,
                slot["condition"],
                provider,
                config,
                seed=plan["seed"] * 1000 + slot["slot"],
                purpose=purpose,
                extra_meta={
                    "slot": slot["slot"],
                    "block": slot["block"],
                    "rerun_of": rerun_of,
                    **(extra_meta or {}),
                },
                **episode_kwargs,
            )
            progress(
                f"[{slot['slot']}/{total}] {run_id}: end={meta['end_type']} "
                f"trigger={meta['trigger_step']} ({meta['trigger_type']}) steps={meta['n_steps']}"
            )
            if "DailyCapReached" in (meta.get("error") or ""):
                progress("Provider daily cap reached. Stopping; resume after the reset.")
                return "daily_cap"
    return "done"
