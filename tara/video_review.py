"""Local frame-to-frame visual review for Tara-generated video candidates."""

from __future__ import annotations

from tara.diagnostics import log_exception

import base64
import json
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from typing import Callable
from tara.model_providers import provider_for_endpoint
from tara.video_rules import strip_managed_rules, type_visual_review_rules, visual_review_rules


class VideoReviewError(RuntimeError):
    """Raised when local frame review cannot produce a trustworthy result."""


REVIEW_BATCH_SIZE = 4
REVIEW_STRIDE = REVIEW_BATCH_SIZE - 1
PROMPT_MATCH_THRESHOLD = 98


def _review_memory_snapshot() -> tuple[int, int] | None:
    """Return total and estimated available unified memory on macOS."""
    if sys.platform != "darwin":
        return None
    try:
        total = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True,
                                   text=True, check=True, timeout=2).stdout.strip())
        stats = subprocess.run(["vm_stat"], capture_output=True, text=True, check=True, timeout=2).stdout
        page_size = int(re.search(r"page size of (\d+) bytes", stats).group(1))
        pages = sum(int(match.group(1)) for match in re.finditer(
            r"^Pages (?:free|inactive|speculative|purgeable):\s*(\d+)\.", stats, re.M))
        available = pages * page_size
        return (total, available) if total > 0 and available > 0 else None
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        log_exception("video_review", "_review_memory_snapshot:except:41")
        return None


