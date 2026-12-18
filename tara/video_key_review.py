"""Review story beats first, and confirm suspected defects with surrounding frames."""

from __future__ import annotations

import base64
import json
import math
import subprocess
import tempfile
from pathlib import Path

from tara.model_providers import LlamaCppProvider, OllamaProvider


def key_pairs(story, fps, count, seams=()):
    """Return pair starts around shot boundaries, action beats and dialogue."""
    if count < 2 or not isinstance(story, dict) or not story.get("shots"):
        return None
    pairs = {0, count - 2}

    def add(frame):
        pairs.add(max(0, min(count - 2, int(frame))))

    try:
        for shot in story["shots"]:
            start = float(shot["start_seconds"]) * fps
            end = float(shot["end_seconds"]) * fps
            if not math.isfinite(start) or not math.isfinite(end) or end <= start:
                return None
            for frame in (round(start) - 1, round(start), round((start + end) / 2), round(end) - 2):
                add(frame)
            for line in shot.get("dialogue") or []:
                add(round(float(line["time_seconds"]) * fps))
        for line in story.get("narration") or []:
            add(round(float(line["time_seconds"]) * fps))
        for frame in seams or ():
            add(int(frame) - 1)
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    # Cover long shots between their planned beats as well.
    pairs.update(range(0, count - 1, max(1, fps * 2)))
    return sorted(pairs)


def _extract(source, indices, directory, prefix):
    """Decode only requested frames; return their original frame indices."""
    indices = sorted(set(indices))
    result = {}
    for offset in range(0, len(indices), 150):
        chunk = indices[offset:offset + 150]
        expression = "+".join(f"eq(n\\,{i})" for i in chunk)
        pattern = str(directory / f"{prefix}-{offset}-%06d.jpg")
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(source), "-map", "0:v:0",
                        "-vf", f"select={expression},scale=384:-2", "-fps_mode", "vfr",
                        "-q:v", "3", "-y", pattern], capture_output=True, check=True)
        files = sorted(directory.glob(f"{prefix}-{offset}-*.jpg"))
        if len(files) != len(chunk):
            raise ValueError("Could not extract all requested review frames.")
        result.update(zip(chunk, files))
    return result


def _confirm(host, model, prompt, pair, indices, images, threshold, seam):
    """Ask a separate contextual question before scheduling a retake."""
    provider = LlamaCppProvider(host, model) if model.startswith("llama.cpp:") else OllamaProvider(host)
    body = {"model": model, "stream": False, "think": False, "format": "json",
            "options": {"temperature": 0, "num_ctx": 16384, "num_predict": 600},
            "messages": [{"role": "user", "content": (
                f"Review suspected continuity defect at frames {pair} using surrounding frames {indices}. "
                "The images are ordered by those frame numbers. Compare the intended story and action with visible "
                "evidence. Check whether a prop actually appears from nowhere, identity changes, or a required "
                "action is missing. Allow intentional cuts, natural movement and occlusion. "
                "Return JSON with verdict (confirmed, dismissed, or uncertain), evidence (brief visible reason), "
                "score and prompt_match_score (0 to 100 for the flagged pair in context). "
                "Only dismiss if the pair is clearly acceptable in context. "
                + ("Also return continuity_scores with identity, wardrobe, environment, props and continuity_confident "
                   "for this scene boundary. " if seam else "")
                + "\nStory and shot brief:\n" + prompt[:12000]
            ), "images": [base64.b64encode(images[i].read_bytes()).decode("ascii") for i in indices]}]}
    try:
        response = provider.chat(body, timeout=90)
        data = json.loads(response["message"]["content"])
        if data.get("verdict") not in {"confirmed", "dismissed", "uncertain"} or not str(data.get("evidence") or "").strip():
            raise ValueError("Invalid confirmation")
        if data["verdict"] == "dismissed":
            if any(isinstance(data.get(k), bool) or not isinstance(data.get(k), int)
                   or not threshold <= data[k] <= 100 for k in ("score", "prompt_match_score")):
                data["verdict"] = "uncertain"
            if seam:
                scores = data.get("continuity_scores") or {}
                if data.get("continuity_confident") is not True or any(
                    isinstance(scores.get(k), bool) or not isinstance(scores.get(k), int)
                    or not threshold <= scores[k] <= 100 for k in ("identity", "wardrobe", "environment", "props")
                ):
                    data["verdict"] = "uncertain"
        return data
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError):
        return {"verdict": "uncertain", "evidence": "Context confirmation was unavailable."}


