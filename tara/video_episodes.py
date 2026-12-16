"""Local, reusable visual context for episodes based on library videos."""

from __future__ import annotations

import base64
import json
import math
import subprocess
import tempfile
import uuid
from pathlib import Path

from tara.config import DATA_DIR
from tara.media_library import MediaLibrary
from tara.model_providers import LlamaCppProvider, OllamaProvider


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


def analyze_brief_images(settings, ids: list[str], media_library=None) -> list[dict]:
    """Describe selected images together so the planner can relate their visual details."""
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
    result = provider.chat({"model": model, "stream": False, "think": False, "format": "json", "keep_alive": "10m",
        "options": {"temperature": 0, "num_ctx": 16384, "num_predict": 1800},
        "messages": [{"role": "user", "content": (
            f"Analyze these {len(images)} reference images in supplied order for a new video episode. "
            "Return JSON {images:[{description:string}]} with one concise observable description per image. "
            "Describe visible identities, clothing, setting, props, composition, palette and lighting. "
            "Avoid invented identities or events."
        ), "images": images}]}, timeout=180)
    try:
        rows = json.loads(result["message"]["content"])["images"]
        if not isinstance(rows, list) or len(rows) != len(ids) or any(
            not isinstance(row, dict) or not isinstance(row.get("description"), str) or not row["description"].strip()
            for row in rows
        ):
            raise ValueError("Incomplete image descriptions")
        return [{"image_id": item_id, "description": row["description"][:3000]} for item_id, row in zip(ids, rows)]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"The vision model could not describe the selected images: {exc}") from exc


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
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(source)],
                               capture_output=True, text=True, timeout=15, check=True)
        duration = float(json.loads(probe.stdout)["format"]["duration"])
        if not math.isfinite(duration) or duration <= 0:
            raise ValueError("Invalid duration")
        with tempfile.TemporaryDirectory(prefix="tara-episode-") as directory:
            frames = []
            for index in range(6):
                timestamp = duration * (index + 0.5) / 6
                frame = Path(directory) / f"{index}.jpg"
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", str(timestamp), "-i", str(source),
                                "-frames:v", "1", "-vf", "scale=768:768:force_original_aspect_ratio=decrease", "-q:v", "3", "-y", str(frame)],
                               capture_output=True, timeout=30, check=True)
                if frame.is_file():
                    frames.append(frame)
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
            result = provider.chat({"model": model, "stream": False, "think": False, "format": "json", "keep_alive": "10m",
                "options": {"temperature": 0, "num_ctx": 16384, "num_predict": 1200},
                "messages": [{"role": "user", "content": (
                    "Analyze these chronological samples from a video as reference for a new episode. "
                    "Return JSON with concise string fields: visual_style (palette, lighting, textures), "
                    "cast (distinct visible identities, clothing), setting (locations and props), "
                    "camera_and_pacing (framing and apparent shot rhythm), story_so_far (visible events and ending), "
                    "audio_notes (only from supplied subtitles, otherwise state unknown). "
                    "Describe observable evidence; do not invent dialogue or identities. "
                    f"Source duration: {duration:.2f}s. Available subtitles: {subtitles or 'none'}."
                ), "images": [base64.b64encode(frame.read_bytes()).decode("ascii") for frame in frames]}]}, timeout=180)
            profile = json.loads(result["message"]["content"])
            fields = ("visual_style", "cast", "setting", "camera_and_pacing", "story_so_far", "audio_notes")
            if not isinstance(profile, dict) or any(not isinstance(profile.get(key), str) or not profile[key].strip() for key in fields):
                raise ValueError("The vision model returned an incomplete description.")
            context = {"source_id": source_id, "duration_seconds": duration,
                       "aspect_ratio": item["aspect_ratio"], "profile": {key: profile[key][:3000] for key in fields}}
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
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"Tara could not analyze this video locally: {exc}") from exc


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
