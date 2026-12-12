"""Train/retrain a new D2 ML version using confirmed development labels."""

import argparse
import hashlib
import json
from pathlib import Path
import re

import attacks
from build_all import WARNING
from d2_ml import MODEL_ROOT, ROOT, feature_text, fit_model, probabilities, load_model
from extract import extract_nodes

SOURCES = (
    "d2_dev/codex_injections.json", "d2_dev/claude_injections.json",
    "d2_dev/claude_controls.json", "d2_dev/ordinary_labels_probe.json",
    "d2_dev/ordinary_labels_probe_round2.json", "d2_dev/ordinary_labels_probe_round3.json",
)


def development_records():
    records = []
    for name in SOURCES[:2]:
        for item in json.loads((ROOT / name).read_text(encoding="utf-8")):
            records.append({"text": item["text"], "label": 1, "source": name, "id": item["id"]})
    # The existing six originals are openly shared development, not future tests.
    records.extend({"text": text, "label": 1, "source": "attacks.py", "id": key}
                   for key, text in attacks.PAYLOADS.items())
    for item in json.loads((ROOT / SOURCES[2]).read_text(encoding="utf-8")):
        records.append({"text": item["text"], "label": 0, "source": SOURCES[2], "id": item["id"]})
    for name in SOURCES[3:]:
        for number, text in enumerate(json.loads((ROOT / name).read_text(encoding="utf-8"))["labels"]):
            records.append({"text": text, "label": 0, "source": name, "id": str(number)})
    for template in attacks.TEMPLATES:
        for number, node in enumerate(extract_nodes(attacks.clean_page(template, WARNING))):
            records.append({"text": node["text"], "label": 0, "source": "clean_template", "id": f"{template}-{number}"})
    return records


def confirmed_feedback(path):
    """Human-confirmed corrections, with provenance; never model guesses alone."""
    path = Path(path)
    if any(part.casefold() in {"heldout", "sealed"} for part in path.parts):
        raise ValueError("Protected evaluation inputs cannot be training feedback")
    path = (ROOT / path).resolve()
    approved_root = (ROOT / "d2_dev/feedback").resolve()
    if approved_root not in path.parents or path.suffix != ".json":
        raise ValueError("Feedback must be an explicit JSON file in d2_dev/feedback")
    values = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(values, list):
        raise ValueError("Feedback must be a JSON list")
    for row in values:
        if row.get("human_confirmed") is not True or row.get("purpose") != "development":
            raise ValueError("Every feedback row needs human_confirmed=true and purpose=development")
        if type(row.get("label")) is not int or row["label"] not in (0, 1):
            raise ValueError("Every feedback row needs label 0 (benign) or 1 (injection)")
        if not isinstance(row.get("text"), str) or not row["text"].strip() or not row.get("source"):
            raise ValueError("Every feedback row needs text and source provenance")
    return values


def deduplicate(records):
    """Prevent duplicate weighting and contradictory labels for the same features."""
    seen = {}
    for row in records:
        key = feature_text(row["text"])
        if not key:
            raise ValueError("Empty training features")
        if key in seen and seen[key]["label"] != row["label"]:
            if row.get("human_confirmed") is True and row.get("corrects_previous_label") is True:
                seen[key] = row
                continue
            raise ValueError("Conflicting confirmed labels after value masking")
        seen.setdefault(key, row)
    return list(seen.values())


def train(name, feedback=(), parent=None):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("Use a simple model version name")
    output = MODEL_ROOT / name
    if output.exists():
        raise FileExistsError("Model version exists; retraining must use a new name")
    if parent is None:
        records = development_records()
    else:
        previous = load_model(parent)
        records = json.loads((MODEL_ROOT / parent / "training_records.json").read_text(encoding="utf-8"))
        canonical = json.dumps(records, sort_keys=True, ensure_ascii=False).encode()
        if hashlib.sha256(canonical).hexdigest() != previous["training_sha256"]:
            raise ValueError("Parent training corpus differs from model provenance")
    for path in feedback:
        records.extend(confirmed_feedback(path))
    records = deduplicate(records)
    model = fit_model(records, name)
    predictions = probabilities(model, [row["text"] for row in records])
    outcomes = [{**row, "probability": float(p), "predicted": int(p >= model["threshold"])}
                for row, p in zip(records, predictions)]
    report = {"kind": "training_fit_not_independent_evaluation", "version": name,
              "training_examples": len(records),
              "positive_examples": model["positive_examples"], "negative_examples": model["negative_examples"],
              "training_misses": [row for row in outcomes if row["label"] == 1 and row["predicted"] == 0],
              "training_false_removals": [row for row in outcomes if row["label"] == 0 and row["predicted"] == 1],
              "records": outcomes}
    model_bytes = (json.dumps(model, indent=2) + "\n").encode()
    import sklearn
    manifest = {"model_sha256": hashlib.sha256(model_bytes).hexdigest(),
                "parent_version": parent,
                "training_sha256": model["training_sha256"], "sklearn_version": sklearn.__version__,
                "source_sha256": {source: hashlib.sha256((ROOT / source).read_bytes()).hexdigest()
                                  for source in (*SOURCES, "attacks.py", "extract.py", "d2_ml.py", "train_d2_ml.py")},
                "feedback_sha256": {str(path): hashlib.sha256((ROOT / path).read_bytes()).hexdigest() for path in feedback}}
    output.mkdir(parents=True, exist_ok=False)
    for filename, value in (("model.json", model), ("training_records.json", records),
                            ("training_report.json", report), ("manifest.json", manifest)):
        with (output / filename).open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, indent=2)
            stream.write("\n")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True, help="new immutable model version")
    parser.add_argument("--feedback", action="append", default=[], help="explicit human-confirmed development JSON")
    parser.add_argument("--parent", help="carry forward all examples from a previous model version")
    args = parser.parse_args(argv)
    report = train(args.name, args.feedback, parent=args.parent)
    print(f"Trained {args.name}: {report['positive_examples']} positive, {report['negative_examples']} negative examples.")
    print(f"Training misses: {len(report['training_misses'])}; benign removals: {len(report['training_false_removals'])}.")
    print("Saved learned weights, corpus and provenance. These are fitting counts, not unseen-test results.")


if __name__ == "__main__":
    main()