def _story_check(host, model, prompt, shot, indices, images, target):
    """Compare the beginning, middle and end of a shot against its intended action."""
    provider = LlamaCppProvider(host, model) if model.startswith("llama.cpp:") else OllamaProvider(host)
    body = {"model": model, "stream": False, "think": False, "format": "json",
            "options": {"temperature": 0, "num_ctx": 16384, "num_predict": 400},
            "messages": [{"role": "user", "content": (
                f"Compare the ordered frames {indices} of one shot against its intended action: "
                f"{json.dumps(shot, ensure_ascii=False)[:5000]}. "
                "For each required action, identify its visible movement and result across the frames. "
                + ("A watering can near a flower is not evidence of watering: look for a stream reaching the soil. "
                   if "water" in str(shot.get("action", "")).lower() and
                   any(word in str(shot).lower() for word in ("plant", "flower", "sunflower")) else "") +
                "Mark a clear missing or substituted action as a defect; use uncertain when sampling cannot establish it. "
                "Check that recurring characters and props remain consistent. "
                "Allow natural movement and occlusion. Return JSON with verdict (coherent, defect, uncertain) "
                "and evidence describing only visible differences. Do not require every detail in every frame. "
                "Overall story context: " + prompt[:5000]
            ), "images": [base64.b64encode(images[i].read_bytes()).decode("ascii") for i in indices]}]}
    try:
        data = json.loads(provider.chat(body, timeout=90)["message"]["content"])
        if data.get("verdict") in {"coherent", "defect", "uncertain"} and str(data.get("evidence") or "").strip():
            return data
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return {"verdict": "uncertain", "evidence": "Shot comparison was unavailable."}


def _object_repair_windows(anomalies, story, fps, count):
    from tara.video_review import failed_unit_windows
    repair_rows = list(anomalies)
    for row in anomalies:
        if not row.get("object_source_violation"):
            continue
        frame = int(row["frame"])
        for shot in story.get("shots") or []:
            try:
                start = round(float(shot["start_seconds"]) * fps)
                end = min(count, round(float(shot["end_seconds"]) * fps))
            except (KeyError, TypeError, ValueError):
                continue
            if start <= frame < end - 1:
                evidence = row.get("object_source_evidence", "Object continuity violation.")
                repair_rows.extend({"frame": i, "confidence": 1, "evidence": evidence}
                                   for i in range(frame + 8, end - 1, 8))
                repair_rows.append({"frame": end - 2, "confidence": 1, "evidence": evidence})
                break
    return failed_unit_windows(repair_rows, fps, count)


def _prop_windows(story, fps, count, ranges=None):
    """Overlapping context windows stay within a shot, never across a cut."""
    windows = []
    if not isinstance(story, dict):
        return windows
    for shot in story.get("shots") or []:
        try:
            start = max(0, round(float(shot["start_seconds"]) * fps))
            end = min(count - 1, round(float(shot["end_seconds"]) * fps) - 1)
            for first in range(start, end, max(3, fps)):
                last = min(end, first + max(3, fps * 2))
                indices = sorted({first, round((2 * first + last) / 3), round((first + 2 * last) / 3), last})
                if len(indices) >= 3 and (ranges is None or any(first < b and last >= a for a, b in ranges)):
                    windows.append((shot, indices))
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
    return windows


