"""Stable comparison identity for the inputs that affect a video render."""

from tara.diagnostics import log_exception

import hashlib
import json
from pathlib import Path


def comparison_fingerprint(project, model_id):
    manifest = project.get("manifest") or {}
    fields = ("category", "story_plan", "story_plan_text_edited", "character_ids",
              "character_profiles", "video_languages", "narration_requested", "ambience_requested",
              "subtitles_requested", "lip_synced_requested", "character_video", "resolution")
    refs = []
    for raw in manifest.get("reference_image_paths") or []:
        try:
            digest = hashlib.sha256()
            with Path(raw).expanduser().open("rb") as image:
                for chunk in iter(lambda: image.read(1024 * 1024), b""):
                    digest.update(chunk)
            refs.append(digest.hexdigest())
        except (OSError, TypeError, ValueError):
            log_exception("video_comparison", "comparison_fingerprint:except:21")
            refs.append("unavailable:" + str(raw))
    data = {"version": 1, "model_id": model_id, "references": refs,
            **{key: project.get(key) for key in ("prompt", "target_duration", "aspect_ratio", "frame_rate")},
            "manifest": {key: manifest.get(key) for key in fields}}
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":")).encode()).hexdigest()
