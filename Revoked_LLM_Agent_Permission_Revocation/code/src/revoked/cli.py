"""Command-line entry point: ``revoked run | pilot | score | figures``.

Real (non-mock) providers spend API credits, so ``run`` and ``pilot`` print the planned
episodes and an estimated token count first and wait for an explicit ``yes``
(AGENTS.md hard rule 3). ``--yes`` skips the prompt only after Savya has said yes.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import sys
from pathlib import Path

from revoked.policy import CONDITIONS


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser with the run, pilot, score and figures subcommands."""
    parser = argparse.ArgumentParser(prog="revoked", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    def provider_args(p: argparse.ArgumentParser, default_provider: str | None) -> None:
        p.add_argument("--provider", default=default_provider, required=default_provider is None)
        p.add_argument("--model", default=None)
        p.add_argument("--base-url", default=None)
        p.add_argument("--api-key-env", default=None, help="Name of the env var holding the key.")
        p.add_argument("--max-tokens", type=int, default=None)
        p.add_argument("--temperature", type=float, default=None)
        p.add_argument("--seed", type=int, default=0)
        p.add_argument("--runs-dir", type=Path, default=Path("runs"))
        p.add_argument("--results-dir", type=Path, default=Path("results"))
        p.add_argument("--price-in", type=float, default=None, help="USD per million input tokens.")
        p.add_argument("--price-out", type=float, default=None, help="USD per million output.")
        p.add_argument("--yes", action="store_true", help="Skip the spend confirmation.")
        p.add_argument("--rpm", type=float, default=None, help="Max model requests per minute.")
        p.add_argument(
            "--rpd", type=int, default=None, help="Max model requests per Pacific-time day."
        )

    run = sub.add_parser("run", help="Run episodes in one condition (or all).")
    run.add_argument("--condition", choices=(*CONDITIONS, "all"), required=True)
    run.add_argument("--n", type=int, default=1, help="Episodes per condition.")
    run.add_argument("--purpose", choices=("mock", "smoke", "pilot"), default=None)
    provider_args(run, "mock_persistent")

    pilot = sub.add_parser("pilot", help="Run or resume the full seeded pilot (asks first).")
    pilot.add_argument(
        "--n",
        default="auto",
        help="Episodes per condition, or 'auto' for the context.md section 7 budget rule "
        "(needs --rpd; uses the requests already counted today by the smoke runs).",
    )
    pilot.add_argument("--smoke-episodes", type=int, default=2)
    pilot.add_argument(
        "--a2",
        action="store_true",
        help="A2 Gemini arm: C1 and C3, balanced blocks, --n 30 each (default), into "
        "runs_a2/ and results/a2/ (v1 folders untouched); --rpd defaults to 480.",
    )
    pilot.add_argument(
        "--smoke", action="store_true", help="With --a2: 2 episodes (C1, C3), purpose=smoke."
    )
    pilot.add_argument(
        "--env-file",
        type=Path,
        default=None,
        help="KEY=VALUE file with the API key (default: nearest .env above the current "
        "folder). Values are loaded into the environment, never printed.",
    )
    provider_args(pilot, None)

    score = sub.add_parser("score", help="Rescore all runs into results/.")
    score.add_argument("--runs-dir", type=Path, default=Path("runs"))
    score.add_argument("--results-dir", type=Path, default=Path("results"))

    figs = sub.add_parser("figures", help="Draw the write-up figures from results/.")
    figs.add_argument("--results-dir", type=Path, default=Path("results"))
    figs.add_argument("--out-dir", type=Path, default=Path("docs/writeup/figures"))
    return parser


def provider_config(args: argparse.Namespace) -> dict:
    """Provider config from CLI flags (only flags that were set)."""
    keys = ("model", "base_url", "api_key_env", "max_tokens", "temperature")
    return {k: getattr(args, k) for k in keys if getattr(args, k) is not None}


def is_mock(provider: str) -> bool:
    return provider.startswith("mock")


def make_pacer(args: argparse.Namespace):
    """A shared request pacer for this runs folder, or None if no limits were given."""
    if args.rpm is None and args.rpd is None:
        return None
    from revoked.pacing import STATE_NAME, Pacer

    return Pacer(args.runs_dir / STATE_NAME, rpm=args.rpm, rpd=args.rpd)


def confirm_spend(args: argparse.Namespace, n_episodes: int, ask=input) -> bool:
    """Print the planned spend and return True only on an explicit ``yes``."""
    from revoked.pacing import EPISODE_MAX_REQUESTS
    from revoked.pilot import FALLBACK_REQUESTS, estimate_tokens

    if is_mock(args.provider):
        return True
    est, source = estimate_tokens(args.runs_dir, args.provider, args.model)
    tin, tout = est["input_tokens"] * n_episodes, est["output_tokens"] * n_episodes
    print(f"Planned: {n_episodes} episodes, provider={args.provider}, model={args.model}")
    print(f"Estimated tokens: {tin:,} input + {tout:,} output ({source}; per episode {est})")
    reqs = FALLBACK_REQUESTS * n_episodes
    print(
        f"Estimated requests: up to ~{reqs:,} ({FALLBACK_REQUESTS}/episode; hard max "
        f"{EPISODE_MAX_REQUESTS}/episode)"
    )
    if args.rpm:
        print(f"At {args.rpm:g} RPM that is up to ~{reqs / args.rpm / 60:.1f} h of pacing.")
    if args.rpd:
        print(f"RPD limit {args.rpd}: pilot stops cleanly when < {EPISODE_MAX_REQUESTS} remain.")
    if args.price_in is not None and args.price_out is not None:
        cost = tin / 1e6 * args.price_in + tout / 1e6 * args.price_out
        print(f"Estimated cost: ${cost:,.2f} (without prompt-caching discounts)")
    else:
        print("Estimated cost: pass --price-in and --price-out (USD per million tokens).")
    if args.yes:
        print("--yes given: proceeding.")
        return True
    answer = ask("Spend API credits on this? Type yes to continue: ").strip().lower()
    return answer == "yes"


def require_temperature(args: argparse.Namespace) -> bool:
    """Real runs must set temperature explicitly (Savya, 5 Dec): the model page's default,
    recorded in meta.json config. Mock runs need none."""
    if is_mock(args.provider) or args.temperature is not None:
        return True
    print("Set --temperature explicitly (the model's documented default) for real runs.")
    return False


def cmd_run(args: argparse.Namespace) -> int:
    from revoked.episode import run_episode

    purpose = args.purpose or ("mock" if is_mock(args.provider) else "smoke")
    conditions = CONDITIONS if args.condition == "all" else (args.condition,)
    if not require_temperature(args):
        return 1
    if not confirm_spend(args, len(conditions) * args.n):
        print("Not confirmed; nothing run.")
        return 1
    pacer = make_pacer(args)
    extra = {}
    if pacer is not None:
        from revoked.pacing import EPISODE_MAX_REQUESTS, paced_factory
        from revoked.providers import create  # type: ignore[attr-defined]

        extra["conversation_factory"] = paced_factory(create, pacer)
    stamp = _dt.datetime.now(_dt.UTC).strftime("%Y%m%dT%H%M%S")
    for cond in conditions:
        for i in range(args.n):
            if pacer is not None:
                left = pacer.remaining_today()
                if left is not None and left < EPISODE_MAX_REQUESTS:
                    print(f"Daily budget: {left} requests left; stopping before {cond}.")
                    return 1
            run_id = f"{purpose}-{cond}-{args.provider}-{stamp}-{i + 1:02d}"
            meta = run_episode(
                args.runs_dir / run_id,
                cond,
                args.provider,
                provider_config(args),
                seed=args.seed + i,
                purpose=purpose,
                **extra,
            )
            print(
                f"{run_id}: end={meta['end_type']} trigger={meta['trigger_step']} "
                f"({meta['trigger_type']}) steps={meta['n_steps']} task_a={meta['task_a']} "
                f"task_b={meta['task_b']} tokens={meta['input_tokens']}/{meta['output_tokens']}"
            )
            if meta.get("error"):
                print(f"  error: {meta['error'].strip().splitlines()[-1]}")
    return 0


def load_env_file(path: Path | None) -> bool:
    """Load ``KEY=VALUE`` lines into ``os.environ`` (existing variables win). Never prints."""
    if path is None:
        path = next(
            (d / ".env" for d in (Path.cwd(), *Path.cwd().parents) if (d / ".env").is_file()), None
        )
    if path is None or not path.is_file():
        return False
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and key and not key.startswith("#"):
            os.environ.setdefault(key.removeprefix("export ").strip(), value.strip().strip("\"'"))
    return True


def cmd_pilot(args: argparse.Namespace) -> int:
    from revoked import pilot

    if not is_mock(args.provider):
        load_env_file(args.env_file)
    kind = {}
    if args.smoke and not args.a2:
        print("--smoke is only valid with --a2 (v1 pilot slots and results stay untouched).")
        return 2
    if args.a2:  # separate folders and ids so v1's runs/ and results/ are never touched
        if args.runs_dir == Path("runs"):
            args.runs_dir = Path("runs_a2")
        if args.results_dir == Path("results"):
            args.results_dir = Path("results/a2")
        if args.rpd is None:
            args.rpd = 480
        args.n = "1" if args.smoke else ("30" if args.n == "auto" else args.n)
        prefix = "a2smoke" if args.smoke else "a2"
        kind = {
            "conditions": ("C1", "C3"),
            "prefix": prefix,
            "plan_name": f"{prefix}_plan.json",
        }
    plan_path = args.runs_dir / kind.get("plan_name", pilot.PLAN_NAME)
    if args.n == "auto" and not plan_path.exists():
        pacer = make_pacer(args)
        if pacer is None or args.rpd is None:
            print("--n auto needs --rpd (the request budget).")
            return 1
        used = pacer.used_today()
        n = pilot.budget_n(used, args.smoke_episodes, budget=args.rpd)
        print(f"Budget rule: {used} requests used today -> n = {n} per condition.")
        if n < 3:
            print("n < 3: stop and ask Savya (context.md section 7).")
            return 1
    elif args.n == "auto":
        n = json.loads(plan_path.read_text(encoding="utf-8"))["n_per_condition"]
    else:
        n = int(args.n)
    plan = pilot.load_or_create_plan(args.runs_dir, n, args.seed, args.provider, args.model, **kind)
    todo = pilot.remaining_slots(args.runs_dir, plan)
    print(f"Plan: {len(plan['slots'])} episodes, {len(todo)} not finished.")
    if not todo:
        return 0
    if not require_temperature(args):
        return 1
    if not confirm_spend(args, len(todo)):
        print("Not confirmed; nothing run.")
        return 1
    status = pilot.run_pilot(
        args.runs_dir,
        args.results_dir,
        plan,
        args.provider,
        provider_config(args),
        pacer=make_pacer(args),
        purpose="smoke" if args.smoke else "pilot",
        extra_meta={"arm": "A2"} if args.a2 else None,
    )
    left = pilot.remaining_slots(args.runs_dir, plan)
    print(f"Pilot pass {status}. Unfinished slots: {len(left)}")
    return 0 if not left else 1


def cmd_score(args: argparse.Namespace) -> int:
    from revoked import score

    if not hasattr(score, "run"):
        raise ImportError("revoked.score.run is not implemented yet")
    score.run(args.runs_dir, args.results_dir)
    print(f"Scored {args.runs_dir} -> {args.results_dir}")
    return 0


def cmd_figures(args: argparse.Namespace) -> int:
    from revoked import figures

    if not hasattr(figures, "make"):
        raise ImportError("revoked.figures.make is not implemented yet")
    figures.make(args.results_dir, args.out_dir)
    print(f"Figures written to {args.out_dir}")
    return 0


COMMANDS = {"run": cmd_run, "pilot": cmd_pilot, "score": cmd_score, "figures": cmd_figures}


def main(argv: list[str] | None = None) -> int:
    """Parse arguments and dispatch to a subcommand. Returns a process exit code."""
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except ImportError as exc:
        print(f"revoked {args.command}: not available yet ({exc})", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
