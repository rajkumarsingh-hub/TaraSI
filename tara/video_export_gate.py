"""Fail-closed export gate for generated video.

An export may be recorded only when, at export time:

* a visual quality review result is present and bound to this export:
  it must carry a fresh timestamp (``checked_at`` / ``reviewed_at``)
  and the output path it describes (``single_file_export``) matching
  the file being recorded — a missing timestamp or path is not fresh
  and blocks, it is never assumed current — and its status shows the review
  actually ran (``passed`` / ``repaired`` / ``attention``), or the user
  explicitly chose a flow that skips visual review (Fast mode) or passed an
  explicit ``user_override``;
* the burned-in text / subtitle pixel check ran and reported ``clear``
  (including its stream check, when present), and no burned subtitles were
  detected.

The text check is a hard gate: neither Fast mode nor ``user_override`` can
bypass a ``text_detected`` / ``unavailable`` / missing pixel-text result.
That is the 2026-12-13 post-mortem failure (export succeeding with the
reviewer down and garbled burned-in captions) made impossible at the
recording choke point, regardless of which caller finalizes the export.

``attention`` means the review ran and found quality below threshold; the
clip is saved for inspection, as before. Only an unavailable / missing /
stale review blocks.

When the review carries a stick-video quality score (``stick_score``,
from ``tara.stick_quality_score.score_stick_video``), a ``reject``
verdict is likewise a hard block: neither Fast mode nor
``user_override`` waives a measured stick-quality rejection.  Reviews
without ``stick_score`` (non-stick styles) are unaffected.
"""
from __future__ import annotations

import time

# A review older than this at export time is stale: it cannot describe the
# file being exported now. Fresh reviews are produced immediately before
# export, so a generous window only rejects genuinely reused results.
MAX_REVIEW_AGE_SECONDS = 24 * 60 * 60
# Tolerate small clock skew for a review stamped slightly in the future.
MAX_REVIEW_FUTURE_SKEW_SECONDS = 300

_REVIEW_RAN_STATUSES = {"passed", "repaired", "attention"}
_REVIEW_SKIPPED_STATUSES = {"not_requested"}


class ExportGateError(RuntimeError):
    """Export blocked because review/text verification did not pass."""


def _review_timestamp(review: dict) -> float | None:
    for key in ("reviewed_at", "checked_at", "review_timestamp"):
        value = review.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
    return None


def bind_review_to_output(review: dict, output_path: str,
                          now: float | None = None) -> dict:
    """Stamp a review record with the output it describes and when.

    Callers invoke this at the moment the finished file has actually
    been checked (pixel-text check done, tracks muxed), immediately
    before recording the export. ``checked_at`` therefore means "this
    record was verified against this file at this time"; it must not
    be stamped earlier to make a stale review look fresh.
    """
    review["single_file_export"] = str(output_path)
    review["checked_at"] = time.time() if now is None else float(now)
    return review


def _stick_score_block(review: dict) -> str | None:
    """Blocking reason when ``review['stick_score']`` rejects, else None.

    Accepts the ``score_stick_video`` result dict, a bare overall number
    (0-10, floor 7.0), or a verdict string.  A present but malformed /
    unverifiable score blocks (fail closed); an absent key does not.
    """
    if "stick_score" not in review or review.get("stick_score") is None:
        return None
    score = review["stick_score"]
    if isinstance(score, dict):
        verdict = str(score.get("verdict") or "").strip().lower()
        overall = score.get("overall")
        critical = score.get("critical_failures")
        rejected = (
            verdict == "reject"
            or (isinstance(critical, (list, tuple)) and len(critical) > 0)
            or (not verdict and isinstance(overall, (int, float))
                and not isinstance(overall, bool) and float(overall) < 7.0))
        if rejected:
            detail = "; ".join(
                str(item) for item in (score.get("reasons") or [])
                if str(item).strip())
            overall_text = (f" overall={float(overall):.2f}"
                            if isinstance(overall, (int, float))
                            and not isinstance(overall, bool) else "")
            return ("Export blocked: stick quality score rejected this "
                    f"video.{overall_text}"
                    + (f" {detail}" if detail else ""))
        if verdict == "pass":
            return None
        return ("Export blocked: stick quality score is present but "
                "unverifiable (no pass/reject verdict). Re-score the "
                "video before exporting.")
    if isinstance(score, (int, float)) and not isinstance(score, bool):
        if float(score) < 7.0:
            return ("Export blocked: stick quality score rejected this "
                    f"video. overall={float(score):.2f} (< 7.0 floor)")
        return None
    if isinstance(score, str) and score.strip().lower() == "pass":
        return None
    if isinstance(score, str) and score.strip().lower() == "reject":
        return "Export blocked: stick quality score rejected this video."
    return ("Export blocked: stick quality score is present but "
            "unverifiable. Re-score the video before exporting.")


