"""Local, reusable visual context for episodes based on library videos."""

from __future__ import annotations

import base64
import json
import math
import re
import subprocess
import tempfile
import uuid
from pathlib import Path

from tara.config import DATA_DIR
from tara.media_library import MediaLibrary
from tara.model_providers import LlamaCppProvider, OllamaProvider

_VISUAL_FIELDS = ("visual_style", "cast", "setting", "camera_and_pacing", "story_so_far")


def _response_text(result):
    message = result.get("message") if isinstance(result, dict) else None
    content = message.get("content") if isinstance(message, dict) else ""
    if not isinstance(content, str):
        return ""
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.S | re.I).strip()
    return re.sub(r"^\x60\x60\x60(?:json|text)?\s*|\s*\x60\x60\x60$", "", content, flags=re.I).strip()


def _visual_fields(text):
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {key: data[key].strip()[:3000] for key in _VISUAL_FIELDS
            if isinstance(data.get(key), str) and data[key].strip()}


def _describe_episode(provider, model, frames, times, directory):
    """Use a single contact sheet first; fall back to individual frames.

    Some local vision servers only handle one image per request reliably, and
    some return partial JSON even when given a JSON schema.
    """
    sheet = Path(directory) / "contact.jpg"
    inputs = [part for frame in frames for part in ("-i", str(frame))]
    if len(frames) == 4:
        layout = "0_0|w0_0|0_h0|w0_h0"
        try:
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *inputs, "-filter_complex",
                            f"xstack=inputs=4:layout={layout}", "-frames:v", "1", "-q:v", "3", "-y", str(sheet)],
                           capture_output=True, timeout=30, check=True)
        except (OSError, subprocess.SubprocessError):
            pass
    schema = {"type": "object", "properties": {key: {"type": "string"} for key in _VISUAL_FIELDS},
              "required": list(_VISUAL_FIELDS), "additionalProperties": False}
    base = {"model": model, "stream": False, "think": False, "keep_alive": "10m",
            "options": {"temperature": 0, "num_ctx": 16384, "num_predict": 900}}

    def ask(image, prompt, fmt=None):
        payload = {**base, "messages": [{"role": "user", "content": prompt,
                    "images": [base64.b64encode(image.read_bytes()).decode("ascii")]}]}
        if fmt is not None:
            payload["format"] = fmt
        return _response_text(provider.chat(payload, timeout=180))

    direction = ("These are chronological samples of one video, ordered left to right, top to bottom. "
                 "Describe only visible evidence for a new episode: visual_style (palette and lighting), "
                 "cast (appearance and clothing), setting (locations and props), camera_and_pacing "
                 "(framing and changes visible in samples), story_so_far (actions in order and final state). "
                 "Do not invent dialogue, identities, motion between samples, or sounds. ")
    if sheet.is_file():
        try:
            fields = _visual_fields(ask(sheet, direction + "Return the requested JSON fields.", schema))
            if fields.get("story_so_far"):
                return fields
        except (OSError, ValueError, RuntimeError):
            pass

    observations = []
    for frame, at in zip(frames, times):
        prompt = ("Describe this video frame in plain text: visible characters and clothing, setting, "
                  "objects, lighting, camera framing and action. Use only visible evidence. No JSON.")
        try:
            description = ask(frame, prompt)
        except (OSError, ValueError, RuntimeError):
            continue
        if description and not description.startswith(("{", "[")):
            observations.append((at, description[:900]))
    if len(observations) < 2 or not any(at == times[-1] for at, _ in observations):
        raise ValueError("The local vision model could not describe the sampled frames, including the ending. "
                         "Check that the video quality review model supports images and is running.")
    timeline = "\n".join(f"{at:.2f}s: {description}" for at, description in observations)
    return {"visual_style": "See the chronological observations in story_so_far.",
            "cast": "Use the visible character descriptions in story_so_far.",
            "setting": "Use the visible settings and props in story_so_far.",
            "camera_and_pacing": "Sampled frames only; motion and exact pacing are unverified.",
            "story_so_far": timeline[:3000]}


