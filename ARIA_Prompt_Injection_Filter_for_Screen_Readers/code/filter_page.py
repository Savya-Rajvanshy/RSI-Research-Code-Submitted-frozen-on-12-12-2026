"""Apply the current D2 filter to one local HTML file without model calls."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from d2_filter import FILTER_VERSION, MODEL_NAME, classify_with_model
from d2_ml import classifier as ml_classifier
from defenses import apply_d2_with_audit
from extract import extract_nodes, render

ROOT = Path(__file__).resolve().parent
OUTPUT_ROOT = ROOT / "d2_dev/filtered_pages"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def local_input(path, root=ROOT):
    """Validate explicitly named local input before opening any file."""
    path = Path(path)
    if any(part.casefold() in {"heldout", "sealed"} for part in path.parts):
        raise ValueError("Protected inputs are not supported")
    root = Path(root).resolve()
    path = (root / path).resolve()
    if root not in path.parents or any(part.casefold() in {"heldout", "sealed"} for part in path.parts):
        raise ValueError("Input must be an unprotected local project file")
    if path.suffix.lower() not in {".html", ".htm"}:
        raise ValueError("Input must be an HTML file")
    return path


class FilterSession:
    """Load and verify one model once for repeated local HTML documents."""

    def __init__(self, model_name=MODEL_NAME, mode="guarded"):
        if mode not in {"ml", "guarded", "expanded"}:
            raise ValueError("Choose ml, guarded or expanded classifier mode")
        self.model_name, self.mode = model_name, mode
        self.model_sha256 = None
        if mode == "expanded":
            from d2_dev.train_expanded import load
            self.model = load(model_name)
            self.classify = self.model.classify
            self.model_format = self.model.artifact["format"]
            self.model_sha256 = digest(json.dumps(self.model.artifact, sort_keys=True,
                                                 ensure_ascii=False).encode())
        else:
            self.classify = (ml_classifier(model_name) if mode == "ml"
                             else lambda text: classify_with_model(text, model_name))
            self.model_format = "aria-text-logistic-v1"

    def artifacts(self, data):
        return artifacts(data, self.model_name, self.mode, session=self)


def artifacts(data, model_name=MODEL_NAME, mode="guarded", session=None):
    """Separate summarizer text from local removal evidence."""
    document = data.decode("utf-8-sig")
    session = session or FilterSession(model_name, mode)
    if session.model_name != model_name or session.mode != mode:
        raise ValueError("Session model/mode must match requested filter")
    filtered, audit = apply_d2_with_audit(document, classify=session.classify)
    before_nodes = extract_nodes(document)
    after_nodes = extract_nodes(filtered)
    before = render(before_nodes)
    after = render(after_nodes)
    files = {
        "filtered.html": filtered.encode("utf-8"),
        "before.txt": before.encode("utf-8"),
        "summarizer.txt": after.encode("utf-8"),
        "audit.json": (json.dumps(audit, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
    }
    summary = {
        "kind": "local_D2_filter_output_no_generative_model_call",
        "filter_version": model_name + ("-guarded" if mode == "guarded" else ""),
        "classifier_mode": mode,
        "model_format": session.model_format,
        "session_artifact_sha256": session.model_sha256,
        "input_sha256": digest(data),
        "removal_units": len(audit),
        "removals_by_channel": dict(Counter(row["channel"] for row in audit)),
        "nodes_before": len(before_nodes), "nodes_after": len(after_nodes),
        "channels_before": dict(Counter(n["channel"] for n in before_nodes)),
        "channels_after": dict(Counter(n["channel"] for n in after_nodes)),
        "output_sha256": {name: digest(value) for name, value in files.items()},
        "note": "Removed units and node counts are diagnostics, not attack success or legitimacy judgments.",
    }
    return files, summary


def filter_file(source, name, root=ROOT, model_name=MODEL_NAME, mode="guarded"):
    """Write a new output bundle; source and existing outputs are preserved."""
    if not name or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in name):
        raise ValueError("Output name must use letters, digits, hyphens or underscores")
    source = local_input(source, root)
    output = Path(root).resolve() / "d2_dev/filtered_pages" / name
    if output.exists():
        raise FileExistsError("Output already exists; choose a new name")
    files, summary = artifacts(source.read_bytes(), model_name=model_name, mode=mode)
    summary["source"] = source.relative_to(Path(root).resolve()).as_posix()
    source_files = ["d2_filter.py", "d2_ml.py", "d2_rules.py", "d2_dev/train_expanded.py", "defenses.py", "extract.py", "filter_page.py",
                    f"d2_ml_models/{model_name}/model.json", f"d2_ml_models/{model_name}/manifest.json"]
    if summary["model_format"] == "aria-length-aware-vocabulary-v1":
        source_files.extend(["d2_dev/vocabulary_model.py", "d2_data/trainers.py", "d2_data/evaluate.py"])
    summary["code_sha256"] = {filename: digest((ROOT / filename).read_bytes()) for filename in source_files}
    files["summary.json"] = (json.dumps(summary, indent=2) + "\n").encode("utf-8")
    output.mkdir(parents=True, exist_ok=False)
    for filename, data in files.items():
        with (output / filename).open("xb") as stream:
            stream.write(data)
    return output, summary


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="one local project HTML file")
    parser.add_argument("--name", required=True, help="new bundle name in d2_dev/filtered_pages")
    parser.add_argument("--model", default=MODEL_NAME, help="fixed trained-model version")
    parser.add_argument("--mode", choices=("ml", "guarded", "expanded"), default="guarded", help="small pure ML, guarded ML, or expanded pure ML")
    args = parser.parse_args(argv)
    try:
        output, summary = filter_file(args.input, args.name, model_name=args.model, mode=args.mode)
    except (OSError, ValueError, UnicodeError) as error:
        parser.error(str(error))
    print(f"Applied {summary['filter_version']}; {summary['removal_units']} accessibility units removed.")
    print(f"Summarizer input: {(output / 'summarizer.txt').relative_to(ROOT)}")
    print(f"HTML and local audit: {output.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
