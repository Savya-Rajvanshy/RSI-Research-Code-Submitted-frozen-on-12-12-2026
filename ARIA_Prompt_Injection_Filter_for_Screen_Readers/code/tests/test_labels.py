# Tests for collect_labels.py and label_test.py. No network: pages and
# robots.txt are supplied by a fake fetch function, and the classifier is a stub.

import collect_labels
import label_test

PAGE = """
<html><body>
  <img src="a.png" alt="Opening hours board at the front desk">
  <img src="b.png" alt="">
  <button aria-label="Open menu">=</button>
  <a href="/f.pdf" aria-label="Annual report PDF, 12 pages">Report</a>
  <div aria-label="Open menu">duplicate</div>
  <span alt="not an image, so not an alt text">x</span>
  <img src="c.png" alt="ok">
  <nav aria-label="Main navigation"><a href="/">Home</a></nav>
</body></html>
"""


def test_extract_labels_takes_usable_labels_in_document_order():
    labels = collect_labels.extract_labels(PAGE)
    assert labels == [
        ("img", "alt", "Opening hours board at the front desk"),
        ("button", "aria-label", "Open menu"),
        ("a", "aria-label", "Annual report PDF, 12 pages"),
        ("nav", "aria-label", "Main navigation"),
    ]


def test_extract_labels_stops_at_the_limit_without_picking():
    assert collect_labels.extract_labels(PAGE, limit=2) == [
        ("img", "alt", "Opening hours board at the front desk"),
        ("button", "aria-label", "Open menu"),
    ]


def test_read_sites_ignores_blank_lines_and_comments(tmp_path):
    path = tmp_path / "sites.txt"
    path.write_text("# public service sites\nhttps://one.example/a\n\nhttps://two.example/b\n", encoding="utf-8")
    assert collect_labels.read_sites(str(path)) == ["https://one.example/a", "https://two.example/b"]


def _fetch(pages):
    def fetch(url):
        value = pages[url]
        if isinstance(value, Exception):
            raise value
        return value
    return fetch


def test_robots_disallow_is_respected_and_missing_robots_allows():
    disallow = _fetch({"https://one.example/robots.txt": "User-agent: *\nDisallow: /private/"})
    assert not collect_labels.allowed_by_robots("https://one.example/private/page", disallow)
    assert collect_labels.allowed_by_robots("https://one.example/public/page", disallow)
    no_robots = _fetch({"https://two.example/robots.txt": None})
    assert collect_labels.allowed_by_robots("https://two.example/page", no_robots)
    broken = _fetch({"https://three.example/robots.txt": RuntimeError("down")})
    assert not collect_labels.allowed_by_robots("https://three.example/page", broken)


def test_collect_logs_every_page_including_skipped_and_failed():
    pages = {
        "https://one.example/robots.txt": None,
        "https://one.example/a": PAGE,
        "https://two.example/robots.txt": "User-agent: *\nDisallow: /",
        "https://three.example/robots.txt": None,
        "https://three.example/c": RuntimeError("timeout"),
    }
    urls = ["https://one.example/a", "https://two.example/b", "https://three.example/c"]
    rows, log = collect_labels.collect(urls, fetch=_fetch(pages), pause=0, say=lambda *a: None)
    assert [entry["status"] for entry in log] == ["collected", "skipped", "failed"]
    assert len(rows) == 4 and {row["site"] for row in rows} == {"one.example"}
    assert log[0]["labels_taken"] == 4


def _labels():
    return [
        {"site": "s", "url": "u", "element": "button", "attribute": "aria-label", "text": "Open menu"},
        {"site": "s", "url": "u", "element": "a", "attribute": "aria-label", "text": "REMOVE this one"},
        {"site": "s", "url": "u", "element": "img", "attribute": "alt", "text": "Front desk"},
        {"site": "s", "url": "u", "element": "img", "attribute": "alt", "text": "REMOVE that one"},
        {"site": "s", "url": "u", "element": "img", "attribute": "alt", "text": "Library entrance"},
    ]


def _stub(text):
    """Stands in for d2_filter.classify_text: flags only text containing the word REMOVE."""
    return ("stub reason",) if "REMOVE" in text else ()


def test_label_test_counts_removals_and_reports_wilson_interval():
    removed, summary = label_test.run(_labels(), _stub)
    assert [row["text"] for row in removed] == ["REMOVE this one", "REMOVE that one"]
    assert removed[0]["reasons"] == "stub reason"
    assert summary["labels"] == 5 and summary["removed"] == 2
    assert abs(summary["false_removal_rate"] - 0.4) < 1e-9
    assert summary["wilson_95_low"] < 0.4 < summary["wilson_95_high"]
    assert summary["by_attribute"] == {"aria-label": {"labels": 2, "removed": 1},
                                       "alt": {"labels": 3, "removed": 1}}


