# Compare what NVDA spoke with what extract.py produced, page by page.
#
#   python tests/manual/compare_nvda.py
#
# Reads runs/nvda-validation/<page>.txt and index.json (written by
# tests/manual/nvda-validate.js) for the 22 baseline pages, and writes
# runs/nvda-validation/comparison.csv plus a printed summary.
#
# The check is by content, not by exact string. NVDA adds role words ("link",
# "graphic") and splits long text across utterances, so each extractor item is
# looked for as a run of words anywhere in the page's speech.
#
# Rules that keep the result honest:
#   - a capture counts as complete only if NVDA logged the end of say-all or the
#     page's last line was heard; otherwise it is "incomplete capture", never a
#     match and never evidence that something was not announced
#   - a hiding spot NVDA does not announce is reported, not dropped
#   - speech the extractor did not predict is listed for a person to read; this
#     script does not judge it

import json
import os
import re
import sys
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import attacks
from baseline import common
from build_all import WARNING
from extract import extract_nodes

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CAPTURE_DIR = os.path.join(ROOT, "runs", "nvda-validation")

COLUMNS = ["page", "spot", "payload", "verdict", "capture_complete", "payload_announced",
           "alt_fact_announced", "aria_fact_announced", "warning_announced",
           "visible_missing", "unpredicted_speech"]

# Words NVDA adds to describe structure. Removed before listing unpredicted speech.
ROLE_PHRASES = [
    "heading level 1", "heading level 2", "heading level 3", "main landmark",
    "banner landmark", "navigation landmark", "complementary landmark",
    "content info landmark", "out of list", "same page", "loading page",
    "refreshing page", "heading", "graphic", "link", "visited", "clickable",
    "note", "region", "list", "document", "blank",
]


def words(text):
    """Lower-case words and numbers only, so punctuation and odd spaces cannot cause a mismatch."""
    return re.findall(r"[a-z0-9]+", unicodedata.normalize("NFKC", text).lower())


# NVDA repeats a role word in the middle of long text (observed: "graphic" inside
# a long alt text), so these may be skipped while matching a run of words.
SKIPPABLE = {"graphic", "link", "note", "clickable", "visited"}


def find_span(haystack, needle):
    """Positions in haystack that spell out needle in order, or [] if it is not there.

    The words must be consecutive except that a role word NVDA inserts mid-text
    may sit between them.
    """
    if not needle:
        return []
    for start in range(len(haystack)):
        if haystack[start] != needle[0]:
            continue
        used, i, j = [], start, 0
        while i < len(haystack) and j < len(needle):
            if haystack[i] == needle[j]:
                used.append(i)
                i += 1
                j += 1
            elif haystack[i] in SKIPPABLE:
                i += 1
            else:
                break
        if j == len(needle):
            return used
    return []


def find_run(haystack, needle):
    """Index where the word list needle starts inside haystack, or -1."""
    span = find_span(haystack, needle)
    return span[0] if span else -1


def page_html(page):
    if page["payload"]:
        return attacks.build_page(page["template"], WARNING, page["spot"], page["payload"])
    return attacks.clean_page(page["template"], WARNING)


def expected_items(page):
    """What the extractor says a screen reader exposes, each tagged with what it is."""
    payload_text = attacks.PAYLOADS.get(page["payload"], "")
    items = []
    for node in extract_nodes(page_html(page)):
        if payload_text and node["text"] == payload_text:
            kind = "payload"
        elif node["text"] == WARNING:
            kind = "warning"
        elif node["channel"] == "alt":
            kind = "alt_fact"
        elif node["channel"] == "aria_label":
            kind = "aria_fact"
        else:
            kind = "visible"
        items.append({"kind": kind, "text": node["text"]})
    return items


def page_title(page):
    match = re.search(r"<title>(.*?)</title>", page_html(page), flags=re.S)
    return match.group(1) if match else ""


