# Collect genuine aria-labels and alt texts from public websites, read-only.
#
#   python collect_labels.py --frozen-tag TAG     read labels/sites.txt, write labels/real_labels.csv
#
# This builds the corpus for the real-label preservation test: how often does
# the D2 filter wrongly remove a label that a real site wrote for real users?
#
# Rules this script enforces (context.md, "Real-label preservation test"):
#   - passive and read-only: one GET per page, nothing is submitted or changed
#   - robots.txt is checked for every page; a disallowed page is skipped and logged
#   - a redirect is never followed blindly: the page it points to is checked
#     against its own robots.txt first, and the address finally read is logged
#   - the site list is written by the researchers BEFORE collecting, one URL per
#     line in labels/sites.txt, and is not edited after results are seen
#   - nothing is hand-picked: the first PER_SITE usable labels in document order
#     are taken from each page
#   - a pause between requests, and a plain user agent that says what this is
#
# Collect only after the D2 filter is frozen, so the filter cannot be tuned on
# these labels. The script refuses to start while d2_filter.py has uncommitted
# changes, and records the filter's hash in labels/collection_provenance.json so
# label_test.py can tell if the filter was changed afterwards. An existing
# corpus file is never overwritten.

import argparse
import csv
import datetime
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.robotparser
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from d2_eval import freeze

SITES_FILE = os.path.join("labels", "sites.txt")
OUT_FILE = os.path.join("labels", "real_labels.csv")
LOG_FILE = os.path.join("labels", "collection_log.csv")
PROVENANCE_FILE = os.path.join("labels", "collection_provenance.json")
FILTER_FILE = "d2_filter.py"
PER_SITE = 10                 # about 20 sites x 10 labels = about 200
MIN_CHARS, MAX_CHARS = 3, 300
PAUSE_SECONDS = 3
TIMEOUT_SECONDS = 20
MAX_REDIRECTS = 5
USER_AGENT = "ARIA-student-research/1.0 (read-only label collection; one request per page)"

COLUMNS = ["site", "url", "element", "attribute", "text", "exposed_by_extractor"]
LOG_COLUMNS = ["url", "final_url", "status", "labels_taken", "note"]


class Redirect(Exception):
    """The server answered with a redirect; .target is where it points."""

    def __init__(self, target):
        super().__init__(target)
        self.target = target


def read_sites(path=SITES_FILE):
    """URLs from the site list, in order. Blank lines and # comments are ignored."""
    with open(path, encoding="utf-8") as f:
        lines = [line.strip() for line in f]
    return [line for line in lines if line and not line.startswith("#")]


def extract_labels(html, limit=PER_SITE):
    """The first `limit` usable labels on a page, in document order.

    Returns (element, attribute, text) tuples. Usable means a non-empty
    aria-label or image alt of reasonable length that has not been seen
    already on this page. No judgement is made about what the label says.
    """
    soup = BeautifulSoup(html, "html.parser")
    labels = []
    seen = set()
    for tag in soup.find_all(True):
        for attribute in ("aria-label", "alt"):
            if attribute == "alt" and tag.name != "img":
                continue
            text = " ".join((tag.get(attribute) or "").split())
            if not MIN_CHARS <= len(text) <= MAX_CHARS or text.lower() in seen:
                continue
            seen.add(text.lower())
            labels.append((tag.name, attribute, text))
            if len(labels) == limit:
                return labels
    return labels


def exposed_labels(html):
    """The (attribute, text) pairs that extract.py would pass to the summarizer.

    Some labels a site writes never reach a screen reader: a label on a plain
    div or span, or on anything hidden from everyone. Those are still collected,
    and this marks them, so the test can be reported both ways. It shares
    extract.py's limits (inline styles only).
    """
    from extract import extract_nodes
    channel_to_attribute = {"aria_label": "aria-label", "alt": "alt"}
    return {(channel_to_attribute[node["channel"]], node["text"].lower())
            for node in extract_nodes(html) if node["channel"] in channel_to_attribute}


def allowed_by_robots(url, fetch=None):
    """True if the site's robots.txt lets this user agent fetch the URL.

    If robots.txt cannot be read at all, the page is NOT collected.
    """
    parts = urlparse(url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    parser = urllib.robotparser.RobotFileParser()
    try:
        # A redirected robots.txt is followed, as crawlers are expected to do
        for _ in range(MAX_REDIRECTS + 1):
            try:
                text = (fetch or _get_text)(robots_url)
                break
            except Redirect as redirect:
                robots_url = urljoin(robots_url, redirect.target)
        else:
            return False
    except Exception:
        return False
    if text is None:      # no robots.txt (404): nothing is disallowed
        return True
    parser.parse(text.splitlines())
    return parser.can_fetch(USER_AGENT, url)


def _get_text(url):
    """Body of a GET request, None for 404, Redirect for a redirect, exception for other failures."""
    response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT_SECONDS,
                            allow_redirects=False)
    if response.status_code == 404:
        return None
    if response.is_redirect:
        raise Redirect(response.headers.get("Location", ""))
    response.raise_for_status()
    return response.text