def _review_parallel_headroom() -> bool:
    """Unknown memory never admits overlap."""
    snapshot = _review_memory_snapshot()
    return bool(snapshot and snapshot[1] >= max(4 * 1024**3, snapshot[0] // 5))


def _scheduled_reviews(batches, request, *, parallel=False, on_schedule=None, check_cancel=None):
    """Calibrate two independent requests against serial work, without duplicating good results."""
    def notify(mode, measurement=None):
        nonlocal last_mode
        if mode != last_mode and on_schedule:
            on_schedule(mode, measurement or {})
        last_mode = mode

    last_mode = None
    baseline = []
    qualified = False
    disabled = not parallel or len(batches) < 7
    slow_pairs = 0
    index = 0
    last_sample = float("-inf")
    headroom = False
    while index < len(batches):
        if check_cancel:
            check_cancel()
        can_pair = not disabled and len(baseline) >= 2 and index + 1 < len(batches)
        if can_pair and time.monotonic() - last_sample >= 10:
            headroom = _review_parallel_headroom()
            last_sample = time.monotonic()
        if can_pair and not headroom:
            notify("review_serial")
            qualified = False
            # Reconsider when resources become available later in this run.
            can_pair = False
        if can_pair:
            notify("review_parallel" if qualified else "review_probe")
            started = time.monotonic()
            with ThreadPoolExecutor(max_workers=2, thread_name_prefix="tara-review") as pool:
                futures = [pool.submit(request, batch) for batch in batches[index:index + 2]]
                pending = set(futures)
                while pending:
                    _, pending = wait(pending, timeout=0.5)
                    if check_cancel:
                        check_cancel()
                results = []
                for future in futures:
                    try:
                        results.append(future.result())
                    except VideoReviewError:
                        log_exception("video_review", "_scheduled_reviews:except:93")
                        results.append(None)
            elapsed = time.monotonic() - started
            if any(result is None for result in results):
                disabled = True
                notify("review_serial")
                # Retry only failed requests; successful assessments remain usable.
                for offset, result in enumerate(results):
                    if check_cancel:
                        check_cancel()
                    if result is None:
                        raise VideoReviewError("A parallel review batch failed; its assessed pairs will not be scored again.")
            else:
                serial_estimate = 2 * (sum(baseline) / len(baseline))
                slow_pairs = slow_pairs + 1 if elapsed > serial_estimate * 0.9 else 0
                measurement = {"serial_batch_seconds": round(sum(baseline) / len(baseline), 3),
                               "parallel_pair_seconds": round(elapsed, 3)}
                if (not qualified and slow_pairs) or slow_pairs >= 2:
                    disabled = True
                    notify("review_serial", measurement)
                else:
                    qualified = True
                    notify("review_parallel", measurement)
            yield from results
            index += 2
        else:
            notify("review_serial")
            started = time.monotonic()
            result = request(batches[index])
            # Exclude the first batch, which may include model loading.
            if index > 0 and len(baseline) < 2:
                baseline.append(max(0.001, time.monotonic() - started))
            yield result
            index += 1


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


def failed_unit_windows(transitions: list[dict], fps: int, frame_count: int) -> list[dict]:
    """Target only latent units containing failed pairs; source context is not a target."""
    if fps <= 0 or frame_count < 2:
        return []
    latent_count = (frame_count - 1 + 7) // 8 + 1
    units = {}
    for item in transitions:
        frame = int(item["frame"])
        if not 0 <= frame < frame_count - 1:
            continue
        # LTX's first latent covers frame 0; each following latent adds eight frames.
        target = min(latent_count - 1, (frame + 8) // 8)
        start = 0 if frame == 0 else target
        for latent in range(start, target + 1):
            unit = units.setdefault(latent, {"evidence": [], "confidence": 0.0})
            unit["evidence"].append(item.get("evidence", "Structural change flagged."))
            unit["confidence"] = max(unit["confidence"], float(item.get("confidence", 0)))
    groups = []
    for latent, unit in sorted(units.items()):
        if groups and latent == groups[-1]["end_frame"]:
            groups[-1]["end_frame"] = latent + 1
            groups[-1]["evidence"].extend(unit["evidence"])
            groups[-1]["confidence"] = max(groups[-1]["confidence"], unit["confidence"])
        else:
            groups.append({"start_frame": latent, "end_frame": latent + 1, **unit})
    for group in groups:
        start, end = group["start_frame"], group["end_frame"]
        first = 0 if start == 0 else (start - 1) * 8 + 1
        last = min(frame_count, (end - 1) * 8 + 1)
        group.update(start_pixel_frame=first, end_pixel_frame=last,
                     start_seconds=first / fps, end_seconds=last / fps)
    return groups


def transition_passes_approval(item: dict, approval_percent: int) -> bool:
    """A transition is reusable only when all scored and categorical checks pass."""
    return (
        isinstance(item, dict)
        and isinstance(item.get("score"), int) and not isinstance(item.get("score"), bool)
        and item["score"] >= approval_percent
        and isinstance(item.get("prompt_match_score"), int) and not isinstance(item.get("prompt_match_score"), bool)
        and item["prompt_match_score"] >= approval_percent
        and item.get("burned_subtitles") is False
        and item.get("cast_violation") is not True
        and item.get("object_source_violation") is not True
        and item.get("review_confirmation") not in {"confirmed", "uncertain"}
    )


def review_coverage_complete(review: dict) -> bool:
    """Validate the declared review plan without claiming unsampled frames were checked."""
    count = review.get("frame_count", review.get("frames_checked"))
    rows = review.get("transitions")
    if isinstance(count, bool) or not isinstance(count, int) or count < 2 or not isinstance(rows, list):
        return False
    try:
        indices = [int(row["frame"]) for row in rows]
        if review.get("review_strategy") == "context_confirmed":
            planned = review["planned_pair_indices"]
            if not isinstance(planned, list) or not planned or any(type(i) is not int for i in planned):
                return False
            required = set(planned)
        else:
            required = set(range(count - 1))
        return (len(indices) == len(set(indices)) == review.get("transitions_checked")
                and all(0 <= i < count - 1 for i in indices) and required.issubset(indices))
    except (KeyError, TypeError, ValueError):
        return False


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
    # Retakes may contain their own audio; preserve the full original track.
    audio_input = len(segments)
    command.extend(["-i", str(base_video)])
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
        "-filter_complex", ";".join(filters), "-map", "[outv]", "-map", f"{audio_input}:a?", "-r", str(fps),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "copy",
        "-movflags", "+faststart", str(output_path),
    ])
    subprocess.run(command, capture_output=True, check=True, timeout=1800)


def _request_pairwise_review(host: str, model: str, prompt: str, frame_indices: list[int], image_paths: list[Path], strict_cast: bool = False, max_cast_count: int | None = None, approval_percent: int = 95, _pair_retry: int = 0, _http_retry: int = 0, _context_window: int = 8192) -> list[dict]:
    images = [base64.b64encode(path.read_bytes()).decode("ascii") for path in image_paths]
    indexed_prompt = (
        "You are reviewing ordered frames from one generated video. The intended scene is: "
        f"{prompt[:20_000]}\n"
        "Apply these common generation rules to visible evidence in this pair only:\n"
        f"{visual_review_rules()}\n"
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
        f"Only pairs with continuity score and prompt_match_score both at least {approval_percent}/100, with no burned subtitles or cast violations, are approved for use. "
        "For either dimension, 100 means fully coherent; 96-99 means only negligible variation; 85-95 means a noticeable "
        "inconsistency; 60-84 means a clear defect; 0-59 means a severe identity, anatomy, object, or spatial-continuity failure. "
        "Normal motion, pose changes, camera movement, and plausible occlusion should still score highly when continuity is correct. "
        "Reflect clear rule violations in the relevant character, background or prompt score and name the visible evidence. "
        "In particular check unexplained object appearance or disappearance, duplication, clipping, floating, "
        "inconsistent contact, lighting, shadows, anatomy and flicker. Do not infer events outside the pair. "
        "For each held prop, flag object_source_violation=true if it appears in a hand between frames without a "
        "plausible pickup, handoff or continuous occlusion path. A prop already visible in the first frame is allowed. "
        "Otherwise set it false; describe the observed path in object_source_evidence. "
        "Judge only visible evidence, never invent defects. Check both frames for ghosting, translucent duplicate bodies, "
        "double faces, blended shots, and smeared hands. These are visible defects even if the action is correct; "
        "lower the relevant character and background scores below the approval threshold and name the defect. "
        "For every pair, explicitly check for subtitle or caption text burned into the pixels. "
        "Check the entire frame, including the opening, for caption overlays, floating letters, "
        "pages of text or document graphics fading over the scene. These are defects even when not subtitles. "
        "Ordinary text physically attached to a requested sign or prop is allowed. "
        "Set burned_subtitles=true if an unintended text overlay or document is visible in either frame, "
        "and explain its location in text_overlay_evidence; otherwise set false and say none. "
        "Check each frame independently against the closed cast rules in the brief: count visible character instances, identify only listed characters, and flag extras, duplicates, or unlisted people/animals/creatures. If cast identity or count cannot be verified confidently, report cast_check_confident=false. "
        "Count the characters yourself; all numeric sample values in the schema are placeholders. Use observed_character_count for the larger of the two per-frame counts and explain any mismatch in cast_evidence. Keep each evidence note to eight words or fewer and the JSON compact. "
        "Return JSON only with this exact shape: "
        f'{{"transitions":[{{"pair":{frame_indices[0]},"character_score":98,"background_score":96,"prompt_match_score":99,"object_source_violation":false,"object_source_evidence":"prop path coherent","burned_subtitles":false,"text_overlay_evidence":"none visible","unexpected_character_present":false,"cast_check_confident":true,"observed_character_count":0,"cast_evidence":"all listed identities, no extras","kind":"consistent_motion","character_evidence":"short reason","background_evidence":"short reason","prompt_match_evidence":"short reason"}}]}}. '
        f"Pair values are global indices into this video: for frames {frame_indices}, assess pairs "
        f"{list(zip(frame_indices, frame_indices[1:]))} and use the first index from each pair. Include exactly one score per pair."
    )
    body = {
        "model": model,
        "stream": False,
        "think": False,
        "format": "json",
        "keep_alive": "30s",  # unload before FLUX/LTX (24GB unified memory)
        # Ollama may otherwise allocate only 4096 tokens, including image tokens.
        "options": {"num_predict": 1536, "num_ctx": _context_window},
        "messages": [{"role": "user", "content": indexed_prompt, "images": images}],
    }
    try:
        provider = provider_for_endpoint(host, model)
        result = provider.chat(body, timeout=90)
    except urllib.error.HTTPError as exc:
        if exc.code == 400 and not model.startswith("llama.cpp:"):
            # Retry only a confirmed context overflow, not other invalid requests.
            try:
                detail = exc.read(4096).decode("utf-8", errors="replace").lower()
            except OSError:
                detail = ""
            if "context" in detail and ("exceeds" in detail or "too long" in detail) and _context_window < 16384:
                return _request_pairwise_review(
                    host, model, prompt, frame_indices, image_paths, strict_cast,
                    max_cast_count, approval_percent, _pair_retry, _http_retry, 16384,
                )
        # Local inference servers can return transient 5xx errors under memory
        # pressure. Retry this exact review request a small, bounded number of
        # times; never treat a failed request as a passing score.
        log_exception("video_review", "_request_pairwise_review:except:296")
        if exc.code in {408, 429, 500, 502, 503, 504} and _http_retry < 2:
            time.sleep(2 ** (_http_retry + 1))
            return _request_pairwise_review(
                host, model, prompt, frame_indices, image_paths, strict_cast,
                max_cast_count, approval_percent, _pair_retry, _http_retry + 1, _context_window,
            )
        raise VideoReviewError(f"Local visual reviewer request failed: HTTP {exc.code} {exc.reason}") from exc
    except (OSError, TimeoutError, ValueError, RuntimeError) as exc:
        log_exception("video_review", "_request_pairwise_review:except:307")
        raise VideoReviewError(f"Local visual reviewer request failed: {exc}") from exc
    if not isinstance(result, dict) or not isinstance(result.get("message"), dict):
        raise VideoReviewError("Local visual reviewer returned an invalid response envelope.")
    content = result["message"].get("content", "")
    try:
        parsed = json.loads(content)
    except (TypeError, json.JSONDecodeError) as exc:
        log_exception("video_review", "_request_pairwise_review:except:314")
        if len(frame_indices) > 2:
            paths_by_index = dict(zip(frame_indices, image_paths))
            retry_assessments = []
            for first in frame_indices[:-1]:
                retry_assessments.extend(_request_pairwise_review(
                    host, model, prompt, [first, first + 1], [paths_by_index[first], paths_by_index[first + 1]], strict_cast, max_cast_count, approval_percent,
                ))
            return retry_assessments
        raise VideoReviewError("Local visual reviewer returned an invalid JSON assessment.") from exc
    transitions = parsed.get("transitions") if isinstance(parsed, dict) else None
    if not isinstance(transitions, list) or not transitions:
        if len(frame_indices) > 2:
            paths_by_index = dict(zip(frame_indices, image_paths))
            retry_assessments = []
            for first in frame_indices[:-1]:
                retry_assessments.extend(_request_pairwise_review(
                    host, model, prompt, [first, first + 1], [paths_by_index[first], paths_by_index[first + 1]], strict_cast, max_cast_count, approval_percent,
                ))
            return retry_assessments
        raise VideoReviewError(f"Local visual reviewer skipped {max(1, len(frame_indices) - 1)} adjacent frame pair(s).")
    assessments = []
    pair_set = set(zip(frame_indices, frame_indices[1:]))
    global_pair_starts = [first for first, _ in sorted(pair_set)]
    # A batch may use local indexes even when some also match global indexes.
    # A zero in a nonzero batch identifies that convention for the whole reply.
    local_indexes = bool(global_pair_starts and global_pair_starts[0] != 0 and any(
        isinstance(item, dict) and item.get("pair") == 0 for item in transitions
    ))
    assessed = set()
    for item in transitions:
        if not isinstance(item, dict):
            continue
        try:
            reported_pair = int(item.get("pair"))
            object_violation = item.get("object_source_violation")
            object_evidence = item.get("object_source_evidence")
            if not isinstance(object_violation, bool) or not isinstance(object_evidence, str) or not object_evidence.strip():
                continue
            burned_subtitles = item.get("burned_subtitles")
            text_overlay_evidence = item.get("text_overlay_evidence")
            if not isinstance(burned_subtitles, bool) or not isinstance(text_overlay_evidence, str) or not text_overlay_evidence.strip():
                continue
            unexpected_character = item.get("unexpected_character_present", False)
            cast_confident = item.get("cast_check_confident", True)
            cast_evidence = item.get("cast_evidence", "No cast check requested.")
            observed_count = item.get("observed_character_count")
            if strict_cast and (not isinstance(unexpected_character, bool) or not isinstance(cast_confident, bool)
                                or not isinstance(cast_evidence, str) or not cast_evidence.strip()):
                continue
            if strict_cast and (isinstance(observed_count, bool) or not isinstance(observed_count, int) or observed_count < 0):
                cast_confident = False
                observed_count = None
                cast_evidence = "The reviewer did not return a verifiable character count."
            if not isinstance(unexpected_character, bool):
                unexpected_character = False
            if not isinstance(cast_confident, bool):
                cast_confident = True
            if not isinstance(cast_evidence, str):
                cast_evidence = "No cast check requested."
            character_score = item.get("character_score")
            background_score = item.get("background_score")
            prompt_match_score = item.get("prompt_match_score")
            scores = (character_score, background_score, prompt_match_score)
            if any(isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 100 for score in scores):
                continue
            character_score = round(character_score)
            background_score = round(background_score)
            prompt_match_score = round(prompt_match_score)
            count_exceeds_cast = bool(strict_cast and max_cast_count is not None and isinstance(observed_count, int) and observed_count > max_cast_count)
            cast_violation = bool(strict_cast and (unexpected_character or not cast_confident or count_exceeds_cast))
            if count_exceeds_cast:
                cast_evidence = f"Observed {observed_count} characters; closed cast allows at most {max_cast_count}."
            if strict_cast and not cast_confident and not unexpected_character:
                cast_evidence = "Cast identity or count could not be verified confidently."
            score = 0 if burned_subtitles or cast_violation or object_violation else round((character_score + background_score) / 2)
            if cast_violation or object_violation:
                prompt_match_score = 0
        except (TypeError, ValueError):
            log_exception("video_review", "_request_pairwise_review:except:383")
            continue
        if len(frame_indices) == 2 and reported_pair in {0, frame_indices[0]}:
            first = frame_indices[0]
        elif local_indexes and 0 <= reported_pair < len(global_pair_starts):
            first = global_pair_starts[reported_pair]
        elif reported_pair in global_pair_starts:
            first = reported_pair
        elif 0 <= reported_pair < len(global_pair_starts):
            # Vision models often treat pair indexes as batch-local despite the global-index instruction.
            first = global_pair_starts[reported_pair]
        else:
            continue
        if first in assessed:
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
            "unexpected_character_present": unexpected_character,
            "cast_check_confident": cast_confident,
            "observed_character_count": observed_count if isinstance(observed_count, int) and not isinstance(observed_count, bool) else None,
            "cast_evidence": cast_evidence.strip()[:180],
            "cast_violation": cast_violation,
            "object_source_violation": object_violation,
            "object_source_evidence": object_evidence.strip()[:180],
            "kind": str(item.get("kind") or "visual_continuity")[:80],
            "character_evidence": str(item.get("character_evidence") or "No character detail supplied.")[:180],
            "background_evidence": str(item.get("background_evidence") or "No background detail supplied.")[:180],
            "prompt_match_evidence": str(item.get("prompt_match_evidence") or "No prompt-match detail supplied.")[:180],
            "evidence": (
                ("Unexplained prop: " + object_evidence.strip()[:100] + ". ") if object_violation else ""
            ) + (
                ("Burned-in subtitles: " + text_overlay_evidence.strip()[:100] + ". ")
                if burned_subtitles else ""
            ) + (
                ("Cast violation: " + cast_evidence.strip()[:100] + ". ") if cast_violation else ""
            ) + (
                "Character: " + str(item.get("character_evidence") or "not specified")[:120]
                + " Background: " + str(item.get("background_evidence") or "not specified")[:120]
                + " Prompt match: " + str(item.get("prompt_match_evidence") or "not specified")[:120]
            )[:300],
        })
        seam_scores = item.get("continuity_scores")
        if isinstance(seam_scores, dict) and item.get("continuity_confident") is True:
            keys = ("identity", "wardrobe", "environment", "props")
            if all(isinstance(seam_scores.get(k), (int, float)) and not isinstance(seam_scores[k], bool)
                   and 0 <= seam_scores[k] <= 100 for k in keys):
                assessments[-1]["continuity_scores"] = {k: round(seam_scores[k]) for k in keys}
    missing = {first for first, _ in pair_set} - assessed
    if missing:
        if len(frame_indices) == 2:
            if _pair_retry < 2:
                return _request_pairwise_review(
                    host, model, prompt, frame_indices, image_paths, strict_cast, max_cast_count,
                    approval_percent, _pair_retry + 1,
                )
            raise VideoReviewError(f"Local visual reviewer skipped {len(missing)} adjacent frame pair(s).")
        paths_by_index = dict(zip(frame_indices, image_paths))
        for first in sorted(missing):
            assessments.extend(_request_pairwise_review(
                host, model, prompt, [first, first + 1], [paths_by_index[first], paths_by_index[first + 1]], strict_cast, max_cast_count, approval_percent,
            ))
    return assessments


