"""Select up to three independently scored versions of each flagged video unit."""

from pathlib import Path
import subprocess

from tara.diagnostics import log_exception
from tara.video_review import VideoReviewError, summarize_review, transition_passes_approval


def conform_retake(path, baseline):
    """Align the model's 8n+1 output with the original pixel timeline."""
    from tara.video_tracks import VideoTrackError, conform_video_length
    try:
        resolution = baseline["resolution"]
        conform_video_length(path, int(baseline["frame_count"]), int(baseline["frame_rate"]),
                             width=int(resolution["width"]), height=int(resolution["height"]))
    except (KeyError, ValueError, OSError, subprocess.SubprocessError, VideoTrackError) as exc:
        raise VideoReviewError("The retake could not be aligned to the original timeline.") from exc


def select_scored_versions(source, initial, threshold, max_versions, generate, score, check_cancel):
    """Generate from the original source; score each new version once, stopping on approval.

    generate(source, window, version) returns a new path or None.
    score(path, window, initial, version) returns a selective review on the original timeline.
    Returned regions refer to files owned by the caller's temporary directory.
    """
    max_versions = max(1, min(3, int(max_versions)))
    count = int(initial.get("frame_count", initial["frames_checked"]))
    original = {int(row["frame"]): row for row in initial["transitions"]}
    planned = set(initial.get("planned_pair_indices", range(count - 1)))
    if not planned or not planned.issubset(original) or any(not 0 <= i < count - 1 for i in original):
        raise VideoReviewError("The initial review must cover every adjacent pair.")
    final = dict(original)
    regions, history = [], []
    attempts = 0

    def pair_range(window):
        return (max(0, int(window["start_pixel_frame"]) - 1),
                min(count - 1, int(window["end_pixel_frame"])))

    def quality(rows):
        approved = bool(rows) and all(transition_passes_approval(row, threshold) for row in rows)
        clean = bool(rows) and all(row.get("burned_subtitles") is False
                                   and row.get("cast_violation") is not True
                                   and row.get("object_source_violation") is not True
                                   and row.get("review_confirmation") not in {"confirmed", "uncertain"} for row in rows)
        values = [min(int(row["score"]), int(row["prompt_match_score"])) for row in rows]
        return (approved, clean, min(values, default=-1), sum(values))

    # Overlapping padded windows form one unit, so no pair is scored twice.
    units = []
    for window in sorted(initial.get("repair_windows") or [], key=lambda w: pair_range(w)[0]):
        start, end = pair_range(window)
        if not 0 <= start < end <= count - 1:
            raise VideoReviewError("A repair unit is outside the video.")
        if units and start < pair_range(units[-1])[1]:
            previous = units[-1]
            for key in ("end_pixel_frame", "end_frame", "end_seconds"):
                previous[key] = max(previous[key], window[key])
            previous["evidence"] = [*previous.get("evidence", []), *window.get("evidence", [])]
        else:
            units.append(dict(window))

    for index, window in enumerate(units):
        check_cancel()
        start, end = pair_range(window)
        indices = sorted(i for i in original if start <= i < end)
        original_rows = [original[i] for i in indices]
        best_rows, best_path, best_version = original_rows, Path(source), 1
        best_quality = quality(original_rows)
        versions = [{"version": 1, "approved": best_quality[0], "score": best_quality[2]}]
        candidates = []
        for version in range(2, max_versions + 1):
            if best_quality[0]:
                break
            check_cancel()
            attempts = max(attempts, version - 1)
            try:
                path = generate(Path(source), window, version)
            except (OSError, subprocess.SubprocessError):
                log_exception("video_versions", "generate_retake")
                check_cancel()
                path = None
            if path is None:
                versions.append({"version": version, "status": "generation_failed"})
                continue
            path = Path(path)
            if path == Path(source) or path in candidates:
                raise ValueError("Each retake must have its own output file.")
            candidates.append(path)
            try:
                candidate = score(path, window, initial, version)
                rows_by_frame = {int(row["frame"]): row for row in candidate["transitions"]}
                rows = [rows_by_frame[i] for i in indices]
                # A retake must also pass the actual joins against the original.
                joins = [row for i, row in rows_by_frame.items() if start <= i < end and i not in indices]
                if joins and not all(transition_passes_approval(row, threshold) for row in joins):
                    raise VideoReviewError("A retake join needs attention.")
                rating = quality(rows)
            except (VideoReviewError, OSError, subprocess.SubprocessError, KeyError):
                log_exception("video_versions", "score_retake")
                check_cancel()
                versions.append({"version": version, "status": "review_unavailable"})
                continue
            versions.append({"version": version, "approved": rating[0], "score": rating[2]})
            if rating > best_quality:
                best_rows, best_path, best_version, best_quality = rows + joins, path, version, rating
        check_cancel()
        for row in best_rows:
            final[int(row["frame"])] = row
        if best_version != 1:
            regions.append({"start_pixel_frame": window["start_pixel_frame"],
                            "end_pixel_frame": window["end_pixel_frame"], "source_path": str(best_path),
                            "score": best_quality[2], "iteration": best_version - 1})
        history.append({"unit": index, "start_pixel_frame": window["start_pixel_frame"],
                        "end_pixel_frame": window["end_pixel_frame"], "selected_version": best_version,
                        "approved": best_quality[0], "versions": versions})
        for path in candidates:
            if path != best_path:
                path.unlink(missing_ok=True)
    result = summarize_review(initial, list(final.values()), threshold)
    return result, regions, history, attempts
