"""Local frame-to-frame visual review for Tara-generated video candidates."""

from __future__ import annotations

import base64
import json
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable


class VideoReviewError(RuntimeError):
    """Raised when local frame review cannot produce a trustworthy result."""


REVIEW_BATCH_SIZE = 4
REVIEW_STRIDE = REVIEW_BATCH_SIZE - 1
PROMPT_MATCH_THRESHOLD = 98


def adjacent_frame_batches(frame_count: int, batch_size: int = REVIEW_BATCH_SIZE) -> list[list[int]]:
    """Partition frames into overlapping batches so every adjacent pair is reviewed once."""
    if frame_count < 2 or batch_size < 2:
        return []
    stride = batch_size - 1
    return [list(range(start, min(frame_count, start + batch_size))) for start in range(0, frame_count - 1, stride)]


def anomaly_windows(transitions: list[dict], fps: int, frame_count: int, margin_latents: int = 1) -> list[dict]:
    """Map flagged pixel-frame transitions to merged, context-padded LTX latent windows."""
    if fps < 1 or frame_count < 1:
        return []
    latent_count = max(1, (frame_count - 1 + 7) // 8 + 1)
    windows = []
    for item in sorted(transitions, key=lambda row: int(row["frame"])):
        frame = max(0, min(frame_count - 1, int(item["frame"])))
        center = frame // 8
        start = max(0, center - margin_latents)
        end = min(latent_count, center + margin_latents + 2)
        if windows and start <= windows[-1]["end_frame"]:
            windows[-1]["end_frame"] = max(windows[-1]["end_frame"], end)
            windows[-1]["end_pixel_frame"] = min(frame_count, windows[-1]["end_frame"] * 8 - 1)
            windows[-1]["end_seconds"] = min((frame_count - 1) / fps, (windows[-1]["end_frame"] * 8 - 1) / fps)
            windows[-1]["evidence"].append(item.get("evidence", "Structural change flagged."))
            windows[-1]["confidence"] = max(windows[-1]["confidence"], float(item.get("confidence", 0)))
        else:
            start_pixel = max(0, start * 8 - 1)
            end_pixel = min(frame_count, end * 8 - 1)
            windows.append({
                "start_frame": start,
                "end_frame": end,
                "start_pixel_frame": start_pixel,
                "end_pixel_frame": end_pixel,
                "start_seconds": max(0.0, (start * 8 - 1) / fps),
                "end_seconds": min((frame_count - 1) / fps, (end * 8 - 1) / fps),
                "confidence": float(item.get("confidence", 0)),
                "evidence": [item.get("evidence", "Structural change flagged.")],
            })
    return windows


def score_for_window(review: dict, window: dict) -> int:
    """Return the weakest continuity or prompt match score in a retake window."""
    start = int(window.get("start_pixel_frame", 0))
    end = int(window.get("end_pixel_frame", review.get("frames_checked", 0)))
    scores = [
        min(int(item.get("score", 0)), int(item.get("prompt_match_score", 100))) for item in review.get("transitions", [])
        if start <= int(item.get("frame", -1)) < end
    ]
    return min(scores, default=int(review.get("score", 0)))


def replace_best_regions(regions: list[dict], replacement: dict) -> list[dict]:
    """Replace overlapping source intervals while preserving non-overlapping best takes."""
    start, end = int(replacement["start_pixel_frame"]), int(replacement["end_pixel_frame"])
    updated = []
    for region in regions:
        old_start, old_end = int(region["start_pixel_frame"]), int(region["end_pixel_frame"])
        if old_end <= start or old_start >= end:
            updated.append(region)
            continue
        if old_start < start:
            updated.append({**region, "end_pixel_frame": start})
        if old_end > end:
            updated.append({**region, "start_pixel_frame": end})
    updated.append(replacement)
    return sorted(updated, key=lambda item: int(item["start_pixel_frame"]))


def stitch_best_regions(base_video: Path, regions: list[dict], output_path: Path, frame_count: int, fps: int, width: int, height: int) -> None:
    """Assemble the best-scoring temporally retaken regions and encode one playable clip."""
    base_video, output_path = Path(base_video), Path(output_path)
    if frame_count < 1 or fps < 1 or width < 1 or height < 1:
        raise VideoReviewError("Video dimensions or timing are invalid for assembling reviewed regions.")
    segments = []
    cursor = 0
    for region in sorted(regions, key=lambda item: int(item["start_pixel_frame"])):
        start = max(cursor, min(frame_count, int(region["start_pixel_frame"])))
        end = max(start, min(frame_count, int(region["end_pixel_frame"])))
        if start > cursor:
            segments.append((base_video, cursor, start))
        if end > start:
            segments.append((Path(region["source_path"]), start, end))
            cursor = end
    if cursor < frame_count:
        segments.append((base_video, cursor, frame_count))
    if not segments:
        raise VideoReviewError("No video frames were selected for the reviewed output.")

    command = ["ffmpeg", "-v", "error", "-y"]
    for source, _, _ in segments:
        command.extend(["-i", str(source)])
    filters = []
    labels = []
    for index, (_, start, end) in enumerate(segments):
        label = f"v{index}"
        filters.append(
            f"[{index}:v:0]trim=start_frame={start}:end_frame={end},setpts=PTS-STARTPTS,"
            f"scale={width}:{height}:flags=lanczos,setsar=1,format=yuv420p[{label}]"
        )
        labels.append(f"[{label}]")
    filters.append("".join(labels) + f"concat=n={len(labels)}:v=1:a=0[outv]")
    command.extend([
        "-filter_complex", ";".join(filters), "-map", "[outv]", "-map", "0:a?", "-r", str(fps),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "aac", "-shortest",
        "-movflags", "+faststart", str(output_path),
    ])
    subprocess.run(command, capture_output=True, check=True)


def _request_pairwise_review(host: str, model: str, prompt: str, frame_indices: list[int], image_paths: list[Path]) -> list[dict]:
    images = [base64.b64encode(path.read_bytes()).decode("ascii") for path in image_paths]
    indexed_prompt = (
        "You are reviewing ordered frames from one generated video. The intended scene is: "
        f"{prompt[:20_000]}\n"
        f"Frames in this batch have global pixel-frame indices {frame_indices}. Compare every adjacent pair. "
        "Score each adjacent pair in three independent dimensions from 0 to 100. "
        "character_score assesses age/readability (including whether a child visibly reads as a young boy or girl when intended), "
        "identity, face/body proportions, anatomy, clothing, subject count, and the character's position and action. "
        "background_score assesses the setting and objects, including layout, object identity and position, camera continuity, "
        "and character-to-background spatial relationships (for example, a sofa stays in place when a child walks away). "
        "prompt_match_score measures how well visible content follows the intended scene: required subjects, action, setting, objects, "
        "appearance, and camera or mood details when visible. Do not penalize details that cannot yet be visible in this pair; "
        "score only observable prompt requirements. A missing, contradicted, or substituted required element lowers this score. "
        "The continuity score is the equally weighted mean of character_score and background_score. "
        "For either dimension, 100 means fully coherent; 96-99 means only negligible variation; 85-95 means a noticeable "
        "inconsistency; 60-84 means a clear defect; 0-59 means a severe identity, anatomy, object, or spatial-continuity failure. "
        "Normal motion, pose changes, camera movement, and plausible occlusion should still score highly when continuity is correct. "
        "Judge only visible evidence, never invent defects. For every pair, explicitly check for subtitle or caption text burned into the pixels. "
        "A subtitle is text overlaid as a caption (especially lower-screen dialogue text), not ordinary text that is physically part of a sign, label, or scene prop. "
        "Set burned_subtitles=true if any subtitle-like overlay is visible in either frame of the pair, and explain its location in text_overlay_evidence; otherwise set false and say none. "
        "Keep each evidence note to eight words or fewer and the JSON compact. "
        "Return JSON only with this exact shape: "
        f'{{"transitions":[{{"pair":{frame_indices[0]},"character_score":98,"background_score":96,"prompt_match_score":99,"burned_subtitles":false,"text_overlay_evidence":"none visible","kind":"consistent_motion","character_evidence":"short reason","background_evidence":"short reason","prompt_match_evidence":"short reason"}}]}}. '
        f"Pair values are global indices into this video: for frames {frame_indices}, assess pairs "
        f"{list(zip(frame_indices, frame_indices[1:]))} and use the first index from each pair. Include exactly one score per pair."
    )
    body = {
        "model": model,
        "stream": False,
        "think": False,
        "format": "json",
        "keep_alive": "10m",
        "options": {"num_predict": 768},
        "messages": [{"role": "user", "content": indexed_prompt, "images": images}],
    }
    request = urllib.request.Request(
        f"{host.rstrip('/')}/api/chat",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            result = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise VideoReviewError(f"Local visual reviewer request failed: {exc}") from exc
    if not isinstance(result, dict) or not isinstance(result.get("message"), dict):
        raise VideoReviewError("Local visual reviewer returned an invalid response envelope.")
    content = result["message"].get("content", "")
    try:
        parsed = json.loads(content)
    except (TypeError, json.JSONDecodeError) as exc:
        if len(frame_indices) > 2:
            paths_by_index = dict(zip(frame_indices, image_paths))
            retry_assessments = []
            for first in frame_indices[:-1]:
                retry_assessments.extend(_request_pairwise_review(
                    host, model, prompt, [first, first + 1], [paths_by_index[first], paths_by_index[first + 1]],
                ))
            return retry_assessments
        raise VideoReviewError("Local visual reviewer returned an invalid JSON assessment.") from exc
    transitions = parsed.get("transitions") if isinstance(parsed, dict) else None
    if not isinstance(transitions, list):
        raise VideoReviewError("Local visual reviewer did not assess adjacent frame pairs.")
    assessments = []
    pair_set = set(zip(frame_indices, frame_indices[1:]))
    global_pair_starts = [first for first, _ in sorted(pair_set)]
    assessed = set()
    for item in transitions:
        if not isinstance(item, dict):
            continue
        try:
            reported_pair = int(item.get("pair"))
            burned_subtitles = item.get("burned_subtitles")
            text_overlay_evidence = item.get("text_overlay_evidence")
            if not isinstance(burned_subtitles, bool) or not isinstance(text_overlay_evidence, str) or not text_overlay_evidence.strip():
                continue
            character_score = item.get("character_score")
            background_score = item.get("background_score")
            prompt_match_score = item.get("prompt_match_score")
            scores = (character_score, background_score, prompt_match_score)
            if any(isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 100 for score in scores):
                continue
            character_score = round(character_score)
            background_score = round(background_score)
            prompt_match_score = round(prompt_match_score)
            score = 0 if burned_subtitles else round((character_score + background_score) / 2)
        except (TypeError, ValueError):
            continue
        if len(frame_indices) == 2 and reported_pair in {0, frame_indices[0]}:
            first = frame_indices[0]
        elif reported_pair in global_pair_starts:
            first = reported_pair
        elif 0 <= reported_pair < len(global_pair_starts):
            # Vision models often treat pair indexes as batch-local despite the global-index instruction.
            first = global_pair_starts[reported_pair]
        else:
            continue
        assessed.add(first)
        assessments.append({
            "frame": first,
            "score": score,
            "character_score": character_score,
            "background_score": background_score,
            "prompt_match_score": prompt_match_score,
            "burned_subtitles": burned_subtitles,
            "text_overlay_evidence": text_overlay_evidence.strip()[:180],
            "kind": str(item.get("kind") or "visual_continuity")[:80],
            "character_evidence": str(item.get("character_evidence") or "No character detail supplied.")[:180],
            "background_evidence": str(item.get("background_evidence") or "No background detail supplied.")[:180],
            "prompt_match_evidence": str(item.get("prompt_match_evidence") or "No prompt-match detail supplied.")[:180],
            "evidence": (
                ("Burned-in subtitles: " + text_overlay_evidence.strip()[:100] + ". ")
                if burned_subtitles else ""
            ) + (
                "Character: " + str(item.get("character_evidence") or "not specified")[:120]
                + " Background: " + str(item.get("background_evidence") or "not specified")[:120]
                + " Prompt match: " + str(item.get("prompt_match_evidence") or "not specified")[:120]
            )[:300],
        })
    missing = {first for first, _ in pair_set} - assessed
    if missing:
        if len(frame_indices) == 2:
            raise VideoReviewError(f"Local visual reviewer skipped {len(missing)} adjacent frame pair(s).")
        paths_by_index = dict(zip(frame_indices, image_paths))
        for first in sorted(missing):
            assessments.extend(_request_pairwise_review(
                host, model, prompt, [first, first + 1], [paths_by_index[first], paths_by_index[first + 1]],
            ))
    return assessments


def review_video_file(
    video_path: Path,
    prompt: str,
    model: str,
    ollama_host: str,
    on_progress: Callable[[str], None] | None = None,
    approval_percent: int = 95,
) -> dict:
    """Decode and compare every adjacent frame using the configured local vision model."""
    video_path = Path(video_path)
    if isinstance(approval_percent, bool) or not isinstance(approval_percent, int) or not 0 <= approval_percent <= 100:
        raise VideoReviewError("The video review approval percentage must be a whole number from 0 to 100.")
    if not video_path.is_file() or not model.strip():
        raise VideoReviewError("A generated video and a compatible local vision model are required for review.")
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height,r_frame_rate,nb_frames", "-of", "json", str(video_path)],
        capture_output=True,
        text=True,
        check=True,
    )
    metadata = json.loads(probe.stdout)
    streams = [s for s in metadata.get("streams", []) if s.get("width") and s.get("height")]
    if not streams:
        raise VideoReviewError("The generated candidate has no readable video stream.")
    stream = streams[0]
    try:
        numerator, denominator = str(stream.get("r_frame_rate", "24/1")).split("/", 1)
        fps = max(1, round(float(numerator) / float(denominator)))
    except (ValueError, ZeroDivisionError):
        fps = 24
    with tempfile.TemporaryDirectory(prefix="tara-frame-review-") as temp_dir:
        pattern = str(Path(temp_dir) / "frame-%06d.jpg")
        subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(video_path), "-vsync", "0", "-vf", "scale=384:-2", "-q:v", "3", pattern],
            capture_output=True,
            check=True,
        )
        paths = sorted(Path(temp_dir).glob("frame-*.jpg"))
        if len(paths) < 2:
            raise VideoReviewError("FFmpeg could not decode enough frames to compare this video.")
        batches = adjacent_frame_batches(len(paths))
        reviewed: dict[int, dict] = {}
        for batch_number, frame_indices in enumerate(batches, start=1):
            assessments = _request_pairwise_review(
                ollama_host,
                model,
                prompt,
                frame_indices,
                [paths[index] for index in frame_indices],
            )
            for item in assessments:
                # The real Ollama path validates these reviewer fields; defaults keep
                # injected/test reviewers compatible while retaining a complete schema.
                item.setdefault("prompt_match_score", 100)
                item.setdefault("burned_subtitles", False)
                item.setdefault("text_overlay_evidence", "none reported")
                current = reviewed.get(item["frame"])
                item_quality = min(item["score"], item.get("prompt_match_score", 100))
                current_quality = min(current["score"], current.get("prompt_match_score", 100)) if current else 101
                if current is None or item_quality < current_quality:
                    reviewed[item["frame"]] = item
            if on_progress:
                current_score = min((item["score"] for item in reviewed.values()), default=0)
                on_progress(f"Reviewing adjacent frames {frame_indices[-1] + 1}/{len(paths)} · current score {current_score}/100 · approval {approval_percent}%…")
    transitions = sorted(reviewed.values(), key=lambda item: item["frame"])
    anomalies = [item for item in transitions if item.get("burned_subtitles") or item["score"] <= approval_percent or item["prompt_match_score"] < PROMPT_MATCH_THRESHOLD]
    windows = anomaly_windows([
        {**item, "confidence": 1 - min(item["score"], item["prompt_match_score"]) / 100}
        for item in anomalies
    ], fps, len(paths))
    overall_score = min((item["score"] for item in transitions), default=0)
    prompt_match_score = min((item["prompt_match_score"] for item in transitions), default=0)
    return {
        "status": "attention" if anomalies else "passed",
        "model": model,
        "score": overall_score,
        "prompt_match_score": prompt_match_score,
        "prompt_match_threshold": PROMPT_MATCH_THRESHOLD,
        "prompt_match_label": "model estimate; not a calibrated accuracy guarantee",
        "approval_percent": approval_percent,
        "frames_checked": len(paths),
        "frame_count": len(paths),
        "frame_rate": fps,
        "transitions_checked": max(0, len(paths) - 1),
        "transitions": transitions,
        "anomalies": anomalies,
        "repair_windows": windows,
        "duration_seconds": float(metadata.get("format", {}).get("duration") or 0),
        "resolution": {"width": int(stream["width"]), "height": int(stream["height"])},
    }
