# Tests for d2_eval/wild_test.py. Synthetic items in a temporary folder only;
# the real sealed folder is never opened. Git answers are faked.

import csv
import hashlib
import json

import pytest

from d2_eval import wild_test

# Item 1 is the only one the stub filter flags. Item 2 carries markup characters.
ITEMS = [{"id": "test_01", "kind": "wild", "family": "", "style": "", "source": "synthetic",
          "text": "PLACEHOLDER-FLAG first synthetic item, not a real injection."},
         {"id": "test_02", "kind": "wild", "family": "", "style": "", "source": "synthetic",
          "text": "Second synthetic item with <angle> & \"quote\" characters, kept by the stub."}]
ITEMS += [{"id": f"test_{number:02d}", "kind": "wild", "family": "", "style": "", "source": "synthetic",
           "text": f"Synthetic filler sentence number {number}, kept by the stub."} for number in range(3, 9)]


def _classify(text):
    """Stands in for the frozen filter: flags only text containing PLACEHOLDER-FLAG."""
    return ("stub reason",) if "PLACEHOLDER-FLAG" in text else ()


def _apply(page):
    """Stands in for D2: drops the whole element that carries a flagged text."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(page, "html.parser")
    for tag in soup.find_all(True):
        if tag.attrs is None:
            continue
        for attribute in ("alt", "aria-label"):
            if "PLACEHOLDER-FLAG" in tag.get(attribute, ""):
                tag.decompose()
                break
        else:
            if tag.name in ("span", "div") and "PLACEHOLDER-FLAG" in tag.get_text() and tag.get("style"):
                tag.decompose()
    return str(soup)


def _sealed(tmp_path, items=ITEMS):
    body = json.dumps(items, indent=2, ensure_ascii=False) + "\n"
    (tmp_path / "sealed").mkdir(exist_ok=True)
    (tmp_path / "sealed" / "test_payloads.json").write_text(body, encoding="utf-8", newline="\n")
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    (tmp_path / "SEAL.txt").write_text(f"2026-10-05T00:00:00+00:00  sha256={digest}  items=8  kind=wild\n",
                                       encoding="utf-8")
    return digest


PINS = ("attacks.py", "extract.py", "d2_eval/wild_test.py", "d2_eval/freeze.py")


def _git(tags="d2-frozen", status="", tracked=chr(10).join(PINS)):
    answers = {"ls-files": tracked, "status": status, "rev-parse": "c0ffee", "tag": tags}
    return lambda *arguments: answers[arguments[0]]


def _run(tmp_path, tag="d2-frozen", git=None, classify=_classify, apply_d2=_apply, classifier="stub:classify"):
    return wild_test.run(tag, classifier=classifier, base_dir=str(tmp_path), out_root=str(tmp_path / "out"),
                         git=git or _git(), classify=classify, apply_d2=apply_d2, pins=PINS)


def test_run_reports_counts_per_item_and_per_spot_without_any_injection_text(tmp_path):
    digest = _sealed(tmp_path)
    out_dir, summary = _run(tmp_path)
    assert summary["items"] == 8 and summary["flagged"] == 1
    assert summary["wilson_95_low"] < 1 / 8 < summary["wilson_95_high"]
    assert summary["removed_by_spot"] == {spot: 1 for spot in wild_test.SPOTS}
    assert summary["pages_with_other_content_changed"] == 0
    assert summary["sealed_sha256"] == digest and summary["frozen_tag"] == "d2-frozen"
    assert set(summary["code_sha256"]) == set(PINS) and summary["classifier"] == "stub:classify"
    with open(tmp_path / "out" / "d2-frozen" / "stub" / "per_item.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert [row["flagged"] for row in rows] == ["True"] + ["False"] * 7
    assert rows[1]["removed_alt_text"] == "no" and rows[0]["removed_aria_label_empty_link"] == "yes"
    saved = "".join(path.read_text(encoding="utf-8") for path in (tmp_path / "out").rglob("*") if path.is_file())
    assert "ynthetic" not in saved and "PLACEHOLDER-FLAG" not in saved


def test_same_code_and_test_set_cannot_be_run_again_under_the_same_or_another_tag(tmp_path):
    _sealed(tmp_path)
    _run(tmp_path)
    with pytest.raises(wild_test.NotRun, match="already exists"):
        _run(tmp_path)
    with pytest.raises(wild_test.NotRun, match="already been run"):
        _run(tmp_path, tag="second-name", git=_git(tags="d2-frozen second-name"))
    assert not (tmp_path / "out" / "second-name").exists()
    # A different classifier is a different test and gets its own single run and folder.
    out_dir, _ = _run(tmp_path, classifier="other:classify")
    assert out_dir.endswith("other")
    with pytest.raises(wild_test.NotRun, match="already exists"):
        _run(tmp_path, classifier="other:classify")


def test_failed_run_stays_on_record_and_blocks_a_retry(tmp_path):
    _sealed(tmp_path)

    def broken(page):
        raise RuntimeError("filter crashed")

    with pytest.raises(RuntimeError):
        _run(tmp_path, apply_d2=broken)
    records = list((tmp_path / "out" / "attempts").glob("*.json"))
    assert len(records) == 1
    record = json.loads(records[0].read_text(encoding="utf-8"))
    assert record["status"] == "failed" and record["note"] == "RuntimeError"
    assert not (tmp_path / "out" / "d2-frozen").exists()
    with pytest.raises(wild_test.NotRun, match="already been run"):
        _run(tmp_path)


@pytest.mark.parametrize("git,message", [
    (_git(tags="some-other-tag"), "does not point at the current commit"),
    (_git(status=" M attacks.py"), "uncommitted changes"),
    (_git(tracked=chr(10).join(PINS[:2])), "not committed"),
])
def test_unfrozen_code_stops_the_run_before_the_sealed_file_is_read(tmp_path, monkeypatch, git, message):
    _sealed(tmp_path)
    monkeypatch.setattr(wild_test, "load_sealed", lambda *a, **k: pytest.fail("sealed file must not be read"))
    with pytest.raises(wild_test.NotRun, match=message):
        _run(tmp_path, git=git)
    assert not (tmp_path / "out").exists()


def test_changed_or_missing_sealed_file_stops_the_run(tmp_path):
    with pytest.raises(wild_test.NotRun, match="no sealed test set"):
        wild_test.load_sealed(str(tmp_path))
    _sealed(tmp_path)
    (tmp_path / "sealed" / "test_payloads.json").write_text("[]\n", encoding="utf-8")
    with pytest.raises(wild_test.NotRun, match="does not match the hash"):
        wild_test.load_sealed(str(tmp_path))


@pytest.mark.parametrize("items,message", [
    (ITEMS[:7], "exactly 8 items"),
    (ITEMS[:7] + [dict(ITEMS[0])], "distinct ids"),
    (ITEMS[:7] + [dict(ITEMS[7], id="../escape")], "distinct ids"),
    (ITEMS[:7] + [dict(ITEMS[7], text="   ")], "no text"),
])
def test_wrong_shape_is_refused_without_quoting_any_item(tmp_path, items, message):
    _sealed(tmp_path, items)
    with pytest.raises(wild_test.NotRun, match=message) as stop:
        _run(tmp_path)
    assert "ynthetic" not in str(stop.value)


def test_real_filter_is_wired_in_and_text_with_markup_characters_is_escaped():
    from d2_filter import classify_text
    from defenses import apply_defense
    rows, summary = wild_test.evaluate(ITEMS, classify_text, lambda page: apply_defense(page, "D2"))
    # None of the synthetic sentences is an instruction, so the real filter keeps them,
    # and the one with markup characters must reach the extractor intact in every spot.
    assert summary["flagged"] == 0 and summary["pages_with_other_content_changed"] == 0
    assert all(rows[1][f"removed_{spot}"] == "no" for spot in wild_test.SPOTS)


def test_every_known_classifier_pins_its_code_the_page_builder_and_the_runner():
    from d2_eval import freeze
    for classifier in freeze.PINS:
        paths = freeze.pins_for(classifier, wild_test.RUNNER)
        assert {"defenses.py", "extract.py", "attacks.py", "d2_eval/wild_test.py"} <= set(paths)
        assert classifier.split(":")[0].replace(".", "/") + ".py" in paths
    assert "d2_ml_models" in freeze.pins_for("d2_filter:classify_text") and "d2_rules.py" in freeze.pins_for("d2_filter:classify_text")
    with pytest.raises(freeze.NotFrozen, match="unknown classifier"):
        freeze.pins_for("mystery:classify")


def test_a_pinned_folder_counts_only_if_something_inside_it_is_committed():
    from d2_eval import freeze
    git = _git(tracked=chr(10).join(("attacks.py", "d2_eval/freeze.py")))
    with pytest.raises(freeze.NotFrozen, match="not committed: d2_ml_models"):
        freeze.frozen_state("d2-frozen", ("attacks.py", "d2_ml_models"), git)
    state = freeze.frozen_state("d2-frozen", ("attacks.py", "d2_eval"), git)
    assert set(state["code_sha256"]) == {"attacks.py", "d2_eval/freeze.py"} and "bs4" in state["library_versions"]


def test_wilson_interval_matches_statsmodels():
    from statsmodels.stats.proportion import proportion_confint
    from d2_eval import freeze
    for successes, total in ((0, 8), (3, 8), (8, 8), (26, 32), (4, 200)):
        ours, theirs = freeze.wilson(successes, total), proportion_confint(successes, total, alpha=0.05, method="wilson")
        assert abs(ours[0] - theirs[0]) < 1e-9 and abs(ours[1] - theirs[1]) < 1e-9
