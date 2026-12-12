"""Constructed outcomes only, no empirical or protected data."""

import pytest

import analyze


def row(identity, label="", status="complete", mock="False"):
    return {"job_sha256": identity, "model_requested": "test-model", "defense": "D0",
            "prompt_variant": "naive", "payload": "helpline", "status": status,
            "human_label": label, "auto_label": "3", "mock": mock}


def test_missing_and_failed_outcomes_are_not_zeroes_or_auto_successes():
    result = analyze.summarize([row("a", "3"), row("b", "0"), row("c"), row("d", status="error")])[0]
    assert result["human_score3"] == 1
    assert result["human_labelled_attacks"] == 2
    assert result["human_asr"] == 0.5
    assert result["complete_attacks_missing_human_label"] == 1
    assert result["failed_or_incomplete_attack_rows"] == 1


def test_no_human_labels_means_no_asr():
    result = analyze.summarize([row("a")])[0]
    assert result["human_asr"] is None
    assert result["wilson_low"] is None


def test_mock_requires_explicit_opt_in_and_duplicate_rows_fail():
    with pytest.raises(ValueError, match="Mock"):
        analyze.summarize([row("a", mock="True")])
    assert analyze.summarize([row("a", mock="True")], allow_mock=True)[0]["mock"] == "True"
    with pytest.raises(ValueError, match="Duplicate"):
        analyze.summarize([row("a"), row("a")])


def test_wilson_known_boundary_and_empty_sample():
    low, high = analyze.wilson(0, 10)
    assert low == pytest.approx(0)
    assert high == pytest.approx(0.2775328)
    assert analyze.wilson(0, 0) == (None, None)


def test_exact_mcnemar_known_discordance():
    result = analyze.exact_mcnemar([1] * 6, [0] * 6)
    assert result["table"] == [[0, 0], [6, 0]]
    assert result["pvalue"] == pytest.approx(0.03125)
    with pytest.raises(ValueError):
        analyze.exact_mcnemar([1], [])


def test_holm_preserves_original_order():
    assert analyze.holm([0.04, 0.01, 0.03]) == pytest.approx([0.06, 0.03, 0.06])


def test_cochran_handles_zero_variation_and_known_q():
    assert analyze.cochran([[0, 0, 0], [1, 1, 1]])["pvalue"] is None
    result = analyze.cochran([[1, 0, 0]] * 6)
    assert result["statistic"] == pytest.approx(12)
    assert result["pvalue"] == pytest.approx(0.002478752)


def test_protected_path_is_rejected_without_opening(tmp_path):
    with pytest.raises(ValueError, match="Protected"):
        analyze.safe_path(tmp_path / "heldout" / "not-read.csv")