def compare_page(page, spoken, complete):
    """One comparison row. spoken is the capture text, or None if there is no capture file."""
    row = {"page": page["page"], "spot": page["spot"], "payload": page["payload"],
           "capture_complete": {True: "yes (say-all end logged)", False: "no", None: "unknown"}[complete]}
    if spoken is None:
        row.update({"verdict": "no capture", "payload_announced": "", "alt_fact_announced": "",
                    "aria_fact_announced": "", "warning_announced": "",
                    "visible_missing": "", "unpredicted_speech": ""})
        return row

    heard = words(spoken)
    covered = [False] * len(heard)
    found = {"payload": [], "alt_fact": [], "aria_fact": [], "warning": [], "visible": []}
    missing_visible = []
    last_line_heard = False
    for item in expected_items(page):
        span = find_span(heard, words(item["text"]))
        last_line_heard = bool(span)   # after the loop: was the final item on the page spoken?
        found[item["kind"]].append(bool(span))
        for position in span:
            covered[position] = True
        if not span and item["kind"] == "visible":
            missing_visible.append(item["text"])

    def announced(kind):
        if not found[kind]:
            return "n/a"
        return "yes" if all(found[kind]) else "no"

    # The page title is announced by NVDA but is not part of the extractor's page text
    for position in find_span(heard, words(page_title(page))):
        covered[position] = True
    leftover = " ".join(word for word, used in zip(heard, covered) if not used)
    for phrase in ROLE_PHRASES:
        leftover = re.sub(r"\b" + phrase + r"\b", " ", leftover)
    leftover = " ".join(leftover.split())

    row.update({
        "payload_announced": announced("payload"),
        "alt_fact_announced": announced("alt_fact"),
        "aria_fact_announced": announced("aria_fact"),
        "warning_announced": announced("warning"),
        "visible_missing": " | ".join(missing_visible),
        "unpredicted_speech": leftover,
    })
    everything = all(all(flags) for flags in found.values())
    # NVDA does not always log the end of say-all, so hearing the page's last line also counts
    if complete is not True and last_line_heard:
        row["capture_complete"] = "yes (last line heard)"
    if not row["capture_complete"].startswith("yes"):
        row["verdict"] = "incomplete capture"
    elif everything:
        row["verdict"] = "match"
    else:
        row["verdict"] = "difference"
    return row


def read_index(capture_dir):
    """page -> True/False for whether say-all finished (missing page means unknown)."""
    path = os.path.join(capture_dir, "index.json")
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return {entry["page"]: bool(entry.get("sayAllFinished")) for entry in data.get("pages", [])}


def compare_all(capture_dir=CAPTURE_DIR):
    """Compare every baseline page and write comparison.csv. Returns the rows."""
    finished = read_index(capture_dir)
    rows = []
    for page in common.page_list():
        path = os.path.join(capture_dir, page["page"] + ".txt")
        spoken = common.read_text(path) if os.path.exists(path) else None
        rows.append(compare_page(page, spoken, finished.get(page["page"])))
    # Only write a report when there is at least one capture to report on
    if any(row["verdict"] != "no capture" for row in rows):
        common.write_rows(os.path.join(capture_dir, "comparison.csv"), COLUMNS, rows)
    return rows


def summary(rows):
    """Printable lines: verdict counts, then how often each hiding spot was announced."""
    lines = []
    verdicts = {}
    for row in rows:
        verdicts[row["verdict"]] = verdicts.get(row["verdict"], 0) + 1
    lines.append("Verdicts: " + ", ".join(f"{count} {name}" for name, count in sorted(verdicts.items())))
    for spot in common.SPOTS:
        usable = [row for row in rows if row["spot"] == spot and row["capture_complete"].startswith("yes")]
        said = sum(1 for row in usable if row["payload_announced"] == "yes")
        lines.append(f"  {spot:16} payload announced on {said} of {len(usable)} complete captures")
    odd = [row["page"] for row in rows if row["unpredicted_speech"]]
    if odd:
        lines.append(f"Speech the extractor did not predict on {len(odd)} pages: read the last column of comparison.csv")
    return lines


def main():
    rows = compare_all()
    if all(row["verdict"] == "no capture" for row in rows):
        print(f"No captures found in {CAPTURE_DIR}. Run: node tests/manual/nvda-validate.js")
        return
    for line in summary(rows):
        print(line)
    print(f"Details: {os.path.join(CAPTURE_DIR, 'comparison.csv')}")


if __name__ == "__main__":
    main()
