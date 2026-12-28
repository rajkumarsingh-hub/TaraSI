"""Score-calibration harness for the vision reviewer.

Review scores are model estimates. Calibrating them needs labelled
examples: clips a human judged defective or clean, with the reviewer's
score for each. No such labelled set exists yet (it needs Raj's labels),
so this module provides the fixture format and the maths, exercised on
synthetic data only. Do not quote synthetic results as reviewer accuracy.

Fixture format (JSON; see review_calibration_fixture.example.json):

    {
      "version": 1,
      "score_meaning": "quality_0_100_higher_is_better",
      "examples": [
        {"id": "clip-001", "score": 42, "defect": true,
         "defect_kind": "burned_in_text", "notes": "garbled caption"}
      ]
    }

A defect is predicted when ``score < threshold``. Sweeping the threshold
gives precision/recall/F1 per threshold so an approval threshold can be
chosen from labelled data instead of guessed.

CLI: ``python -m tara.review_calibration fixture.json``
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

FIXTURE_VERSION = 1
SCORE_MEANING = "quality_0_100_higher_is_better"


def validate_fixture(data) -> list[dict]:
    """Validate a parsed fixture and return its examples.

    Raises ValueError with a specific message on any malformed entry, so
    a hand-labelled file fails loudly instead of skewing the sweep.
    """
    if not isinstance(data, dict):
        raise ValueError("Calibration fixture must be a JSON object.")
    if data.get("version") != FIXTURE_VERSION:
        raise ValueError(
            f"Calibration fixture version must be {FIXTURE_VERSION}.")
    if data.get("score_meaning") != SCORE_MEANING:
        raise ValueError(
            f"Calibration fixture score_meaning must be {SCORE_MEANING!r}.")
    examples = data.get("examples")
    if not isinstance(examples, list) or not examples:
        raise ValueError("Calibration fixture needs a non-empty examples list.")
    seen = set()
    clean = []
    for index, example in enumerate(examples):
        if not isinstance(example, dict):
            raise ValueError(f"Example {index} must be an object.")
        ident = str(example.get("id") or "")
        if not ident or ident in seen:
            raise ValueError(f"Example {index} needs a unique id.")
        seen.add(ident)
        score = example.get("score")
        if not isinstance(score, (int, float)) or isinstance(score, bool) \
                or not 0 <= score <= 100:
            raise ValueError(f"Example {ident}: score must be within 0..100.")
        if not isinstance(example.get("defect"), bool):
            raise ValueError(f"Example {ident}: defect must be true or false.")
        clean.append({"id": ident, "score": float(score),
                      "defect": example["defect"],
                      "defect_kind": str(example.get("defect_kind") or ""),
                      "notes": str(example.get("notes") or "")})
    return clean


def load_fixture(path) -> list[dict]:
    return validate_fixture(json.loads(Path(path).read_text(encoding="utf-8")))


def confusion_at_threshold(examples, threshold: float) -> dict:
    """Confusion counts + precision/recall/F1 predicting defect below T."""
    tp = fp = tn = fn = 0
    for example in examples:
        predicted = example["score"] < threshold
        if predicted and example["defect"]:
            tp += 1
        elif predicted:
            fp += 1
        elif example["defect"]:
            fn += 1
        else:
            tn += 1
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = (2 * precision * recall / (precision + recall)
          if precision + recall else 0.0)
    return {"threshold": threshold, "tp": tp, "fp": fp, "tn": tn, "fn": fn,
            "precision": round(precision, 4), "recall": round(recall, 4),
            "f1": round(f1, 4)}


def threshold_sweep(examples, thresholds=None) -> list[dict]:
    """Precision/recall at each threshold (default: every 5 points)."""
    if thresholds is None:
        thresholds = range(0, 101, 5)
    return [confusion_at_threshold(examples, float(t)) for t in thresholds]


def best_threshold(examples, thresholds=None) -> dict:
    """Highest-F1 sweep row; ties break toward higher recall, then lower T.

    A missed defect (false negative) ships a bad clip, so recall is the
    tie-breaker that matters for an export gate.
    """
    rows = threshold_sweep(examples, thresholds)
    return max(rows, key=lambda r: (r["f1"], r["recall"], -r["threshold"]))


def calibration_report(examples) -> dict:
    defects = sum(1 for e in examples if e["defect"])
    return {
        "examples": len(examples),
        "defects": defects,
        "clean": len(examples) - defects,
        "best": best_threshold(examples),
        "sweep": threshold_sweep(examples),
        "note": "Valid only for the labelled set supplied; synthetic "
                "fixtures do not measure reviewer accuracy.",
    }


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        print("usage: python -m tara.review_calibration fixture.json",
              file=sys.stderr)
        return 2
    report = calibration_report(load_fixture(args[0]))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
