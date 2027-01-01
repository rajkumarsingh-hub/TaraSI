"""Reviewable scene production for New Video. All working assets are project scoped."""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
import uuid

from tara.atomic_io import atomic_write_json
from tara.config import DATA_DIR
from tara.character_video import is_gpu_memory_error
from tara.video import (CLEAN_FRAME_NEGATIVE_PROMPT, resolve_character_references,
                        selected_video_model, video_dimensions,
                        video_frame_count, video_output_frame_count)
from tara.video_styles import style_direction
from tara.still_narration import is_still_narration
from tara.stick_figure import STICK_STAGES, is_stick_figure

ROOT = DATA_DIR / "video-production"


# One unified pipeline for every video generation: all New Video stages,
# with the relevant character-video stages mixed in (character voice and
# animation audio, video-model load, voice synchronisation, LipDub
# lip-sync refinement and the lip-sync check). Character generation
# reports the same stage ids through its progress messages.
PIPELINE_STEPS = [
    ("planning", "Plan story and prompt"),
    ("narration_script", "Narration script"),
    ("voice", "Prepare character voices"),
    ("timing", "Measure dialogue and timing"),
    ("references", "Prepare character, location and prop references"),
    ("reference_review", "Approve reference sheets"),
    ("images", "Generate and check scene images"),
    ("image_review", "Approve scene images"),
    ("model", "Load video model"),
    ("animations", "Animate and check scenes"),
    ("video_review", "Approve scene animations"),
    ("zoom", "Zoom animation"),
    ("assembly", "Join approved scenes"),
    ("sound", "Mix audio and finalize tracks"),
    ("sync", "Synchronize voice"),
    ("lipdub", "Lip-sync refinement (LipDub)"),
    ("lip_check", "Lip-sync check"),
    ("quality", "Verify final video and audio"),
    ("export", "Save video to library"),
    ("complete", "Video ready"),
]
PIPELINE_STAGE_IDS = [key for key, _ in PIPELINE_STEPS]

# Stages that only appear when the prompt/requirements actually call for
# them. Everything else (planning, timing, scene images/animations and
# their approval gates, model load, assembly, quality, export) is part of
# every scene production. Approvals are inherent gates in this workflow;
# reference approval additionally needs reference designs to approve.
_CONDITIONAL_STAGES = {
    "narration_script": ("still_narration", "stick_figure"),
    "zoom": "still_narration",
    "model": "animated",
    "animations": ("animated", "stick_figure"),
    "video_review": ("animated", "stick_figure"),
    "voice": "speech",
    "references": "references",
    "reference_review": "reference_review",
    "sound": "audio",
    "sync": "speech",
    "lipdub": "lip_sync",
    "lip_check": "lip_sync",
}


def _truthy_cues(value):
    return isinstance(value, list) and any(
        isinstance(cue, dict) and str(cue.get("text") or "").strip()
        or isinstance(cue, str) and cue.strip() for cue in value)


def pipeline_requirements(project=None, state=None):
    """Derive which conditional stages this generation actually needs.

    Tara's analysis of the prompt/plan decides: LipDub and the lip-sync
    check only for requested lip-sync with speaking dialogue, voice/sync
    only with dialogue or narration, sound only with some audio track,
    and references/reference approval only when characters, locations,
    props or supplied reference assets produce reference designs.
    Unknown legacy state (no project, nothing stored) keeps every stage.
    """
    state = state or {}
    stored = state.get("pipeline_requirements")
    if project is None and isinstance(stored, dict) and stored:
        requirements = {key: bool(stored.get(key, True)) for key in
                        ("dialogue", "narration", "speech", "audio",
                         "lip_sync", "references", "reference_review",
                         "still_narration", "animated", "stick_figure")}
    elif project is None:
        # Scenes alone cannot prove a stage is unneeded (audio/lip-sync
        # live in the manifest), so keep every stage; only settled
        # designs can remove the reference stages below.
        requirements = {key: True for key in ("dialogue", "narration", "speech",
                        "audio", "lip_sync", "references", "reference_review")}
        requirements.update(still_narration=False, animated=True)
    else:
        manifest = (project or {}).get("manifest") or {}
        plan = manifest.get("story_plan") or {}
        timing = manifest.get("production_timing") or {}
        scenes = state.get("scenes") or []
        shots = [s.get("shot") or {} for s in scenes if isinstance(s, dict)]
        plan_shots = [s for s in plan.get("shots") or [] if isinstance(s, dict)]
        dialogue = (_truthy_cues(plan.get("dialogues"))
                    or _truthy_cues(timing.get("dialogues"))
                    or any(_truthy_cues(shot.get("dialogues")) for shot in shots + plan_shots)
                    or bool(manifest.get("lip_synced_requested")))
        narration = (_truthy_cues(plan.get("narration"))
                     or _truthy_cues(timing.get("narration"))
                     or bool(manifest.get("narration_requested")))
        speech = dialogue or narration
        reference_audio = any(
            ref.get("use_audio") for scene in scenes if isinstance(scene, dict)
            for ref in scene.get("references") or [] if isinstance(ref, dict))
        music = any(manifest.get(key) for key in
                    ("music_requested", "song_requested", "background_music_requested"))
        audio = speech or bool(manifest.get("ambience_requested")) or music or reference_audio
        characters = bool(
            manifest.get("character_profiles") or manifest.get("reference_characters")
            or plan.get("characters")
            or any(shot.get("characters") for shot in shots + plan_shots))
        references = bool(
            characters or state.get("designs")
            or manifest.get("brief_reference_image_ids")
            or manifest.get("brief_reference_video_ids")
            or any(shot.get("environment") or shot.get("location") or shot.get("props")
                   for shot in shots + plan_shots))
        still = is_still_narration(manifest)
        stick = is_stick_figure(manifest)
        requirements = {
            "dialogue": dialogue and not still and not stick,
            "narration": narration or still or stick,
            "speech": speech or still or stick,
            "audio": audio or still or stick,
            "lip_sync": bool(manifest.get("lip_synced_requested")) and dialogue and not still and not stick,
            "references": references and not stick,
            "reference_review": references and not stick,
            "still_narration": still, "animated": not still and not stick,
            "stick_figure": stick,
        }
    # Once designs are known, reference approval exists only if there is
    # something to approve; no designs also means no references stage.
    if state.get("designs_ready"):
        requirements["reference_review"] = bool(state.get("designs"))
        requirements["references"] = bool(state.get("designs"))
    return requirements


STILL_STAGE_LABELS = {
    "planning": "Plan Story", "narration_script": "Narration Script",
    "voice": "Prepare Voice", "timing": "Measure Narration",
    "references": "References", "reference_review": "Approve References",
    "images": "Scene Images", "image_review": "Approve Images",
    "zoom": "Zoom Animation", "assembly": "Join Scenes",
    "sound": "Mix Audio", "quality": "Verify Video/Audio",
    "export": "Save to Library", "complete": "Video Ready",
}


def _requirement_met(requirements, key):
    if isinstance(key, tuple):
        return any(bool(requirements.get(k)) for k in key)
    return bool(requirements.get(key, True))


def applicable_pipeline_steps(requirements):
    """The snakeline stages for this generation, in pipeline order."""
    if requirements.get("stick_figure"):
        return list(STICK_STAGES)
    still = bool(requirements.get("still_narration"))
    steps = []
    for key, label in PIPELINE_STEPS:
        if not _requirement_met(requirements, _CONDITIONAL_STAGES.get(key, "")):
            continue
        if still and key in {"sync", "lipdub", "lip_check"}:
            continue
        steps.append((key, STILL_STAGE_LABELS.get(key, label) if still else label))
    return steps


def _stage_applicable(state, stage):
    requirements = (state or {}).get("pipeline_requirements")
    if not isinstance(requirements, dict) or not requirements:
        return True
    return _requirement_met(requirements, _CONDITIONAL_STAGES.get(stage, ""))


# Stages a stick-figure generation can never enter: no gallery
# references, no scene images, no video model, no voice sync/LipDub.
_STICK_FORBIDDEN_STAGES = frozenset({
    "references", "reference_review", "images", "image_review",
    "model", "zoom", "sync", "lipdub", "lip_check"})


def record_pipeline_stage(state, stage, message, progress=None):
    """Move the unified pipeline to a stage and log the transition.

    One progress contract: this is the only owner of stage state.
    Stages that do not apply to this generation are neither shown nor
    logged, so progress counts and the operation log stay truthful.
    Stick-figure generations additionally can never record a model,
    reference, image or lip-sync stage.
    """
    requirements = (state or {}).get("pipeline_requirements") or {}
    if requirements.get("stick_figure") and stage in _STICK_FORBIDDEN_STAGES:
        return None
    if not _stage_applicable(state, stage):
        return None
    state["pipeline_stage"] = stage
    state["message"] = message
    previous = state.get("stage_progress") or {}
    started_at = (previous.get("started_at")
                  if previous.get("stage") == stage else None) or time.time()
    fraction = (max(0.0, min(1.0, float(progress)))
                if progress is not None else previous.get("fraction")
                if previous.get("stage") == stage else None)
    from tara.production_contract import elapsed_eta
    elapsed, eta = elapsed_eta(started_at, fraction)
    state["stage_progress"] = {"stage": stage, "fraction": fraction,
                               "at": time.time(), "started_at": started_at,
                               "elapsed_seconds": elapsed,
                               "eta_seconds": eta}
    log = state.setdefault("pipeline_log", [])
    entry = {"stage": stage, "message": message, "at": time.time()}
    if not log or log[-1].get("stage") != stage or log[-1].get("message") != message:
        log.append(entry)
        del log[:-200]
    try:
        from tara.diagnostics import log_event
        log_event("video_pipeline", stage, "stage", message=message)
    except Exception:
        pass
    return entry


def scene_pipeline(state, project=None):
    """Report the applicable production checkpoints shared by all pages.

    Only stages this generation needs are returned, so the snakeline,
    checkpoint counts and operation log all reflect the actual work.
    """
    state = state or {}
    requirements = pipeline_requirements(project, state)
    state["pipeline_requirements"] = requirements
    steps = applicable_pipeline_steps(requirements)
    step_ids = [key for key, _ in steps]
    message = str(state.get("message") or "")
    stage = state.get("pipeline_stage")
    if stage not in PIPELINE_STAGE_IDS:
        stage = ("animations" if "animating" in message.lower() else
                 "images" if "scene image" in message.lower() else
                 "references" if "reference" in message.lower() else "timing")
    if stage not in step_ids:
        # A stage recorded before requirements were known (or since
        # removed): advance to the next applicable stage after it.
        later = [key for key in step_ids
                 if PIPELINE_STAGE_IDS.index(key) > PIPELINE_STAGE_IDS.index(stage)]
        stage = later[0] if later else step_ids[-1]
    scenes = state.get("scenes") or []
    status = state.get("status")
    total = len(scenes)
    images = sum(s.get("image_status") in {"ready", "approved"} for s in scenes)
    animations = sum(s.get("video_status") in {"ready", "approved"} for s in scenes)
    approved_images = sum(s.get("image_status") == "approved" for s in scenes)
    approved_animations = sum(s.get("video_status") == "approved" for s in scenes)
    active = step_ids.index(stage)
    if status in {"reference_review", "image_review", "video_review"} and status in step_ids:
        active = step_ids.index(status)
    elif status == "ready":
        active = step_ids.index("assembly")
    if status == "complete":
        active = len(steps)
    counts = {"images": images, "image_review": approved_images,
              "animations": animations, "video_review": approved_animations,
              "zoom": animations}
    # Elapsed/ETA are recomputed at read time from started_at: the
    # stored values only move when a stage records progress, which
    # made the UI clock look frozen during long renders.
    from tara.production_contract import elapsed_eta as _elapsed_eta
    _sp = state.get("stage_progress") or {}
    _elapsed, _eta = _elapsed_eta(_sp.get("started_at"), _sp.get("fraction"))
    result = []
    for i, (key, label) in enumerate(steps):
        mode = "complete" if i < active else "waiting"
        if i == active:
            mode = ("failed" if status == "error" else "paused" if status in {"interrupted", "cancelling"}
                    else "ready" if status == "ready"
                    else "review" if status in {"reference_review", "image_review", "video_review"}
                    else "active")
        fraction = None
        sp = state.get("stage_progress") or {}
        if mode == "active" and sp.get("stage") == key:
            fraction = sp.get("fraction")
        result.append({"id": key, "label": label, "status": mode,
                       "count": counts.get(key), "total": total if key in counts else None,
                       "progress": fraction,
                       "elapsed_seconds": (_elapsed
                                           if mode == "active" and sp.get("stage") == key else None),
                       "eta_seconds": (_eta
                                       if mode == "active" and sp.get("stage") == key else None),
                       "started_at": (sp.get("started_at")
                                      if mode == "active" and sp.get("stage") == key else None)})
    log = [entry for entry in state.get("pipeline_log") or []
           if entry.get("stage") in step_ids]
    active_progress = state.get("stage_progress") or {}
    return {"stage": stage, "status": status, "message": message, "total": total,
            "images": images, "animations": animations, "steps": result,
            "requirements": requirements,
            "preflight": state.get("preflight"),
            "elapsed_seconds": _elapsed,
            "eta_seconds": _eta,
            "started_at": active_progress.get("started_at"),
            "updated_at": active_progress.get("at"),
            "stage_total": len(steps),
            "stage_completed": sum(s["status"] == "complete" for s in result),
            "log": log[-50:]}


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".webm", ".m4v"}
AUDIO_SUFFIXES = {".wav", ".mp3", ".m4a", ".aiff", ".aif", ".flac", ".ogg"}
class _ReferenceCopy(Exception):
    """Scene near-duplicates a reference sheet; retry, never approve."""


CHECKS = ("style", "identity", "location", "props", "interaction", "no_duplicates", "no_text", "hand_anatomy", "prop_contact", "location_continuity", "scene_not_reference_copy")