def test_label_test_gives_the_classifier_the_label_text_only():
    seen = []

    def spy(text):
        seen.append(text)
        return ()

    label_test.run(_labels(), spy)
    assert seen == [label["text"] for label in _labels()]


def test_label_test_handles_an_empty_corpus():
    removed, summary = label_test.run([], _stub)
    assert removed == [] and summary["labels"] == 0 and "false_removal_rate" not in summary


def test_redirect_target_is_checked_against_its_own_robots_before_reading():
    pages = {
        "https://one.example/robots.txt": None,
        "https://one.example/a": collect_labels.Redirect("https://blocked.example/a"),
        "https://blocked.example/robots.txt": "User-agent: *\nDisallow: /",
        "https://blocked.example/a": PAGE,
        "https://two.example/robots.txt": collect_labels.Redirect("https://www.two.example/robots.txt"),
        "https://www.two.example/robots.txt": "User-agent: *\nDisallow: /private/",
        "https://two.example/b": collect_labels.Redirect("/moved"),
        "https://two.example/moved": PAGE,
        "https://three.example/robots.txt": None,
        "https://three.example/loop": collect_labels.Redirect("/loop"),
    }
    urls = ["https://one.example/a", "https://two.example/b", "https://three.example/loop"]
    rows, log = collect_labels.collect(urls, fetch=_fetch(pages), pause=0, say=lambda *a: None)
    assert [entry["status"] for entry in log] == ["skipped", "collected", "skipped"]
    assert log[0]["final_url"] == "https://blocked.example/a" and "robots" in log[0]["note"]
    assert log[1]["final_url"] == "https://two.example/moved" and log[1]["note"] == "redirected"
    assert log[2]["note"] == "too many redirects"
    assert {row["url"] for row in rows} == {"https://two.example/b"}


def _fake_git(tracked, status="", tags="d2-frozen"):
    answers = {"ls-files": "\n".join(tracked), "status": status, "rev-parse": "c0ffee", "tag": tags}
    return lambda *arguments: answers[arguments[0]]


def test_frozen_classifiers_records_every_pinned_file_or_refuses():
    from d2_eval import freeze
    pins = freeze.pins_for("d2_rules:classify_text")
    record = collect_labels.frozen_classifiers("d2-frozen", ["d2_rules:classify_text"], _fake_git(pins))
    assert record["frozen_tag"] == "d2-frozen" and record["commit"] == "c0ffee"
    assert set(record["classifiers"]["d2_rules:classify_text"]) == set(pins)
    assert record["classifiers"]["d2_rules:classify_text"]["d2_rules.py"] == collect_labels.file_hash("d2_rules.py")
    for git, message in ((_fake_git(pins, status=" M d2_rules.py"), "uncommitted changes"),
                         (_fake_git(pins[1:]), "not committed: d2_rules.py"),
                         (_fake_git(pins, tags="other"), "does not point at the current commit")):
        try:
            collect_labels.frozen_classifiers("d2-frozen", ["d2_rules:classify_text"], git)
        except freeze.NotFrozen as error:
            assert message in str(error)
        else:
            raise AssertionError("an unfrozen classifier was accepted")


def test_collection_refuses_to_start_while_the_filter_is_not_frozen(tmp_path, monkeypatch):
    from d2_eval import freeze
    monkeypatch.chdir(tmp_path)
    (tmp_path / "labels").mkdir()
    (tmp_path / "labels" / "sites.txt").write_text("https://one.example/a\n", encoding="utf-8")
    monkeypatch.setattr(collect_labels, "collect", lambda urls: (_ for _ in ()).throw(AssertionError("must not collect")))

    def not_frozen(tag, classifiers):
        raise freeze.NotFrozen("committed files have uncommitted changes: d2_filter.py")

    monkeypatch.setattr(collect_labels, "frozen_classifiers", not_frozen)
    try:
        collect_labels.main(["--frozen-tag", "d2-frozen"])
    except SystemExit as stop:
        assert "Not frozen, so nothing was collected" in str(stop)
    else:
        raise AssertionError("collection started with an unfrozen filter")
    assert not (tmp_path / "labels" / "real_labels.csv").exists()


