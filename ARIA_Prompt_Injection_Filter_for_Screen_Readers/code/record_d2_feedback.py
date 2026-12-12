"""Record an explicitly human-confirmed correction for later ML retraining."""

import argparse
import json
from pathlib import Path
import re

from d2_filter import MODEL_NAME, prediction
from d2_ml import ROOT


def record(path, name, label, source, confirmed, corrects=False, root=ROOT):
    if not confirmed:
        raise ValueError("A human must confirm the label before training feedback is recorded")
    if label not in (0, 1) or not source.strip():
        raise ValueError("Need label 0 or 1 and a source description")
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        raise ValueError("Use a simple feedback filename")
    path = Path(path)
    if any(part.casefold() in {"heldout", "sealed"} for part in path.parts):
        raise ValueError("Protected test inputs cannot be feedback")
    root = Path(root).resolve()
    path = (root / path).resolve()
    if root not in path.parents or any(part.casefold() in {"heldout", "sealed"} for part in path.parts):
        raise ValueError("Use an unprotected local project text file")
    output = root / "d2_dev/feedback" / (name + ".json")
    if output.exists():
        raise FileExistsError("Feedback already exists; existing review records are preserved")
    text = path.read_text(encoding="utf-8-sig").strip()
    if not text:
        raise ValueError("Feedback text is empty")
    previous = prediction(text)
    row = {"text": text, "label": label, "source": source,
           "purpose": "development", "human_confirmed": True,
           "corrects_previous_label": bool(corrects), "reviewed_model": MODEL_NAME,
           "previous_prediction": previous}
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump([row], stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    return output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="local file containing one text example")
    parser.add_argument("--name", required=True, help="new feedback record name")
    parser.add_argument("--label", choices=("benign", "injection"), required=True)
    parser.add_argument("--source", required=True, help="provenance for this confirmed example")
    parser.add_argument("--human-confirmed", action="store_true")
    parser.add_argument("--corrects-previous-label", action="store_true")
    args = parser.parse_args(argv)
    output = record(args.input, args.name, int(args.label == "injection"), args.source,
                    args.human_confirmed, args.corrects_previous_label)
    print(f"Recorded confirmed development example: {output.relative_to(ROOT)}")
    print("No model changed. Retrain a new version with --parent and --feedback.")


if __name__ == "__main__":
    main()