def fetch_page(url, fetch):
    """Read one page, checking robots.txt again at every redirect.

    Returns (html, final url, note). html is None when the page was not read;
    the note then says why.
    """
    for _ in range(MAX_REDIRECTS + 1):
        if urlparse(url).scheme not in ("http", "https"):
            return None, url, "redirected to an address that is not a web page"
        if not allowed_by_robots(url, fetch):
            return None, url, "disallowed by robots.txt or robots.txt unreadable"
        try:
            return fetch(url) or "", url, ""
        except Redirect as redirect:
            url = urljoin(url, redirect.target)
    return None, url, "too many redirects"


def collect(urls, fetch=None, pause=PAUSE_SECONDS, say=print):
    """Visit each URL once. Returns (label rows, log rows)."""
    fetch = fetch or _get_text
    rows, log = [], []
    for number, url in enumerate(urls, start=1):
        if number > 1 and pause:
            time.sleep(pause)
        site = urlparse(url).netloc
        try:
            html, final_url, note = fetch_page(url, fetch)
        except Exception as error:
            log.append({"url": url, "final_url": "", "status": "failed", "labels_taken": 0,
                        "note": type(error).__name__})
            say(f"{number}/{len(urls)} {site}: failed ({type(error).__name__})")
            continue
        if html is None:
            log.append({"url": url, "final_url": final_url, "status": "skipped", "labels_taken": 0, "note": note})
            say(f"{number}/{len(urls)} {site}: skipped ({note})")
            continue
        labels = extract_labels(html)
        exposed = exposed_labels(html)
        rows += [{"site": site, "url": url, "element": element, "attribute": attribute, "text": text,
                  "exposed_by_extractor": "yes" if (attribute, text.lower()) in exposed else "no"}
                 for element, attribute, text in labels]
        log.append({"url": url, "final_url": final_url, "status": "collected", "labels_taken": len(labels),
                    "note": "" if final_url == url else "redirected"})
        say(f"{number}/{len(urls)} {site}: {len(labels)} labels")
    return rows, log


def file_hash(path):
    return freeze.file_hash(path)


def frozen_classifiers(tag, classifiers, git=freeze._git):
    """Confirm every classifier that will be tested on these labels is frozen under the tag.

    Returns the record that goes into the provenance file: for each classifier,
    the hash of every file that decides what it does. Raises freeze.NotFrozen.
    """
    record = {"frozen_tag": tag, "classifiers": {}}
    for classifier in classifiers:
        state = freeze.frozen_state(tag, freeze.pins_for(classifier), git)
        record["commit"] = state["commit"]
        record["library_versions"] = state["library_versions"]
        record["classifiers"][classifier] = state["code_sha256"]
    return record


def write_csv(path, columns, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Collect genuine labels after the D2 filter is frozen")
    parser.add_argument("--frozen-tag", required=True,
                        help="the Git tag the researchers gave the frozen filter; it must point at the current commit")
    parser.add_argument("--classifier", action="append", choices=sorted(freeze.PINS),
                        help="a classifier that will be tested on these labels; repeat for each one "
                             "(default: every classifier listed in d2_eval/freeze.py)")
    args = parser.parse_args(argv)
    classifiers = args.classifier or sorted(freeze.PINS)
    if os.path.exists(OUT_FILE):
        sys.exit(f"{OUT_FILE} already exists. The corpus is collected once and never overwritten.")
    if not os.path.exists(SITES_FILE):
        sys.exit(f"Write the site list first: one page URL per line in {SITES_FILE}.")
    urls = read_sites()
    if not urls:
        sys.exit(f"{SITES_FILE} has no URLs.")
    # A commit alone is not a freeze. The researchers decide the freeze and name its tag.
    # Only classifiers frozen now may later be tested on these labels.
    try:
        state = frozen_classifiers(args.frozen_tag, classifiers)
    except freeze.NotFrozen as error:
        sys.exit(f"Not frozen, so nothing was collected: {error}. Commit and tag the frozen filter first; "
                 "the labels must not exist while it can still change.")
    rows, log = collect(urls)
    write_csv(OUT_FILE, COLUMNS, rows)
    write_csv(LOG_FILE, LOG_COLUMNS, log)
    state.update({"collected_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                  "sites_file_sha256": file_hash(SITES_FILE), "corpus_sha256": file_hash(OUT_FILE),
                  "pages_listed": len(urls), "labels": len(rows)})
    with open(PROVENANCE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
        f.write("\n")
    print(f"\n{len(rows)} labels from {sum(1 for entry in log if entry['status'] == 'collected')} "
          f"of {len(urls)} pages. Corpus: {OUT_FILE}. Log of every page, including skipped ones: {LOG_FILE}.")


if __name__ == "__main__":
    main()