def root_for(project_id):
    try:
        value = str(uuid.UUID(str(project_id)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("Choose a saved video project.") from None
    return ROOT / value


def fingerprint(project):
    manifest = project.get("manifest") or {}
    keys = ("visual_style", "video_format", "story_plan", "story_plan_text_edited", "input_mode", "video_languages",
            "source_brief", "character_profiles", "character_mapping_previews", "reference_characters",
            "brief_reference_image_ids", "brief_reference_video_ids", "lip_synced_requested",
            "narration_requested", "ambience_requested", "narration_volume", "ambience_volume",
            "voice_style", "resolution", "production_timing", "zoom_direction", "image_mode", "stick_cast_mode", "stick_palette", "stick_render_mode", "stick_captions", "stick_caption_format", "stick_hud", "stick_music", "voice_preset")
    value = [project.get(k) for k in ("prompt", "target_duration", "aspect_ratio", "frame_rate")]
    value.append({k: manifest.get(k) for k in keys})
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def write_state(root, state):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    atomic_write_json(root / "state.json", state, ensure_ascii=False)


def read_state(root):
    path = root / "state.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def asset_stamp(path):
    stat = path.stat()
    return {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def asset_valid(path, stamp):
    try:
        return bool(stamp) and asset_stamp(path) == stamp
    except OSError:
        return False


def poster_size(project):
    """Real poster pixel size for the project orientation (9:16 default)."""
    width, height = video_dimensions(project)
    return (1080, 1920) if height >= width else (1920, 1080)


def poster_file_valid(path, project):
    """True only for a real PNG at full poster size on disk.

    A state entry or UI label claiming poster.png is not a poster:
    the smoke export had the claim, no file (export cleanup discards
    the production folder), and only a 270x480 library thumbnail.
    """
    try:
        if not Path(path).is_file() or Path(path).stat().st_size == 0:
            return False
        from PIL import Image
        with Image.open(path) as img:
            return img.format == "PNG" and img.size == poster_size(project)
    except Exception:
        return False


def schedule(project):
    fps = int(project["frame_rate"])
    total = video_output_frame_count(float(project["target_duration"]), fps)
    manifest = project.get("manifest") or {}
    if manifest.get("input_mode") == "video_prompt":
        profiles = manifest.get("character_profiles") or []
        speaker = next((str(p.get("name")) for p in profiles if isinstance(p, dict) and p.get("name")), "Character")
        from tara.video_prompt_structure import parse_prompt_scenes
        authored_scenes, _ = parse_prompt_scenes(project.get("prompt", ""),
                                                  float(project["target_duration"]), fps, speaker)
        if authored_scenes:
            ranges = [(s["start"], s["end"], s["shot"]) for s in authored_scenes]
            result = []
            for a, b, shot in ranges:
                count = max(1, math.ceil((b - a) / (12 * fps)))
                for part in range(count):
                    start = a + round((b - a) * part / count)
                    end = a + round((b - a) * (part + 1) / count)
                    result.append({"start": start, "end": end, "shot": shot, "part": part, "parts": count,
                                   "image_status": "pending", "video_status": "pending",
                                   "image_note": "", "video_note": "", "image_review": "", "video_review": ""})
            return result
    saved = (manifest.get("production_timing") or {}).get("scenes")
    wordless_stick = is_stick_figure(manifest) and \
        str(manifest.get("stick_caption_format") or "") in (
            "captions_only", "music_only")
    if saved and saved[0]["start"] == 0 and saved[-1]["end"] == total and \
            not (wordless_stick and total >= 8 * fps
                 and len(saved) < math.ceil(total / (3.5 * fps))):
        return [{**s, "image_status": "pending", "video_status": "pending", "image_note": "",
                 "video_note": "", "image_review": "", "video_review": ""} for s in saved]
    plan = manifest.get("story_plan") or {}
    shots = plan.get("shots") or []
    use_plan = bool(shots) and manifest.get("input_mode") != "video_prompt" and not manifest.get("story_plan_text_edited")
    ranges = []
    if use_plan:
        for shot in shots:
            try:
                a, b = round(float(shot["start_seconds"]) * fps), round(float(shot["end_seconds"]) * fps)
            except (KeyError, TypeError, ValueError, OverflowError):
                ranges = []
                break
            if not 0 <= a < b <= total or (ranges and a != ranges[-1][1]) or (not ranges and a != 0):
                ranges = []
                break
            ranges.append((a, b, shot))
        if not ranges or ranges[-1][1] != total:
            ranges = []
    if manifest.get("story_plan_text_edited"):
        text = str(project.get("prompt") or "")
        headers = list(re.finditer(r"(?im)^\s*(\d+(?:\.\d+)?)\s*[-–—]\s*(\d+(?:\.\d+)?)s\s*·\s*([^\n]+)", text))
        edited = []
        for i, header in enumerate(headers):
            a, b = round(float(header.group(1))*fps), round(float(header.group(2))*fps)
            if not 0 <= a < b <= total or a != (edited[-1][1] if edited else 0):
                edited = []
                break
            body = text[header.end():headers[i+1].start() if i+1 < len(headers) else len(text)]
            fields = dict(re.findall(r"(?im)^\s*(Action|Staging|Camera|Lighting):\s*([^\n]+)", body))
            parts = header.group(3).split(" · ")
            shot = {k.lower(): v.strip() for k, v in fields.items()}
            shot["scene_title"] = parts[0].strip()
            if len(parts) > 1 and parts[1] != "No characters visible":
                shot["characters"] = [name.strip() for name in parts[1].split(",")]
            if not shot.get("action"):
                shot["action"] = body[:1500].strip()
            edited.append((a, b, shot))
        if edited and edited[-1][1] == total:
            ranges = edited
    if not ranges:
        prompt = str(project.get("prompt") or "")
        from tara.video_segments import culinary_scenes
        authored = culinary_scenes(re.sub(r"(?im)^(\s*)SHOT(?=\s+\d+\b)", r"\1SCENE", prompt), total/fps, fps)
        if authored:
            ranges = [(a, b, {"action": "\n".join((context, body)), "scene_title": heading})
                      for a, b, context, heading, body in authored if b > a]
        else:
            count = max(1, math.ceil(total/(12*fps)))
            sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n{2,}", prompt) if s.strip()]
            for i in range(count):
                a, b = round(total*i/count), round(total*(i+1)/count)
                portion = sentences[round(len(sentences)*i/count):round(len(sentences)*(i+1)/count)]
                action = ("Focus on this part of the brief: " + " ".join(portion) +
                          "\nOverall context, preserve event order without repeating earlier actions: " + prompt
                          if count > 1 else prompt)
                ranges.append((a, b, {"action": action, "scene_title": f"Scene {i+1}"}))
    result = []
    for a, b, shot in ranges:
        count = max(1, math.ceil((b-a)/(12*fps)))
        # Wordless stick (captions/music only): one planner shot must
        # not stretch a single caption/scene over the whole video.
        # Split long shots into ~3.5s beats; caption phrases are
        # distributed across them in prepare_timing.
        if is_stick_figure(manifest) and \
                str(manifest.get("stick_caption_format") or "") in (
                    "captions_only", "music_only"):
            count = max(count, math.ceil((b - a) / (3.5 * fps)))
        for part in range(count):
            start, end = a + round((b-a)*part/count), a + round((b-a)*(part+1)/count)
            if end <= start:
                continue
            result.append({"start": start, "end": end, "shot": shot, "part": part, "parts": count,
                           "image_status": "pending", "video_status": "pending",
                           "image_note": "", "video_note": "", "image_review": "", "video_review": ""})
    return result


def speech_manifest(project):
    """Keep authored scene dialogue in its own time range."""
    from tara.scene_speech import _SPEECH_HEADER, _QUOTED_SPEECH
    from tara.video_segments import culinary_scenes
    manifest = project["manifest"]
    timing = manifest.get("production_timing")
    if timing:
        return {**manifest, "story_plan": {**(manifest.get("story_plan") or {}),
                    "dialogues": timing["dialogues"], "narration": timing["narration"]}}
    if manifest.get("input_mode") != "video_prompt" and not manifest.get("story_plan_text_edited"):
        return manifest
    fps = int(project["frame_rate"])
    duration = float(project["target_duration"])
    if manifest.get("story_plan_text_edited"):
        text = str(project.get("prompt") or "")
        spoken, narration = [], []
        mode = ""
        for line in text.splitlines():
            heading = line.strip().upper()
            if heading in {"DIALOGUE", "OFF-SCREEN NARRATION"}:
                mode = heading
                continue
            if heading.startswith(("VOICE PERFORMANCE", "SCENE SOUND MIX", "GENERATION PROMPT", "AUTHORITATIVE CONFIGURED")):
                mode = ""
            match = re.match(r'^\s*(\d+(?:\.\d+)?)s\s*·\s*([^:]+):\s*["“](.+?)["”]', line)
            if match and mode:
                at = float(match.group(1))
                if 0 <= at < duration:
                    (spoken if mode == "DIALOGUE" else narration).append({
                        "time_seconds": at, "speaker": match.group(2).strip(), "text": match.group(3)})
        if spoken or narration:
            return {**manifest, "story_plan": {**(manifest.get("story_plan") or {}),
                                               "dialogues": spoken, "narration": narration}}
    text = re.sub(r"(?im)^(\s*)SHOT(?=\s+\d+\b)", r"\1SCENE", str(project.get("prompt") or ""))
    if manifest.get("input_mode") == "video_prompt":
        profiles = manifest.get("character_profiles") or []
        speaker = next((str(p.get("name")) for p in profiles if isinstance(p, dict) and p.get("name")), "Character")
        from tara.video_prompt_structure import parse_prompt_scenes
        _, lyrics = parse_prompt_scenes(text, duration, fps, speaker)
        if lyrics:
            return {**manifest, "story_plan": {**(manifest.get("story_plan") or {}),
                                                 "dialogues": lyrics, "narration": []}}
    authored = culinary_scenes(text, duration, fps)
    dialogues, narration = [], []
    profiles = [p for p in manifest.get("character_profiles", []) if isinstance(p, dict) and p.get("name")]
    default_speaker = profiles[0]["name"] if len(profiles) == 1 else "Character"
    sections = [(a/fps, b/fps, body) for a, b, _, _, body in authored] if authored else [
        (0, duration, str(project.get("prompt") or ""))]
    for start, end, body in sections:
        found = []
        for match in _SPEECH_HEADER.finditer(body):
            visible = match.group(1).upper() in {"DIALOGUE", "DIALOG"}
            for line in match.group(2).strip().splitlines():
                named = re.match(r"^([\w][\w .'-]{0,60}):\s*(.+)$", line.strip())
                speaker, text = (named.group(1), named.group(2)) if named else (default_speaker, line.strip())
                if text:
                    found.append((visible, {"speaker": speaker, "text": text.strip(' "“”')}))
        if not found:
            found = [(True, {"speaker": default_speaker, "text": m.group(1)}) for m in _QUOTED_SPEECH.finditer(body)]
        for i, (visible, cue) in enumerate(found):
            cue["time_seconds"] = start + (end-start)*i/max(1, len(found))
            (dialogues if visible else narration).append(cue)
    if manifest.get("narration_requested") and not narration:
        raise ValueError("Add NARRATION lines to the video prompt for narration.")
    return {**manifest, "story_plan": {**(manifest.get("story_plan") or {}),
                                      "dialogues": dialogues, "narration": narration}}


def run(command, stop=None, env=None, timeout=None):
    import tempfile
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen([str(x) for x in command], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=errors, start_new_session=True, env=env)
        try:
            started = time.monotonic()
            while process.poll() is None:
                if stop and stop.is_set():
                    raise InterruptedError("Production stopped.")
                if timeout and time.monotonic() - started > timeout:
                    raise TimeoutError(
                        f"Local media operation timed out after {timeout:.0f}s "
                        f"({command[0]}); it was stopped instead of spinning. "
                        "Resume to retry this scene.")
                time.sleep(.2)
            if process.returncode:
                errors.seek(0)
                raise RuntimeError(errors.read()[-900:].decode(errors="replace") or "Local media operation failed.")
        finally:
            if process.poll() is None:
                import signal
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()


def check_stop(stop):
    if stop.is_set():
        raise InterruptedError("Production stopped.")


CLEAN_FRAME_CORRECTION = (
    "Clean frame only: plain unmarked surfaces edge to edge, no added "
    "lettering anywhere; clothing graphics exactly as in the approved "
    "image and nothing repeated elsewhere.")

# Short-side render sizes for the scene OOM ladder, largest first. The
# finish filter upscales back to the project size, so a smaller render
# changes memory use, not delivered dimensions.
_SCENE_RENDER_SHORT_SIDES = (576, 448, 384, 320)


def scene_render_ladder(width: int, height: int) -> list[tuple[int, int]]:
    """Aspect-preserving render sizes to try, largest first.

    Starts at the project size (capped at a 576 short side, the size
    scene production already targets) and shrinks only the short side
    through 448/384/320, rounding to the LTX 64-pixel grid.
    """
    width, height = int(width), int(height)
    short = min(width, height)
    ladder: list[tuple[int, int]] = []
    for target in _SCENE_RENDER_SHORT_SIDES:
        if target > short and ladder:
            continue
        scale = min(1.0, target / short) if short else 1.0
        dims = (max(64, round(width * scale / 64) * 64),
                max(64, round(height * scale / 64) * 64))
        if dims not in ladder:
            ladder.append(dims)
    return ladder or [(width, height)]


def command_with_dimensions(command: list, width: int, height: int) -> list:
    """Copy an LTX command with --width/--height replaced."""
    updated = list(command)
    for flag, value in (("--width", width), ("--height", height)):
        if flag not in updated:
            raise ValueError(f"Scene render command has no {flag}.")
        updated[updated.index(flag) + 1] = str(value)
    return updated


def render_with_oom_ladder(command: list, width: int, height: int, runner):
    """Render a scene, shrinking only on GPU-memory failure.

    Returns ``(render_width, render_height, attempts)`` where attempts
    records every size tried. Non-memory errors fail directly — a
    smaller retry cannot fix a bad prompt or missing file and would
    only waste minutes.
    """
    attempts = []
    ladder = scene_render_ladder(width, height)
    for index, (render_w, render_h) in enumerate(ladder):
        attempts.append({"width": render_w, "height": render_h})
        try:
            runner(command_with_dimensions(command, render_w, render_h))
            return render_w, render_h, attempts
        except InterruptedError:
            raise
        except RuntimeError as exc:
            if index == len(ladder) - 1 or not is_gpu_memory_error(str(exc)):
                raise
    raise RuntimeError("Scene render failed.")  # pragma: no cover


def review_exception_result(exc: Exception) -> tuple[bool, str]:
    """A reviewer exception is not a pass.

    The scene stays ready for the human approval gate, explicitly
    marked as needing manual review, instead of ``passed=True``.
    """
    return False, "Manual review needed: " + str(exc)[:250]


def sample_frames(path, folder, stop=None, count=5):
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob("frame-*.jpg"):
        old.unlink()
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                            "-of", "default=nw=1:nk=1", str(path)], capture_output=True, text=True,
                           check=True, timeout=30)
    duration = float(probe.stdout.strip())
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("The reference video has no usable duration.")
    for i in range(count):
        run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(max(0, (duration-.08)*i/max(1,count-1))),
             "-i", path, "-frames:v", "1", "-vf", "scale=640:640:force_original_aspect_ratio=decrease",
             folder / f"frame-{i}.jpg"], stop)
    return sorted(folder.glob("frame-*.jpg"))


def encoded_image(path, size=768):
    from PIL import Image, ImageOps
    import io
    with Image.open(path) as source:
        rgba = source.convert("RGBA")
        im = Image.new("RGB", rgba.size, "#b8b4ad")
        im.paste(rgba, mask=rgba.getchannel("A"))
        im.thumbnail((size, size))
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=85)
        return base64.b64encode(buf.getvalue()).decode()


def visual_review(storyboards, images, instruction, checks):
    from tara.storyboard import review_schema, review_verdict
    payload = {"model": storyboards.settings.model, "stream": False, "think": False,
               "format": review_schema(checks), "options": {"temperature": 0},
               "messages": [{"role": "user", "content": instruction + " Return each required boolean and concrete "
                             "visible evidence in reason. Mark uncertain checks false.",
                             "images": [encoded_image(p, 512) for p in images]}]}
    value = json.loads(storyboards.vision_chat(payload, timeout=180)["message"]["content"])
    passed, reason = review_verdict(value, checks)
    if passed:
        from tara.visual_quality import review_contradictions
        contradictions = review_contradictions(reason, instruction)
        if contradictions:
            return False, (reason + " Review evidence contradicts its pass: "
                           + ", ".join(contradictions) + ".")[:600]
    return passed, reason


def identity_review(storyboards, target, character_refs, identities):
    """Focused selected-character identity gate.

    Whole-frame review has passed adult substitutes while describing
    them as the chosen child character. This pass compares only the
    scene character(s) with the character reference(s)/identity text:
    age/build/proportions, face/hair, clothing colours/design and
    accessories. A substitute, wrong clothing, duplicate or uncertain
    identity is a failure; reviewer error is not a pass.
    """
    if not identities:
        return True, "No named character identity to check."
    try:
        return visual_review(
            storyboards, [target, *list(character_refs)[:4]],
            "First image is the proposed scene; remaining images, when "
            "present, are the authoritative selected-character "
            "reference(s). Check ONLY character identity. State the "
            "observed age/build, hair, face and clothing colours for "
            "each visible character in the reason, then compare with: "
            + "; ".join(identities) + ". Reject a different person, an "
            "adult/teen substitute for a child or a child substitute "
            "for an adult, wrong proportions, wrong hair/face, wrong "
            "clothing colours or design, missing signature accessories, "
            "a duplicated character, or any identity you are uncertain "
            "about. Do not repeat the intended identity as evidence; "
            "describe what is actually visible. Mark uncertain false.",
            ("identity",))
    except Exception as exc:
        return False, f"identity check unavailable ({exc})"


def hand_crop_review(storyboards, target, instruction):
    """Enlarged character-region review of arms, hands, fingers, grip.

    Generic for any cast/prop: crops the central character band,
    upscales it, and asks only the hand_anatomy/prop_contact checks
    with explicit counting. A reviewer error is a failed check with
    the reason named, never a silent pass.
    """
    import tempfile
    from PIL import Image
    try:
        with Image.open(target) as image:
            image = image.convert("RGB")
            width, height = image.size
            crop = image.crop((int(width * 0.08), int(height * 0.30),
                               int(width * 0.92), int(height * 0.92)))
            crop = crop.resize((crop.width * 2, crop.height * 2),
                               Image.LANCZOS)
            with tempfile.NamedTemporaryFile(
                    suffix=".png", delete=False) as handle:
                crop.save(handle.name)
                crop_path = Path(handle.name)
        try:
            return visual_review(
                storyboards, [crop_path],
                "Close-up crop of the character in a scene. Count the "
                "arms and hands out loud in the reason. Reject: more or "
                "fewer than two arms or two hands for a human character, "
                "missing/merged/extra fingers on any visible hand, a "
                "held/carried prop with no hand visibly wrapping its "
                "handle or body, a floating prop, or a hand raised "
                "holding nothing while a prop floats beside/above the "
                "character. Mark uncertain checks false. Shot: "
                + instruction[:1500],
                ("hand_anatomy", "prop_contact"))
        finally:
            crop_path.unlink(missing_ok=True)
    except Exception as exc:  # reviewer/crop failure is not a pass
        return False, f"close-up check unavailable ({exc})"


def _reject_criteria(shot, manifest, staging=None, speaking=False):
    from tara.visual_quality import review_instruction
    return review_instruction(shot, manifest, staging, speaking)


# Fixed architectural features belong to the location design, never to a
# separate prop design: a "Window" prop sheet invites the renderer to
# draw a second window, and duplicate prop designs ("red ball" + "Ball")
# invite a second copy of the prop.
_ARCHITECTURAL_FEATURES = {
    "window", "door", "wall", "floor", "ceiling", "roof", "stairs",
    "staircase", "gate", "archway", "pillar", "column", "balcony",
}


def clean_staging_props(props, shot_text=""):
    """De-duplicate staging props by head noun, most specific name first."""
    candidates = []
    for prop in props or []:
        if not isinstance(prop, dict):
            continue
        name = re.sub(r"\s+", " ", str(prop.get("name") or "")).strip()
        if not name:
            continue
        if shot_text and name.casefold() not in shot_text:
            continue
        head = re.sub(r"[^a-z0-9 ]", "", name.casefold()).split()
        if not head or head[-1] in _ARCHITECTURAL_FEATURES:
            continue
        candidates.append((len(name), name.casefold(),
                           {"name": name,
                            "description": str(prop.get("description") or "")[:500]}))
    result, seen = [], set()
    for _, lowered, prop in sorted(candidates, key=lambda item: -item[0]):
        head = re.sub(r"[^a-z0-9 ]", "", lowered).split()[-1]
        if head in seen:
            continue
        seen.add(head)
        result.append(prop)
    return result[:4]


def _prop_head(name):
    words = re.sub(r"[^a-z0-9 ]", "", str(name or "").casefold()).split()
    return words[-1] if words else ""


def _prop_specificity(name):
    words = re.sub(r"[^a-z0-9 ]", "", str(name or "").casefold()).split()
    return (len(words), len(str(name or "")))


class PropDesignRegistry:
    """One canonical design per prop head noun across ALL scenes.

    Per-scene staging may name the same recurring object differently
    ("red ball" in one scene, "Ball" in another). Aggregating designs
    by label then creates two reference sheets for one object, and the
    renderer draws both. The most specific name wins; every scene's
    design id is aliased to the canonical design.
    """

    def __init__(self):
        self.canonical = {}   # head -> (ident, name)
        self.aliases = {}     # ident -> canonical ident

    def register(self, ident, name):
        """Return (canonical_ident, replaced_ident_or_None, is_new)."""
        head = _prop_head(name)
        if not head:
            return ident, None, True
        existing = self.canonical.get(head)
        if existing is None:
            self.canonical[head] = (ident, name)
            return ident, None, True
        existing_ident, existing_name = existing
        if existing_ident == ident:
            return ident, None, False
        if _prop_specificity(name) > _prop_specificity(existing_name):
            self.canonical[head] = (ident, name)
            self.aliases[existing_ident] = ident
            return ident, existing_ident, True
        self.aliases[ident] = existing_ident
        return existing_ident, None, False

    def resolve(self, ident):
        seen = set()
        while ident in self.aliases and ident not in seen:
            seen.add(ident)
            ident = self.aliases[ident]
        return ident


def location_design_description(description, cast_names=()):
    """Place-only text for a location reference: no cast, no action.

    A location sheet must show the empty place. Feeding it the shot's
    action prose ("<character> stands holding ...") makes the image
    model draw a generic substitute person in the room, who is then
    shown at reference approval as if they were the selected character.
    """
    names = [str(n).strip() for n in cast_names if str(n).strip()]
    sentences = re.split(r"(?<=[.!?])\s+", str(description or ""))
    kept = []
    for sentence in sentences:
        text = sentence.strip()
        if not text:
            continue
        if any(re.search(r"\b" + re.escape(name) + r"\b", text, re.I)
               for name in names):
            continue
        if re.search(r"\b(he|she|they|his|her|their|him|them)\b", text, re.I) \
                and re.search(r"\b(stand|stands|standing|sit|sits|sitting|"
                              r"hold|holds|holding|walk|walks|walking|look|"
                              r"looks|looking|sing|sings|singing|speak|speaks|"
                              r"speaking|smile|smiles|smiling)\b", text, re.I):
            continue
        kept.append(text)
    return " ".join(kept)[:2000]


def plan_staging(storyboards, project, scene, paths, labels, stop):
    """Use the same spatial planning principles as Storyboard before drawing a frame."""
    shot = scene["shot"]
    fallback = {"start": str(shot.get("staging") or shot.get("action") or ""),
                "motion": str(shot.get("action") or ""), "source": "planned_text"}
    if stop.is_set():
        raise InterruptedError()
    payload = {"model": storyboards.settings.model, "stream": False, "think": False,
               "format": "json", "options": {"temperature": 0.1}, "messages": [{"role": "user",
               "content": "Plan the opening composition and subsequent motion for one shot. "
               "The references are designs, not separate panels. Describe spatial positions, scale, "
               "grounding, lighting, contact and what is actually in frame at the start. Track props "
               "off screen until the camera reveals them; describe their physical paths when moved. "
               "Preserve the brief, timing and dialogue; do not invent actions. Return JSON with "
               "start and motion strings, each describing only this shot, and props: an array of up to "
               "four explicitly mentioned important objects with name and description. Also return characters "
               "as name and description pairs for visible subjects explicitly named in the shot, and "
               "location as name and description for the setting. Include placements "
               "keyed by character or prop name with normalized x (center), y (bottom), h (height). "
               "Design the room for its actual function, with suitable furniture and stable positions. "
               "Use real relative dimensions for people, animals, furnishings and props. Do not "
               "invent background people or creatures. Describe weather, light and expressions "
               "as a progression across the same setting, following the dialogue. "
               "Reference order: " + ", ".join(labels[:4]) +
               "\nVisual style: " + style_direction(project["manifest"].get("visual_style")) +
               "\nShot: " + json.dumps(shot, ensure_ascii=False) +
               "\nPart: " + str(scene.get("part", 0)+1) + " of " + str(scene.get("parts", 1)) +
               "\nRequested changes: " + scene.get("image_note", ""),
               "images": [encoded_image(p, 512) for p in paths[:4]]}]}
    try:
        value = json.loads(storyboards.vision_chat(payload, timeout=180)["message"]["content"])
        if stop.is_set():
            raise InterruptedError()
        if not all(isinstance(value.get(k), str) and value[k].strip() for k in ("start", "motion")):
            return fallback
        raw_props = value.get("props") if isinstance(value.get("props"), list) else []
        shot_text = json.dumps(shot, ensure_ascii=False).casefold()
        props = clean_staging_props(
            [{"name": p["name"].strip()[:100],
              "description": str(p.get("description") or "")[:500]}
             for p in raw_props[:8] if isinstance(p, dict)
             and isinstance(p.get("name"), str) and p["name"].strip()],
            shot_text)
        placements = value.get("placements") if isinstance(value.get("placements"), dict) else {}
        cast = value.get("characters") if isinstance(value.get("characters"), list) else []
        cast = [{"name": c["name"].strip()[:80], "description": str(c.get("description") or "")[:800]}
                for c in cast[:8] if isinstance(c, dict) and isinstance(c.get("name"), str)
                and c["name"].strip() and c["name"].strip().casefold() in shot_text]
        location = value.get("location") if isinstance(value.get("location"), dict) else {}
        location = {"name": str(location.get("name") or "")[:100],
                    "description": str(location.get("description") or "")[:900]}
        return {"start": value["start"].strip()[:4000], "motion": value["motion"].strip()[:4000],
                "props": props, "placements": placements, "characters": cast, "location": location, "source": "vision"}
    except InterruptedError:
        raise
    except Exception:
        if stop.is_set():
            raise InterruptedError() from None
        return fallback