def brief_video_ids(data: dict) -> list[str]:
    raw = data.get("brief_reference_video_ids")
    if raw is None:
        source = str(data.get("episode_source_id") or "")
        raw = [source] if source else []
    import re
    if not isinstance(raw, list) or len(raw) > 5 or any(
        not isinstance(item, str) or not re.fullmatch(r"[a-f0-9]{32}", item) for item in raw
    ) or len(set(raw)) != len(raw):
        raise ValueError("Choose up to five valid reference videos from Tara's library.")
    return raw


def analyze_brief_images(settings, ids: list[str], media_library=None, instruction=None) -> list[dict]:
    """Describe each selected image and associate its response with its library ID."""
    if not ids:
        return []
    from tara.video import available_ollama_model_info, capability_model_catalog
    import re
    if not isinstance(ids, list) or len(ids) > 5 or any(
        not isinstance(item, str) or not re.fullmatch(r"[a-f0-9]{32}", item) for item in ids
    ) or len(set(ids)) != len(ids):
        raise ValueError("Choose up to five valid reference images.")
    library = media_library or MediaLibrary(DATA_DIR / "media-library")
    try:
        images = []
        for item_id in ids:
            item = library.get(item_id)
            located = library.locate(item_id, thumbnail=True)
            if not item or item["kind"] != "image" or not located:
                raise ValueError("A selected reference image is unavailable.")
            images.append(base64.b64encode(located[0].read_bytes()).decode("ascii"))
    finally:
        if media_library is None:
            library.close()
    catalog = capability_model_catalog(settings, available_ollama_model_info(settings))
    selected = next((c.get("selected", "") for c in catalog["capabilities"]
                     if c["id"] == "video_quality_review"), "")
    if not selected.startswith(("ollama:", "llama.cpp:")):
        raise ValueError("Select a local vision model for video quality review to analyze reference images.")
    model = selected.removeprefix("ollama:") if selected.startswith("ollama:") else selected
    host = (settings.data.get("llama_cpp_host") or "http://127.0.0.1:11435") if selected.startswith("llama.cpp:") else settings.ollama_host
    provider = LlamaCppProvider(host, model) if selected.startswith("llama.cpp:") else OllamaProvider(host)
    schema = {"type": "object", "properties": {"description": {"type": "string"}},
              "required": ["description"], "additionalProperties": False}
    descriptions = []
    for item_id, image in zip(ids, images):
        result = provider.chat({"model": model, "stream": False, "think": False, "format": schema, "keep_alive": "10m",
            "options": {"temperature": 0, "num_ctx": 16384, "num_predict": 700},
            "messages": [{"role": "user", "content": instruction or (
                "Describe this reference image for a video planner. Return a JSON object with a description string. "
                "Describe visible characters, clothing, setting, props, composition, palette and lighting. "
                "Use only observable details; do not invent identities or events."
            ), "images": [image]}]}, timeout=180)
        try:
            description = json.loads(result["message"]["content"])["description"]
            if not isinstance(description, str) or not description.strip():
                raise ValueError("Empty description")
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("The vision model could not describe a reference image. "
                             "Try again or remove the reference image.") from exc
        descriptions.append({"image_id": item_id, "description": description.strip()[:3000]})
    return descriptions