def evaluate_export_gate(quality_review, *, output_path: str = "",
                         execution_mode: str = "current",
                         user_override: bool = False,
                         now: float | None = None) -> dict:
    """Return the gate decision dict, or raise ExportGateError to block.

    The returned dict is stored on the export record so an override is
    always visible and auditable after the fact.
    """
    checked_at = time.time() if now is None else float(now)
    reasons: list[str] = []
    override_used = False

    if not isinstance(quality_review, dict) or not quality_review:
        raise ExportGateError(
            "Export blocked: no quality review result. "
            "Run visual review before exporting.")
    review = quality_review

    # --- burned-in text / subtitles: hard gate, no override ---
    text_check = review.get("pixel_text_check")
    if not isinstance(text_check, dict) or not text_check:
        raise ExportGateError(
            "Export blocked: burned-in text check result is missing. "
            "Verify the finished frames are free of visible text first.")
    if text_check.get("status") == "text_detected":
        raise ExportGateError(
            "Export blocked: burned-in text/subtitles detected in the "
            "finished frames. Regenerate to obtain a clean frame.")
    if text_check.get("status") != "clear":
        raise ExportGateError(
            "Export blocked: burned-in text check was unavailable "
            f"({text_check.get('status')!r}). Restore Tara's text checker "
            "and try again.")
    stream_check = text_check.get("stream_check")
    if isinstance(stream_check, dict) and stream_check.get("status") != "clear":
        raise ExportGateError(
            "Export blocked: finished video stream check did not pass.")
    if review.get("burned_subtitles_detected") is True:
        raise ExportGateError(
            "Export blocked: burned-in subtitles were detected.")

    # --- stick quality score: hard gate when present, no override ---
    stick_block = _stick_score_block(review)
    if stick_block:
        raise ExportGateError(stick_block)

    # --- visual review: must have run, be fresh, and match this output ---
    # Binding is required, not optional: a review record with no
    # timestamp cannot be shown fresh, and one with no output path
    # cannot be shown to describe this file. Neither Fast mode nor a
    # user override waives provenance (they waive review quality only).
    reviewed_output = review.get("single_file_export")
    if not isinstance(reviewed_output, str) or not reviewed_output:
        raise ExportGateError(
            "Export blocked: quality review result is not bound to an "
            "output file (missing single_file_export). Re-run review "
            "for this export.")
    if output_path and reviewed_output != output_path:
        raise ExportGateError(
            "Export blocked: quality review result is for a different "
            "file (stale review). Re-run review for this export.")
    stamp = _review_timestamp(review)
    if stamp is None:
        raise ExportGateError(
            "Export blocked: quality review result has no timestamp, "
            "so it cannot be shown fresh. Re-run review before exporting.")
    age = checked_at - stamp
    if age > MAX_REVIEW_AGE_SECONDS:
        raise ExportGateError(
            "Export blocked: quality review result is stale "
            f"({age:.0f}s old). Re-run review before exporting.")
    if age < -MAX_REVIEW_FUTURE_SKEW_SECONDS:
        raise ExportGateError(
            "Export blocked: quality review timestamp is in the "
            "future. Re-run review before exporting.")

    status = str(review.get("status") or "")
    if status in _REVIEW_RAN_STATUSES:
        reasons.append(f"visual review ran (status={status})")
    elif status in _REVIEW_SKIPPED_STATUSES and execution_mode == "fast":
        # Fast mode is an explicit user choice to skip visual review and
        # retakes. It never skips the pixel-text check above.
        override_used = True
        reasons.append("visual review skipped by explicit Fast mode choice")
    elif user_override:
        override_used = True
        reasons.append(
            f"visual review status {status or 'missing'!r} accepted by "
            "explicit user override")
    elif status == "unavailable":
        raise ExportGateError(
            "Export blocked: visual review was unavailable. Restore the "
            "local vision reviewer, or explicitly choose Fast mode / "
            "override, before exporting.")
    elif status in _REVIEW_SKIPPED_STATUSES:
        raise ExportGateError(
            "Export blocked: visual review was not requested outside "
            "Fast mode. Run review before exporting.")
    else:
        raise ExportGateError(
            f"Export blocked: unrecognised quality review status "
            f"{status or 'missing'!r}. Re-run review before exporting.")

    reasons.append("burned-in text check clear")
    stick_score = review.get("stick_score")
    stick_summary = None
    if isinstance(stick_score, dict):
        stick_summary = {
            "verdict": stick_score.get("verdict"),
            "overall": stick_score.get("overall"),
        }
        reasons.append(
            "stick quality score passed "
            f"(overall={stick_score.get('overall')})")
    elif stick_score is not None:
        stick_summary = {
            "verdict": "pass",
            "overall": stick_score if isinstance(stick_score, (int, float))
            and not isinstance(stick_score, bool) else None,
        }
        reasons.append(f"stick quality score passed ({stick_score})")
    # Degraded subsystems (soundscape/speech unavailable etc.) are
    # recorded explicitly on the decision, never folded silently into
    # an "attention" status. Recording them does not block here; the
    # callers that must fail closed on a subsystem do so before export.
    raw_degraded = review.get("degraded")
    degraded = ([str(item) for item in raw_degraded if str(item).strip()]
                if isinstance(raw_degraded, (list, tuple)) else [])
    if degraded:
        reasons.append("degraded subsystems recorded: " + ", ".join(degraded))
    return {
        "decision": "allowed",
        "checked_at": checked_at,
        "review_timestamp": stamp,
        "output_path": reviewed_output,
        "review_status": status,
        "pixel_text_status": "clear",
        "execution_mode": execution_mode,
        "override_used": override_used,
        "stick_score": stick_summary,
        "degraded": degraded,
        "reasons": reasons,
    }


def run_export_gate(reviewer, *, output_path: str = "",
                    execution_mode: str = "current",
                    user_override: bool = False,
                    now: float | None = None) -> tuple[dict, dict]:
    """Call ``reviewer()`` and gate its result, failing closed.

    A reviewer that raises (down/unavailable) or returns nothing blocks
    the export instead of being treated as a pass. Returns
    ``(quality_review, gate_decision)``.
    """
    try:
        review = reviewer()
    except ExportGateError:
        raise
    except Exception as exc:
        raise ExportGateError(
            "Export blocked: visual reviewer unavailable "
            f"({type(exc).__name__}: {exc}).") from exc
    decision = evaluate_export_gate(
        review, output_path=output_path, execution_mode=execution_mode,
        user_override=user_override, now=now)
    return review, decision