class VideoProduction:
    def __init__(self, service, storyboards, media):
        self.service, self.storyboards, self.media = service, storyboards, media
        self.lock = threading.RLock()
        self.jobs = {}

    def _project(self, project_id):
        project = self.service.video_projects.get(project_id)
        if not project:
            raise ValueError("That saved video project was not found.")
        return project

    def _public(self, state, project=None):
        if not state:
            return {"status": "empty", "scenes": []}
        public = {k: state.get(k) for k in ("status", "message", "scenes", "fingerprint", "designs", "duration", "preflight", "retake_plan", "poster")}
        poster = public.get("poster") or {}
        # Never claim a poster the state cannot prove: file, asset
        # stamp and full pixel dimensions must all be recorded.
        if not (poster.get("file") == "poster.png" and poster.get("asset")
                and int(poster.get("width") or 0) >= 1080
                and int(poster.get("height") or 0) >= 1080):
            public["poster"] = None
        return {**public, "pipeline": scene_pipeline(state, project)}

    def _save(self, root, state):
        with self.lock:
            write_state(root, state)

    def _stage(self, root, state, stage, message, progress=None):
        record_pipeline_stage(state, stage, message, progress=progress)
        self._save(root, state)

    def _reconcile(self, root, state):
        """Never reuse approval after a scene artifact was removed or replaced."""
        changed = interrupted = False
        for i, scene in enumerate(state.get("scenes", [])):
            if scene.get("image_status") in {"ready", "approved"} and not asset_valid(
                    root / f"scene-{i}.png", scene.get("image_asset")):
                scene.update(image_status="pending", video_status="pending", image_review="", video_review="")
                changed = interrupted = True
            if scene.get("video_status") in {"ready", "approved"} and not asset_valid(
                    root / f"clip-{i}.mp4", scene.get("video_asset")):
                scene.update(video_status="pending", video_review="")
                changed = interrupted = True
        poster = state.get("poster") or {}
        poster_dims = None
        try:
            from PIL import Image
            with Image.open(root / "poster.png") as img:
                if img.format == "PNG":
                    poster_dims = img.size
        except Exception:
            poster_dims = None
        poster_ok = bool(poster_dims and min(poster_dims) >= 1080
                         and max(poster_dims) >= 1920)
        if poster and not (poster_ok and asset_valid(
                root / "poster.png", poster.get("asset"))):
            state.pop("poster", None)
            changed = interrupted = True
        elif not poster and poster_ok:
            # Poster was rendered but its state entry was lost: adopt
            # the verified full-size file instead of reporting none.
            state["poster"] = {"file": "poster.png",
                               "width": poster_dims[0],
                               "height": poster_dims[1],
                               "asset": asset_stamp(root / "poster.png")}
            if state.get("scenes"):
                state["scenes"][0]["poster_asset"] = state["poster"]["asset"]
            changed = True
        if changed:
            # Poster adoption alone is not an interruption.
            if interrupted:
                state.update(status="interrupted", message="Some scene files changed or are missing. Resume to prepare them again.")
            self._save(root, state)

    def _ensure_stick_poster(self, root, state, project, candidate=None,
                             force=False):
        """Guarantee poster.png + state["poster"] for a stick project.

        Every stick render style gets a poster, from any re-render
        indices: growth renders its title poster, other styles (and
        any growth-poster failure) fall back to a scene frame fitted
        to poster size.  A valid existing poster is kept unless the
        opening scene was just re-rendered (force).  Returns True when
        a poster exists and state records its asset stamp.
        """
        manifest = project.get("manifest") or {}
        if not is_stick_figure(manifest):
            return False
        poster_path = root / "poster.png"
        title = str(project.get("title") or "").strip()
        if candidate is not None:
            title = title or candidate[3]
        title = title or "Tiny Stories. Big Motivation."
        existing = state.get("poster") or {}
        size = poster_size(project)
        if not force and poster_file_valid(poster_path, project) and \
                asset_valid(poster_path, existing.get("asset")):
            existing.update({"file": "poster.png", "width": size[0],
                             "height": size[1]})
            state["poster"] = existing
            if state.get("scenes"):
                state["scenes"][0]["poster_asset"] = existing["asset"]
            return True
        if not force and poster_file_valid(poster_path, project) \
                and (candidate is None or candidate[0] != 0):
            # Verified full-size file present, state entry lost: adopt.
            state["poster"] = {"file": "poster.png",
                               "width": size[0], "height": size[1],
                               "asset": asset_stamp(poster_path),
                               "title": title}
            if state.get("scenes"):
                state["scenes"][0]["poster_asset"] = state["poster"]["asset"]
            return True
        root.mkdir(parents=True, exist_ok=True)
        from tara.stick_figure import render_mode
        style = render_mode(manifest.get("stick_render_mode"))
        source = None
        if candidate is not None and style == "growth":
            _i, cast, stick_scene, _t, _frame = candidate
            try:
                from tara.stick_growth import render_poster
                render_poster(cast, stick_scene, title,
                              tagline=str(manifest.get("tagline") or ""),
                              width=size[0], height=size[1]
                              ).save(poster_path)
                source = "growth_poster"
            except Exception:
                source = None       # fall through to the scene frame
        if source is None:
            frame = candidate[4] if candidate is not None else None
            if frame is None or not Path(frame).is_file():
                frames = sorted(root.glob("scene-*.png"),
                                key=lambda f: int(re.search(r"(\d+)", f.stem).group(1))
                                if re.search(r"(\d+)", f.stem) else 9999)
                frame = frames[0] if frames else None
            if frame is not None and Path(frame).is_file():
                from PIL import Image, ImageOps
                with Image.open(frame) as img:
                    ImageOps.fit(img.convert("RGB"), size).save(poster_path)
                source = "scene_frame"
            elif candidate is not None:
                # No frame on disk yet: render one from the candidate
                # scene so the poster never depends on file timing.
                from tara.stick_figure import render_frame
                from PIL import ImageOps
                _i, cast, stick_scene, _t, _frame = candidate
                width, height = video_dimensions(project)
                frame_img = render_frame(cast, stick_scene, 0.5, width,
                                         height,
                                         palette=stick_scene.palette)
                ImageOps.fit(frame_img.convert("RGB"), size).save(poster_path)
                source = "scene_frame"
        if source is None or not poster_file_valid(poster_path, project):
            # Never record a poster claim the file cannot prove.
            state.pop("poster", None)
            return False
        state["poster"] = {"file": "poster.png",
                           "width": size[0], "height": size[1],
                           "asset": asset_stamp(poster_path),
                           "title": title, "source": source}
        if state.get("scenes"):
            state["scenes"][0]["poster_asset"] = state["poster"]["asset"]
        return True


    @staticmethod
    def _story_outcome_issues(project, state):
        """Planned payoff must be shown in the final scene record."""
        manifest = project.get("manifest") or {}
        if not is_stick_figure(manifest):
            return []
        from tara.stick_growth import outcome_issues, story_outcome
        plan = manifest.get("story_plan") or {}
        outcome = story_outcome(" ".join([
            str(manifest.get("source_brief") or ""),
            str(project.get("title") or ""),
            " ".join(str(c.get("text") or "")
                     for c in plan.get("narration") or [])]))
        scenes = state.get("scenes") or []
        final = (scenes[-1].get("outcome") if scenes else None)
        return outcome_issues(outcome, final)

    @staticmethod
    def _brief_semantics_issues(project, state):
        """Explicit brief action/place beats must be shown in order.

        A bench+sitting brief rendered as street walking is blocked
        here instead of silently exporting (Mac bench smoke).
        """
        manifest = project.get("manifest") or {}
        if not is_stick_figure(manifest):
            return []
        from tara.stick_growth import semantics_issues
        records = [(s.get("semantics") or {}) for s in
                   state.get("scenes") or []]
        if not any(records):
            return []
        return semantics_issues(
            str(manifest.get("source_brief") or ""), records)

    def _start(self, root, state, operation):
        if str(root) in self.jobs:
            raise ValueError("Wait for the current scene operation to finish.")
        stop = threading.Event()
        stop.finished = threading.Event()
        self.jobs[str(root)] = stop
        state.update(status="working", message="Preparing scenes…")
        self._save(root, state)

        def worker():
            self.storyboards.worker.cancel = stop
            try:
                operation(stop)
                if stop.is_set():
                    raise InterruptedError()
            except InterruptedError:
                state.update(status="interrupted", message="Scene work stopped. Resume or start fresh.")
            except Exception as exc:
                if stop.is_set():
                    state.update(status="interrupted", message="Scene work stopped.")
                else:
                    state.update(status="error", message=str(exc)[:1200])
            finally:
                self.storyboards.worker.__dict__.pop("cancel", None)
                with self.lock:
                    self.jobs.pop(str(root), None)
                    try:
                        if stop.is_set() and getattr(stop, "discard", False):
                            if root.exists():
                                shutil.rmtree(root)
                        else:
                            self._save(root, state)
                    except OSError as exc:
                        stop.cleanup_error = str(exc)
                    finally:
                        stop.finished.set()
        threading.Thread(target=worker, daemon=True, name="tara-video-production").start()

    def discard(self, project_id, strict=False):
        root = root_for(project_id)
        with self.lock:
            stop = self.jobs.get(str(root))
            if stop:
                state = read_state(root) or {}
                state["discard"] = True
                write_state(root, state)
                # The worker owns its state; mark it through the shared event.
                stop.discard = True
                stop.set()
                return {"status": "cancelling", "scenes": []}
            if root.exists():
                shutil.rmtree(root, ignore_errors=not strict)
        return {"status": "empty", "scenes": []}

    def discard_and_wait(self, project_id):
        root = root_for(project_id)
        with self.lock:
            stop = self.jobs.get(str(root))
            self.discard(project_id, strict=True)
        if stop:
            if not stop.finished.wait(240):
                raise ValueError("Scene cleanup is still running. Try again when it finishes.")
            if getattr(stop, "cleanup_error", None):
                raise ValueError("Scene cleanup failed: " + stop.cleanup_error)

    def _references(self, project, shot, root, scene, stop):
        manifest = resolve_character_references(project.get("manifest") or {}, self.media)
        visible = ({str(n).casefold() for n in shot.get("characters", []) if isinstance(n, str)}
                   if "characters" in shot else None)
        anchors = manifest.get("character_reference_ids") or {}
        all_ids = {str(v) for ids in anchors.values() for v in ids}
        visible_ids = {str(v) for name, ids in anchors.items() if visible is None or str(name).casefold() in visible for v in ids}
        paths = [Path(p) for p in manifest.get("reference_image_paths") or []
                 if Path(p).is_file() and (Path(p).stem not in all_ids or Path(p).stem in visible_ids)]
        for ident in manifest.get("brief_reference_image_ids") or []:
            if str(ident) in all_ids:
                continue
            located = self.media.locate(str(ident))
            if located and located[1].startswith("image/") and Path(located[0]) not in paths:
                paths.append(Path(located[0]))
        names = {str(v): name for name, ids in anchors.items() for v in ids}
        labels = [names.get(p.stem, p.name) for p in paths]
        # Uploaded review references are analyzed and used as conditioning images.
        for ref in (scene.get("references") or []) + (scene.get("continuity_references") or []):
            if ref.get("stage") != "image":
                continue
            path = root / "inputs" / ref["id"] / ("source" + ref["suffix"])
            if not path.is_file():
                raise ValueError("A temporary review reference is missing.")
            if ref["kind"] == "image":
                frames = [path]
            elif ref["kind"] == "video":
                frames = sample_frames(path, path.parent / "frames", stop, 4)
            else:
                continue
            paths.extend(frames)
            labels.extend([ref["name"]] * len(frames))
        return paths, labels

    def _reference_notes(self, root, scene, stop, manifest):
        notes = []
        for ref in scene.get("references") or []:
            if stop.is_set():
                raise InterruptedError()
            path = root / "inputs" / ref["id"] / ("source" + ref["suffix"])
            if not path.is_file():
                raise ValueError("A temporary review reference is missing.")
            if ref["kind"] == "audio":
                from tara.voice import Voice
                import tempfile
                with tempfile.TemporaryDirectory(prefix="tara-review-audio-") as tmp:
                    wav = Path(tmp) / "reference.wav"
                    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                            "-of", "default=nw=1:nk=1", str(path)], capture_output=True,
                                           text=True, check=True, timeout=30)
                    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", path, "-t", "30", "-vn", "-ac", "1", "-ar", "16000", wav], stop)
                    from tara.languages import LANGUAGES
                    languages = manifest.get("video_languages") or []
                    code = str(languages[0].get("code", "")).lower() if languages else "en"
                    locale = (LANGUAGES.get(code) or {}).get("locale", "en-US")
                    try:
                        transcript = Voice("", 0).transcribe(wav, locale)
                    except Exception:
                        transcript = ""
                    notes.append("Audio reference duration: " + probe.stdout.strip() + " seconds. " +
                                 ("Transcript of first 30 seconds: " + transcript[:2500] if transcript else
                                  "No recognizable speech; use the accompanying description for sound direction."))
            else:
                frames = [path] if ref["kind"] == "image" else sample_frames(path, path.parent / "frames", stop, 4)
                payload = {"model": self.storyboards.settings.model, "stream": False, "think": False,
                           "format": "json", "options": {"temperature": 0},
                           "messages": [{"role": "user", "content": "Describe the visible reference design, "
                           "composition, colors and, for ordered video frames, motion. Return JSON with a concise "
                           "description. Do not invent unseen details.", "images": [encoded_image(p, 512) for p in frames]}]}
                # The image is also supplied directly as a conditioning guide. A
                # missing caption must not prevent using that visual reference.
                try:
                    data = json.loads(self.storyboards.vision_chat(payload, timeout=180)["message"]["content"])
                    description = str(data.get("description") or "").strip()
                except (ValueError, KeyError, TypeError, OSError, RuntimeError):
                    description = ""
                notes.append(ref["name"] + ": " + (description[:2500] if description else
                             "Use the attached visual reference for visible design and composition."))
        return "\n".join(notes)

    def _world_anchors(self, project, root, shot, paths, labels, props, stop):
        """Generate reusable design references for recurring cast, settings and props.

        Hybrid/Z mode: the location anchor is the ONE master reference,
        generated by Z-Image-Turbo and cached per location/style/mode
        (the cache key carries all three, so it regenerates only when
        location, style or mode changes). Character and prop anchors
        stay canonical Klein designs: saved-character identity is
        authoritative and Z-Image has no multi-reference conditioning.
        """
        from tara.image_model import (normalize_image_mode,
                                      render_local_image,
                                      render_master_reference)
        image_mode = normalize_image_mode(
            (project.get("manifest") or {}).get("image_mode"))
        from tara.video_slot import try_acquire_video_slot
        from PIL import Image
        manifest = project["manifest"]
        plan = manifest.get("story_plan") or {}
        characters = {str(c.get("name", "")).casefold(): c for c in plan.get("characters", []) if c.get("name")}
        characters.update({str(c.get("name", "")).casefold(): c for c in manifest.get("character_profiles", []) if c.get("name")})
        for character in shot.get("design_characters", []):
            characters.setdefault(character["name"].casefold(), character)
        designs = []
        visible = (shot.get("characters", []) if "characters" in shot else
                   [c["name"] for c in characters.values()
                    if re.search(r"\b" + re.escape(c["name"]) + r"\b", str(shot.get("action") or ""), re.I)])
        for name in visible:
            character = characters.get(str(name).casefold())
            if character:
                designs.append(("character", character["name"], character.get("visual_identity") or character.get("description") or ""))
        environment = shot.get("environment") or shot.get("location")
        if environment:
            designs.append(("location", shot.get("location") or shot.get("scene_id") or shot.get("scene_title") or "Setting", environment))
        designs.extend(("prop", p["name"], p.get("description", "")) for p in props if p.get("name"))
        folder = root / "anchors"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        style = style_direction(manifest.get("visual_style"))
        for kind, name, description in designs:
            check_stop(stop)
            label = name if kind == "character" else ("Location: " if kind == "location" else "Object: ") + name
            if label.casefold() in {str(s).casefold() for s in labels}:
                continue
            if kind == "location":
                description = location_design_description(
                    description, [c["name"] for c in characters.values()])
            # v2: location anchors are empty-place designs; v3: prop
            # anchors show the object alone with no hand holding it. The
            # version in the key stops reuse of older defective anchors.
            version = "v3" if kind == "prop" else "v2"
            master = image_mode if kind == "location" else ""
            key = hashlib.sha256((style + "\0" + version + "\0" + kind + "\0" + str(name).casefold()
                                  + "\0" + str(description) + "\0" + master).encode()).hexdigest()
            target = folder / (key + ".png")
            try:
                with Image.open(target) as image:
                    image.verify()
            except (OSError, ValueError):
                target.unlink(missing_ok=True)
                partial = folder / (key + ".partial.png")
                partial.unlink(missing_ok=True)
                direction = {"character": "One full body character design, clear face and outfit, centered on a plain neutral background.",
                             "location": ("An empty, unoccupied wide view of the location only, consistent "
                                          "architecture, furniture and layout. Absolutely no people, children, "
                                          "animals, characters, faces or figures anywhere, and no held or "
                                          "carried objects: furnishings and fixed features only."),
                             "prop": ("Exactly one isolated object alone, resting on a plain neutral "
                                      "surface, clearly visible, showing its shape, colour and materials. "
                                      "Absolutely no hands, fingers, arms, people, faces or figures, and "
                                      "no second copy of the object.")}[kind]
                prompt = f"{style}\n{direction} Design: {name}. {description}. No lettering, borders or panels."
                slot = try_acquire_video_slot()
                if slot is None:
                    raise ValueError("The local GPU is busy. Resume when it is available.")
                try:
                    with slot:
                        started = time.time()
                        if kind == "location":
                            model_name, result = render_master_reference(
                                prompt, partial, 1024, 576, stop,
                                lambda *a: None, mode=image_mode)
                        else:
                            model_name, result = "flux2-klein-4b", render_local_image(
                                prompt, [], partial, 576, 1024, stop,
                                lambda *a: None)
                        anchor_timing = {"model": model_name,
                                         "seconds": round(time.time() - started, 1),
                                         "mode": image_mode}
                        (folder / (key + ".json")).write_text(
                            json.dumps(anchor_timing), encoding="utf-8")
                    check_stop(stop)
                    if result.returncode or not partial.is_file():
                        raise RuntimeError(f"Could not create the {kind} reference for {name}.")
                    with Image.open(partial) as image:
                        image.verify()
                    partial.replace(target)
                finally:
                    partial.unlink(missing_ok=True)
            paths.append(target)
            labels.append(label)

    def _prepare(self, project, root, state, stop):
        from tara.production_timing import prepare_timing
        state["pipeline_requirements"] = pipeline_requirements(project, state)
        stick = is_stick_figure(project.get("manifest") or {})
        narrated = is_still_narration(project.get("manifest") or {}) or stick
        if not state.get("timing_ready"):
            # Stage semantics reflect the real work, in order:
            # narration script (check) -> voice (synthesize lines, the
            # long part, reported per line) -> timing (measure the
            # synthesized lines and allocate scene frames, fast).
            # Narration-only styles never show character-voice wording.
            if narrated:
                self._stage(root, state, "narration_script",
                            "Narration script ready.")
            self._stage(root, state, "voice",
                        "Preparing narration voice…"
                        if narrated else "Preparing character voices…",
                        progress=0.0)
            prepared, timeline, measured = prepare_timing(
                project, root, self.service.settings, stop,
                progress=lambda message, stage="voice", fraction=None:
                    self._stage(root, state, stage, message,
                                progress=fraction))
            check_stop(stop)
            if measured:
                project = self.service.video_projects.save_production_timing(
                    project, prepared["target_duration"], prepared["manifest"], prepared["prompt"])
            state.update(fingerprint=fingerprint(project), scenes=timeline, timing_ready=True,
                         duration=project["target_duration"])
            self._stage(root, state, "timing",
                        f"Scene timing ready · {float(project['target_duration']):.1f}s measured."
                        if measured else
                        "Scene timing ready (no speech to measure).",
                        progress=1.0)
            # Production-contract preflight on the measured timeline:
            # frames/time estimate, draft size and fit warnings are
            # recorded before any scene rendering starts.
            from tara.production_contract import preflight
            width, height = video_dimensions(project)
            _plan = (project.get("manifest") or {}).get("story_plan") or {}
            state["preflight"] = preflight(
                timeline, width, height, fps=int(project["frame_rate"]),
                planned_duration=float(_plan.get("duration_seconds") or 0)
                or None)
            self._save(root, state)
        else:
            project = self._project(project["id"])
        if stick:
            # No reference sheets or scene images: draw doodle clips
            # directly from the plan + measured narration.
            state.update(designs=[], designs_ready=True)
            state["pipeline_requirements"] = pipeline_requirements(project, state)
            self._stick_clips(project, root, state,
                              list(range(len(state["scenes"]))), stop)
            return
        self._designs(project, root, state, stop)

    def _designs(self, project, root, state, stop):
        """Create review sheets and retain a single canonical image per design."""
        record_pipeline_stage(state, "references",
                              "Preparing character, location and prop references…")
        from PIL import Image
        folder = root / "designs"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        designs, staging_cache = {}, {}
        prop_registry = PropDesignRegistry()
        for i, scene in enumerate(state["scenes"]):
            check_stop(stop)
            shot = scene["shot"]
            state["message"] = f"Planning reference designs for scene {i+1}/{len(state['scenes'])}…"
            self._save(root, state)
            paths, labels = self._references(project, shot, root, scene, stop)
            if not scene.get("staging"):
                key = json.dumps(shot, sort_keys=True, ensure_ascii=False)
                if key not in staging_cache:
                    staging_cache[key] = plan_staging(self.storyboards, project, scene, paths, labels, stop)
                scene["staging"] = staging_cache[key]
            initial = len(paths)
            staging = scene["staging"]
            from tara.scene_world import world_spec
            world = world_spec(shot, project["manifest"])
            scene["world"] = world
            inferred = staging.get("characters") or []
            location = staging.get("location") or {}
            design_shot = {**shot, "design_characters": inferred}
            if world["room"]:
                # A shared location reference keeps furniture and geometry
                # stable. It is designed from the place alone, never from
                # the shot's action prose: action text naming the cast
                # makes the renderer draw a generic substitute person in
                # the room instead of the empty place.
                from tara.scene_design import PLACES, place_design_direction
                spec = PLACES.get(world.get("place") or "")
                design_shot["location"] = f"{world['room']} · {world['scene_id'] or 'setting'}"
                design_shot["environment"] = (
                    place_design_direction(spec, weather=False) if spec else
                    f"A {world['room']} with functional furnishings: "
                    f"{world['furnishings']}. Preserve relative scale and layout.")
            if "characters" not in shot:
                design_shot["characters"] = [c["name"] for c in inferred]
                design_shot["characters"] += [c["name"] for c in project["manifest"].get("character_profiles", [])
                    if re.search(r"\b"+re.escape(c["name"])+r"\b", str(shot.get("action") or ""), re.I)]
            if not shot.get("environment") and location.get("description"):
                design_shot["environment"] = location["description"]
                design_shot["location"] = location.get("name") or shot.get("scene_title") or "Setting"
            self._world_anchors(project, root, design_shot, paths, labels, [], stop)
            self._world_anchors(project, root, design_shot, paths, labels,
                                clean_staging_props(staging.get("props") or []), stop)
            names = {str(n).casefold() for n in shot.get("characters", [])}
            names.update(str(c["name"]).casefold() for c in
                         list((project["manifest"].get("story_plan") or {}).get("characters", [])) +
                         list(project["manifest"].get("character_profiles", [])) + inferred
                         if re.search(r"\b"+re.escape(c["name"])+r"\b", str(shot.get("action") or ""), re.I))
            ids = []
            for n, (path, label) in enumerate(zip(paths, labels)):
                if n < initial and label.casefold() not in names:
                    continue
                kind = "location" if label.startswith("Location: ") else "prop" if label.startswith("Object: ") else "character"
                ident = hashlib.sha256(label.casefold().encode()).hexdigest()[:24]
                if kind == "prop":
                    # One canonical sheet per recurring object across
                    # scenes, however each scene named it.
                    canonical, replaced, is_new = prop_registry.register(
                        ident, label.split(": ", 1)[-1])
                    if replaced:
                        designs.pop(replaced, None)
                    if canonical not in ids:
                        ids.append(canonical)
                    if not is_new:
                        continue
                    ident = canonical
                else:
                    ids.append(ident)
                if ident in designs:
                    continue
                target = folder / (ident + ".png")
                if not target.is_file():
                    with Image.open(path) as im:
                        im.convert("RGB").save(target)
                designs[ident] = {"id": ident, "name": label.split(": ", 1)[-1], "kind": kind,
                                  "label": label, "status": "ready"}
                state["message"] = f"Rendering {kind} reference sheet: {designs[ident]['name']}…"
                self._save(root, state)
                self._render_design_sheet(project, root, designs[ident], stop)
                state["designs"] = list(designs.values())
                self._save(root, state)
            scene["design_ids"] = ids
        for scene in state["scenes"]:
            resolved = []
            for ident in scene.get("design_ids", []):
                canonical = prop_registry.resolve(ident)
                if canonical in designs and canonical not in resolved:
                    resolved.append(canonical)
            scene["design_ids"] = resolved
        state["pipeline_requirements"] = pipeline_requirements(
            project, {**state, "designs": list(designs.values()), "designs_ready": True})
        state.update(designs=list(designs.values()), designs_ready=True, status="reference_review" if designs else "image_review",
                     message="Review character, location and object reference sheets." if designs else "Preparing scene images.")
        if not designs:
            self._images(project, root, state, list(range(len(state["scenes"]))), stop)

    def _render_design_sheet(self, project, root, design, stop):
        from tara.image_model import render_local_image
        from tara.video_slot import try_acquire_video_slot
        target = root / "designs" / (design["id"] + ".png")
        sheet = target.with_suffix(".sheet.png")
        if sheet.is_file():
            return
        exclusion = {"prop": " Show the object alone in every view: absolutely no hands, "
                             "fingers, arms, people or figures, and exactly one copy per view.",
                     "location": " The place is empty and unoccupied in every view: absolutely "
                                 "no people, animals, characters or figures.",
                     "character": ""}.get(design["kind"], "")
        prompt = (style_direction(project["manifest"].get("visual_style")) +
                  "\nCreate a clean reference sheet of the exact same " + design["kind"] +
                  " shown in the reference. Show consistent front, side and three quarter views, "
                  "with matching shapes, colors, materials and proportions. Neutral background, "
                  "clear separation between views, no text or labels." + exclusion +
                  " " + design.get("note", ""))
        slot = try_acquire_video_slot()
        if slot is None:
            raise ValueError("The local GPU is busy. Resume when it is available.")
        import base64
        partial = sheet.with_name(sheet.stem + ".partial.png")
        try:
            with slot:
                result = render_local_image(prompt, [base64.b64encode(target.read_bytes()).decode()],
                                            partial, 1024, 576, stop, lambda *a: None)
            check_stop(stop)
            if result.returncode or not partial.is_file():
                raise RuntimeError("Could not render the reference sheet.")
            partial.replace(sheet)
        finally:
            partial.unlink(missing_ok=True)

    def _images(self, project, root, state, indices, stop, retry=2):
        record_pipeline_stage(state, "images", "Generating scene images…")
        from tara.image_model import normalize_image_mode, render_scene_image
        image_mode = normalize_image_mode(
            (project.get("manifest") or {}).get("image_mode"))
        from tara.world_visuals import conditioned_references, world_direction
        from tara.scene_world import world_constraints, continuity_direction, WORLD_CHECKS
        from tara.scene_speech import visual_only_prompt
        from tara.still_narration import still_review_criteria
        if image_mode == "z" and (project.get("manifest") or {}).get("character_profiles"):
            # Z-Image only is text-to-image in mflux: it cannot condition
            # on the selected character reference and verified scenes
            # substituted different adult characters. Fail directly
            # instead of generating the wrong character.
            raise ValueError(
                "Z-Image-Turbo only cannot preserve a saved character: "
                "choose Hybrid (Z-Image master + Klein scenes) or Klein "
                "only so the selected character reference conditions "
                "every scene.")
        width, height = video_dimensions(project)
        # FLUX works best at a full scene resolution, independent of preview size.
        iw, ih = (576, 1024) if height > width else (1024, 576)
        for i in indices:
            if stop.is_set():
                raise InterruptedError()
            scene = state["scenes"][i]
            state["message"] = f"Creating scene image {i+1}/{len(state['scenes'])}"
            self._save(root, state)
            shot = scene["shot"]
            scene["reference_notes"] = self._reference_notes(root, {
                "references": [r for r in scene.get("references", []) + scene.get("continuity_references", [])
                               if r.get("stage") == "image"]}, stop, project["manifest"])
            paths, labels = self._references(project, shot, root, scene, stop)
            designs = {d["id"]: d for d in state.get("designs", [])}
            # Canonical design anchors in identity priority order:
            # character first, then the empty location sheet (exact
            # architecture/layout anchor), then canonical props.
            # Location sheets are empty-place designs, so they anchor
            # buildings without duplicating the cast.
            _priority = {"character": 0, "location": 1, "prop": 2}
            guides = sorted(
                [(root / "designs" / (ident + ".png"), designs[ident]["label"])
                 for ident in scene.get("design_ids", [])
                 if ident in designs
                 and designs[ident].get("kind") in _priority],
                key=lambda item: _priority[
                    next(d.get("kind") for d in designs.values()
                         if d["label"] == item[1])])
            if guides:
                existing = {label.casefold() for _, label in guides}
                extras = [(p, label) for p, label in zip(paths, labels) if label.casefold() not in existing]
                paths, labels = zip(*(guides + extras))
                paths, labels = list(paths), list(labels)
            # The previous scene image is used for review comparison
            # only, never as a generation reference: image models
            # tend to draw the character from that reference AND the
            # character from the design sheet, producing duplicates.
            instruction = "\n".join(str(shot.get(k) or "") for k in
                                    ("scene_title", "location", "environment", "action", "staging", "camera", "lighting", "props", "characters"))
            plan = project["manifest"].get("story_plan") or {}
            visible = {str(n).casefold() for n in shot.get("characters", []) if isinstance(n, str)}
            # Saved gallery profiles outrank planner identity prose.
            profile_identities = {
                str(c.get("name", "")).casefold():
                str(c.get("name")) + ": " + str(c.get("description") or c.get("visual_identity") or "")
                for c in project["manifest"].get("character_profiles", []) if c.get("name")}
            identities = [profile_identities.get(str(c.get("name", "")).casefold(),
                          str(c.get("name")) + ": " + str(c.get("visual_identity") or ""))
                          for c in plan.get("characters", []) if str(c.get("name", "")).casefold() in visible]
            if "characters" not in shot:
                identities = list(profile_identities.values()) or identities
            environments = [str(e.get("description") or "") for e in plan.get("environments", [])
                            if e.get("scene_id") == shot.get("scene_id")]
            instruction += "\nCharacter designs: " + "; ".join(identities) + "\nSetting: " + "; ".join(environments)
            if not scene.get("staging"):
                scene["staging"] = plan_staging(self.storyboards, project, scene, paths, labels, stop)
                self._save(root, state)
            canonical = "; ".join(
                d["kind"] + " " + str(d.get("name") or d["label"]) + ": " + str(d.get("description") or d.get("note") or "")
                for d in state.get("designs", []))
            from tara.visual_quality import weather_state_direction
            prompt = (style_direction(project["manifest"].get("visual_style")) +
                      "\nCreate one complete full frame scene, with coherent perspective, contact shadows, "
                      "physically grounded subjects and props. Show the opening pose for this shot. Objects enter "
                      "only from a plausible location or frame edge; do not add objects prematurely. "
                      "No panels, cutouts, text or watermarks.\n" + instruction +
                      "\nOpening composition: " + scene["staging"]["start"] + "\n" + world_direction(instruction) +
                      "\n" + world_constraints(shot, project["manifest"]) +
                      "\n" + continuity_direction(state["scenes"], i) +
                      "\nPlanned relative positions (x center, y bottom, h height): " +
                      json.dumps(scene["staging"].get("placements") or {}, ensure_ascii=False)[:2000] +
                      "\nApproved design changes: " + "; ".join(
                          d["label"] + ": " + d["note"] for d in state.get("designs", [])
                          if d["id"] in scene.get("design_ids", []) and d.get("note")) +
                      f"\nPart {scene['part']+1} of {scene['parts']}. " +
                      scene.get("image_note", "") + "\n" + scene.get("continuity_note", "") + "\n" + scene.get("image_correction", "") +
                      "\nCanonical designs (exact appearance in every scene; a named prop keeps "
                      "its exact colour, material and pattern from its design in every shot, never a "
                      "substitute colour or pattern): " + canonical +
                      "\n" + weather_state_direction(shot) +
                      "\nDo not add unrequested toys, objects, plants or figures beyond the staging." +
                      "\nReference observations: " + scene["reference_notes"] +
                      "\nReference designs: " + ", ".join(labels[:4]))
            if is_still_narration(project["manifest"]):
                from tara.still_narration import still_image_direction
                prompt += "\n" + still_image_direction(
                    project["manifest"].get("visual_style"))
            prompt = visual_only_prompt(prompt, project["manifest"])
            cast_names = [str(n) for n in shot.get("characters", [])
                          if isinstance(n, str)]
            prompt += ("\nFINAL COUNT RULE: exactly "
                       + (str(len(cast_names)) + " character(s) in the "
                          "whole image: " + ", ".join(cast_names)
                          if cast_names else "the named cast")
                       + ". No extra, duplicated, background or "
                       "window-reflection people. Each named prop "
                       "appears exactly once in the whole image. "
                       "Clean frame, plain surfaces, no added "
                       "lettering; clothing graphics only as in the "
                       "saved character design.")
            prompt += ("\nLOCATION CONTINUITY RULE: the Location "
                       "reference is the exact place to reproduce: same "
                       "building count, same positions left/right, same "
                       "wall and roof colours, roof shape, door/window "
                       "count and positions, relative sizes, path, "
                       "fence and trees in the same places in every "
                       "scene. Do not redesign, recolour, swap, add or "
                       "remove buildings. The location reference is "
                       "empty only as a design sheet; place the named "
                       "cast and props into that same place.")
            target = root / f"scene-{i}.png"
            with conditioned_references(paths, labels) as guides:
                encoded = [base64.b64encode(p.read_bytes()).decode() for p in guides]
                from tara.video_slot import try_acquire_video_slot
                slot = try_acquire_video_slot()
                if slot is None:
                    raise ValueError("The local GPU is busy. Resume when it is available.")
                with slot:
                    started = time.time()
                    model_name, result = render_scene_image(
                        image_mode, prompt, encoded, target, iw, ih,
                        stop, lambda *a: None)
                    scene["image_model"] = model_name
                    scene["image_mode"] = image_mode
                    scene["image_seconds"] = round(time.time() - started, 1)
                if stop.is_set():
                    raise InterruptedError()
                if result.returncode or not target.is_file():
                    raise RuntimeError("Image model could not create the scene image: " + str(result.stderr or "")[-500:])
            scene["image_status"] = "ready"
            scene["image_asset"] = asset_stamp(target)
            state["message"] = f"Checking scene image {i+1}/{len(state['scenes'])}…"
            self._save(root, state)
            try:
                from tara.visual_quality import reference_copy_reason
                copy_reason = reference_copy_reason(target, paths[:4])
                if copy_reason:
                    raise _ReferenceCopy(copy_reason)
                previous = root / f"scene-{i-1}.png" if i else None
                review_refs = ([previous] if previous and previous.is_file() else []) + paths[:4]
                passed, reason = visual_review(self.storyboards, [target, *review_refs],
                    "First image is the proposed scene; remaining images are design references. Check the "
                    "whole scene for the requested style, identity, location, props, physical interaction, "
                    "and absence of added text. Reject subtitles, captions, lyrics, labels, signs or watermarks; "
                    "allow only explicitly specified graphics that belong to clothing. "
                    "Reject duplicated props or characters. Reject a reference-copy: the scene must not repeat a reference image pose, composition or plain/black background, and must visibly show the named setting, action and props in a complete environment; a character alone on a plain background is a failure even if identity matches. Reject unrequested background figures, implausible relative sizes, "
                    + (still_review_criteria() + " "
                       if is_still_narration(project["manifest"]) else "") +
                    "furniture unsuitable for the room, changes to fixed layout and ungrounded objects. "
                    + _reject_criteria(shot, project["manifest"],
                        {**(scene.get("staging") or {}),
                         "props": list((scene.get("staging") or {}).get("props") or []) +
                         [{"name": str(d.get("name") or d["label"])}
                          for d in state.get("designs", []) if d.get("kind") == "prop"]}) +
                    " " + weather_state_direction(shot) +
                    "The previous shot is included when available; compare persistent layout, scale and "
                    "prop state, allowing intentional cuts. " + continuity_direction(state["scenes"], i) +
                    " Compare the scene with the intended world: " + world_constraints(shot, project["manifest"]) +
                    " A still need not show motion. " + style_direction(project["manifest"].get("visual_style")) +
                    " Shot: " + instruction, (*CHECKS, *WORLD_CHECKS))
                if passed and identities:
                    character_refs = [p for p, label in zip(paths, labels)
                                      if label.casefold() in visible]
                    id_passed, id_reason = identity_review(
                        self.storyboards, target, character_refs, identities)
                    if not id_passed:
                        passed = False
                        reason = "Character identity check failed: " + id_reason
                if passed:
                    # Focused second pass on an enlarged character crop:
                    # whole-frame review has passed floating umbrellas,
                    # a third arm and merged fingers while claiming the
                    # opposite. Count limbs and grip contact up close.
                    crop_passed, crop_reason = hand_crop_review(
                        self.storyboards, target, instruction)
                    if not crop_passed:
                        passed = False
                        reason = ("Hand/prop close-up check failed: "
                                  + crop_reason)
                scene["image_review"] = ("Passed: " if passed else "Review suggested: ") + reason
                review_unavailable = False
            except InterruptedError:
                raise
            except _ReferenceCopy as exc:
                passed, reason = False, str(exc)
                scene["image_review"] = "Review suggested: " + reason
                review_unavailable = False
            except Exception as exc:
                # Not a pass: the human image-approval gate decides.
                # Re-rendering cannot fix a down reviewer, so no retry.
                passed, reason = review_exception_result(exc)
                scene["image_review"] = reason
                review_unavailable = True
            if not passed and retry and not review_unavailable:
                scene["image_correction"] = "Correct these visible issues: " + reason
                self._images(project, root, state, [i], stop, retry=retry - 1)
                state["status"] = "working"
            elif not passed and not review_unavailable:
                # Retries exhausted: fail directly with the defect named.
                # A defective image is never sent to approval as usable.
                scene["image_status"] = "failed"
                scene["image_review"] = "Failed review: " + reason
                self._save(root, state)
                raise RuntimeError(
                    f"Scene {i + 1} image failed visual review after "
                    f"retries and was not approved: {reason}")
            elif is_still_narration(project["manifest"]):
                # Pixel text gate on the still itself: lettering costs
                # one scene retry, never the whole video at export.
                from tara.video_text_check import (inspect_video_text,
                                                   requested_apparel_text)
                import tempfile as _tempfile
                with _tempfile.TemporaryDirectory(prefix="still-text-", dir=root) as _tmp:
                    probe = Path(_tmp) / "probe.mp4"
                    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-loop", "1",
                         "-framerate", "24", "-i", target, "-t", "1",
                         "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                         "-pix_fmt", "yuv420p", "-an", probe], stop)
                    text_check = inspect_video_text(
                        probe, lambda: check_stop(stop),
                        requested_apparel_text(project["manifest"]))
                scene["still_text_check"] = text_check
                if text_check.get("status") == "text_detected" and retry:
                    scene["image_correction"] = (
                        "Remove every letter, caption, speech bubble, panel "
                        "border and sign; plain surfaces only, clothing "
                        "graphics exactly as in the character design.")
                    scene["revision"] = scene.get("revision", 0) + 1
                    self._images(project, root, state, [i], stop, retry=retry - 1)
                    state["status"] = "working"
                elif text_check.get("status") != "clear":
                    raise RuntimeError(
                        f"Visible-text check failed for scene {i + 1} still: "
                        f"{text_check.get('reason') or text_check.get('status')}. "
                        "The scene was not approved.")
            self._save(root, state)
        state.update(status="image_review",
                     message="Review the scene images before zoom animation."
                     if is_still_narration(project["manifest"])
                     else "Review the scene images before animation.")

    def _videos(self, project, root, state, indices, stop, retry=2):
        # LTX guard: deterministic styles never enter the model route.
        from tara.production_contract import guard_model_route
        guard_model_route(project.get("manifest") or {}, "ltx")
        if is_still_narration(project.get("manifest") or {}):
            raise ValueError(
                "Still-image narration styles use zoom animation, "
                "not the LTX video model.")
        record_pipeline_stage(state, "model", "Load video model…")
        from tara.scene_speech import scene_speech
        from tara.character_video import _A2V_WITH_AUDIO_CONTEXT
        from tara.scene_speech import visual_only_prompt
        from tara.scene_world import world_constraints, continuity_direction, WORLD_CHECKS
        from tara.video_slot import try_acquire_video_slot
        from tara.ltx_speed import render_environment
        import tempfile
        model = selected_video_model(self.service.settings.data)
        if model["id"] != "ltx25_mlx_q8" or not model["generation_enabled"]:
            raise ValueError("Select the installed LTX 2.5 MLX video model for scene production.")
        speech = project
        manifest = project["manifest"]
        if manifest.get("input_mode") == "video_prompt" or manifest.get("story_plan_text_edited") or manifest.get("production_timing"):
            speech = {**project, "manifest": speech_manifest(project)}
        width, height = video_dimensions(project)
        fps = int(project["frame_rate"])
        from tara.soundscape import planned_cues
        sounds = planned_cues(speech["manifest"], float(project["target_duration"])) if manifest.get("ambience_requested") else []
        for i in indices:
            if stop.is_set():
                raise InterruptedError()
            scene = state["scenes"][i]
            if scene.get("image_status") != "approved":
                raise ValueError("Approve the scene image before animating it.")
            self._stage(root, state, "animations",
                        f"Animate scenes · Animation stage {i+1} of {len(state['scenes'])}")
            start, end = scene["start"]/fps, scene["end"]/fps
            duration = end-start
            shot = scene["shot"]
            local_manifest = dict(speech["manifest"])
            plan = dict(local_manifest.get("story_plan") or {})
            for key in ("dialogues", "narration"):
                plan[key] = [{**c, "time_seconds": float(c["time_seconds"])-start}
                             for c in plan.get(key, []) if start <= float(c["time_seconds"]) < end]
            local_manifest["story_plan"] = plan
            scene["video_reference_notes"] = self._reference_notes(root, {
                "references": [r for r in scene.get("references", []) if r.get("stage") == "video"]}, stop, manifest)
            motion = "\n".join(str(shot.get(k) or "") for k in
                               ("action", "staging", "camera", "lighting", "location", "props"))
            motion += "\nPlanned motion: " + str((scene.get("staging") or {}).get("motion") or "")
            prompt = (style_direction(manifest.get("visual_style")) +
                      "\nAnimate the approved full scene image from its opening pose. Preserve its design, "
                      "identity, environment, scale and lighting. Show the requested action progressing with "
                      "physically plausible contact, object paths and occlusion. Never make props appear or vanish. "
                      "Use camera movement to reveal offscreen objects naturally. No panels or watermarks.\n"
                        + motion + "\n" + world_constraints(shot, manifest) +
                      "\nClean cinematic frame, edge to edge, plain surfaces only; "
                      "clothing graphics exactly as in the approved image, nothing added." +
                      "\n" + continuity_direction(state["scenes"], i) +
                      f"\nPart {scene['part']+1} of {scene['parts']}; progress without restarting.\n"
                      + scene.get("video_note", "") + "\n" + scene.get("video_correction", "") + "\n"
                      + scene["video_reference_notes"])
            prompt = visual_only_prompt(prompt, local_manifest)
            if local_manifest.get("lip_synced_requested") and plan.get("dialogues"):
                cues = sorted((c for c in plan["dialogues"] if isinstance(c, dict) and c.get("text")),
                              key=lambda c: float(c.get("time_seconds", 0)))
                if cues:
                    # Timing and speaker only. Putting the exact spoken
                    # words in the visual prompt is what invites the
                    # model to draw them as garbled burned-in lyrics;
                    # the words already reach it through the audio guide.
                    prompt += ("\nLIP-SYNC PERFORMANCE: Keep the named speaking character's face visible, "
                               "unobstructed and large enough to read. Use a medium or close view during the "
                               "line; hold the shot instead of cutting away. Match clear mouth opening and "
                               "closing to the supplied audio syllables, with expressive singing shapes when "
                               "the delivery is sung. A voice over a static or closed mouth is incorrect. "
                               "Speaking turns (timing reference for mouth movement only):\n" + "\n".join(
                                   f"{float(c.get('time_seconds', 0)):.2f}s, "
                                   f"{str(c.get('speaker') or 'visible character')} speaks"
                                   for c in cues))
            prompt += ("\nFINAL FRAME RULE: clean cinematic frame edge to edge; "
                       "plain walls and surfaces, no added lettering of any kind.")
            target = root / f"clip-{i}.mp4"
            from tara.production_review import boundary, identity_score, mouth_score, frame_at, assess
            previous_frame, scene["boundary_review"] = boundary(self.storyboards, root, state["scenes"], i, fps, stop)
            scene["boundary_source"] = bool(previous_frame)
            opening_image = previous_frame or root / f"scene-{i}.png"
            with tempfile.TemporaryDirectory(prefix="speech-", dir=root) as tmp:
                tmp = Path(tmp)
                speech_root = root / "speech"
                if (speech_root / "mix.wav").is_file():
                    mixed, guide = tmp / "mix.wav", None
                    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(start), "-i",
                         speech_root / "mix.wav", "-t", str(duration), mixed], stop)
                    intervals = (manifest.get("production_timing") or {}).get("dialogue_intervals", [])
                    if (speech_root / "dialogue.wav").is_file() and any(a < end and b > start for a, b in intervals):
                        guide = tmp / "dialogue.wav"
                        run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(start), "-i",
                             speech_root / "dialogue.wav", "-t", str(duration), guide], stop)
                else:
                    guide, mixed = scene_speech(local_manifest, duration, tmp,
                                            lambda cmd: run(cmd, stop), self.service.settings)
                mixed = self.mix_reference_audio(root, state["scenes"], mixed, tmp / "review-mix.wav",
                                                 fps, scene["end"]-scene["start"], stop, only=i)
                raw = tmp / "raw.mp4"
                frames = video_frame_count(duration, fps)
                command = [model["runtime_path"], "a2v" if guide else "generate",
                           "--model", model["model_path"], "--distilled", "--low-ram",
                           "--height", str(height), "--width", str(width), "--frames", str(frames),
                           "--frame-rate", str(fps), "--output", str(raw),
                           "--image", str(opening_image), "0", "1.0", "replace",
                           "--prompt", prompt,
                           # Negative prompt only on the generate path,
                           # whose CLI accepts it with --distilled (as in
                           # tara.video). Distilled a2v rejects CFG-family
                           # flags; speaking scenes rely on the positive
                           # clean-frame prompt + early pixel text check.
                           *(["--negative-prompt", CLEAN_FRAME_NEGATIVE_PROMPT]
                             if not guide else []),
                           "--seed", str(4100+i*137+scene.get("revision", 0)*7919)]
                if guide:
                    padded = tmp / "context.wav"
                    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", guide, "-af", "apad",
                         "-t", str(frames/fps+.5), padded], stop)
                    command = [str(Path(model["runtime_path"]).with_name("python")), "-c",
                               _A2V_WITH_AUDIO_CONTEXT, *command[1:], "--audio", str(padded)]
                else:
                    command.append("--no-audio")
                slot = try_acquire_video_slot()
                if slot is None:
                    raise ValueError("The local GPU is busy. Resume when it is available.")
                with slot:
                    env = render_environment(command, DATA_DIR)
                    # Use the same local MLX environment as the main
                    # renderer. On GPU-memory failure only, retry this
                    # scene smaller; the finish filter below upscales
                    # back to the project size.
                    render_w, render_h, render_attempts = render_with_oom_ladder(
                        command, width, height,
                        lambda cmd: run(cmd, stop, {**os.environ, **env}))
                scene["render_size"] = {"width": render_w, "height": render_h,
                                        "attempts": render_attempts}
                scene.pop("degraded", None)
                scene["soundscape"] = {"status": "not_requested"}
                from tara.visual_quality import (camera_plan, finish_filter,
                                                 parse_mean_luma)
                speaking = bool(local_manifest.get("lip_synced_requested")
                                and plan.get("dialogues"))
                plan_camera = camera_plan(shot, speaking)
                scene["camera_plan"] = plan_camera
                probe = subprocess.run(
                    ["ffmpeg", "-nostdin", "-v", "info", "-i", str(raw),
                     "-vf", "fps=2,signalstats,metadata=print:key=lavfi.signalstats.YAVG",
                     "-an", "-f", "null", "-"],
                    capture_output=True, text=True, timeout=120)
                mean_luma = parse_mean_luma(probe.stderr)
                scene["mean_luma"] = mean_luma
                night = bool(re.search(r"\b(night|midnight|dusk|evening|moonlight)\b",
                                       motion, re.I))
                finish = finish_filter(plan_camera, width, height, duration,
                                       mean_luma, night)
                run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", raw, "-an", "-vf",
                     f"fps={fps},{finish}", "-frames:v", str(scene["end"]-scene["start"]),
                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                     "-movflags", "+faststart", target], stop)
                if mixed:
                    muxed = tmp / "review.mp4"
                    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", target, "-i", mixed,
                         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
                         "-t", str(duration), "-movflags", "+faststart", muxed], stop)
                    shutil.copyfile(muxed, target)
                # Early pixel-text check, immediately after finish/mux
                # and before lip diagnostic, soundscape, speech review
                # and visual review: burned-in text costs one scene
                # retry, not the whole downstream pipeline.
                from tara.video_text_check import (early_text_action,
                                                   inspect_video_text,
                                                   requested_apparel_text)
                text_check = inspect_video_text(
                    target, lambda: check_stop(stop),
                    requested_apparel_text(manifest))
                scene["text_check"] = text_check
                action = early_text_action(text_check, retry)
                if action == "retry":
                    scene["video_correction"] = CLEAN_FRAME_CORRECTION
                    # Fresh seed: revision feeds the seed calculation.
                    scene["revision"] = scene.get("revision", 0) + 1
                    scene["video_status"] = "pending"
                    state["message"] = (
                        f"Visible text in scene {i+1}; regenerating "
                        "that scene with a clean frame…")
                    self._save(root, state)
                    self._videos(project, root, state, [i], stop,
                                 retry=retry - 1)
                    continue
                if action == "fail":
                    scene["video_status"] = "pending"
                    if text_check.get("status") == "text_detected":
                        detail = (f"Visible text detected in scene {i+1} "
                                  f"near {float(text_check.get('seconds') or 0):.1f}s "
                                  "after clean-frame retries; the scene "
                                  "was not approved.")
                    else:
                        detail = (f"Text check unavailable for scene {i+1}: "
                                  f"{text_check.get('reason') or 'checker unavailable'}. "
                                  "Restore the local text checker and "
                                  "regenerate the scene; it was not approved.")
                    scene["video_review"] = detail
                    self._save(root, state)
                    raise RuntimeError(detail)
                if guide:
                    from tara.lip_sync import diagnose_lip_sync
                    lip_video = tmp / "lip-check.mp4"
                    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", target, "-i", guide,
                         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
                         "-t", str(duration), lip_video], stop)
                    scene["lip_diagnostic"] = diagnose_lip_sync(lip_video, lambda: check_stop(stop))
            if manifest.get("ambience_requested"):
                from tara.soundscape import mix_soundscape
                from tara import stable_audio
                local_sounds = [{**c, "start_seconds": max(start, c["start_seconds"])-start,
                                 "end_seconds": min(end, c["end_seconds"])-start}
                                for c in sounds if c["end_seconds"] > start and c["start_seconds"] < end]
                sound_plan = {"soundscape": local_sounds, "shots": [{**shot, "start_seconds": 0,
                              "end_seconds": duration}]}
                sound_manifest = {**local_manifest, "story_plan": sound_plan, "source_brief": ""}
                choice = (self.service.settings.data.get("model_capabilities") or {}).get("ambient_audio", "")
                try:
                    scene["soundscape"] = mix_soundscape(target, sound_manifest, duration,
                        run_command=lambda cmd: run(cmd, stop, timeout=120), check_cancel=lambda: check_stop(stop),
                        use_stable_audio=choice == "stable_audio_3_small_sfx" and stable_audio.ready())
                except InterruptedError:
                    raise
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                    scene["soundscape"] = {"status": "unavailable", "reason": str(exc)[:250]}
                    degraded = scene.setdefault("degraded", [])
                    if "soundscape:unavailable" not in degraded:
                        degraded.append("soundscape:unavailable")
            from tara.video_speech_review import review_video_speech
            check_stop(stop)
            state["message"] = f"Checking speech and visual continuity for scene {i+1}/{len(state['scenes'])}…"
            self._save(root, state)
            has_speech = ((local_manifest.get("lip_synced_requested") and plan.get("dialogues")) or
                          (local_manifest.get("narration_requested") and plan.get("narration")))
            scene["audio_review"] = (review_video_speech(target, local_manifest, duration)
                                     if has_speech else {"status": "not_requested"})
            intervals = (manifest.get("production_timing") or {}).get("dialogue_intervals", [])
            if any(a < start < b or a < end < b for a, b in intervals):
                scene["audio_review"] = {"status": "crosses_scene_boundary"}
            check_stop(stop)
            from tara.generation_record import build_generation_record
            scene["generation_record"] = build_generation_record(
                model=model,
                seed=4100 + i * 137 + scene.get("revision", 0) * 7919,
                prompt=prompt, source="scene_production",
                params={"scene_index": i, "width": width, "height": height,
                        "render_width": scene.get("render_size", {}).get("width"),
                        "render_height": scene.get("render_size", {}).get("height"),
                        "fps": fps, "duration_seconds": duration,
                        "revision": scene.get("revision", 0)})
            scene["video_status"] = "ready"
            scene["video_asset"] = asset_stamp(target)
            # scene["text_check"] was set by the early check right
            # after finish/mux; a non-clear result never reaches here.
            try:
                with tempfile.TemporaryDirectory(prefix="review-", dir=root) as tmp:
                    samples = sample_frames(target, Path(tmp), stop)
                    scene["identity_score"] = identity_score(self.storyboards, root, scene, i, samples)
                    passed, reason = visual_review(self.storyboards, [root / f"scene-{i}.png", *samples],
                        "First image is the approved scene. Remaining images are ordered animation samples. "
                        "Check style, identity, continuity, intended action, physical motion and absence of "
                        "burned-in text, including subtitles, captions, lyrics, signs or labels. "
                        "Check "
                        "object paths and contact. Allow natural occlusion. Camera movement alone does not "
                        "prove action. " + style_direction(manifest.get("visual_style")) +
                        " Reject unexpected figures, size changes, furniture drift and abrupt weather or "
                        "lighting changes. Check expression against the intended performance. "
                        + _reject_criteria(shot, manifest, scene.get("staging"),
                                           bool(local_manifest.get("lip_synced_requested") and plan.get("dialogues"))) + " " +
                        world_constraints(shot, manifest) + " Shot: " + json.dumps(shot, ensure_ascii=False),
                        ("style", "identity", "continuity", "action", "physical_motion", "no_text", *WORLD_CHECKS))
                    from tara.world_visuals import expects_motion
                    if expects_motion(shot.get("action")) and not self.storyboards.check_scene_motion(target, i):
                        passed = False
                        reason = "Little frame change detected for the requested movement. " + reason
                    if scene.get("text_check", {}).get("status") == "text_detected":
                        passed = False
                        reason = ("Visible garbled text was detected in the clip; "
                                  "regenerate with a clean frame. " + reason)
                    identity = scene.get("identity_score") or {}
                    if identity.get("status") == "estimated" and (
                            not identity.get("compatible") or
                            min(identity.get("identity", 100), identity.get("physical_continuity", 100)) < 75):
                        passed = False
                        reason = "Identity or physical continuity needs attention: " + identity.get("reason", "") + ". " + reason
                    scene["video_review"] = ("Passed: " if passed else "Review suggested: ") + reason
                review_unavailable = False
            except InterruptedError:
                raise
            except Exception as exc:
                # Not a pass: the human animation-approval gate
                # decides. Re-rendering cannot fix a down reviewer.
                passed, reason = review_exception_result(exc)
                scene["video_review"] = reason
                review_unavailable = True
            if scene.get("text_check", {}).get("status") == "text_detected":
                # A pixel-level text detection is never waived by a
                # failed/unavailable vision review.
                passed = False
                reason = ("Visible garbled text was detected in the clip; "
                          "regenerate with a clean frame.")
                scene["video_review"] = "Review suggested: " + reason
            intervals = (manifest.get("production_timing") or {}).get("dialogue_intervals", [])
            scene["lip_review"] = mouth_score(self.storyboards, root, i, scene, intervals, fps, stop)
            lip = scene["lip_review"]
            if lip.get("status") == "visual_proxy" and not lip.get("compatible", True) and (
                    min(lip.get("mouth_motion", 100), lip.get("speaker_visibility", 100)) < 75):
                passed = False
                review_unavailable = False
                reason = "Check the visible speaker and mouth motion: " + lip.get("reason", "")
                scene["video_review"] = "Review suggested: " + reason
            if i and scene.get("boundary_review", {}).get("status") in {"reused", "separate_opening"}:
                try:
                    last = root / "boundaries" / f"end-{i-1}.png"
                    first = frame_at(target, 0, root / "boundaries" / f"start-{i}.png", stop)
                    score = assess(self.storyboards, [last, first],
                        "Compare the previous final frame and next first frame of a continuous scene. "
                        "Check identity, framing, lighting, object positions and physical motion continuity.",
                        ["identity", "physical_continuity", "framing"])
                    scene["boundary_review"]["output_score"] = score
                except InterruptedError:
                    raise
                except Exception as exc:
                    scene["boundary_review"]["output_note"] = str(exc)[:250]
            if not passed and retry and not review_unavailable:
                scene["video_correction"] = "Correct these visible issues: " + reason
                # A correction retry must use a fresh seed; re-rendering
                # the same seed reproduces the same defects.
                scene["revision"] = scene.get("revision", 0) + 1
                self._videos(project, root, state, [i], stop, retry=retry - 1)
                state["status"] = "working"
            self._save(root, state)
        state.update(status="video_review", message="Review the scene animations before export.")

    def _still_clips(self, project, root, state, indices, stop, retry=2):
        """Zoom animation over approved stills + measured narration.

        No LTX, no lip-sync: deterministic FFmpeg zoom/pan per scene,
        narration slice from the prepared mix, optional grounded
        soundscape ducked under narration, pixel text gate per clip.
        Parallax method is recorded honestly as zoom/pan without
        segmentation.
        """
        import tempfile
        from tara.still_narration import (CROSSFADE_SECONDS, focal_point,
                                          scene_zoom, still_clip_command)
        manifest = project["manifest"]
        width, height = video_dimensions(project)
        fps = int(project["frame_rate"])
        fade_frames = round(CROSSFADE_SECONDS * fps)
        speech = {**project, "manifest": speech_manifest(project)}
        from tara.soundscape import planned_cues
        sounds = (planned_cues(speech["manifest"],
                               float(project["target_duration"]))
                  if manifest.get("ambience_requested") else [])
        for i in indices:
            check_stop(stop)
            scene = state["scenes"][i]
            if scene.get("image_status") != "approved":
                raise ValueError("Approve the scene image before zoom animation.")
            self._stage(root, state, "zoom",
                        f"Zoom Animation · Scene {i + 1} of {len(state['scenes'])}")
            start, end = scene["start"] / fps, scene["end"] / fps
            duration = end - start
            frames = scene["end"] - scene["start"]
            extra = fade_frames if i < len(state["scenes"]) - 1 else 0
            direction = scene_zoom(i, manifest.get("zoom_direction"))
            target = root / f"clip-{i}.mp4"
            with tempfile.TemporaryDirectory(prefix="still-", dir=root) as tmp:
                tmp = Path(tmp)
                audio = None
                mix = root / "speech" / "mix.wav"
                if mix.is_file():
                    audio = tmp / "narration.wav"
                    run(["ffmpeg", "-nostdin", "-v", "error", "-y",
                         "-ss", str(start), "-i", mix,
                         "-t", str(duration + extra / fps), audio], stop)
                else:
                    raise ValueError(
                        "Narration audio is missing. Prepare the scene "
                        "images again so narration is measured and mixed.")
                run(still_clip_command(
                    root / f"scene-{i}.png", audio, target,
                    width=width, height=height, frames=frames, fps=fps,
                    direction=direction, focal=focal_point(scene),
                    extra_frames=extra), stop)
            scene["zoom"] = {"direction": direction,
                             "method": "zoom_pan_no_segmentation",
                             "crossfade_seconds": CROSSFADE_SECONDS if extra else 0}
            scene.pop("degraded", None)
            scene["soundscape"] = {"status": "not_requested"}
            from tara.video_text_check import (early_text_action,
                                               inspect_video_text,
                                               requested_apparel_text)
            text_check = inspect_video_text(
                target, lambda: check_stop(stop),
                requested_apparel_text(manifest))
            scene["text_check"] = text_check
            if early_text_action(text_check, 0) != "proceed":
                scene["video_status"] = "pending"
                detail = (f"Visible-text check failed for scene {i + 1} "
                          f"zoom clip: {text_check.get('reason') or text_check.get('status')}. "
                          "Regenerate that scene image with a clean frame.")
                scene["video_review"] = detail
                self._save(root, state)
                raise RuntimeError(detail)
            if manifest.get("ambience_requested") and sounds:
                from tara.soundscape import mix_soundscape
                from tara import stable_audio
                local_sounds = [
                    {**c, "start_seconds": max(start, c["start_seconds"]) - start,
                     "end_seconds": min(end, c["end_seconds"]) - start}
                    for c in sounds
                    if c["end_seconds"] > start and c["start_seconds"] < end]
                if local_sounds:
                    sound_plan = {"soundscape": local_sounds,
                                  "shots": [{**scene["shot"],
                                             "start_seconds": 0,
                                             "end_seconds": duration}]}
                    sound_manifest = {**speech["manifest"],
                                      "story_plan": sound_plan,
                                      "source_brief": ""}
                    choice = (self.service.settings.data.get(
                        "model_capabilities") or {}).get("ambient_audio", "")
                    try:
                        scene["soundscape"] = mix_soundscape(
                            target, sound_manifest, duration + extra / fps,
                            run_command=lambda cmd: run(cmd, stop, timeout=120),
                            check_cancel=lambda: check_stop(stop),
                            use_stable_audio=False)  # stick: procedural bed, no per-scene model reload
                    except InterruptedError:
                        raise
                    except (OSError, ValueError, RuntimeError,
                            subprocess.SubprocessError) as exc:
                        scene["soundscape"] = {
                            "status": "unavailable", "reason": str(exc)[:250]}
                        degraded = scene.setdefault("degraded", [])
                        if "soundscape:unavailable" not in degraded:
                            degraded.append("soundscape:unavailable")
            from tara.video_speech_review import review_video_speech
            local_manifest = dict(speech["manifest"])
            plan = dict(local_manifest.get("story_plan") or {})
            plan["dialogues"] = []
            plan["narration"] = [
                {**c, "time_seconds": float(c["time_seconds"]) - start}
                for c in plan.get("narration", [])
                if start <= float(c["time_seconds"]) < end]
            local_manifest["story_plan"] = plan
            scene["audio_review"] = (
                review_video_speech(target, local_manifest, duration)
                if plan["narration"] else {"status": "not_requested"})
            from tara.generation_record import build_generation_record
            scene["generation_record"] = build_generation_record(
                model={"id": "still_narration_zoom", "name": "Still narration zoom"},
                seed=4100 + i * 137 + scene.get("revision", 0) * 7919,
                prompt=f"Still {manifest.get('visual_style')} scene, "
                       f"{direction}, narration, no lip-sync.",
                source="scene_production_still",
                params={"scene_index": i, "width": width, "height": height,
                        "fps": fps, "duration_seconds": duration,
                        "zoom_direction": direction,
                        "parallax_method": "zoom_pan_no_segmentation",
                        "revision": scene.get("revision", 0)})
            scene["video_status"] = "ready"
            scene["video_asset"] = asset_stamp(target)
            scene["video_review"] = (
                f"Passed: zoom {direction} over approved still, "
                "narration measured, text check clear.")
            self._save(root, state)
        state.update(status="video_review",
                     message="Review the zoom scenes before export.")

    def _stick_clips(self, project, root, state, indices, stop):
        """Deterministic stick animation (tile doodle or cinematic depth).

        No LTX, no gallery character, no reference sheets, no lip-sync:
        Tara draws bold outline doodle scenes (the style-tile look) with
        the shared biped walk cycle, muxes the measured narration slice
        (Qwen3-TTS reference voice when a saved voice is selected) and
        grounded ambience ducked under it.  No text is drawn, so the
        visible-text check is clear by construction.
        """
        import tempfile
        from tara.stick_figure import (build_cast, cast_mode, palette_mode,
                                       plan_scenes, render_frame,
                                       render_video)
        from tara.still_narration import CROSSFADE_SECONDS
        manifest = project["manifest"]
        width, height = video_dimensions(project)
        fps = int(project["frame_rate"])
        fade_frames = round(CROSSFADE_SECONDS * fps)
        mode = cast_mode(manifest.get("stick_cast_mode"))
        palette = palette_mode(manifest.get("stick_palette")
                               or "black_white")
        plan = manifest.get("story_plan") or {}
        names = [str(c.get("name")) for c in plan.get("characters", [])
                 if isinstance(c, dict) and c.get("name")]
        # Multiple means the named cast (at least two): inventing a
        # third unnamed figure crowded the frame and overlapped the
        # rival in a two-character story.
        cast = build_cast(mode, names[:1] if mode == "single" else names,
                          count=max(2, len(names)) if mode == "multiple" else None,
                          brief=str(manifest.get("source_brief") or ""))
        speech = {**project, "manifest": speech_manifest(project)}
        from tara.soundscape import planned_cues
        sounds = (planned_cues(speech["manifest"],
                               float(project["target_duration"]))
                  if manifest.get("ambience_requested") else [])
        narration = (speech["manifest"].get("story_plan") or {}).get(
            "narration", [])
        if not state.get("preflight"):
            from tara.production_contract import preflight
            state["preflight"] = preflight(
                state["scenes"], width, height, fps=fps,
                planned_duration=float(project.get("target_duration") or 0)
                or None)
        prev_direction = None
        continuity = {}
        growth_counter = 0.0
        growth_prev_energy = None
        poster_candidate = None  # (index, cast, scene, title, frame)
        for i in indices:
            check_stop(stop)
            scene = state["scenes"][i]
            self._stage(root, state, "animations",
                        f"Render Stick Animation · Scene {i + 1} of "
                        f"{len(state['scenes'])}")
            start, end = scene["start"] / fps, scene["end"] / fps
            duration = end - start
            frames = scene["end"] - scene["start"]
            extra = 0   # hard-cut assembly: no crossfade tail
            shot = scene.get("shot") or {}
            # ONE caption cue per scene: the cue with the greatest
            # overlap with this scene (a spanning cue continues
            # across its scenes; two cues never join in one pill).
            def _overlap(c):
                c_start = float(c.get("time_seconds", -1))
                c_end = c_start + float(c.get("duration_seconds")
                                        or duration)
                return max(0.0, min(end, c_end) - max(start, c_start))
            _cue = max(narration, key=_overlap, default=None)
            if _cue is not None and _overlap(_cue) <= 0:
                _cue = None
            lines = [str(_cue.get("text") or "")] if _cue else []
            text = " ".join(str(shot.get(k) or "") for k in
                            ("scene_title", "location", "action",
                             "environment")) + " " + " ".join(lines)
            text = re.sub(r"[.!?]+", ",", text).strip(" ,") or "A happy day"
            _cast, planned = plan_scenes(text, mode, palette=palette)
            stick_scene = planned[0]
            stick_scene.figures = list(range(len(cast)))
            stick_scene.palette = palette
            from tara.stick_figure import render_mode, render_mode_label
            stick_scene.render_style = render_mode(
                manifest.get("stick_render_mode"))
            # Persist the canonical mode back so review/export records
            # never show depth unset for a depth render.
            manifest["stick_render_mode"] = stick_scene.render_style
            manifest["stick_captions"] = bool(manifest.get("stick_captions"))
            mode_label = render_mode_label(stick_scene.render_style)
            if stick_scene.render_style in ("depth", "depth3d") and palette == "black_white":
                # Cinematic depth is a colour technique (white bean
                # head, outfit colour); black & white is the doodle
                # palette and would flatten it to grey.
                palette = "colour"
                stick_scene.palette = palette
            stick_scene.captions = bool(manifest.get("stick_captions"))
            # Drawn to Growth settings: caption format drives voice /
            # captions / music; HUD counters and the activeness score
            # derive from the scene plan, never a hardcoded story.
            from tara.stick_growth import (caption_format, format_has_captions,
                                           format_has_voice, outcome_record,
                                           scene_energy, scene_theme,
                                           story_outcome)
            stick_scene.caption_format = caption_format(
                manifest.get("stick_caption_format"),
                captions=stick_scene.captions)
            stick_scene.hud = manifest.get("stick_hud") is not False
            stick_scene.music = manifest.get("stick_music") is not False
            stick_scene.scene_index = i
            stick_scene.scene_count = len(state["scenes"])
            # Timeline-true story progress: scenes have unequal
            # durations, so index/count progress made HUD distances
            # disagree with outcome metadata at the finish.
            _total_frames = max(
                (int(sc.get("end") or 0) for sc in state["scenes"]),
                default=1) or 1
            stick_scene.timeline_start = start * fps / _total_frames
            stick_scene.timeline_end = end * fps / _total_frames
            stick_scene.counter_start = growth_counter
            manifest["stick_caption_format"] = stick_scene.caption_format
            manifest["stick_hud"] = stick_scene.hud
            manifest["stick_music"] = stick_scene.music
            if stick_scene.render_style == "growth":
                stick_scene.captions = format_has_captions(
                    stick_scene.caption_format)
                manifest["stick_captions"] = stick_scene.captions
            # Captions show the narration line only, never shot metadata.
            stick_scene.narration = " ".join(lines)
            # Cue-spanning caption reveal: progress runs across the
            # whole cue, never restarting/fragmenting at a scene cut.
            if _cue is not None:
                _cue_dur = float(_cue.get("duration_seconds")
                                 or duration) or duration
                stick_scene.caption_progress_base = (
                    start - float(_cue.get("time_seconds", start))) \
                    / _cue_dur
                stick_scene.caption_progress_span = duration / _cue_dur
            # Story outcome contract from brief + full narration: the
            # final scenes must visually show this payoff.
            stick_scene.outcome = story_outcome(" ".join([
                str(manifest.get("source_brief") or ""),
                str(project.get("title") or ""),
                " ".join(str(c.get("text") or "") for c in narration)]))
            if stick_scene.outcome == "hero_wins" and \
                    i == len(state["scenes"]) - 1 and \
                    not story_outcome(stick_scene.narration):
                # Payoff caption: final beat names the win it shows.
                stick_scene.narration = (
                    stick_scene.narration.rstrip(". ") + ". He wins!").strip()
            scene["outcome"] = outcome_record(
                stick_scene, i, len(state["scenes"]), progress=1.0)
            stick_scene.camera = "dolly" if stick_scene.render_style in ("depth", "depth3d") else "pan"
            # Cross-scene continuity (each scene is planned alone): a
            # required prop / place / story time persists until the
            # story releases or changes it.
            from tara.stick_figure import _PROP_RELEASE_RE
            if not stick_scene.prop and continuity.get("prop") and \
                    not _PROP_RELEASE_RE.search(text.lower()):
                stick_scene.prop = continuity["prop"]
                if stick_scene.prop in ("umbrella", "lamp", "lantern") and \
                        stick_scene.action in ("stand", "walk"):
                    stick_scene.action = "hold"
            # Semantic guard: a planner shot saying "staircase" does
            # not literalize a metaphor ("steady steps") into a
            # staircase set.  Literal place comes from the story
            # words (brief + narration), generic for all stories.
            from tara.stick_growth import literal_place as _literal_place
            _story_text = " ".join([
                str(manifest.get("source_brief") or ""),
                " ".join(str(c.get("text") or "") for c in narration)])
            _literal = _literal_place(_story_text)
            if stick_scene.place == "stairs" and _literal != "stairs":
                stick_scene.place = _literal or "track" \
                    if stick_scene.outcome else (_literal or "village")
            elif _literal and stick_scene.place in ("village", "track"):
                stick_scene.place = _literal
            if stick_scene.place == "village" and continuity.get("place"):
                stick_scene.place = continuity["place"]
            stick_scene.time_of_day = (stick_scene.time_of_day
                                       or continuity.get("time_of_day", ""))
            stick_scene.weather = (stick_scene.weather
                                   or continuity.get("weather", ""))
            if continuity.get("action") == stick_scene.action == "stand":
                stick_scene.action = ("point", "wave", "think",
                                      "talk")[i % 4]
            # Literal brief semantics drive the scene plan: an
            # explicit action sequence at physical places (bench
            # sit -> stand -> street walk) is mapped onto the timed
            # scenes deterministically, overriding planner/metadata
            # keyword guesses.  Shot action is the fallback source.
            from tara.stick_growth import (apply_brief_semantics,
                                           parse_brief_semantics)
            _sem_beats = parse_brief_semantics(
                str(manifest.get("source_brief") or ""))
            if len(_sem_beats) < 2:
                _shot_beats = parse_brief_semantics(
                    str(shot.get("action") or ""))
                if any(b["place"] == "bench" or b["action"] in
                       ("sit", "sleep") for b in _shot_beats):
                    _sem_beats = _shot_beats
            if _sem_beats and (len(_sem_beats) >= 2 or any(
                    b["place"] == "bench" or b["action"] in
                    ("sit", "stand", "sleep") for b in _sem_beats)):
                apply_brief_semantics(stick_scene, _sem_beats, i,
                                      len(state["scenes"]))
            scene["semantics"] = {
                "action": stick_scene.action,
                "place": stick_scene.place,
                "action_sequence": list(
                    getattr(stick_scene, "action_sequence", []) or []),
                "show_bench": bool(
                    getattr(stick_scene, "show_bench", False))}
            stick_scene.time_offset = i * 0.37
            continuity = {"prop": stick_scene.prop,
                          "place": stick_scene.place,
                          "time_of_day": stick_scene.time_of_day,
                          "weather": stick_scene.weather,
                          "action": stick_scene.action}
            stick_scene.duration = max(0.1, duration - 0.9)
            # Clip length equals the exact scene duration, so scene
            # progress reaches 1.0 at the cut (HUD/caption/tableau
            # complete, no jump at boundaries).
            stick_scene.exact_seconds = duration
            target = root / f"clip-{i}.mp4"
            (root / f"preview-{i}.mp4").unlink(missing_ok=True)
            poster = root / f"scene-{i}.png"
            render_frame(cast, stick_scene, 0.5 + stick_scene.time_offset, width, height,
                         palette=palette,
                         previous_direction=prev_direction).save(poster)
            mix = root / "speech" / "mix.wav"
            if not mix.is_file():
                raise ValueError(
                    "Narration audio is missing. Prepare the scenes "
                    "again so narration is measured and mixed.")
            with tempfile.TemporaryDirectory(prefix="stick-", dir=root) as tmp:
                tmp = Path(tmp)
                # Single-pass render+mux: extract the exact narration
                # slice, then encode frames and narration in ONE ffmpeg.
                # The old silent.mp4 + second mux spun Mac ffmpeg at
                # 100% CPU for minutes (clip stuck at 48 bytes, 0/7).
                narration_slice = tmp / "narration.wav"
                run(["ffmpeg", "-nostdin", "-v", "error", "-y",
                     "-ss", str(start), "-i", mix,
                     "-t", f"{duration + extra / fps:.6f}",
                     "-ac", "2", "-ar", "48000",
                     narration_slice], stop, timeout=60)
                scene_started = time.monotonic()
                last_report = [0.0]
                total_scenes = len(state["scenes"])
                from tara.production_contract import Progress
                # Total frames are known only when rendering starts;
                # Progress is re-based on the first frame report.
                frame_progress = Progress(1, stage="animations")
                def _progress(done, total_frames, _i=i):
                    now = time.monotonic()
                    if now - last_report[0] < 0.5 and done < total_frames:
                        return
                    last_report[0] = now
                    frame_progress.total = max(1, total_frames)
                    frame_progress.t0 = scene_started
                    report = frame_progress.update(done)
                    eta = report["eta_seconds"]
                    self._stage(
                        root, state, "animations",
                        f"Render Stick Animation · Scene {_i + 1} of "
                        f"{total_scenes} · frame {done}/{total_frames} "
                        f"({report['percent']:.0f}%) · "
                        f"{report['elapsed_seconds']:.0f}s elapsed"
                        + (f", ~{eta:.0f}s left" if eta is not None else ""),
                        progress=(_i + done / max(1, total_frames))
                        / max(1, total_scenes))
                audio_path = narration_slice
                if stick_scene.render_style == "growth" and stick_scene.music:
                    # Activeness-matched score for this scene; falter /
                    # comeback derive from the previous scene's energy.
                    from tara.stick_growth import (mix_score, render_score)
                    energy = scene_energy(stick_scene, i,
                                          len(state["scenes"]))
                    score_wav = tmp / "score.wav"
                    info = render_score(
                        score_wav,
                        [{"duration": duration + extra / fps,
                          "energy": energy,
                          "theme": scene_theme(stick_scene, i,
                                               len(state["scenes"]))}],
                        prev_energy=growth_prev_energy)
                    mixed_wav = tmp / "mixed.wav"
                    mix_score(
                        narration_slice
                        if format_has_voice(stick_scene.caption_format)
                        else None,
                        score_wav, mixed_wav,
                        score_gain=0.32)
                    audio_path = mixed_wav
                    scene["music"] = {"kind": info["plan"][0]["kind"],
                                      "bpm": info["plan"][0]["bpm"],
                                      "energy": round(energy, 3)}
                    growth_prev_energy = energy
                render_video(cast, [stick_scene], target, width=width,
                             height=height, fps=fps, palette=palette,
                             audio_path=audio_path,
                             progress=_progress, timeout=300)
            prev_direction = stick_scene.direction
            from tara.stick_growth import counter_value as _counter_value
            growth_counter = _counter_value(stick_scene, duration, i)[0]
            # Poster candidate for EVERY stick style, not just growth:
            # the smoke project (non-growth / re-render indices) ended
            # with no poster.png at all.  Prefer the opening scene,
            # else the first scene this run rendered.
            if poster_candidate is None or i == 0:
                poster_candidate = (i, cast, stick_scene,
                                    str(project.get("title") or "").strip()
                                    or stick_scene.narration
                                    or "Tiny Stories. Big Motivation.",
                                    poster)
            if i == 0:
                # Poster from the opening scene immediately, so it
                # exists even if a later scene fails or is cancelled.
                self._ensure_stick_poster(root, state, project,
                                          candidate=poster_candidate,
                                          force=True)
            scene["image_status"] = "approved"
            scene["image_asset"] = asset_stamp(poster)
            scene["image_review"] = (
                f"Passed: {mode_label.lower()} frame (deterministic).")
            scene["text_check"] = {"status": "clear",
                                   "reason": ("deterministic growth frame; "
                                              "HUD counters/labels and caption "
                                              "pill are intentional"
                                              if stick_scene.render_style == "growth"
                                              else "deterministic stick frame; "
                                              "captions are the narration line"
                                              if stick_scene.captions else
                                              "deterministic doodle, no text drawn"),
                                   "detector": f"stick_{stick_scene.render_style}"}
            scene.pop("degraded", None)
            # Always record a soundscape verdict: a missing status was
            # read at export as "Scene sounds need attention" even
            # when ambience was off or no cue fell in this scene.
            scene["soundscape"] = (
                {"status": "mixed", "sounds": [],
                 "method": "activeness score bed; no scene sound cues"}
                if manifest.get("ambience_requested")
                else {"status": "not_requested"})
            if manifest.get("ambience_requested") and sounds:
                from tara.soundscape import mix_soundscape
                from tara import stable_audio
                local_sounds = [
                    {**c, "start_seconds": max(start, c["start_seconds"]) - start,
                     "end_seconds": min(end, c["end_seconds"]) - start}
                    for c in sounds
                    if c["end_seconds"] > start and c["start_seconds"] < end]
                if local_sounds:
                    sound_plan = {"soundscape": local_sounds,
                                  "shots": [{**shot, "start_seconds": 0,
                                             "end_seconds": duration}]}
                    sound_manifest = {**speech["manifest"],
                                      "story_plan": sound_plan,
                                      "source_brief": ""}
                    choice = (self.service.settings.data.get(
                        "model_capabilities") or {}).get("ambient_audio", "")
                    try:
                        scene["soundscape"] = mix_soundscape(
                            target, sound_manifest, duration + extra / fps,
                            run_command=lambda cmd: run(cmd, stop, timeout=120),
                            check_cancel=lambda: check_stop(stop),
                            use_stable_audio=False)  # stick: procedural bed, no per-scene model reload
                    except InterruptedError:
                        raise
                    except (OSError, ValueError, RuntimeError,
                            subprocess.SubprocessError) as exc:
                        scene["soundscape"] = {
                            "status": "unavailable", "reason": str(exc)[:250]}
                        degraded = scene.setdefault("degraded", [])
                        if "soundscape:unavailable" not in degraded:
                            degraded.append("soundscape:unavailable")
            from tara.video_speech_review import review_video_speech
            local_manifest = dict(speech["manifest"])
            local_plan = dict(local_manifest.get("story_plan") or {})
            local_plan["dialogues"] = []
            local_plan["narration"] = [
                {**c, "time_seconds": float(c["time_seconds"]) - start}
                for c in narration
                if start <= float(c["time_seconds"]) < end]
            local_manifest["story_plan"] = local_plan
            scene["audio_review"] = (
                {"status": "not_requested",
                 "reason": f"{stick_scene.caption_format} format: no voice"}
                if stick_scene.render_style == "growth"
                and not format_has_voice(stick_scene.caption_format)
                else {"status": "deferred_to_export",
                      "reason": "narration measured from TTS; verified once on final export"}
                if local_plan["narration"] else {"status": "not_requested"})
            from tara.generation_record import build_generation_record
            scene["generation_record"] = build_generation_record(
                model={"id": f"stick_{stick_scene.render_style}",
                       "name": mode_label},
                seed=7300 + i * 137 + scene.get("revision", 0) * 7919,
                prompt=f"Stick scene, {stick_scene.action}, "
                       f"{stick_scene.place}, palette {palette}, "
                       f"render {stick_scene.render_style}, "
                       "narration, no lip-sync"
                       + (", captions on." if stick_scene.captions
                          else ", no text."),
                source="scene_production_stick",
                params={"scene_index": i, "width": width, "height": height,
                        "fps": fps, "duration_seconds": duration,
                        "cast_mode": mode, "palette": palette,
                        "render_mode": stick_scene.render_style,
                        "captions": stick_scene.captions,
                        "caption_format": stick_scene.caption_format,
                        "hud": stick_scene.hud, "music": stick_scene.music,
                        "music_kind": (scene.get("music") or {}).get("kind"),
                        "bpm": (scene.get("music") or {}).get("bpm"),
                        "action": stick_scene.action,
                        "place": stick_scene.place,
                        "prop": stick_scene.prop,
                        "revision": scene.get("revision", 0)})
            scene["video_status"] = "ready"
            scene["video_asset"] = asset_stamp(target)
            scene["video_review"] = (
                f"Passed: {mode_label.lower()} animation, narration "
                "measured, "
                + ("captions are the narration line."
                   if stick_scene.captions else "no text drawn."))
            self._save(root, state)
        # Poster must exist for every stick project, even when this
        # run only re-rendered later scenes (indices without scene 0),
        # no scenes at all, or a previous poster was deleted: build
        # it from the candidate / an existing scene frame instead of
        # silently leaving no poster.png.
        self._ensure_stick_poster(
            root, state, project, candidate=poster_candidate,
            force=bool(poster_candidate and poster_candidate[0] == 0))
        state.update(status="video_review",
                     message="Review the stick scenes before export.")
        self._save(root, state)

    def action(self, data):
        project_id = str(data.get("project_id") or "")
        root = root_for(project_id)
        action = data.get("action")
        with self.lock:
            project = self._project(project_id)
            state = read_state(root)
            active = str(root) in self.jobs
            with self.service.lock:
                if project_id in self.service._resetting_video_projects and action != "status":
                    raise ValueError("This project is being cleared. Wait for cleanup to finish.")
                if project_id in self.service._planning_video_projects and action not in {"status", "preview", "design_preview"}:
                    raise ValueError("Wait for prompt generation to finish.")
            if action == "status":
                if active and getattr(self.jobs[str(root)], "discard", False):
                    return {"status": "cancelling", "message": "Removing unfinished scene files…", "scenes": []}
                if state and not active and state.get("status") == "working":
                    state.update(status="interrupted", message="Scene work was interrupted. Resume to continue.")
                    self._save(root, state)
                if state and not active:
                    if state.get("fingerprint") != fingerprint(project):
                        return {"status": "stale", "message": "The project changed. Prepare the scene images again.", "scenes": []}
                    self._reconcile(root, state)
                return self._public(state, project)
            if action == "cancel":
                if active:
                    self.jobs[str(root)].set()
                return {"status": "cancelling" if active else (state or {}).get("status", "empty")}
            activity = self.service.video_project_activity(project_id)
            if action not in {"preview", "design_preview"} and any(
                    kind in activity["operations"] for kind in ("prompt", "video", "cleanup")):
                raise ValueError("Wait for the current generation to finish.")
            with self.service.lock:
                exporting = any(j.get("project_id") == project_id and j.get("status") in
                                {"queued", "running", "cancelling", "finalizing"}
                                for j in self.service.video_jobs.values())
            if exporting and action != "preview":
                raise ValueError("Wait for the current export to finish before changing scenes.")
            if action == "discard":
                return self.discard(project_id)
            if active:
                raise ValueError("Wait for the current scene operation to finish.")
            if action == "prepare":
                if not state or state.get("fingerprint") != fingerprint(project):
                    new_scenes = schedule(project)
                    # Keep temporary uploads until export or an explicit fresh start. Reattach
                    # only to identical shots so a changed script cannot inherit the wrong edit.
                    old_scenes = (state or {}).get("scenes", [])
                    for scene in new_scenes:
                        prior = next((s for s in old_scenes if s.get("shot") == scene["shot"]
                                      and s.get("part") == scene["part"]), None)
                        if prior:
                            for key in ("references", "continuity_references", "image_note", "video_note", "continuity_note"):
                                if key in prior:
                                    scene[key] = prior[key]
                    if root.is_dir():
                        for pattern in ("scene-*.png", "clip-*.mp4", "preview-*.mp4", "poster.png"):
                            for path in root.glob(pattern):
                                path.unlink(missing_ok=True)
                        for folder in ("anchors", "designs", "speech"):
                            shutil.rmtree(root / folder, ignore_errors=True)
                    state = {"fingerprint": fingerprint(project), "scenes": new_scenes, "status": "new"}
                    self._start(root, state, lambda stop: self._prepare(project, root, state, stop))
                    return self._public(state, project)
                else:
                    self._reconcile(root, state)
                if not state.get("designs_ready"):
                    self._start(root, state, lambda stop: self._prepare(project, root, state, stop))
                    return self._public(state, project)
                if any(not (root / "designs" / (d["id"] + ".sheet.png")).is_file()
                       for d in state.get("designs", [])):
                    self._start(root, state, lambda stop: self._designs(project, root, state, stop))
                    return self._public(state, project)
                if state.get("status") == "reference_review":
                    return self._public(state, project)
                indices = [i for i, s in enumerate(state["scenes"]) if s["image_status"] not in {"ready", "approved"}]
                if is_stick_figure(project["manifest"]):
                    self._reconcile(root, state)
                    pending = [i for i, s in enumerate(state["scenes"]) if s["video_status"] not in {"ready", "approved"}]
                    if not pending and state["scenes"]:
                        # All clips ready but poster missing/stale (any
                        # stick style): rebuild it from the scene frame
                        # now; only re-render scene 0 if no frame exists.
                        if not self._ensure_stick_poster(root, state, project):
                            pending = [0]
                    if pending:
                        self._start(root, state, lambda stop: self._stick_clips(project, root, state, pending, stop))
                    else:
                        state["status"] = ("ready" if all(s["video_status"] == "approved" for s in state["scenes"]) else "video_review")
                        self._save(root, state)
                elif indices:
                    self._start(root, state, lambda stop: self._images(project, root, state, indices, stop))
                else:
                    state["status"] = ("ready" if all(s["video_status"] == "approved" for s in state["scenes"])
                                       else "video_review" if all(s["video_status"] in {"ready", "approved"} for s in state["scenes"])
                                       else "image_review")
                    self._save(root, state)
                return self._public(state, project)
            if not state or state.get("fingerprint") != fingerprint(project):
                raise ValueError("The project changed. Prepare the scene images again.")
            if action in {"upload_begin", "upload_chunk", "upload_finish"}:
                return self._upload(root, data)
            if action in {"design_preview", "revise_design"}:
                ident = str(data.get("design_id") or "")
                design = next((d for d in state.get("designs", []) if d["id"] == ident), None)
                if not design:
                    raise ValueError("Choose a reference design.")
                target = root / "designs" / (ident + ".png")
                sheet = target.with_suffix(".sheet.png")
                if action == "design_preview":
                    path = sheet if data.get("sheet") else target
                    return {"mime": "image/jpeg", "data": encoded_image(path, 1000)}
                note = str(data.get("note") or "").strip()[:4000]
                if not note:
                    raise ValueError("Describe the design change.")
                def revise(stop):
                    from tara.image_model import render_local_image
                    from tara.video_slot import try_acquire_video_slot
                    import base64
                    slot = try_acquire_video_slot()
                    if slot is None:
                        raise ValueError("The local GPU is busy. Resume when it is available.")
                    partial = target.with_name(ident + ".partial.png")
                    try:
                        with slot:
                            result = render_local_image(style_direction(project["manifest"].get("visual_style")) +
                                "\nUpdate this canonical " + design["kind"] + " design: " + note +
                                "\nPreserve all other features. Single subject, neutral background, no text.",
                                [base64.b64encode(target.read_bytes()).decode()], partial, 576, 1024, stop, lambda *a: None)
                        check_stop(stop)
                        if result.returncode or not partial.is_file():
                            raise RuntimeError("Could not update the reference design.")
                        partial.replace(target)
                    finally:
                        partial.unlink(missing_ok=True)
                    design["note"] = note
                    sheet.unlink(missing_ok=True)
                    for i, scene in enumerate(state["scenes"]):
                        scene.update(image_status="pending", video_status="pending", image_review="", video_review="")
                        for key in ("image_asset", "video_asset", "audio_review", "soundscape"):
                            scene.pop(key, None)
                        for pattern in (f"scene-{i}.png", f"clip-{i}.mp4", f"preview-{i}.mp4"):
                            (root / pattern).unlink(missing_ok=True)
                    self._render_design_sheet(project, root, design, stop)
                    state.update(status="reference_review", message="Review the updated reference sheets.")
                self._start(root, state, revise)
                return self._public(state, project)
            if action == "approve_designs":
                if state.get("status") != "reference_review":
                    raise ValueError("Prepare the reference sheets first.")
                if not all((root / "designs" / (d["id"] + ".png")).is_file() and
                           (root / "designs" / (d["id"] + ".sheet.png")).is_file() for d in state.get("designs", [])):
                    raise ValueError("A reference sheet is missing. Resume preparation.")
                if all(s["image_status"] == "approved" for s in state["scenes"]):
                    state["status"] = ("ready" if all(s["video_status"] == "approved" for s in state["scenes"])
                                       else "video_review" if all(s["video_status"] == "ready" for s in state["scenes"])
                                       else "image_review")
                    self._save(root, state)
                    return self._public(state, project)
                self._start(root, state, lambda stop: self._images(project, root, state,
                    [i for i, s in enumerate(state["scenes"]) if s["image_status"] not in {"ready", "approved"}], stop))
                return self._public(state, project)
            if action == "review_designs":
                if not state.get("designs_ready") or not state.get("designs"):
                    raise ValueError("No reference sheets are available.")
                state.update(status="reference_review", message="Review character, location and object reference sheets.")
                self._save(root, state)
                return self._public(state, project)
            if action == "preview":
                i = self._index(state, data)
                kind = data.get("kind")
                if kind == "image":
                    path = root / f"scene-{i}.png"
                    if not path.is_file():
                        path = root / "poster.png"  # approval fallback
                    if not path.is_file():
                        raise ValueError("Scene image is unavailable.")
                    return {"mime": "image/jpeg", "data": encoded_image(path, 900)}
                if kind == "video":
                    source = root / f"clip-{i}.mp4"
                    if not source.is_file():
                        raise ValueError("Scene animation is unavailable.")
                    preview = root / f"preview-{i}.mp4"
                    stale = (not preview.is_file() or
                             preview.stat().st_mtime < source.stat().st_mtime)
                    if stale:
                        try:
                            run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", source, "-vf",
                                 "scale=480:480:force_original_aspect_ratio=decrease:force_divisible_by=2,fps=12",
                                 "-c:v", "libx264", "-crf", "30", "-preset", "fast", "-c:a", "aac", "-b:a", "64k",
                                 "-movflags", "+faststart", preview])
                        except Exception:
                            preview = source  # playable original beats none
                    return {"mime": "video/mp4", "data": base64.b64encode(preview.read_bytes()).decode()}
                raise ValueError("Choose an image or video preview.")
            if action in {"revise_image", "revise_video"}:
                i = self._index(state, data)
                stage = "image" if action == "revise_image" else "video"
                note = str(data.get("note") or "").strip()[:4000]
                refs = data.get("references") or []
                if not isinstance(refs, list) or len(refs) > 4:
                    raise ValueError("Choose up to four reference files.")
                validated = [self._reference(root, ref, stage) for ref in refs]
                if not note and not validated:
                    raise ValueError("Describe the improvement or attach a reference.")
                indices = list(range(len(state["scenes"]))) if data.get("all_scenes") else [i]
                # Production contract: a single-scene revise is a retake
                # (keep every other scene). Extending a scene changes
                # measured narration timing, so it must re-time rather
                # than silently stretching the timeline.
                if data.get("extend_seconds"):
                    raise ValueError(
                        "Extending a scene needs narration re-timing. "
                        "Prepare the scenes again so timing is measured, "
                        "then retake the scene.")
                if not data.get("all_scenes"):
                    from tara.production_contract import retake_plan
                    plan = retake_plan(state["scenes"], i)
                    state["retake_plan"] = {
                        "retake": plan["retake"], "keep": plan["keep"],
                        "extend_seconds": plan["extend_seconds"]}
                propagated = []
                if stage == "image" and not data.get("all_scenes") and data.get("carry_continuity", True):
                    scene_id = state["scenes"][i]["shot"].get("scene_id")
                    if scene_id:
                        for n in range(i+1, len(state["scenes"])):
                            if state["scenes"][n]["shot"].get("scene_id") != scene_id:
                                break
                            propagated.append(n)
                    indices += propagated
                if stage == "video" and any(state["scenes"][n]["image_status"] != "approved" for n in indices):
                    raise ValueError("Approve the scene images first.")
                dependents = []
                for n in sorted(indices):
                    next_index = n + 1
                    while (next_index < len(state["scenes"]) and next_index not in indices
                           and state["scenes"][next_index].get("boundary_source")):
                        if next_index not in dependents:
                            dependents.append(next_index)
                        next_index += 1
                for n in indices:
                    scene = state["scenes"][n]
                    if n in propagated:
                        scene["continuity_note"] = ("Carry forward only lasting design and layout changes from the previous shot. "
                                                    "Preserve this shot's own action. Requested change: " + note)
                        scene["continuity_references"] = validated
                    else:
                        scene[stage+"_note"] = note
                        scene["references"] = [r for r in scene.get("references", []) if r.get("stage") != stage] + validated
                        if stage == "image":
                            scene.pop("continuity_note", None)
                            scene.pop("continuity_references", None)
                    scene["revision"] = scene.get("revision", 0)+1
                    scene.pop(stage+"_correction", None)
                    scene["video_status"] = "pending"
                    for key in ("video_asset", "video_review", "audio_review", "soundscape"):
                        scene.pop(key, None)
                    (root / f"clip-{n}.mp4").unlink(missing_ok=True)
                    (root / f"preview-{n}.mp4").unlink(missing_ok=True)
                    if stage == "image":
                        scene["image_status"] = "pending"
                        scene.pop("staging", None)
                        scene.pop("image_asset", None)
                        scene.pop("image_review", None)
                        (root / f"scene-{n}.png").unlink(missing_ok=True)
                for n in dependents:
                    scene = state["scenes"][n]
                    scene.update(video_status="pending", video_review="")
                    for key in ("video_asset", "audio_review", "soundscape", "boundary_review",
                                "boundary_source", "identity_score", "lip_review", "lip_diagnostic"):
                        scene.pop(key, None)
                    (root / f"clip-{n}.mp4").unlink(missing_ok=True)
                    (root / f"preview-{n}.mp4").unlink(missing_ok=True)
                if is_stick_figure(project["manifest"]):
                    self._start(root, state, lambda stop: self._stick_clips(project, root, state, sorted(set(indices+dependents)), stop))
                elif stage == "image":
                    self._start(root, state, lambda stop: self._images(project, root, state, indices, stop))
                elif is_still_narration(project["manifest"]):
                    self._start(root, state, lambda stop: self._still_clips(project, root, state, sorted(set(indices+dependents)), stop))
                else:
                    self._start(root, state, lambda stop: self._videos(project, root, state, sorted(set(indices+dependents)), stop))
                return self._public(state, project)
            if action == "approve_images":
                self._reconcile(root, state)
                if not all(s["image_status"] in {"ready", "approved"} for s in state["scenes"]):
                    raise ValueError("Prepare all scene images first.")
                for scene in state["scenes"]:
                    scene["image_status"] = "approved"
                indices = [i for i, s in enumerate(state["scenes"]) if s["video_status"] not in {"ready", "approved"}]
                if is_stick_figure(project["manifest"]):
                    self._start(root, state, lambda stop: self._stick_clips(project, root, state, indices, stop))
                elif is_still_narration(project["manifest"]):
                    self._start(root, state, lambda stop: self._still_clips(project, root, state, indices, stop))
                else:
                    self._start(root, state, lambda stop: self._videos(project, root, state, indices, stop))
                return self._public(state, project)
            if action == "approve_videos":
                self._reconcile(root, state)
                if not all(s["image_status"] == "approved" and s["video_status"] in {"ready", "approved"}
                           for s in state["scenes"]):
                    raise ValueError("Prepare all scene animations first.")
                # Early per-scene text gate: a scene whose own clip
                # already failed the pixel text check is regenerated
                # alone now, instead of failing the whole export
                # after assembly.
                unverified = [i + 1 for i, s in enumerate(state["scenes"])
                              if (s.get("text_check") or {}).get("status")
                              not in {"clear", "text_detected"}]
                if unverified:
                    raise ValueError(
                        "Text check unavailable for scene(s) "
                        + ", ".join(str(i) for i in unverified)
                        + ". Restore the local text checker and "
                        "regenerate those scenes before approving.")
                flagged = [i for i, s in enumerate(state["scenes"])
                           if (s.get("text_check") or {}).get("status")
                           == "text_detected"]
                if flagged:
                    for i in flagged:
                        scene = state["scenes"][i]
                        scene["video_status"] = "pending"
                        scene["video_correction"] = (
                            "Clean frame only: plain surfaces, no added "
                            "lettering anywhere; clothing graphics "
                            "exactly as in the approved image.")
                        scene["revision"] = scene.get("revision", 0) + 1
                    state.update(status="working",
                                 message="Regenerating scene(s) "
                                 + ", ".join(str(i + 1) for i in flagged)
                                 + " with a clean frame…")
                    self._save(root, state)
                    if is_stick_figure(project["manifest"]):
                        self._start(root, state, lambda stop: self._stick_clips(
                            project, root, state, flagged, stop))
                    elif is_still_narration(project["manifest"]):
                        # Text in a zoom clip comes from the still:
                        # regenerate those scene images, not the zoom.
                        for i in flagged:
                            state["scenes"][i]["image_status"] = "pending"
                            state["scenes"][i]["image_correction"] = (
                                "Remove every letter, caption, speech bubble, "
                                "panel border and sign; plain surfaces only.")
                        self._start(root, state, lambda stop: self._images(
                            project, root, state, flagged, stop))
                    else:
                        self._start(root, state, lambda stop: self._videos(
                            project, root, state, flagged, stop))
                    return self._public(state, project)
                if is_stick_figure(project["manifest"]) and \
                        not self._ensure_stick_poster(root, state, project):
                    raise ValueError(
                        "The poster thumbnail could not be created. "
                        "Prepare the scenes again so a poster frame exists.")
                outcome_issues = self._story_outcome_issues(project, state)
                if outcome_issues:
                    raise ValueError(
                        "Story outcome not shown: " + "; ".join(outcome_issues)
                        + ". Regenerate the final scene so the payoff "
                          "happens on screen before export.")
                semantics_issues = self._brief_semantics_issues(
                    project, state)
                if semantics_issues:
                    raise ValueError(
                        "Brief actions not shown: "
                        + "; ".join(semantics_issues)
                        + ". Regenerate the scenes so every required "
                          "action/place happens on screen before export.")
                for scene in state["scenes"]:
                    scene["video_status"] = "approved"
                state.update(status="ready", message="Scenes approved and ready to export.")
                self._save(root, state)
                return self._public(state, project)
            raise ValueError("Unknown scene production action.")

    @staticmethod
    def _index(state, data):
        i = int(data.get("scene", -1))
        if not 0 <= i < len(state["scenes"]):
            raise ValueError("Choose a scene.")
        return i

    def _upload(self, root, data):
        action = data["action"]
        if action == "upload_begin":
            name = Path(str(data.get("name") or "")).name[:160]
            suffix = Path(name).suffix.lower()
            kind = ("image" if suffix in IMAGE_SUFFIXES else "video" if suffix in VIDEO_SUFFIXES
                    else "audio" if suffix in AUDIO_SUFFIXES else "")
            size = int(data.get("size") or 0)
            if not kind or not 0 < size <= 100*1024*1024:
                raise ValueError("Choose a supported image, audio or video under 100 MB.")
            ident = uuid.uuid4().hex
            folder = root / "inputs" / ident
            folder.mkdir(parents=True, mode=0o700)
            atomic_write_json(folder / "meta.json", {"id": ident, "name": name, "suffix": suffix,
                                                         "kind": kind, "size": size})
            (folder / "partial").touch()
            return {"upload_id": ident, "kind": kind}
        ident = str(data.get("upload_id") or "")
        if not re.fullmatch(r"[a-f0-9]{32}", ident):
            raise ValueError("Invalid reference upload.")
        folder = root / "inputs" / ident
        meta = json.loads((folder / "meta.json").read_text())
        partial = folder / "partial"
        if action == "upload_chunk":
            chunk = base64.b64decode(str(data.get("data") or ""), validate=True)
            if len(chunk) > 350000 or not partial.is_file() or partial.stat().st_size != int(data.get("offset", -1)):
                raise ValueError("Invalid reference upload chunk.")
            if partial.stat().st_size + len(chunk) > meta["size"]:
                raise ValueError("Reference upload is too large.")
            with partial.open("ab") as out:
                out.write(chunk)
            return {"received": partial.stat().st_size}
        if not partial.is_file() or partial.stat().st_size != meta["size"]:
            raise ValueError("Reference upload is incomplete.")
        target = folder / ("source" + meta["suffix"])
        partial.replace(target)
        try:
            if meta["kind"] == "image":
                from PIL import Image
                with Image.open(target) as im:
                    im.verify()
            else:
                result = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(target)],
                                        capture_output=True, text=True, check=True, timeout=30)
                streams = json.loads(result.stdout)["streams"]
                if not any(s.get("codec_type") == meta["kind"] for s in streams):
                    raise ValueError("The reference has no supported media stream.")
        except Exception:
            shutil.rmtree(folder, ignore_errors=True)
            raise ValueError("The reference file could not be read.") from None
        return {"reference": {k: meta[k] for k in ("id", "name", "suffix", "kind")}}

    @staticmethod
    def _reference(root, value, stage):
        ident = str((value or {}).get("id") or "")
        if not re.fullmatch(r"[a-f0-9]{32}", ident):
            raise ValueError("Invalid reference.")
        folder = root / "inputs" / ident
        meta = json.loads((folder / "meta.json").read_text())
        if stage == "image" and meta["kind"] != "image":
            raise ValueError("Image review accepts image files only.")
        if not (folder / ("source" + meta["suffix"])).is_file():
            raise ValueError("The reference upload is incomplete.")
        return {**{k: meta[k] for k in ("id", "name", "suffix", "kind")}, "stage": stage,
                "use_audio": stage == "video" and meta["kind"] == "audio" and value.get("use_audio") is True}

    @staticmethod
    def mix_reference_audio(root, scenes, speech, output, fps, frames, stop=None, only=None):
        refs = []
        for i, scene in enumerate(scenes):
            if only is not None and i != only:
                continue
            for ref in scene.get("references", []):
                if ref.get("use_audio"):
                    path = root / "inputs" / ref["id"] / ("source" + ref["suffix"])
                    if not path.is_file():
                        raise ValueError("A temporary audio reference is missing.")
                    refs.append((path, 0 if only is not None else scene["start"], scene["end"]-scene["start"]))
        if not refs:
            return speech
        duration = frames / fps
        command = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
        filters, labels = [], []
        if speech:
            command.extend(["-i", str(speech)])
            filters.append("[0:a]aresample=48000,apad[base]")
            labels.append("[base]")
        for path, start, length in refs:
            index = len(labels)
            command.extend(["-i", str(path)])
            filters.append(f"[{index}:a]aresample=48000,atrim=duration={length/fps:.9f},"
                           f"volume=0.65,adelay={round(start/fps*1000)}:all=1,apad[a{index}]")
            labels.append(f"[a{index}]")
        filters.append("".join(labels) + f"amix=inputs={len(labels)}:normalize=0,alimiter,"
                       f"atrim=duration={duration:.9f}[out]")
        command.extend(["-filter_complex", ";".join(filters), "-map", "[out]", "-t", str(duration), str(output)])
        run(command, stop)
        return output

    def approved(self, project):
        root = root_for(project["id"])
        state = read_state(root)
        if not state or state.get("fingerprint") != fingerprint(project) or state.get("status") != "ready":
            return None
        if not all(s.get("image_status") == "approved" and s.get("video_status") == "approved"
                   and asset_valid(root / f"scene-{i}.png", s.get("image_asset"))
                   and asset_valid(root / f"clip-{i}.mp4", s.get("video_asset"))
                   for i, s in enumerate(state["scenes"])):
            return None
        if is_stick_figure(project.get("manifest") or {}):
            # Export gate: a stick project never exports poster-less;
            # rebuild from the approved scene frame if it went missing.
            if not self._ensure_stick_poster(root, state, project):
                return None
            if self._story_outcome_issues(project, state):
                return None
            if self._brief_semantics_issues(project, state):
                return None
            self._save(root, state)
        return root, state

    @staticmethod
    def reviewed_audio(root, scenes, fps, output, checked):
        """Join the exact audio heard in the approved previews, including silent gaps."""
        from tara.video_tracks import probe_tracks
        paths = [root / f"clip-{i}.mp4" for i in range(len(scenes))]
        has_audio = [any(s.get("codec_type") == "audio" for s in probe_tracks(path)) for path in paths]
        if not any(has_audio):
            return None
        command = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-filter_complex_threads", "1"]
        for path in paths:
            command.extend(["-threads", "1", "-i", str(path)])
        silence_index = len(paths)
        if not all(has_audio):
            command.extend(["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])
        filters, labels = [], []
        for i, scene in enumerate(scenes):
            source = i if has_audio[i] else silence_index
            samples = round((scene["end"]-scene["start"]) * 48000 / fps)
            filters.append(f"[{source}:a:0]aresample=48000,aformat=channel_layouts=stereo,"
                           f"apad=whole_len={samples},atrim=end_sample={samples},asetpts=N/SR/TB[a{i}]")
            labels.append(f"[a{i}]")
        filters.append("".join(labels) + f"concat=n={len(labels)}:v=0:a=1[out]")
        command.extend(["-filter_complex", ";".join(filters), "-map", "[out]", "-c:a", "aac",
                        "-b:a", "192k", "-movflags", "+faststart", str(output)])
        checked(command)
        return output

    def assemble(self, project, output, check_cancel, settings):
        from tara.scene_assembly import assemble_scene_clips
        approved = self.approved(project)
        if not approved:
            raise ValueError("The approved scene files changed or were removed. Review them again.")
        root, state = approved
        state["pipeline_requirements"] = pipeline_requirements(project, state)
        fps = int(project["frame_rate"])
        width, height = video_dimensions(project)
        # Measured scene timeline wins over planned target duration:
        # narration-measured stick/comic timelines (e.g. 31.13s) exceed
        # the 10s plan, and truncating to the plan cut narration and
        # failed the export speech gate with missing lines.
        scene_frames = max((int(sc.get("end") or 0)
                            for sc in state.get("scenes") or []), default=0)
        frames = scene_frames or video_output_frame_count(
            float(project["target_duration"]), fps)
        def checked(command):
            check_cancel()
            # run() also checks cancellation while ffmpeg is active.
            stop = threading.Event()
            watcher = threading.Event()
            def monitor():
                while not watcher.wait(.25):
                    try:
                        check_cancel()
                    except Exception:
                        stop.set()
                        return
            thread = threading.Thread(target=monitor, daemon=True)
            thread.start()
            try:
                run(command, stop)
            finally:
                watcher.set()
                thread.join(timeout=1)
            check_cancel()
        import tempfile
        with tempfile.TemporaryDirectory(prefix="assembly-", dir=root) as tmp:
            tmp = Path(tmp)
            still = is_still_narration(project["manifest"]) or is_stick_figure(project["manifest"])
            self._stage(root, state, "assembly",
                        "Join Scenes…" if still else "Assemble video…")
            self._stage(root, state, "sound",
                        "Mix Audio…" if still else "Mix audio and finalize tracks…")
            if still:
                durations = [(sc["end"] - sc["start"]) / fps
                             for sc in state["scenes"]]
                if is_stick_figure(project["manifest"]):
                    # Hard cuts for stick: crossfading HUD counters,
                    # labels and caption pills ghosts text and reads
                    # as double figures.  Trim each clip to its exact
                    # scene duration and concat.
                    parts = []
                    for i, dur in enumerate(durations):
                        parts.append(
                            f"[{i}:v]trim=duration={dur:.6f},"
                            f"setpts=PTS-STARTPTS[v{i}];"
                            f"[{i}:a]atrim=duration={dur:.6f},"
                            f"asetpts=PTS-STARTPTS[a{i}]")
                    graph = ";".join(parts) + ";" + "".join(
                        f"[v{i}][a{i}]" for i in range(len(durations))
                    ) + f"concat=n={len(durations)}:v=1:a=1[vout][aout]"
                else:
                    from tara.still_narration import crossfade_filter
                    graph, _total = crossfade_filter(
                        len(durations), durations)
                command = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
                for i in range(len(durations)):
                    command += ["-i", str(root / f"clip-{i}.mp4")]
                command += ["-filter_complex", graph,
                            "-map", "[vout]", "-map", "[aout]",
                            "-frames:v", str(frames), "-r", str(fps),
                            "-c:v", "libx264", "-preset", "veryfast",
                            "-crf", "18", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-b:a", "192k",
                            "-movflags", "+faststart", str(output)]
                checked(command)
                self._stage(root, state, "quality", "Verify Video/Audio…")
                return
            audio = self.reviewed_audio(root, state["scenes"], fps, tmp / "approved-audio.m4a", checked)
            ranges = [{"path": root / f"clip-{i}.mp4", "start_frame": s["start"],
                       "end_frame_exclusive": s["end"]} for i, s in enumerate(state["scenes"])]
            assembled = tmp / "assembled.mp4"
            self._stage(root, state, "sync", "Synchronize voice…")
            assemble_scene_clips(ranges, assembled, frames, fps, width, height, audio_source=audio,
                                 run_command=checked)
            final = self._lipdub_refine(project, root, state, assembled, audio, tmp,
                                        frames, fps, width, height, checked)
            shutil.copyfile(final, output)
            self._stage(root, state, "lip_check", "Lip-sync check…")
            try:
                from tara.lip_sync import diagnose_lip_sync
                sync = diagnose_lip_sync(output, check_cancel)
                state["lip_sync_check"] = sync
                if sync.get("status") == "diagnostic_only":
                    record_pipeline_stage(
                        state, "lip_check",
                        f"Lip-sync check: mouth offset {sync.get('offset_ms')}ms "
                        f"(positive = mouth late), correlation "
                        f"{sync.get('correlation')} (advisory).")
            except Exception as exc:  # advisory only, but never silent
                state["lip_sync_check"] = {"status": "unavailable", "reason": str(exc)[:250]}
                record_pipeline_stage(state, "lip_check",
                                      f"Lip-sync check unavailable: {str(exc)[:160]}")
            self._stage(root, state, "quality", "Verify final video and audio…")

    def _lipdub_refine(self, project, root, state, assembled, audio, tmp,
                       frames, fps, width, height, checked):
        """Character-pipeline LipDub finish for New Video assembly."""
        manifest = project.get("manifest") or {}
        from tara.production_contract import guard_model_route
        guard_model_route(manifest, "lipdub")
        if not pipeline_requirements(project, state)["lip_sync"]:
            # Not a speaking/lip-sync generation: no LipDub stage in the
            # snakeline or the operation log.
            return assembled
        self._stage(root, state, "lipdub", "Lip-sync refinement (LipDub)…")
        from tara.character_video import (LIPDUB_PREFER, build_lipdub_command,
                                          build_lipdub_prompt, error_summary,
                                          lipdub_dimensions, lipdub_lora_path,
                                          lipdub_model_pack, lipdub_padded_frames)
        model = selected_video_model(self.service.settings.data)
        lora = lipdub_lora_path(model) if LIPDUB_PREFER else None
        pack, gemma = lipdub_model_pack(model) if lora else (None, None)
        if lora is None or pack is None:
            record_pipeline_stage(
                state, "lipdub",
                "LipDub LoRA / LTX-2.3 pack not installed; keeping the "
                "audio-driven animation.")
            self._save(root, state)
            return assembled
        profiles = manifest.get("character_profiles") or []
        character = profiles[0] if profiles else {}
        duration = frames / fps
        padded = lipdub_padded_frames(frames)
        attempts = [lipdub_dimensions(width, height, 320, 576),
                    lipdub_dimensions(width, height, 256, 448)]
        if attempts[1] == attempts[0]:
            attempts = attempts[:1]
        runtime_python = Path(model["runtime_path"]).with_name("python")
        candidate = tmp / "lipdubbed.mp4"
        for index, (try_w, try_h) in enumerate(attempts):
            reference = tmp / f"lipdub-reference-{index}.mp4"
            try:
                checked(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(assembled),
                         "-vf", (f"scale={try_w}:{try_h}:flags=lanczos,"
                                 f"tpad=stop_mode=clone:stop_duration="
                                 f"{(padded - frames) / fps:.6f}"),
                         "-af", "apad", "-frames:v", str(padded),
                         "-t", f"{padded / fps:.6f}", "-r", str(fps),
                         "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                         "-pix_fmt", "yuv420p", "-c:a", "aac", str(reference)])
                candidate.unlink(missing_ok=True)
                checked(build_lipdub_command(
                    runtime_python, model, seed=4100, width=try_w, height=try_h,
                    output=candidate, prompt=build_lipdub_prompt(character),
                    reference_video=reference, lora=lora, pack=pack,
                    gemma=gemma, low_ram=True))
            except Exception as exc:
                record_pipeline_stage(
                    state, "lipdub",
                    f"LipDub attempt {index + 1} at {try_w}x{try_h} failed "
                    f"({error_summary(exc)})."
                    + (" Retrying smaller…" if index + 1 < len(attempts)
                       else " Keeping the audio-driven animation."))
                self._save(root, state)
                continue
            if not (candidate.is_file() and candidate.stat().st_size > 0):
                continue
            from tara.video_text_check import inspect_video_text, requested_apparel_text
            check = inspect_video_text(candidate, lambda: None,
                                       requested_apparel_text(manifest))
            if check.get("status") != "clear":
                record_pipeline_stage(state, "lipdub",
                                      "LipDub output failed the visible-text check; "
                                      "keeping the audio-driven animation.")
                self._save(root, state)
                return assembled
            refined = tmp / "lipdub-refined.mp4"
            command = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(candidate)]
            if audio:
                command += ["-i", str(audio), "-map", "0:v:0", "-map", "1:a:0"]
            command += ["-vf", f"scale={width}:{height}:flags=lanczos",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                        "-pix_fmt", "yuv420p", "-c:a", "aac",
                        "-frames:v", str(frames), "-r", str(fps),
                        "-t", f"{duration:.6f}", "-movflags", "+faststart",
                        str(refined)]
            checked(command)
            record_pipeline_stage(state, "lipdub",
                                  f"LipDub refinement complete at {try_w}x{try_h}.")
            self._save(root, state)
            return refined
        return assembled
