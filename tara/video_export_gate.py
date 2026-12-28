"""Fail-closed export gate for generated video.

An export may be recorded only when, at export time:

* a visual quality review result is present and fresh (not missing, not
  stale, not for a different output file), and its status shows the review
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

    # --- visual review: must have run, be fresh, and match this output ---
    reviewed_output = review.get("single_file_export")
    if output_path and isinstance(reviewed_output, str) and reviewed_output \
            and reviewed_output != output_path:
        raise ExportGateError(
            "Export blocked: quality review result is for a different "
            "file (stale review). Re-run review for this export.")
    stamp = _review_timestamp(review)
    if stamp is not None:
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
    return {
        "decision": "allowed",
        "checked_at": checked_at,
        "review_status": status,
        "pixel_text_status": "clear",
        "execution_mode": execution_mode,
        "override_used": override_used,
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