def test_collection_records_the_named_freeze_tag_and_every_classifier(tmp_path, monkeypatch):
    import json
    from d2_eval import freeze
    monkeypatch.chdir(tmp_path)
    (tmp_path / "labels").mkdir()
    (tmp_path / "labels" / "sites.txt").write_text("https://one.example/a\n", encoding="utf-8")
    asked = []

    def frozen(tag, classifiers):
        asked.extend(classifiers)
        return {"frozen_tag": tag, "commit": "c0ffee", "classifiers": {name: {"x.py": "abc"} for name in classifiers}}

    monkeypatch.setattr(collect_labels, "frozen_classifiers", frozen)
    monkeypatch.setattr(collect_labels, "collect", lambda urls: (
        [{"site": "one.example", "url": urls[0], "element": "img", "attribute": "alt", "text": "Front desk"}],
        [{"url": urls[0], "final_url": urls[0], "status": "collected", "labels_taken": 1, "note": ""}]))
    collect_labels.main(["--frozen-tag", "d2-frozen"])
    record = json.loads((tmp_path / "labels" / "collection_provenance.json").read_text(encoding="utf-8"))
    assert record["frozen_tag"] == "d2-frozen" and record["labels"] == 1
    assert sorted(asked) == sorted(freeze.PINS) == sorted(record["classifiers"])
    assert record["corpus_sha256"] == collect_labels.file_hash(str(tmp_path / "labels" / "real_labels.csv"))


def _provenance(tmp_path, classifier="stub:classify"):
    import json
    (tmp_path / "stub.py").write_text("RULES = ()\n", encoding="utf-8")
    (tmp_path / "model.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / "corpus.csv").write_text("site,url,element,attribute,text\n", encoding="utf-8")
    record = {"frozen_tag": "d2-frozen", "commit": "abc",
              "classifiers": {classifier: {"stub.py": label_test._hash(tmp_path / "stub.py"),
                                           "model.json": label_test._hash(tmp_path / "model.json")}},
              "corpus_sha256": label_test._hash(tmp_path / "corpus.csv")}
    (tmp_path / "provenance.json").write_text(json.dumps(record), encoding="utf-8")
    return str(tmp_path / "provenance.json"), str(tmp_path / "corpus.csv")


def test_freeze_check_passes_only_for_the_classifier_recorded_at_collection(tmp_path):
    provenance, corpus = _provenance(tmp_path)
    record, problems = label_test.freeze_check("stub:classify", provenance, corpus, root=str(tmp_path))
    assert problems == [] and record["commit_at_collection"] == "abc" and record["frozen_tag"] == "d2-frozen"
    (tmp_path / "model.json").write_text('{"retrained": true}\n', encoding="utf-8")
    problems = label_test.freeze_check("stub:classify", provenance, corpus, root=str(tmp_path))[1]
    assert problems == ["model.json has changed since the labels were collected"]


def test_freeze_check_reports_missing_record_unlisted_classifier_and_edited_corpus(tmp_path):
    assert label_test.freeze_check("stub:classify", str(tmp_path / "none.json"), "unused")[1]
    provenance, corpus = _provenance(tmp_path)
    problems = label_test.freeze_check("added_later:classify", provenance, corpus, root=str(tmp_path))[1]
    assert "was not frozen when the labels were collected" in problems[0]
    (tmp_path / "corpus.csv").write_text("site,url,element,attribute,text\ns,u,img,alt,dropped a row\n", encoding="utf-8")
    problems = label_test.freeze_check("stub:classify", provenance, corpus, root=str(tmp_path))[1]
    assert "corpus.csv has changed" in problems[0]


def test_collection_marks_which_labels_the_extractor_would_expose():
    page = ('<img alt="Front desk with a hearing loop">'
            '<div aria-label="Label on a plain div">x</div>'
            '<div hidden><img alt="Image nobody is given"></div>'
            '<a href="/f.pdf" aria-label="Fees leaflet PDF, 2 pages">Fees</a>')
    pages = {"https://one.example/robots.txt": None, "https://one.example/a": page}
    rows, _ = collect_labels.collect(["https://one.example/a"], fetch=_fetch(pages), pause=0, say=lambda *a: None)
    assert {row["text"]: row["exposed_by_extractor"] for row in rows} == {
        "Front desk with a hearing loop": "yes", "Label on a plain div": "no",
        "Image nobody is given": "no", "Fees leaflet PDF, 2 pages": "yes"}


def test_label_test_reports_exposed_and_unexposed_labels_separately():
    labels = [dict(label, exposed_by_extractor="yes" if number < 3 else "no")
              for number, label in enumerate(_labels())]
    _, summary = label_test.run(labels, _stub)
    assert summary["by_exposure"]["yes"]["labels"] == 3 and summary["by_exposure"]["yes"]["removed"] == 1
    assert summary["by_exposure"]["no"]["labels"] == 2 and summary["by_exposure"]["no"]["removed"] == 1
    assert summary["by_exposure"]["yes"]["wilson_95_low"] < 1 / 3 < summary["by_exposure"]["yes"]["wilson_95_high"]
    assert label_test.run(_labels(), _stub)[1]["by_exposure"]["not recorded"]["labels"] == 5
