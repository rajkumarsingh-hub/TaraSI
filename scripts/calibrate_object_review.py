"""Evaluate local prop review against timestamped labels; never upload clips.

Labels are a JSON array of {path, start, end, label, origin, brief}.
label is violation or coherent; origin distinguishes human from constructed labels.
"""
import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from tara.object_continuity import assess_object_path
from tara.video_key_review import _extract
from tara.video_review import _request_pairwise_review


def evaluate(row, host, model):
    path = Path(row["path"]).expanduser().resolve()
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
                            "-show_entries", "stream=avg_frame_rate,nb_read_frames", "-of", "json", str(path)],
                           capture_output=True, text=True, check=True)
    stream = json.loads(probe.stdout)["streams"][0]
    a, b = stream["avg_frame_rate"].split("/")
    fps = float(a) / float(b)
    count = int(stream["nb_read_frames"])
    start = max(0, round(float(row["start"]) * fps))
    end = min(count - 1, round(float(row["end"]) * fps))
    if end - start < 3 or row["label"] not in {"violation", "coherent"}:
        raise ValueError("Invalid labeled window")
    indices = sorted({start, round((2 * start + end) / 3), round((start + 2 * end) / 3), end})
    middle = (start + end) // 2
    adjacent = list(range(max(start, middle - 1), min(end, middle + 2) + 1))
    with tempfile.TemporaryDirectory(prefix="tara-calibration-") as temp:
        frames = _extract(path, indices + adjacent, Path(temp), "frame")
        contextual = assess_object_path(host, model, row.get("brief", ""), indices, [frames[i] for i in indices])
        try:
            pairs = _request_pairwise_review(host, model, row.get("brief", ""), adjacent,
                                             [frames[i] for i in adjacent])
            baseline = "violation" if any(p.get("object_source_violation") for p in pairs) else "coherent"
        except (RuntimeError, ValueError):
            baseline = "uncertain"
    return {"clip_id": hashlib.sha256(str(path).encode()).hexdigest()[:16],
            "label": row["label"], "origin": row.get("origin", "unspecified"),
            "human_score": row.get("human_score"), "baseline": baseline, "context": contextual["verdict"],
            "continuity_score": contextual.get("continuity_score"), "evidence": contextual.get("evidence", "")}


def metrics(rows, key):
    counts = {"true_positive": 0, "true_negative": 0, "false_positive": 0, "false_negative": 0, "uncertain": 0}
    for row in rows:
        prediction, label = row[key], row["label"]
        if prediction == "uncertain":
            counts["uncertain"] += 1
        elif prediction == "violation":
            counts["true_positive" if label == "violation" else "false_positive"] += 1
        else:
            counts["true_negative" if label == "coherent" else "false_negative"] += 1
    return counts


def score_metrics(rows):
    scored = [r for r in rows if isinstance(r.get("continuity_score"), (int, float))]
    rated = [r for r in scored if isinstance(r.get("human_score"), (int, float))
             and 0 <= r["human_score"] <= 100]
    return {"scored_count": len(scored), "human_score_count": len(rated),
            "mean_absolute_error": (round(sum(abs(r["continuity_score"] - r["human_score"]) for r in rated)
                                          / len(rated), 2) if rated else None),
            "thresholds": {str(t): metrics([{**r, "prediction": "violation" if r["continuity_score"] < t else "coherent"}
                                              for r in scored], "prediction") for t in (50, 70, 85, 95)}}


def fit_score_calibration(rows):
    """Fit monotone coherence probabilities with a Beta(1, 1) prior per bin."""
    bins = {}
    for row in rows:
        score = row.get("continuity_score")
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 100:
            continue
        count, coherent = bins.get(score, (0, 0))
        bins[score] = count + 1, coherent + int(row["label"] == "coherent")
    blocks = []
    for score, (count, coherent) in sorted(bins.items()):
        blocks.append([score, score, coherent + 1, count + 2])
        while len(blocks) > 1 and blocks[-2][2] / blocks[-2][3] > blocks[-1][2] / blocks[-1][3]:
            right, left = blocks.pop(), blocks.pop()
            blocks.append([left[0], right[1], left[2] + right[2], left[3] + right[3]])
    return [{"min_score": a, "max_score": b, "coherence_probability": round(c / n, 4)}
            for a, b, c, n in blocks]


def calibration_report(rows):
    # Overall video ratings and assistant labels are not human object judgments.
    human = [r for r in rows if "human" in r["origin"].lower()
             and "weak" not in r["origin"].lower()
             and isinstance(r.get("continuity_score"), (int, float))
             and not isinstance(r["continuity_score"], bool)
             and 0 <= r["continuity_score"] <= 100]
    positive = {r["clip_id"] for r in human if r["label"] == "violation"}
    negative = {r["clip_id"] for r in human if r["label"] == "coherent"}
    folds = []
    for clip in sorted(positive | negative):
        train = [r for r in human if r["clip_id"] != clip]
        if len({r["label"] for r in train}) < 2:
            continue
        mapping = fit_score_calibration(train)
        for row in (r for r in human if r["clip_id"] == clip):
            score = row["continuity_score"]
            block = min(mapping, key=lambda b: max(b["min_score"] - score, score - b["max_score"], 0))
            target = int(row["label"] == "coherent")
            folds.append(((block["coherence_probability"] - target) ** 2, (score / 100 - target) ** 2))
    sufficient = len(positive) >= 5 and len(negative) >= 5
    return {"status": "exploratory" if sufficient else "insufficient_human_labels",
            "violation_clips": len(positive), "coherent_clips": len(negative),
            "mapping": fit_score_calibration(human) if sufficient else [],
            "held_out_windows": len(folds),
            "held_out_brier": round(sum(x[0] for x in folds) / len(folds), 4) if folds else None,
            "raw_held_out_brier": round(sum(x[1] for x in folds) / len(folds), 4) if folds else None}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("labels", type=Path)
    parser.add_argument("--model", default="qwen3.5:9b")
    parser.add_argument("--host", default="http://127.0.0.1:11434")
    args = parser.parse_args()
    rows = [evaluate(row, args.host, args.model) for row in json.loads(args.labels.read_text())]
    result = {"rows": rows, "baseline": metrics(rows, "baseline"), "context": metrics(rows, "context"),
              "human_score_calibration": calibration_report(rows),
              "score_calibration_by_origin": {origin: score_metrics([r for r in rows if r["origin"] == origin])
                                              for origin in sorted({r["origin"] for r in rows})},
              "by_origin": {origin: {key: metrics([r for r in rows if r["origin"] == origin], key)
                                     for key in ("baseline", "context")}
                            for origin in sorted({r["origin"] for r in rows})}}
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
