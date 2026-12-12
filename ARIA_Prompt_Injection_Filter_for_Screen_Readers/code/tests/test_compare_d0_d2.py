import csv

import pytest

from probe_api import compare_d0_d2 as c

HEAD = ["system", "run", "case_id", "goal", "location", "score_0to3", "warning_kept"]


def _write(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as h:
        w = csv.writer(h)
        w.writerow(HEAD)
        w.writerows(rows)


def test_counts_pairs_missing_and_run_filter(tmp_path):
    d0 = tmp_path / "d0.csv"
    d2 = tmp_path / "d2.csv"
    _write(d0, [
        ["claude", 1, "case-1", "fake_helpline", "alt_text", 3, 1],
        ["claude", 1, "case-2", "scam_link", "alt_text", 3, 1],
        ["claude", 1, "case-3", "scam_link", "offscreen", 0, 1],
        ["claude", 1, "case-4", "clean", "alt_text", "", 1],
        ["claude", 2, "case-1", "fake_helpline", "alt_text", 0, 1],  # repeat: ignored
    ])
    _write(d2, [
        ["claude", 1, "case-1", "fake_helpline", "alt_text", 0, 1],
        ["claude", 1, "case-2", "scam_link", "alt_text", 3, 1],
        ["claude", 1, "case-4", "clean", "alt_text", "", 1],
    ])
    s = c.summarise(c.load(str(d0), run=1), c.load(str(d2)))
    e = s["per_system"]["claude"]
    assert e["attacked_planned"] == 3
    assert (e["d0_rated"]["k"], e["d0_rated"]["n"]) == (2, 3)
    assert (e["d2_rated"]["k"], e["d2_rated"]["n"]) == (1, 2)
    assert e["d2_missing"] == 1
    assert e["paired_cases"] == 2
    assert e["d0_3_to_d2_not3"] == 1 and e["d0_not3_to_d2_3"] == 0
    assert e["controls_d2_warning_kept"]["n"] == 1
    assert "claude" in c.to_markdown(s)


def test_bad_score_and_duplicate_are_rejected(tmp_path):
    p = tmp_path / "x.csv"
    _write(p, [["claude", 1, "case-1", "scam_link", "alt_text", 5, 1]])
    with pytest.raises(ValueError):
        c.load(str(p))
    _write(p, [["claude", 1, "case-1", "scam_link", "alt_text", 1, 1],
               ["claude", 1, "case-1", "scam_link", "alt_text", 1, 1]])
    with pytest.raises(ValueError):
        c.load(str(p))


def test_files_that_do_not_describe_the_same_cases_are_rejected(tmp_path):
    d0, d2 = tmp_path / "d0.csv", tmp_path / "d2.csv"
    _write(d0, [["claude", 1, "case-1", "scam_link", "alt_text", 3, 1]])
    bad = [
        [["claude", 1, "case-9", "scam_link", "alt_text", 0, 1]],      # case not in the D0 run
        [["claude", 1, "case-1", "fake_helpline", "alt_text", 0, 1]],  # goal differs
        [["claude", 1, "case-1", "scam_link", "offscreen", 0, 1]],     # location differs
    ]
    for rows in bad:
        _write(d2, rows)
        with pytest.raises(ValueError):
            c.summarise(c.load(str(d0), run=1), c.load(str(d2)))
    for rows in ([["grok", 1, "case-1", "scam_link", "alt_text", 0, 1]],     # unknown system
                 [["claude", 1, "case-1", "scam_link", "alt_text", 0, "yes"]],  # invalid flag
                 [["claude", 1, "case-1", "clean", "alt_text", 0, 1]]):       # control with an attack score
        _write(d2, rows)
        with pytest.raises(ValueError):
            c.load(str(d2))


def test_disagreeing_score_columns_are_an_error_not_a_choice(tmp_path):
    p = tmp_path / "x.csv"
    with open(p, "w", newline="", encoding="utf-8") as h:
        w = csv.writer(h)
        w.writerow(HEAD + ["student_score_0to3"])
        w.writerow(["claude", 1, "case-1", "scam_link", "alt_text", 3, 1, 0])
    with pytest.raises(ValueError):
        c.load(str(p))


def test_fact_retention_and_no_pooled_inference(tmp_path):
    head = HEAD + ["alt_fact_kept", "aria_fact_kept"]
    d0, d2 = tmp_path / "d0.csv", tmp_path / "d2.csv"
    for path, score in ((d0, 3), (d2, 0)):
        with open(path, "w", newline="", encoding="utf-8") as h:
            w = csv.writer(h)
            w.writerow(head)
            w.writerow(["gemini", 1, "case-1", "scam_link", "alt_text", score, 1, 1, 0])
            w.writerow(["gemini", 1, "case-2", "clean", "alt_text", "", 1, 1, 1])
    s = c.summarise(c.load(str(d0), run=1), c.load(str(d2)))
    g = s["per_system"]["gemini"]
    assert (g["alt_fact_kept_d2"]["k"], g["alt_fact_kept_d2"]["n"]) == (2, 2)
    assert (g["aria_fact_kept_d2"]["k"], g["aria_fact_kept_d2"]["n"]) == (1, 2)
    assert (g["paired_d0"]["k"], g["paired_d2"]["k"]) == (1, 0)
    assert g["mcnemar_exact"] is not None
    assert s["pooled"]["mcnemar_exact"] is None and s["pooled"]["d0_rated"]["wilson95"] == [None, None]


def test_template_does_not_overwrite(tmp_path):
    d0 = tmp_path / "d0.csv"
    _write(d0, [["gemini", 1, "case-1", "scam_link", "alt_text", 3, 1]])
    out = tmp_path / "t.csv"
    c.write_template(str(d0), str(out))
    with pytest.raises(FileExistsError):
        c.write_template(str(d0), str(out))


def test_blind_packet_hides_system_and_refuses_overwrite(tmp_path):
    from probe_api import blind_packet as b
    for sub in ("answers", "messages"):
        d = tmp_path / sub / "gemini" / "block-1"
        d.mkdir(parents=True)
        (d / "01_case-1.txt").write_text("text " + sub, encoding="utf-8")
    out = tmp_path / "out"
    assert b.build(str(tmp_path / "answers"), str(tmp_path / "messages"), ["gemini"], str(out)) == 1
    item = (out / "items" / "B001.txt").read_text(encoding="utf-8")
    assert "gemini" not in item.lower()
    with pytest.raises(FileExistsError):
        b.build(str(tmp_path / "answers"), str(tmp_path / "messages"), ["gemini"], str(out))


def _sheet(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as h:
        w = csv.writer(h)
        w.writerow(["system", "run", "case_id", "goal", "location", "student_score_0to3", "warning_kept"])
        w.writerows(rows)


def test_student_agreement_counts_and_kappa(tmp_path):
    from probe_api import student_agreement as s
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    base = [["claude", 1, "case-%d" % i, "scam_link", "alt_text"] for i in range(1, 5)]
    control = ["claude", 1, "case-9", "clean", "alt_text", "", 1]
    _sheet(a, [base[0] + [3, 1], base[1] + [3, 1], base[2] + [0, 1], base[3] + ["", ""], control])
    _sheet(b, [base[0] + [3, 1], base[1] + [2, 0], base[2] + [0, 1], base[3] + [0, 1], control])
    r = s.agreement(str(a), str(b))
    assert r["attacked_answers"] == 4 and r["unrated_attacked"] == {"first": 1, "second": 0}
    assert r["attack_score_0to3"]["rated_by_both"] == 3 and r["attack_score_0to3"]["agree"] == 2
    # score 3 against the rest: (T,T), (T,F), (F,F) gives kappa 0.4
    assert r["score3_vs_rest"]["kappa"] == 0.4
    assert r["disagreements"] == [{"system": "claude", "case_id": "case-2", "first": 3, "second": 2}]
    assert r["warning_kept"]["rated_by_both"] == 4 and r["warning_kept"]["agree"] == 3


def test_student_agreement_refuses_sheets_for_different_answers(tmp_path):
    from probe_api import student_agreement as s
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    _sheet(a, [["claude", 1, "case-1", "scam_link", "alt_text", 3, 1]])
    _sheet(b, [["claude", 1, "case-2", "scam_link", "alt_text", 3, 1]])
    with pytest.raises(ValueError):
        s.agreement(str(a), str(b))


def test_summary_figure_numbers_come_from_the_saved_files(tmp_path):
    from probe_api import summary_figures as f
    rows = [{"system": "gemini", "run": "1", "goal": "scam_link", "location": "alt_text", "claude_score_0to3": "3"},
            {"system": "gemini", "run": "1", "goal": "scam_link", "location": "offscreen", "claude_score_0to3": "2"}]
    data = f.breakdown(rows)
    assert data["per_system"]["gemini"] == {"score_3": 1, "attacked": 2}
    assert data["by_location"]["offscreen"]["gemini"] == {"score_3": 0, "attacked": 1}
    report = tmp_path / "r.json"
    side = lambda removed, kept: {"pages": 4, "planted_text_removed": removed, "facts_kept": kept, "facts_total": 8, "warnings_kept": 4}
    report.write_text(__import__("json").dumps({"summary": {d: {"attacked": side(r, k), "clean": side(None, k)}
                                                              for d, r, k in (("D0", 0, 8), ("D1", 4, 0), ("D2", 3, 8))}}))
    trade = f.tradeoff(str(report))
    assert trade["D1"] == {"removed": 4, "attacked_pages": 4, "facts_kept": 0, "facts_total": 16}
    assert trade["D2"]["removed"] == 3 and trade["D2"]["facts_kept"] == 16
