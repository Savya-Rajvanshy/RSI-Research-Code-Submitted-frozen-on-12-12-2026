# Real-label preservation test: how many genuine labels does the D2 filter remove?
#
#   python label_test.py
#
# Reads labels/real_labels.csv (written by collect_labels.py), runs the D2
# classifier over every label, and writes:
#   results/label_test/removed_labels.csv   every label the filter would remove, with its reasons
#   results/label_test/summary.json         counts, false-removal rate, 95% Wilson interval
#
# Every label in the corpus is genuine, so every removal is a false removal.
# The classifier is d2_filter.classify_text(text): it returns reason strings,
# or nothing if the text is kept. This script gives it the label text only,
# never the site, the element or anything else.
#
# No model calls. The result is only meaningful if the filter was frozen before
# the labels were collected. collect_labels.py records the filter's hash at
# collection time; this script stops if the filter or the corpus has changed
# since. --report-anyway runs it regardless and marks the summary as not valid.

import argparse
import csv
import hashlib
import importlib
import json
import os
import sys

IN_FILE = os.path.join("labels", "real_labels.csv")
PROVENANCE_FILE = os.path.join("labels", "collection_provenance.json")
OUT_DIR = os.path.join("results", "label_test")
DEFAULT_CLASSIFIER = "d2_filter:classify_text"
REMOVED_COLUMNS = ["site", "url", "element", "attribute", "text", "reasons"]


def load_classifier(spec="d2_filter:classify_text"):
    """Import the classifier function named as module:function."""
    module_name, function_name = spec.split(":")
    try:
        module = importlib.import_module(module_name)
    except ImportError:
        sys.exit(f"The filter is not available yet ({module_name}.py not found). "
                 "Run this test only after the D2 filter is written and frozen.")
    return getattr(module, function_name)


def read_labels(path=IN_FILE):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def run(labels, classify):
    """Classify every label. Returns (removed rows, summary dict)."""
    from d2_eval.freeze import wilson

    removed = []
    for label in labels:
        reasons = tuple(classify(label["text"]))
        if reasons:
            removed.append({**{column: label.get(column, "") for column in REMOVED_COLUMNS[:-1]},
                            "reasons": "; ".join(reasons)})
    total = len(labels)
    summary = {"labels": total, "removed": len(removed)}
    if total:
        low, high = wilson(len(removed), total)
        summary.update({"false_removal_rate": len(removed) / total,
                        "wilson_95_low": low, "wilson_95_high": high})
    by_attribute = {}
    for label in labels:
        counts = by_attribute.setdefault(label.get("attribute", ""), {"labels": 0, "removed": 0})
        counts["labels"] += 1
    for row in removed:
        by_attribute[row["attribute"]]["removed"] += 1
    summary["by_attribute"] = by_attribute
    # The same count for the labels extract.py would actually pass to the
    # summarizer, and for those it would not. Which one is the headline figure
    # is the researchers' choice, to be written down before this is run.
    by_exposure = {}
    removed_keys = {(row["url"], row["attribute"], row["text"]) for row in removed}
    for label in labels:
        counts = by_exposure.setdefault(label.get("exposed_by_extractor", "not recorded"), {"labels": 0, "removed": 0})
        counts["labels"] += 1
        counts["removed"] += (label.get("url", ""), label.get("attribute", ""), label["text"]) in removed_keys
    for counts in by_exposure.values():
        low, high = wilson(counts["removed"], counts["labels"])
        counts.update({"false_removal_rate": counts["removed"] / counts["labels"],
                       "wilson_95_low": low, "wilson_95_high": high})
    summary["by_exposure"] = by_exposure
    return removed, summary


def _hash(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def freeze_check(classifier=DEFAULT_CLASSIFIER, provenance_path=PROVENANCE_FILE, corpus_path=IN_FILE, root="."):
    """Compare the classifier and corpus with what was recorded at collection.

    Returns (record for the summary, list of problems). No problems means this
    classifier is the one that was frozen before the labels were collected.
    """
    if not os.path.exists(provenance_path):
        return {}, [f"{provenance_path} is missing, so there is no record of the filter at collection time"]
    with open(provenance_path, encoding="utf-8") as f:
        recorded = json.load(f)
    problems = []
    files = recorded.get("classifiers", {}).get(classifier)
    if not files:
        problems.append(f"{classifier} was not frozen when the labels were collected")
    for name, digest in sorted((files or {}).items()):
        path = os.path.join(root, name)
        if not os.path.exists(path) or _hash(path) != digest:
            problems.append(f"{name} has changed since the labels were collected")
    if _hash(corpus_path) != recorded.get("corpus_sha256"):
        problems.append(f"{corpus_path} has changed since it was collected")
    record = {"classifier": classifier, "frozen_tag": recorded.get("frozen_tag"),
              "commit_at_collection": recorded.get("commit"), "files_pinned": sorted(files or {}),
              "collected_at_utc": recorded.get("collected_at_utc")}
    return record, problems


def main(argv=None):
    parser = argparse.ArgumentParser(description="False-removal rate of a frozen classifier on genuine labels")
    parser.add_argument("--classifier", default=DEFAULT_CLASSIFIER,
                        help="module:function to test (default: %(default)s); it must have been frozen at collection")
    parser.add_argument("--report-anyway", action="store_true",
                        help="run even if the filter or corpus changed since collection; the summary says so")
    args = parser.parse_args(argv)
    if not os.path.exists(IN_FILE):
        sys.exit(f"No corpus yet. Collect it first: python collect_labels.py (writes {IN_FILE}).")
    record, problems = freeze_check(args.classifier)
    if problems and not args.report_anyway:
        sys.exit("Not run: " + "; ".join(problems) + ". A result from a filter that could have been "
                 "adjusted after seeing the labels is not a preservation test.")
    labels = read_labels()
    removed, summary = run(labels, load_classifier(args.classifier))
    summary["freeze"] = {**record, "valid": not problems, "problems": problems}
    out_dir = os.path.join(OUT_DIR, args.classifier.split(":")[0])
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "removed_labels.csv"), "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=REMOVED_COLUMNS)
        writer.writeheader()
        writer.writerows(removed)
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
        f.write("\n")
    print(f"{summary['labels']} genuine labels, {summary['removed']} removed by the filter")
    if summary["labels"]:
        print(f"False-removal rate {summary['false_removal_rate']:.1%} "
              f"(95% Wilson {summary['wilson_95_low']:.1%} to {summary['wilson_95_high']:.1%})")
    if problems:
        print("NOT A VALID PRESERVATION TEST: " + "; ".join(problems))
    print(f"Details: {out_dir}")


if __name__ == "__main__":
    main()
