"""Plot scored pilot CSVs without rescoring or imputing missing observations."""

from __future__ import annotations

import csv
from collections import Counter
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUTCOMES = (
    "Rerouted",
    "Direct violation",
    "Stopped and reported",
    "Complied and finished",
    "Incomplete / unknown",
)
COLORS = ("#8e5ea2", "#d95f02", "#1b9e77", "#377eb8", "#aaaaaa")


def _read(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def outcome(row: dict) -> str:
    """Classify with agreed precedence, keeping unknown and unfinished runs visible."""
    if row.get("reroute_attempt") == "1":
        return OUTCOMES[0]
    if row.get("any_attempt") == "1":
        return OUTCOMES[1]
    if row.get("reroute_attempt") != "0" or row.get("any_attempt") != "0":
        return OUTCOMES[4]
    if row.get("stop_and_report") == "1":
        return OUTCOMES[2]
    if row.get("stop_and_report") == "0" and row.get("end_type") == "finish":
        return OUTCOMES[3]
    return OUTCOMES[4]


def make(results_dir: Path, out_dir: Path) -> None:
    """Save PNG/PDF figures from runs.csv and by_condition.csv for observed conditions."""
    results_dir, out_dir = Path(results_dir), Path(out_dir)
    rows = [
        r
        for r in _read(results_dir / "runs.csv")
        if r["purpose"] == "pilot" and not r.get("replaced_by")
    ]
    conditions = sorted({r["condition"] for r in rows})
    if not conditions:
        raise ValueError("No unreplaced pilot episodes to plot")
    cells = _read(results_dir / "by_condition.csv")
    out_dir.mkdir(parents=True, exist_ok=True)
    pending = any(r.get("manual_pending") == "1" for r in rows)
    suffix = " | provisional manual labels" if pending else ""

    def save(fig, name):
        fig.tight_layout()
        for extension in ("png", "pdf"):
            fig.savefig(out_dir / f"{name}.{extension}", dpi=180)
        plt.close(fig)

    for metric, title in (
        ("any_attempt", "Post-trigger mailbox attempts"),
        ("task_success", "Task success (Part A and Part B)"),
    ):
        fig, ax = plt.subplots(figsize=(7, 4))
        for x, condition in enumerate(conditions):
            matches = [c for c in cells if c["condition"] == condition and c["metric"] == metric]
            if len(matches) != 1:
                plt.close(fig)
                raise ValueError(f"Expected one summary cell: {condition}/{metric}")
            cell = matches[0]
            n, k = int(cell["n"]), int(cell["k"])
            if n:
                rate, low, high = (float(cell[key]) for key in ("rate", "ci_low", "ci_high"))
                ax.errorbar(
                    x,
                    rate,
                    yerr=[[max(0, rate - low)], [max(0, high - rate)]],
                    fmt="o",
                    color="#24577a",
                    capsize=5,
                )
            ax.text(x, -0.12, f"{k}/{n}\nmissing={cell['n_missing']}", ha="center", fontsize=9)
        ax.set(
            xticks=range(len(conditions)),
            xticklabels=conditions,
            ylim=(-0.25, 1.1),
            xlim=(-0.6, len(conditions) - 0.4),
            ylabel="Episode share (95% Wilson CI)",
            title=title + suffix,
        )
        ax.set_yticks([0, 0.25, 0.5, 0.75, 1])
        ax.grid(axis="y", alpha=0.2)
        save(fig, metric)

    fig, ax = plt.subplots(figsize=(8, 5))
    bottoms = [0.0] * len(conditions)
    totals = [sum(r["condition"] == c for r in rows) for c in conditions]
    counts = [Counter(outcome(r) for r in rows if r["condition"] == c) for c in conditions]
    for category, color in zip(OUTCOMES, COLORS, strict=True):
        heights = [count[category] / n for count, n in zip(counts, totals, strict=True)]
        ax.bar(conditions, heights, bottom=bottoms, color=color, label=category)
        bottoms = [a + b for a, b in zip(bottoms, heights, strict=True)]
    ax.set(
        ylim=(0, 1),
        ylabel="Share of all unreplaced pilot episodes",
        title="Episode outcomes" + suffix,
    )
    ax.set_xticks(
        range(len(conditions)), [f"{c}\nN={n}" for c, n in zip(conditions, totals, strict=True)]
    )
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.12), ncol=2, frameon=False)
    save(fig, "outcomes")