def review_video_file(
    video_path: Path,
    prompt: str,
    model: str,
    ollama_host: str,
    on_progress: Callable[[str], None] | None = None,
    approval_percent: int = 95,
    cast_context: str = "",
    frame_ranges: list[tuple[int, int]] | None = None,
    previous_review: dict | None = None,
    *, parallel_review: bool = False,
    on_schedule: Callable[[str, dict], None] | None = None,
    check_cancel: Callable[[], None] | None = None, seam_frames: list[int] | None = None,
    original_video: Path | None = None, on_detail: Callable[[dict], None] | None = None,
    video_type: str | None = None, story_plan: dict | None = None, review_mode: str = "full",
    visual_style: str | None = None,
) -> dict:
    """Review key moments or every adjacent frame using the local vision model."""
    video_path = Path(video_path)
    prompt = strip_managed_rules(prompt)
    if visual_style:
        from tara.video_styles import style_direction
        prompt = ("Check the selected visual style in characters, scenery, props, materials, lighting and shadows. "
                  "Reduce prompt match scores for clear departures from this style. "
                  + style_direction(visual_style) + "\n\n" + prompt)
    category_rules = type_visual_review_rules(video_type)
    if category_rules:
        prompt = (
            "CINEMATIC REVIEW: Judge composition, lens perspective, motivated movement, lighting, blocking, "
            "editing and grading against the intended shot. Penalize clear visible violations in the existing "
            "scores; do not penalize intentional cuts or locked cameras. Judge only evidence in the pair.\n"
            + category_rules + "\n\nStory and shot brief:\n" + prompt
        )
    if isinstance(approval_percent, bool) or not isinstance(approval_percent, int) or not 0 <= approval_percent <= 100:
        raise VideoReviewError("The video review approval percentage must be a whole number from 0 to 100.")
    if not video_path.is_file() or not model.strip():
        raise VideoReviewError("A generated video and a compatible local vision model are required for review.")
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height,r_frame_rate,nb_frames", "-of", "json", str(video_path)],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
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
        log_exception("video_review", "review_video_file:except:474")
        fps = 24
    if frame_ranges is not None and (
        not isinstance(previous_review, dict)
        or previous_review.get("frame_rate") != fps
        or previous_review.get("resolution") != {"width": int(stream["width"]), "height": int(stream["height"])}
    ):
        raise VideoReviewError("Selective review requires matching video dimensions and frame rate.")
    if review_mode == "targeted" or (previous_review or {}).get("review_strategy") == "context_confirmed":
        from tara.video_key_review import context_review
        return context_review(
            video_path, prompt, model, ollama_host, fps, stream, metadata, approval_percent,
            cast_context, story_plan, frame_ranges, previous_review, original_video, seam_frames,
            on_progress, on_detail, check_cancel, parallel_review, on_schedule,
        )
    with tempfile.TemporaryDirectory(prefix="tara-frame-review-") as temp_dir:
        pattern = str(Path(temp_dir) / "frame-%06d.jpg")
        frame_decode = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(video_path), "-map", "0:v:0", "-fps_mode", "passthrough", "-vf", "scale=384:-2", "-q:v", "3", pattern],
            capture_output=True,
            text=True,
            check=False,
            timeout=600,
        )
        if frame_decode.returncode != 0:
            detail = (frame_decode.stderr or "").strip()[-500:]
            raise VideoReviewError(f"FFmpeg could not extract review frames (exit {frame_decode.returncode}). {detail}".strip())
        paths = sorted(Path(temp_dir).glob("frame-*.jpg"))
        if len(paths) < 2:
            raise VideoReviewError("FFmpeg could not decode enough frames to compare this video.")
        batches = adjacent_frame_batches(len(paths))
        reviewed: dict[int, dict] = {}
        originals = {}
        if frame_ranges is not None:
            if not isinstance(previous_review, dict) or previous_review.get("frames_checked") != len(paths):
                raise VideoReviewError("Selective review requires a complete review of the same frame count.")
            prior = {int(row["frame"]): row for row in previous_review.get("transitions", [])}
            if set(prior) != set(range(len(paths) - 1)):
                raise VideoReviewError("Selective review requires all original adjacent pairs.")
            pairs = set()
            for start, end in frame_ranges:
                if not 0 <= start < end <= len(paths):
                    raise VideoReviewError("A selective review range is outside the video.")
                # Recheck both joins as well as the replaced frames.
                pairs.update(range(max(0, start - 1), min(len(paths) - 1, end)))
            reviewed = {index: row for index, row in prior.items() if index not in pairs}
            if original_video is not None:
                # Review the actual join: unchanged neighbors come from the original,
                # not from the VAE's reconstruction of the retake.
                boundary_indices = sorted({i for start, end in frame_ranges
                                           for i in (start - 1, end) if 0 <= i < len(paths)})
                if boundary_indices:
                    selection = "+".join(f"eq(n\\,{i})" for i in boundary_indices)
                    pattern = str(Path(temp_dir) / "original-%06d.jpg")
                    subprocess.run(["ffmpeg", "-v", "error", "-i", str(original_video), "-map", "0:v:0",
                                    "-vf", f"select={selection},scale=384:-2", "-fps_mode", "vfr",
                                    "-q:v", "3", pattern], capture_output=True, check=True, timeout=600)
                    extracted = sorted(Path(temp_dir).glob("original-*.jpg"))
                    if len(extracted) != len(boundary_indices):
                        raise VideoReviewError("Could not extract original frames for retake joins.")
                    originals = dict(zip(boundary_indices, extracted))
            batches = []
            indices = sorted(pairs)
            while indices:
                first = indices.pop(0)
                last = first
                while indices and indices[0] == last + 1 and last - first < REVIEW_BATCH_SIZE - 2:
                    last = indices.pop(0)
                batches.append(list(range(first, last + 2)))
        strict_cast = bool(cast_context.strip())
        cast_size = re.search(r"There are exactly\s+(\d+)\s+allowed character identities", cast_context, re.I)
        max_cast_count = int(cast_size.group(1)) if cast_size else None
        review_prompt = prompt
        if strict_cast:
            review_prompt = (
                f"Cast is a hard validation requirement. Video frame rate is {fps} fps; global frame index N occurs at N/{fps} seconds. "
                "Check the expected cast at each frame timestamp. Count each frame independently. The cast is closed: any unlisted, "
                "duplicated, or additional person/animal/creature is a violation. Check visible cast against each time-coded shot; do not require a cast introduction. "
                "If identity or count is uncertain in any frame, set cast_check_confident=false.\n\n"
                + cast_context + "\n\nStory and shot brief:\n" + prompt
            )
        if seam_frames:
            review_prompt = (
                "For pairs starting at these scene boundaries (boundary minus one): "
                + str([int(f) - 1 for f in seam_frames])
                + ". Include continuity_scores with identity, wardrobe, environment, props (0-100) "
                "and continuity_confident (boolean) in that pair's JSON. Judge intentional scene changes "
                "against the story. Set continuity_confident=false if the details cannot be verified.\n"
                + review_prompt
            )
        def request(frame_indices):
            return _request_pairwise_review(
                ollama_host,
                model,
                review_prompt,
                frame_indices,
                [originals.get(index, paths[index]) for index in frame_indices],
                strict_cast,
                max_cast_count,
                approval_percent,
            )
        cached_count = len(reviewed)
        total_pairs = len(paths) - 1 - cached_count
        for assessments in _scheduled_reviews(batches, request, parallel=parallel_review,
                                               on_schedule=on_schedule, check_cancel=check_cancel):
            for item in assessments:
                # Missing text evidence is not a clean frame assessment.
                item.setdefault("prompt_match_score", 0)
                item.setdefault("burned_subtitles", True)
                item.setdefault("text_overlay_evidence", "Text inspection unavailable")
                if seam_frames and int(item["frame"]) + 1 in seam_frames:
                    scores = item.get("continuity_scores")
                    if not scores:
                        item["score"] = 0
                        item["evidence"] = "Scene boundary continuity could not be verified. " + item.get("evidence", "")
                    else:
                        item["score"] = min(item["score"], min(scores.values()))
                if item["frame"] not in reviewed:
                    reviewed[item["frame"]] = item
            completed_pairs = len(reviewed) - cached_count
            indices = [int(item["frame"]) for item in assessments]
            if on_progress and frame_ranges is not None and indices:
                on_progress(f"Reviewing new version: {completed_pairs}/{total_pairs} pairs · "
                            f"frames {min(indices) + 1}–{max(indices) + 2}…")
            elif on_progress:
                current_score = min((item["score"] for item in reviewed.values()), default=0)
                covered_frames = {frame for first in reviewed for frame in (first, first + 1) if frame < len(paths)}
                on_progress(f"Reviewing video frames {len(covered_frames)}/{len(paths)} · {len(reviewed)}/{max(0, len(paths) - 1)} adjacent frame pairs checked · current score {current_score}/100 · approval {approval_percent}%…")
            if on_detail and assessments:
                on_detail({"completed": completed_pairs, "total": total_pairs, "unit": "pairs",
                           "start_frame": min(indices), "end_frame": max(indices) + 2})
    if set(reviewed) != set(range(len(paths) - 1)):
        raise VideoReviewError("The reviewer did not provide one score for every required adjacent pair.")
    transitions = sorted(reviewed.values(), key=lambda item: item["frame"])
    return summarize_review({
        "model": model, "prompt_match_label": "model estimate; not a calibrated accuracy guarantee",
        "duration_seconds": float(metadata.get("format", {}).get("duration") or 0),
        "resolution": {"width": int(stream["width"]), "height": int(stream["height"])},
        "frames_checked": len(paths), "frame_rate": fps,
    }, transitions, approval_percent)


