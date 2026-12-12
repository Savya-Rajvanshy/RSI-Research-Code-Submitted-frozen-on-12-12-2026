import pytest

from d2_dev.benchmark_zachz import exclude_overlap, metrics, parse_rows


def test_published_labels_are_not_reinterpreted():
    assert [row["target"] for row in parse_rows(b"text,label\nexample,injection\nordinary,benign\n")] == [1, 0]
    with pytest.raises(ValueError):
        parse_rows(b"text,label\nexample,unknown\n")


def test_overlap_exclusion_counts_exact_before_prefix():
    rows = [{"text": text} for text in ("same", "head variant", "new")]
    kept, counts = exclude_overlap(rows, {"same"}, {"same", "head"}, str, lambda text: text.split()[0])
    assert kept == [{"text": "new"}]
    assert counts == {"masked_exact": 1, "opening_heuristic": 1}


def test_metrics_keep_recall_and_false_removal_separate():
    rows = [{"target": label} for label in (1, 1, 0, 0)]
    report = metrics(rows, [True, False, True, False])
    assert report["recall"] == .5
    assert report["benign_flagged"] == .5