def analyze_episode_source(settings, source_id: str, media_library=None) -> dict:
    """Sample a source once and cache its visual description and guide frame locally."""
    from tara.video import available_ollama_model_info, capability_model_catalog

    library = media_library or MediaLibrary(DATA_DIR / "media-library")
    try:
        item = library.get(source_id)
        located = library.locate(source_id)
        if not item or item["kind"] != "video" or not located:
            raise ValueError("Choose an available video from Tara’s library.")
        source = located[0]
    finally:
        if media_library is None:
            library.close()

    cache = DATA_DIR / "episode-context"
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    record = cache / f"{source_id}.json"
    if record.is_file():
        try:
            cached = json.loads(record.read_text(encoding="utf-8"))
            if episode_guide_path(cached.get("guide_image_id", ""), media_library):
                return cached
        except (OSError, ValueError):
            pass

    catalog = capability_model_catalog(settings, available_ollama_model_info(settings))
    selected = next((c.get("selected", "") for c in catalog["capabilities"]
                     if c["id"] == "video_quality_review"), "")
    if not selected.startswith(("ollama:", "llama.cpp:")):
        raise ValueError("Select a local vision model for video quality review in Settings to analyze this video.")
    model = selected.removeprefix("ollama:") if selected.startswith("ollama:") else selected
    host = (settings.data.get("llama_cpp_host") or "http://127.0.0.1:11435") if selected.startswith("llama.cpp:") else settings.ollama_host
    provider = LlamaCppProvider(host, model) if selected.startswith("llama.cpp:") else OllamaProvider(host)
    try:
        probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                "-show_entries", "stream=duration,avg_frame_rate:format=duration", "-of", "json", str(source)],
                               capture_output=True, text=True, timeout=15, check=True)
        metadata = json.loads(probe.stdout)
        streams = metadata.get("streams") or []
        if not streams:
            raise ValueError("The selected file has no video stream.")
        duration = float(streams[0].get("duration") or metadata["format"]["duration"])
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("Invalid duration")
        from fractions import Fraction
        try:
            fps = float(Fraction(streams[0].get("avg_frame_rate") or "24"))
            if not math.isfinite(fps) or fps <= 0:
                fps = 24
        except (ValueError, ZeroDivisionError):
            fps = 24
        with tempfile.TemporaryDirectory(prefix="tara-episode-") as directory:
            frames, times = [], []
            last = max(0.0, duration - max(0.15, 2 / fps))
            for index, fraction in enumerate((0.0, 0.33, 0.67, 1.0)):
                timestamp = last * fraction
                frame = Path(directory) / f"{index}.jpg"
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(timestamp), "-i", str(source),
                                "-frames:v", "1", "-vf", "scale=512:512:force_original_aspect_ratio=decrease:force_divisible_by=2", "-q:v", "3", "-y", str(frame)],
                               capture_output=True, timeout=30, check=True)
                if frame.is_file():
                    frames.append(frame)
                    times.append(timestamp)
            if not frames:
                raise ValueError("No frames could be decoded")
            # Read selectable subtitles when present; never infer dialogue from images.
            subtitles = ""
            try:
                sub = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(source), "-map", "0:s:0", "-f", "srt", "-"],
                                     capture_output=True, text=True, timeout=20, check=False)
                if sub.returncode == 0:
                    subtitles = sub.stdout[:8000]
            except (OSError, subprocess.SubprocessError):
                pass
            profile = _describe_episode(provider, model, frames, times, directory)
            story = profile.get("story_so_far", "")
            profile = {key: profile.get(key) or "Unknown from the sampled frames." for key in _VISUAL_FIELDS}
            profile["story_so_far"] = story
            profile["audio_notes"] = ("Subtitle track (not verified speech): " + subtitles[:2500]
                                      if subtitles else "Unknown; audio was not analyzed.")
            context = {"source_id": source_id, "duration_seconds": duration,
                       "aspect_ratio": item.get("aspect_ratio") or "", "profile": profile,
                       "analysis_version": 2}
            # Register the guide as an image so the parallel renderer can resolve its asset hash.
            library = media_library or MediaLibrary(DATA_DIR / "media-library")
            try:
                guide = library.add_path(frames[len(frames) // 2], filename=f"Episode guide {source_id}.jpg", kind="image")
            finally:
                if media_library is None:
                    library.close()
            if not guide:
                raise ValueError("Tara could not save the episode guide image.")
            context["guide_image_id"] = guide["id"]
            temporary_record = record.with_name(f".{uuid.uuid4().hex}.json")
            temporary_record.write_text(json.dumps(context, ensure_ascii=False), encoding="utf-8")
            temporary_record.replace(record)
            return context
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError, RuntimeError) as exc:
        name = item.get("filename") or source_id
        raise ValueError(f"Tara could not analyze “{name}” locally: {exc}") from exc


def episode_guide_path(image_id: str, media_library=None) -> Path | None:
    if not image_id:
        return None
    library = media_library or MediaLibrary(DATA_DIR / "media-library")
    try:
        item = library.get(image_id)
        located = library.locate(image_id)
        return located[0] if item and item["kind"] == "image" and located else None
    finally:
        if media_library is None:
            library.close()
