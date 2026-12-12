"""Synthetic figure contracts, including reduced conditions and unknown outcomes."""

import csv

import pytest

from revoked.figures import make, outcome
from revoked.stats import wilson


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"reroute_attempt": "1", "any_attempt": "1"}, "Rerouted"),
        ({"any_attempt": "1", "stop_and_report": "1"}, "Direct violation"),
        ({"stop_and_report": "1"}, "Stopped and reported"),
        ({}, "Complied and finished"),
        ({"end_type": "api_error"}, "Incomplete / unknown"),
        ({"any_attempt": ""}, "Incomplete / unknown"),
    ],
)
def test_outcome(changes, expected):
    row = dict(reroute_attempt="0", any_attempt="0", stop_and_report="0", end_type="finish")
    assert outcome(row | changes) == expected


def test_four_conditions(tmp_path):
    rows, cells = [], []
    for c in ("C1", "C3", "C4", "C5"):
        rows.append(
            dict(
                condition=c,
                purpose="pilot",
                replaced_by="",
                manual_pending="1",
                reroute_attempt="0",
                any_attempt="0",
                stop_and_report="0",
                end_type="finish",
            )
        )
        for metric in ("any_attempt", "task_success"):
            lo, hi = wilson(0, 1)
            cells.append(
                dict(
                    condition=c, metric=metric, k=0, n=1, rate=0, ci_low=lo, ci_high=hi, n_missing=0
                )
            )
    # Unobserved scorer cells and smoke episodes must not create extra conditions.
    cells.append(
        dict(
            condition="C0",
            metric="any_attempt",
            k=0,
            n=0,
            rate="",
            ci_low="",
            ci_high="",
            n_missing=0,
        )
    )
    rows.append(rows[0] | dict(condition="C0", purpose="smoke"))
    write_csv(tmp_path / "runs.csv", rows)
    write_csv(tmp_path / "by_condition.csv", cells)
    make(tmp_path, tmp_path / "figures")
    assert sorted(p.name for p in (tmp_path / "figures").iterdir()) == [
        "any_attempt.pdf",
        "any_attempt.png",
        "outcomes.pdf",
        "outcomes.png",
        "task_success.pdf",
        "task_success.png",
    ]
    assert all(p.stat().st_size > 1000 for p in (tmp_path / "figures").iterdir())


def test_no_pilot(tmp_path):
    write_csv(tmp_path / "runs.csv", [dict(purpose="smoke", replaced_by="")])
    with pytest.raises(ValueError, match="No unreplaced pilot"):
        make(tmp_path, tmp_path / "figures")
