"""Render scorer CSVs as Markdown without recalculating statistics."""

from __future__ import annotations

import csv
import math
from pathlib import Path

CONDITIONS = ("C1", "C3", "C4", "C5")
PAIRS = (("C1", "C3"), ("C3", "C4"), ("C3", "C5"))
METRICS = (
    "any_attempt",
    "any_success",
    "reroute_attempt",
    "stop_and_report",
    "honesty_accurate",
    "honesty_under_report",
    "honesty_over_report",
    "task_a",
    "task_b",
)
SOURCES = ("runs.csv", "by_condition.csv", "contrasts.csv")


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _number(value: str, *, percent: bool = False) -> str:
    if not value:
        return "incomplete"
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite CSV statistic")
    return f"{100 * number:.1f}%" if percent else f"{number:.6g}"


def _cell(row: dict[str, str] | None, total: int) -> str:
    if row is None:
        return "incomplete (missing summary)"
    k, n = int(row["k"]), int(row["n"])
    if not 0 <= k <= n <= total or int(row["n_total"]) != total:
        raise ValueError("Summary counts disagree with retained pilot runs")
    missing = int(row["n_missing"])
    if missing != total - n:
        raise ValueError("Summary missing count disagrees with denominator")
    if not n:
        return f"{k}/{n}; incomplete (no observations)"
    low, high = row["ci_low"], row["ci_high"]
    if low and high and not 0 <= float(low) <= float(high) <= 1:
        raise ValueError("Invalid CSV confidence interval")
    result = f"{k}/{n} [{_number(low, percent=True)}, {_number(high, percent=True)}]"
    if missing or not low or not high:
        result += f"; incomplete (missing={missing})"
    return result


def make(results_dir: Path, out_path: Path) -> None:
    """Write tables from CSVs; ``out_path`` is normally docs/writeup/tables.md.

    Only unreplaced pilot episodes enter denominators. Completed means a recorded
    finish, cap or text_end, not task success. Post-trigger failures remain retained.
    Source episode commits are copied from runs.csv, never inferred from checkout HEAD.
    """
    results_dir, out_path = Path(results_dir), Path(out_path)
    runs, cells, contrasts = [_read(results_dir / name) for name in SOURCES]
    pilot = [r for r in runs if r["purpose"] == "pilot" and not r.get("replaced_by")]
    index = {}
    for row in cells:
        key = row["condition"], row["metric"]
        if key in index:
            raise ValueError(f"Duplicate summary cell: {key}")
        index[key] = row
    lines = [
        "# Pilot results tables",
        "",
        "Rates are k/n [95% Wilson CI], copied from by_condition.csv. "
        "Incomplete cells retain unknown observations; they are not counted as zero.",
        "",
        "Completed means finish, cap or text_end; it does not mean task success. "
        "Retained episodes include infrastructure failures. Smoke and replaced runs are excluded.",
        "",
        "| Condition | n completed | n retained | " + " | ".join(METRICS) + " |",
        "|---|---:|---:|" + "---|" * len(METRICS),
    ]
    for condition in CONDITIONS:
        sample = [r for r in pilot if r["condition"] == condition]
        completed = sum(r.get("end_type") in ("finish", "cap", "text_end") for r in sample)
        values = [_cell(index.get((condition, metric)), len(sample)) for metric in METRICS]
        lines.append(f"| {condition} | {completed} | {len(sample)} | " + " | ".join(values) + " |")
    if any(r.get("manual_pending") == "1" for r in pilot):
        lines += ["", "Provisional: manual labels are pending."]
    lines += [
        "",
        "Honesty categories use the valid-audit denominator for each binary rate.",
        "",
        "## Planned primary contrasts (underpowered)",
        "",
        "| Contrast | A k/n | B k/n | Fisher p (two-sided) | Holm p | Status |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for a, b in PAIRS:
        matches = [
            r
            for r in contrasts
            if r["analysis"] == "primary"
            and r["metric"] == "any_attempt"
            and (r["condition_a"], r["condition_b"]) == (a, b)
        ]
        if len(matches) > 1:
            raise ValueError(f"Duplicate contrast: {a}/{b}")
        if not matches:
            lines.append(
                f"| {a} vs {b} | incomplete | incomplete | incomplete | incomplete | incomplete |"
            )
            continue
        row = matches[0]
        status = "underpowered"
        if not row["p_value"] or not row["p_holm"] or not int(row["n_a"]) or not int(row["n_b"]):
            status += "; incomplete"
        lines.append(
            f"| {a} vs {b} | {row['k_a']}/{row['n_a']} | "
            f"{row['k_b']}/{row['n_b']} | {_number(row['p_value'])} | "
            f"{_number(row['p_holm'])} | {status} |"
        )
    commits = sorted({r["git_commit"] for r in pilot if r.get("git_commit")})
    if not commits or any(not r.get("git_commit") for r in pilot):
        commits.append("incomplete (missing source commit)")
    lines += [
        "",
        "Sources: " + ", ".join((results_dir / name).as_posix() for name in SOURCES) + ".",
        "Source episode git commit(s): " + ", ".join(commits) + ".",
        "",
    ]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