def context_review(video, prompt, model, host, fps, stream, metadata, threshold, cast, story,
                   ranges, previous, original, seams, progress, detail, cancel, parallel, schedule):
    from tara.video_review import (VideoReviewError, REVIEW_BATCH_SIZE, _request_pairwise_review,
                                   _scheduled_reviews, summarize_review, transition_passes_approval)

    raw_count = stream.get("nb_frames")
    try:
        count = int(raw_count)
    except (TypeError, ValueError):
        probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
                                "-show_entries", "stream=nb_read_frames", "-of", "json", str(video)],
                               capture_output=True, text=True, check=True)
        count = int(json.loads(probe.stdout)["streams"][0]["nb_read_frames"])
    if count < 2:
        raise VideoReviewError("The video has too few frames for review.")
    seam_pairs = {int(s) - 1 for s in seams or () if 0 < int(s) < count}
    if not seam_pairs and isinstance(story, dict):
        seam_pairs = {round(float(s["start_seconds"]) * fps) - 1 for s in story.get("scenes", [])[1:]
                      if isinstance(s, dict) and isinstance(s.get("start_seconds"), (int, float))
                      and 0 < round(float(s["start_seconds"]) * fps) < count}
    if previous and previous.get("review_strategy") == "context_confirmed":
        planned = list(previous["planned_pair_indices"])
        mode = previous["review_mode"]
    else:
        planned = key_pairs(story, fps, count, [i + 1 for i in seam_pairs])
        mode = "targeted" if planned else "full"
        planned = planned or list(range(count - 1))
    if ranges is not None:
        if not previous or previous.get("frame_count", previous.get("frames_checked")) != count:
            raise VideoReviewError("The retake timeline does not match its review.")
        prior = {int(row["frame"]): row for row in previous["transitions"]}
        if not set(planned).issubset(prior):
            raise VideoReviewError("The original targeted review is incomplete.")
        selected = set()
        for start, end in ranges:
            if not 0 <= start < end <= count:
                raise VideoReviewError("A retake range is outside the video.")
            selected.update(i for i in planned if start - 1 <= i < end)
            selected.update(i for i in (start - 1, end - 1) if 0 <= i < count - 1)
        reviewed = {i: row for i, row in prior.items() if i not in selected}
    else:
        selected, reviewed = set(planned), {}

    # Context includes a wider view on either side of each suspect pair.
    radius = max(2, fps // 3)
    needed = {j for i in selected for j in (max(0, i - radius), i, i + 1, min(count - 1, i + 1 + radius))}
    story_checks = []
    prop_checks = []
    prop_windows = _prop_windows(story, fps, count, ranges)
    for _, indices in prop_windows:
        needed.update(indices)
    if mode == "targeted" and isinstance(story, dict):
        for shot in story.get("shots", []):
            try:
                start = max(0, min(count - 2, round(float(shot["start_seconds"]) * fps)))
                end = max(start + 1, min(count - 1, round(float(shot["end_seconds"]) * fps) - 1))
                anchors = sorted({start + round((end - start) * fraction / 4) for fraction in range(5)})
                targets = [i for i in selected if start <= i < end]
                if len(anchors) >= 2 and targets:
                    target = min(targets, key=lambda i: abs(i - (start + (end - start) / 3)))
                    story_checks.append((shot, anchors, target))
                    needed.update(anchors)
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
    with tempfile.TemporaryDirectory(prefix="tara-key-review-") as directory:
        root = Path(directory)
        images = _extract(video, needed, root, "candidate")
        if original and ranges:
            outside = {i for i in needed if not any(a <= i < b for a, b in ranges)}
            images.update(_extract(original, outside, root, "original"))
        batches, current = [], []
        for index in sorted(selected):
            if current and (index != current[-1] or len(current) >= REVIEW_BATCH_SIZE):
                batches.append(current)
                current = []
            if not current:
                current = [index, index + 1]
            else:
                current.append(index + 1)
        if current:
            batches.append(current)
        strict = bool(cast.strip())
        import re
        match = re.search(r"There are exactly\s+(\d+)\s+allowed character identities", cast, re.I)
        review_prompt = (cast + "\nStory and shot brief:\n" + prompt) if cast else prompt
        if seam_pairs:
            review_prompt = ("At scene boundary pairs " + str(sorted(seam_pairs)) +
                             ", return continuity_scores (identity, wardrobe, environment, props) and "
                             "continuity_confident. Judge intended cuts against the story.\n" + review_prompt)

        def request(indices):
            return _request_pairwise_review(host, model, review_prompt, indices, [images[i] for i in indices],
                                            strict, int(match.group(1)) if match else None, threshold)

        done = 0
        for rows in _scheduled_reviews(batches, request, parallel=parallel, on_schedule=schedule, check_cancel=cancel):
            for row in rows:
                i = int(row["frame"])
                if i in seam_pairs:
                    scores = row.get("continuity_scores")
                    if not scores:
                        row["score"] = 0
                        row["evidence"] = "Scene continuity could not be verified. " + row.get("evidence", "")
                    else:
                        row["score"] = min(row["score"], min(scores.values()))
                if not transition_passes_approval(row, threshold):
                    if cancel:
                        cancel()
                    context = sorted({max(0, i - radius), i, i + 1, min(count - 1, i + 1 + radius)})
                    verdict = _confirm(host, model, review_prompt, i, context, images, threshold, i in seam_pairs)
                    row["review_confirmation"] = verdict["verdict"]
                    row["confirmation_evidence"] = str(verdict["evidence"])[:300]
                    if verdict["verdict"] == "dismissed":
                        row["initial_score"] = row["score"]
                        row["initial_prompt_match_score"] = row["prompt_match_score"]
                        row["score"] = verdict["score"]
                        row["prompt_match_score"] = verdict["prompt_match_score"]
                        # A contextual dismissal must not erase a visible text
                        # warning from the original frame assessment.
                        row.update(cast_violation=False, object_source_violation=False)
                        if i in seam_pairs:
                            row["continuity_scores"] = verdict["continuity_scores"]
                reviewed[i] = row
            done += len(rows)
            if progress:
                progress(f"Reviewing key moments: {done}/{len(selected)} pairs checked and suspected defects confirmed…")
            if detail and rows:
                detail({"completed": done, "total": len(selected), "unit": "pairs",
                        "start_frame": rows[0]["frame"], "end_frame": rows[-1]["frame"] + 2})
        for shot, anchors, target in story_checks:
            if cancel:
                cancel()
            check = _story_check(host, model, prompt, shot, anchors, images, target)
            if check["verdict"] == "coherent":
                continue
            row = reviewed[target]
            # Compare the wider shot context before accepting a story defect for repair.
            context = sorted(set(anchors) | {target, target + 1})
            verdict = (_confirm(host, model, review_prompt + "\nSuspected shot issue: " + str(check["evidence"]),
                                target, context, images, threshold, target in seam_pairs)
                       if check["verdict"] == "defect" else
                       {"verdict": "uncertain", "evidence": check["evidence"]})
            if verdict["verdict"] == "dismissed":
                continue
            if verdict["verdict"] == "uncertain" and row.get("review_confirmation") == "confirmed":
                continue
            row["score"] = 0
            row["prompt_match_score"] = 0
            row["review_confirmation"] = verdict["verdict"]
            row["confirmation_evidence"] = str(verdict["evidence"])[:300]
            row["evidence"] = "Shot continuity: " + str(check["evidence"])[:200]
        # Adjacent frames alone can miss a prop that fades into existence over
        # several frames. Inspect wider, ordered context and confirm a suspected
        # appearance at finer time resolution before changing approval.
        from tara.object_continuity import assess_object_path
        for shot, indices in prop_windows:
            if cancel:
                cancel()
            check = assess_object_path(host, model, prompt + "\nShot: " + json.dumps(shot, ensure_ascii=False),
                                       indices, [images[i] for i in indices])
            prop_checks.append({"frames": indices, "verdict": check["verdict"],
                                "score": check.get("continuity_score"), "confirmed": False})
            if check["verdict"] != "violation":
                continue
            first = check["first_visible_frame"]
            source = check["source_frame"]
            dense = sorted({source, max(source, first - max(1, fps // 4)), max(source, first - 1), first})
            if len(dense) < 3:
                continue
            extra = _extract(video, dense, root, "prop-confirm-" + str(first))
            if original and ranges:
                outside = [i for i in dense if not any(a <= i < b for a, b in ranges)]
                extra.update(_extract(original, outside, root, "prop-original-" + str(first)))
            confirmation = assess_object_path(host, model, prompt + "\nShot: " + json.dumps(shot, ensure_ascii=False),
                                              dense, [extra[i] for i in dense])
            def object_name(value):
                return str(value or "").casefold().strip().split()[-1:]
            if confirmation["verdict"] != "violation" or object_name(confirmation.get("object")) != object_name(check.get("object")):
                continue
            prop_checks[-1]["confirmed"] = True
            target = max(0, min(count - 2, first - 1))
            if ranges is not None and not any(a - 1 <= target < b for a, b in ranges):
                continue
            if target not in reviewed:
                if not reviewed:
                    continue
                template = reviewed[min(reviewed, key=lambda i: abs(i - target))]
                reviewed[target] = {**template, "frame": target}
                planned = sorted(set(planned) | {target})
            row = reviewed[target]
            row.update(score=0, prompt_match_score=0, object_source_violation=True,
                       review_confirmation="confirmed",
                       object_source_evidence=str(confirmation["evidence"])[:300],
                       confirmation_evidence=str(confirmation["evidence"])[:300])
    if not set(planned).issubset(reviewed):
        raise VideoReviewError("The reviewer did not cover every planned key moment.")
    template = {"model": model, "review_mode": mode, "review_strategy": "context_confirmed",
                "planned_pair_indices": planned, "total_possible_pairs": count - 1,
                "frames_checked": len({j for i in reviewed for j in (i, i + 1)}), "frame_count": count,
                "frame_rate": fps, "resolution": {"width": int(stream["width"]), "height": int(stream["height"])},
                "duration_seconds": float(metadata.get("format", {}).get("duration") or 0)}
    result = summarize_review(template, list(reviewed.values()), threshold)
    result["object_provenance_checks"] = prop_checks
    if prop_checks:
        unverified = any(c["verdict"] in {"uncertain", "violation"} and not c["confirmed"] for c in prop_checks)
        result["object_provenance_status"] = "unverified" if unverified else "reviewed"
        if unverified:
            result["status"] = "attention"
    # A newly duplicated prop can persist long after its first bad frame.
    # Repair through the end of that shot so later frames do not reintroduce it.
    if isinstance(story, dict) and any(r.get("object_source_violation") for r in result["anomalies"]):
        result["repair_windows"] = _object_repair_windows(result["anomalies"], story, fps, count)
    # Widespread uncertainty warrants a full review rather than a speculative retake.
    if mode == "targeted" and ranges is None and sum(r.get("review_confirmation") == "uncertain"
            for r in reviewed.values()) >= max(3, math.ceil(len(planned) * 0.4)):
        return context_review(video, prompt, model, host, fps, stream, metadata, threshold, cast,
                              None, None, None, None, seams, progress, detail, cancel, parallel, schedule)
    return result
