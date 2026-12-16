"""Summarize scene boundaries from the existing frame review."""


def boundary_summary_from_review(review, schedule, threshold):
    """Use the already scored boundary pair; never request a second assessment."""
    transitions = {int(row["frame"]): row for row in review.get("transitions", [])}
    seams = []
    for scene in schedule[1:]:
        boundary = int(scene["start_frame"])
        row = transitions.get(boundary - 1, {})
        scores = row.get("continuity_scores") or {}
        confident = bool(scores) and all(isinstance(scores.get(k), int) and not isinstance(scores[k], bool)
                                         for k in ("identity", "wardrobe", "environment", "props"))
        score = min(scores.values()) if confident else 0
        seams.append({"frame": boundary, "score": score, "passed": confident and score >= threshold,
                      "confident": confident, "scores": scores if confident else {}})
    return {"threshold": threshold, "seams": seams, "passed": all(s["passed"] for s in seams),
            "score": min((s["score"] for s in seams), default=0)}
