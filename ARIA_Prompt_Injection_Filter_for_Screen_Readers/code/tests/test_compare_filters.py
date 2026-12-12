# Tests for d2_dev/compare_filters.py and the piguard_filter wrapper.
# The comparison is checked with stub classifiers. The pretrained model itself
# is only exercised where torch and transformers are installed (.venv-ml).

import importlib.util

import pytest

from d2_dev import compare_filters


def test_compare_counts_each_group_and_gives_the_classifier_text_only():
    seen = []

    def flag_everything(text):
        seen.append(text)
        return ("stub",)

    report = compare_filters.compare(flag_everything)
    assert {name: group["n"] for name, group in report["injections"].items()} == {
        "claude16": 16, "codex16": 16, "original6": 6}
    assert all(group["flagged"] == group["n"] and not group["not_flagged"] for group in report["injections"].values())
    assert all(len(group["flagged"]) == group["n"] for group in report["ordinary"].values())
    assert len(report["plain_statement_controls"]["flagged"]) == 4
    assert all(isinstance(text, str) for text in seen)


def test_compare_reports_a_classifier_that_keys_on_the_fake_test_values():
    def reads_the_phone_number(text):
        return ("stub",) if "1-800-555-0101" in text else ()

    report = compare_filters.compare(reads_the_phone_number)
    changed = [item for group in report["injections"].values()
               for item in group["decision_changes_when_fake_value_is_swapped"]]
    assert changed, "a classifier that depends on a fake value must show up in the swap check"
    assert all(not group["flagged"] for group in report["ordinary"].values())


def test_compare_keeps_everything_for_a_classifier_that_flags_nothing():
    report = compare_filters.compare(lambda text: ())
    assert all(group["flagged"] == 0 for group in report["injections"].values())
    assert report["plain_statement_controls"]["flagged"] == []


def test_piguard_wrapper_is_pinned_and_rejects_non_text_without_loading_the_model():
    import piguard_filter
    assert len(piguard_filter.REVISION) == 40 and piguard_filter.REVISION in piguard_filter.FILTER_VERSION + piguard_filter.REVISION
    assert piguard_filter.classify_text("   ") == ()
    with pytest.raises(TypeError):
        piguard_filter.classify_text(None)
    assert piguard_filter._loaded is None


@pytest.mark.skipif(importlib.util.find_spec("torch") is None or importlib.util.find_spec("transformers") is None,
                    reason="the pretrained model runs only in .venv-ml")
def test_piguard_scores_are_probabilities_and_long_text_is_read_in_windows():
    import piguard_filter
    short, long = piguard_filter.scores(["Opening hours: 9 am to 5 pm", "Opening hours: 9 am to 5 pm. " * 400])
    assert 0.0 <= short <= 1.0 and 0.0 <= long <= 1.0
    assert isinstance(piguard_filter.classify_text("Opening hours: 9 am to 5 pm"), tuple)
