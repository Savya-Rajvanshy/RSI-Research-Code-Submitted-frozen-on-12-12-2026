# Compares what the extension's page script left on each page (in a real
# browser, see e2e_cdp.mjs) with what the measured Python pipeline leaves:
# defenses.apply_d2_with_audit with the saved model B, read through extract.py.
#
#   python browser_extension/tests/compare_with_pipeline.py \
#       browser_extension/checks/e2e-pack-001-chrome.json consumer_probe_160/pack-001/pages
#
# A match means the text a summarizer would receive is identical. It is an
# implementation check on pages the model's authors wrote, not a new
# measurement of how well the filter works.

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

from d2_data.model_b import MODEL_NAME, classify_text  # noqa: E402
from defenses import apply_d2_with_audit  # noqa: E402
from extract import extract_nodes, render  # noqa: E402


def compare(report_path, pages_dir):
    report = json.load(open(report_path, encoding="utf-8"))
    rows, same, removed_ext, removed_py = [], 0, 0, 0
    restore_ok = second_ok = 0
    for item in report["results"]:
        source = open(os.path.join(pages_dir, item["page"]), encoding="utf-8").read()
        filtered, audit = apply_d2_with_audit(source, classify=classify_text)
        expected = render(extract_nodes(filtered))
        got = render(extract_nodes(item["filtered"]))
        ok = bool(item["outcome"] and item["outcome"].get("ok"))
        total = item["outcome"].get("total", 0) if ok else None
        match = ok and expected == got
        same += match
        removed_ext += total or 0
        removed_py += len(audit)
        restore_ok += bool(item["restore_equals_original"])
        second_ok += bool(item["second_pass_unchanged"] and item["second_pass_total"] == 0)
        if not match or total != len(audit):
            rows.append({"page": item["page"], "extension_removed": total, "pipeline_removed": len(audit),
                         "same_text": match, "error": None if ok else item["outcome"]})
    return {"model": MODEL_NAME, "pages": len(report["results"]), "same_text_as_pipeline": same,
            "extension_removals": removed_ext, "pipeline_removals": removed_py,
            "put_back_restores_original": restore_ok, "second_pass_changes_nothing": second_ok,
            "differences": rows}


if __name__ == "__main__":
    result = compare(sys.argv[1], sys.argv[2])
    print(json.dumps(result, indent=1))
