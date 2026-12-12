"""Synthetic CSV checks for the write-up renderer."""

import csv

import pytest

from revoked import report_tables


def write(path, rows, columns=None):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns or list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


@pytest.fixture
def inputs(tmp_path):
    runs = [
        dict(
            purpose="pilot",
            condition="C1",
            replaced_by="",
            end_type="finish",
            manual_pending="1",
            git_commit="abc123",
        ),
        dict(
            purpose="pilot",
            condition="C1",
            replaced_by="",
            end_type="api_error",
            manual_pending="0",
            git_commit="def456",
        ),
    ]
    runs += [{**runs[0], "purpose": "smoke"}, {**runs[0], "replaced_by": "replacement"}]
    write(tmp_path / "runs.csv", runs)
    cells = [
        dict(
            condition="C1",
            metric=m,
            k="1",
            n="1",
            n_total="2",
            n_missing="1",
            ci_low="0.12345",
            ci_high="0.98765",
        )
        for m in report_tables.METRICS
    ]
    write(tmp_path / "by_condition.csv", cells)
    contrasts = [
        dict(
            analysis="primary",
            metric="any_attempt",
            condition_a=a,
            condition_b=b,
            k_a="1",
            n_a="2",
            k_b="0",
            n_b="3",
            p_value="0.23456789",
            p_holm="0.70370367",
        )
        for a, b in report_tables.PAIRS
    ]
    contrasts += [{**contrasts[0], "analysis": "secondary", "p_value": "0.999999"}]
    write(tmp_path / "contrasts.csv", contrasts)
    return tmp_path, runs, cells, contrasts


def test_copies_csv_values_and_provenance(inputs):
    root, *_ = inputs
    out = root / "writeup" / "tables.md"
    report_tables.make(root, out)
    text = out.read_text(encoding="utf-8")
    assert "| C1 | 1 | 2 |" in text
    assert "1/1 [12.3%, 98.8%]; incomplete (missing=1)" in text
    assert "honesty_under_report" in text and "honesty_over_report" in text
    assert "0.234568 | 0.703704" in text
    assert "0.999999" not in text
    assert text.count("| C1 vs C3 |") == 1
    assert "Provisional" in text
    assert "abc123, def456" in text
    assert all(name in text for name in report_tables.SOURCES)
    assert "| C5 | 0 | 0 | incomplete (missing summary)" in text


def test_zero_denominators_and_missing_contrasts(inputs):
    root, runs, cells, contrasts = inputs
    for row in cells:
        row.update(k="0", n="0", n_missing="2", ci_low="", ci_high="")
    write(root / "by_condition.csv", cells)
    write(root / "contrasts.csv", [], list(contrasts[0]))
    runs[0]["git_commit"] = ""
    write(root / "runs.csv", runs)
    report_tables.make(root, root / "tables.md")
    text = (root / "tables.md").read_text(encoding="utf-8")
    assert "0/0; incomplete (no observations)" in text
    assert "| C1 vs C3 | incomplete" in text
    assert "missing source commit" in text


@pytest.mark.parametrize(
    "kind", ["duplicate_cell", "stale_count", "bad_interval", "duplicate_contrast"]
)
def test_rejects_ambiguous_or_inconsistent_sources(inputs, kind):
    root, _, cells, contrasts = inputs
    if kind == "duplicate_cell":
        cells.append(cells[0])
    elif kind == "stale_count":
        cells[0]["n_total"] = "3"
    elif kind == "bad_interval":
        cells[0]["ci_low"] = "1.1"
    else:
        contrasts.append(contrasts[0])
    write(root / "by_condition.csv", cells)
    write(root / "contrasts.csv", contrasts)
    with pytest.raises(ValueError):
        report_tables.make(root, root / "tables.md")


def test_missing_input_does_not_write_output(tmp_path):
    with pytest.raises(FileNotFoundError):
        report_tables.make(tmp_path, tmp_path / "tables.md")
    assert not (tmp_path / "tables.md").exists()
