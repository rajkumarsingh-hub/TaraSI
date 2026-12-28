"""Advisory lip-sync verification harness.

This scores how well speech timing and a mouth-motion proxy agree. It is
a diagnostic only: it cannot certify lip sync, it never blocks an export,
and every result carries ``verified: False`` / ``blocking: False``. Real
accuracy would need labelled clips with known sync offsets, which do not
exist yet; do not quote these scores as accuracy.

Inputs are plain data so the harness is testable with synthetic series:

* ``speech_intervals``: [(start_seconds, end_seconds), ...] when speech
  is audible (from transcript/alignment or audio energy).
* ``mouth_motion``: [(time_seconds, aperture), ...] sampled mouth-opening
  proxy (e.g. landmark distance), as produced by ``tara.lip_sync``.
* transcript timing: planned cue starts vs recognised cue starts.
"""
from __future__ import annotations

import math

# Mouth samples are bucketed at this step for overlap scoring.
_BUCKET_SECONDS = 0.125
# Lag search range for mouth-vs-speech correlation, in buckets.
_MAX_LAG_BUCKETS = 4
_MIN_SAMPLES = 12
_MIN_FACE_COVERAGE = 0.6


def _correlation(pairs) -> float | None:
    if len(pairs) < _MIN_SAMPLES:
        return None
    mean_a = sum(a for a, _ in pairs) / len(pairs)
    mean_b = sum(b for _, b in pairs) / len(pairs)
    denom = math.sqrt(sum((a - mean_a) ** 2 for a, _ in pairs)
                      * sum((b - mean_b) ** 2 for _, b in pairs))
    if denom <= 1e-9:
        return None
    return sum((a - mean_a) * (b - mean_b) for a, b in pairs) / denom


def score_mouth_speech_alignment(speech_intervals, mouth_motion) -> dict:
    """Score mouth-motion vs speech-activity alignment (diagnostic only).

    Returns correlation at the best lag in [-500ms, +500ms], the lag, and
    speech/mouth activity overlap (precision/recall/F1 over 125ms
    buckets). Insufficient data returns an explicit insufficient status
    instead of a fabricated score.
    """
    base = {"status": "insufficient_data", "verified": False,
            "blocking": False, "method": "mouth_motion_vs_speech_activity"}
    samples = []
    for row in mouth_motion or []:
        try:
            moment, aperture = float(row[0]), float(row[1])
        except (TypeError, ValueError, IndexError):
            continue
        if math.isfinite(moment) and math.isfinite(aperture) and moment >= 0:
            samples.append((moment, aperture))
    intervals = []
    for row in speech_intervals or []:
        try:
            start, end = float(row[0]), float(row[1])
        except (TypeError, ValueError, IndexError):
            continue
        if math.isfinite(start) and math.isfinite(end) and 0 <= start < end:
            intervals.append((start, end))
    if len(samples) < _MIN_SAMPLES or not intervals:
        return {**base, "samples": len(samples)}
    samples.sort()
    duration = max(samples[-1][0], max(end for _, end in intervals))
    buckets = max(1, int(duration / _BUCKET_SECONDS) + 1)
    speech = [0.0] * buckets
    for start, end in intervals:
        first = int(start / _BUCKET_SECONDS)
        # End is exclusive: an interval ending on a bucket boundary does
        # not occupy the next bucket.
        last = min(buckets - 1, math.ceil(end / _BUCKET_SECONDS) - 1)
        for index in range(first, last + 1):
            speech[index] = 1.0
    mouth = [None] * buckets
    for moment, aperture in samples:
        index = min(buckets - 1, int(moment / _BUCKET_SECONDS))
        mouth[index] = aperture if mouth[index] is None else max(
            mouth[index], aperture)
    present = [value for value in mouth if value is not None]
    coverage = len(present) / buckets
    if coverage < _MIN_FACE_COVERAGE:
        return {**base, "status": "insufficient_face_coverage",
                "face_coverage": round(coverage, 3), "samples": len(samples)}
    # Mouth-active = aperture above the midpoint of its observed range.
    threshold = (min(present) + max(present)) / 2
    if max(present) - min(present) <= 1e-9:
        return {**base, "status": "insufficient_motion",
                "face_coverage": round(coverage, 3), "samples": len(samples)}
    best = None
    for lag in range(-_MAX_LAG_BUCKETS, _MAX_LAG_BUCKETS + 1):
        pairs = [(value, speech[index + lag])
                 for index, value in enumerate(mouth)
                 if value is not None and 0 <= index + lag < buckets]
        score = _correlation(pairs)
        if score is not None and (best is None or score > best[0]):
            best = (score, lag)
    if best is None:
        return {**base, "status": "insufficient_motion",
                "face_coverage": round(coverage, 3), "samples": len(samples)}
    score, lag = best
    # Overlap at the best lag.
    true_pos = false_pos = false_neg = 0
    for index, value in enumerate(mouth):
        if value is None or not 0 <= index + lag < buckets:
            continue
        mouth_active = value > threshold
        speech_active = speech[index + lag] > 0
        if mouth_active and speech_active:
            true_pos += 1
        elif mouth_active:
            false_pos += 1
        elif speech_active:
            false_neg += 1
    precision = true_pos / (true_pos + false_pos) if true_pos + false_pos else 0.0
    recall = true_pos / (true_pos + false_neg) if true_pos + false_neg else 0.0
    f1 = (2 * precision * recall / (precision + recall)
          if precision + recall else 0.0)
    return {
        "status": "diagnostic_only", "verified": False, "blocking": False,
        "method": "mouth_motion_vs_speech_activity",
        "correlation": round(score, 3),
        "offset_ms": lag * int(_BUCKET_SECONDS * 1000),
        "face_coverage": round(coverage, 3),
        "activity_precision": round(precision, 3),
        "activity_recall": round(recall, 3),
        "activity_f1": round(f1, 3),
        "samples": len(samples),
    }


def score_transcript_timing(planned_starts, observed_starts,
                            tolerance_seconds: float = 0.75) -> dict:
    """Compare planned dialogue cue starts with recognised speech starts.

    Advisory only: timing agreement shows speech landed when planned; it
    does not show the mouth matched it.
    """
    base = {"status": "insufficient_data", "verified": False,
            "blocking": False, "method": "transcript_timing_alignment"}
    try:
        planned = [float(v) for v in planned_starts or []]
        observed = [float(v) for v in observed_starts or []]
    except (TypeError, ValueError):
        return base
    if not planned or len(planned) != len(observed):
        return {**base, "cues": min(len(planned), len(observed))}
    offsets = [abs(o - p) for p, o in zip(planned, observed)]
    within = sum(1 for offset in offsets if offset <= tolerance_seconds)
    return {
        "status": "diagnostic_only", "verified": False, "blocking": False,
        "method": "transcript_timing_alignment",
        "cues": len(planned),
        "mean_abs_offset_seconds": round(sum(offsets) / len(offsets), 3),
        "max_abs_offset_seconds": round(max(offsets), 3),
        "within_tolerance_fraction": round(within / len(planned), 3),
        "tolerance_seconds": tolerance_seconds,
    }
