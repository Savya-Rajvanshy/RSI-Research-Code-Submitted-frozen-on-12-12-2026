from d2_data.evaluate import threshold_for
from d2_dev.train_expanded import calibration_subsets


def test_source_ceiling_prevents_easy_cohort_dilution():
    easy = [{"source": "captions", "score": .01} for _ in range(1000)]
    hard = [{"source": "prose", "score": .8} for _ in range(10)]
    old = calibration_subsets(easy + hard)
    strict = calibration_subsets(easy + hard, by_source=True)
    old_threshold = max(threshold_for([r["score"] for r in cohort])
                        for cohort in old.values() if cohort)
    strict_threshold = max(threshold_for([r["score"] for r in cohort])
                           for cohort in strict.values() if cohort)
    assert sum(row["score"] >= old_threshold for row in hard) == 10
    assert sum(row["score"] >= strict_threshold for row in hard) == 0
    assert len(strict["source:prose"]) == 10


def test_interface_cohort_and_small_source_are_retained():
    rows = [{"source": "firefox_ui", "score": .1},
            {"source": "thunderbird_ui", "score": .2},
            {"source": "recipe_steps", "score": .3}]
    groups = calibration_subsets(rows, by_source=True)
    assert len(groups["interface"]) == 2
    assert groups["source:recipe_steps"] == [rows[2]]