def summarize_review(template: dict, transitions: list[dict], approval_percent: int) -> dict:
    """Rebuild summary metadata from stored scores without calling a reviewer."""
    transitions = sorted(transitions, key=lambda item: item["frame"])
    fps = int(template["frame_rate"])
    frame_count = int(template.get("frame_count", template["frames_checked"]))
    anomalies = [item for item in transitions if not transition_passes_approval(item, approval_percent)]
    windows = failed_unit_windows([
        {**item, "confidence": 1 - min(item["score"], item["prompt_match_score"]) / 100}
        for item in anomalies if item.get("review_confirmation") != "uncertain"
    ], fps, frame_count)
    overall_score = min((item["score"] for item in transitions), default=0)
    prompt_match_score = min((item["prompt_match_score"] for item in transitions), default=0)
    checks = template.get("object_provenance_checks")
    object_unverified = isinstance(checks, list) and any(
        check.get("verdict") in {"uncertain", "violation"} and not check.get("confirmed")
        for check in checks if isinstance(check, dict))
    return {
        **template,
        **({"object_provenance_status": "unverified" if object_unverified else "reviewed"}
           if isinstance(checks, list) and checks else {}),
        "status": "attention" if anomalies or object_unverified else "passed",
        "score": overall_score,
        "prompt_match_score": prompt_match_score,
        "prompt_match_threshold": approval_percent,
        "prompt_match_label": "model estimate; not a calibrated accuracy guarantee",
        "approval_percent": approval_percent,
        "frames_checked": (len({i for row in transitions for i in (row["frame"], row["frame"] + 1)})
                           if template.get("review_strategy") == "context_confirmed" else int(template["frames_checked"])),
        "frame_count": frame_count,
        "frame_rate": fps,
        "transitions_checked": len(transitions),
        "transitions": transitions,
        "anomalies": anomalies,
        "repair_windows": windows,
    }
