"""Conversation and permission service used by Tara's native desktop UI."""

from __future__ import annotations

from tara.diagnostics import log_exception, log_event
from tara.video_rules import rule_type_for_manifest

import hashlib
import json
import math
import os
import re
import queue
import secrets
import shutil
import signal
import pty
import select
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlparse

from tara.agent import Agent
from tara.attachments import prepare_attachments
from tara.config import DATA_DIR, Settings
from tara.artifacts import discard_chat_artifacts
from tara.memory import Memory
from tara.mcp import MCPClient, MCPError, validate_server_url
from tara.languages import LANGUAGES, detect_language_switch, language as get_language, voice_preview_phrases
from tara.model_discovery import PERMISSIVE_LICENSES, discover_open_model_candidates
from tara.policy import FolderPolicy
from tara.tools import _ReadableText, _read_public_url, clean_web_output, display_public_url, redact_trace_text, web_trace_summary
from tara.voice import Voice, ffmpeg_executable, installed_macos_voices
from tara.speaker import model_status
from tara.speaker import SherpaOnnxSpeakerEmbeddingProvider
from tara.speech_providers import SpeakerEmbeddingProvider
from tara.context_window import context_window_options, ollama_model_context_limit
from tara.model_providers import LlamaCppProvider, OllamaProvider, llama_cpp_models, ollama_for, provider_for_model
from tara.video import (
    DEFAULT_GEMMA_MODEL,
    DEFAULT_LTX_CLI,
    DEFAULT_LTX_MODEL,
    DEFAULT_LTX25_MODEL,
    VideoProjects,
    _attach_video_character_profiles,
    acknowledge_model_terms,
    available_ollama_model_info,
    available_ollama_models,
    capability_model_catalog,
    create_project,
    delete_video_character,
    move_video_character_to_bin,
    restore_video_character,
    permanently_delete_video_character,
    video_character_bin,
    generate_video_prompt,
    generate_video_story_plan,
    validate_video_rules,
    model_registry,
    model_setup_catalog,
    system_specifications,
    save_video_settings,
    save_video_character,
    save_capability_models,
    video_characters,
    resolve_character_references,
    resolve_brief_references,
    resolve_episode_reference,
    render_video_story_plan,
    selected_video_model,
    video_retake_command,
    video_generation_command,
    video_dimensions,
    video_section_update_command,
    video_frame_count,
    video_output_frame_count,
    video_cast_context,
    build_subtitle_track,
    subtitle_track_score,
    validate_webvtt,
)
from tara.video_review import PROMPT_MATCH_THRESHOLD, VideoReviewError, anomaly_windows, replace_best_regions, review_video_file, review_coverage_complete, score_for_window, stitch_best_regions, transition_passes_approval
from tara.video_tracks import ensure_selectable_tracks
from tara.subtitles import validate_srt, write_srt_sidecar

MAX_TEXT = 20_000
VIDEO_MEDIA_SUFFIXES = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".wav", ".mp3", ".m4a", ".aac", ".flac", ".ogg", ".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}


class UnknownSpeakerError(ValueError):
    pass


class VideoJobCancelled(RuntimeError):
    """Internal control flow used when a user cancels a local video job."""


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _path_is_within(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _parse_frame_rate(value: str | None, fallback: int) -> int:
    try:
        numerator, denominator = (int(part) for part in str(value).split("/", 1))
        return max(1, round(numerator / denominator)) if denominator else fallback
    except (TypeError, ValueError, ZeroDivisionError):
        return fallback


def _record_subtitle_review(quality_review: dict) -> None:
    """Record detected or unverified overlays without discarding the export."""
    transitions = quality_review.get("transitions") if isinstance(quality_review, dict) else None
    valid_rows = [row for row in transitions if isinstance(row, dict)] if isinstance(transitions, list) else []
    burned_rows = [row for row in valid_rows if row.get("burned_subtitles") is True]
    if burned_rows:
        evidence = "; ".join(str(row.get("text_overlay_evidence") or row.get("evidence") or "subtitle-like text detected") for row in burned_rows[:4])
        quality_review["subtitle_free_review_status"] = "attention"
        quality_review["subtitle_free_review_note"] = "Possible burned captions: " + evidence[:600]
        return
    fully_checked = bool(valid_rows) and quality_review.get("status") != "unavailable" and all(isinstance(row.get("burned_subtitles"), bool) for row in valid_rows)
    if not fully_checked:
        quality_review["subtitle_free_review_status"] = "unavailable"
        quality_review["subtitle_free_review_note"] = "The visual reviewer could not verify every frame; captions remain a separate selectable track."


def _record_video_review(quality_review: dict, approval_percent: int | None = None) -> None:
    """Keep review findings and timestamps for later repairs."""
    threshold = approval_percent if approval_percent is not None else quality_review.get("approval_percent")
    if isinstance(threshold, bool) or not isinstance(threshold, int) or not 0 <= threshold <= 100:
        threshold = 95
    transitions = quality_review.get("transitions")
    frames_checked = quality_review.get("frames_checked")
    expected_pairs = frames_checked - 1 if isinstance(frames_checked, int) and not isinstance(frames_checked, bool) else -1
    complete = review_coverage_complete(quality_review)
    rows = transitions if isinstance(transitions, list) else []
    rejected = [item for item in rows if not transition_passes_approval(item, threshold)]
    fps = max(1, int(quality_review.get("frame_rate") or 1))
    count = quality_review.get("frame_count", frames_checked)
    count = count if isinstance(count, int) and count > 0 else 0
    quality_review["unapproved_timestamps"] = [
        {"start_seconds": max(0, int(row.get("frame", 0)) - 1) / fps,
         "end_seconds": min(count, int(row.get("frame", 0)) + 1) / fps}
        for row in rejected if isinstance(row, dict) and count > 0
    ]
    quality_review["unapproved_count"] = len(rejected)
    quality_review["review_complete"] = complete
    quality_review["approved"] = complete and not rejected and quality_review.get("status") in {"passed", "repaired"}
    if not quality_review["approved"] and quality_review.get("status") != "unavailable":
        quality_review["status"] = "attention"
    quality_review["adjusted_timestamps"] = [
        {"start_seconds": int(r["start_pixel_frame"]) / fps, "end_seconds": int(r["end_pixel_frame"]) / fps}
        for r in quality_review.get("best_regions", []) if "start_pixel_frame" in r and "end_pixel_frame" in r
    ]


def _video_export_context(project: dict, export: dict) -> dict:
    """Use the generation settings saved with this version when planning repairs."""
    snapshot = export.get("generation_snapshot")
    if not isinstance(snapshot, dict):
        return project
    result = dict(project)
    for key in ("prompt", "target_duration", "aspect_ratio", "frame_rate"):
        if snapshot.get(key) is not None:
            result[key] = snapshot[key]
    if isinstance(snapshot.get("manifest"), dict):
        result["manifest"] = {**snapshot["manifest"], "exports": project["manifest"].get("exports", [])}
    return result


VIDEO_PIPELINE_STEPS = (
    ("prepare", "Prepare project"),
    ("load_model", "Load video model"),
    ("render", "Generate video frames"),
    ("review", "Review video"),
    ("export", "Finalize export"),
)


def _video_generation_baseline(width: int, height: int, frame_count: int, frame_rate: int) -> tuple[float, float] | None:
    """Estimate render and post-render time from prior runs of comparable work."""
    log_path = DATA_DIR / "video-generation-runs.jsonl"
    if not log_path.is_file():
        return None
    try:
        rows = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()[-500:] if line.strip()]
    except (OSError, json.JSONDecodeError):
        log_exception("service", "_video_generation_baseline:except:195")
        return None
    starts: dict[str, dict] = {}
    candidates: list[tuple[float, float, int]] = []
    target_work = max(1.0, width * height * frame_count)
    for row in rows:
        job_id = row.get("job_id")
        if not isinstance(job_id, str):
            continue
        if row.get("event") == "generation_started":
            starts[job_id] = row
        elif row.get("event") == "generation_complete":
            start = starts.get(job_id)
            stages = row.get("stage_seconds") if isinstance(row.get("stage_seconds"), dict) else {}
            render_seconds = float(stages.get("ltx_render") or 0)
            total_seconds = float(row.get("total_seconds") or 0)
            if not start or render_seconds <= 0 or total_seconds < render_seconds:
                continue
            try:
                old_frame_count = int(start.get("frame_count") or video_frame_count(
                    float(start.get("project_duration_seconds", 0)), int(start.get("frame_rate", 0)),
                ))
                old_work = max(1.0, int(start.get("width", 0)) * int(start.get("height", 0)) * old_frame_count)
                old_scale = target_work / old_work
                # Prefer matching output dimensions; fall back to scaled history when needed.
                match_weight = 1 if (int(start.get("width", 0)), int(start.get("height", 0))) == (width, height) else 2
                candidates.append((render_seconds * old_scale, max(0.0, total_seconds - render_seconds) * old_scale, match_weight))
            except (TypeError, ValueError, ZeroDivisionError):
                log_exception("service", "_video_generation_baseline:except:222")
                continue
    if not candidates:
        return None
    exact = [item for item in candidates if item[2] == 1]
    selected = (exact or candidates)[-8:]
    return statistics.median(item[0] for item in selected), statistics.median(item[1] for item in selected)


def _parse_duration_seconds(value: str) -> float | None:
    tqdm_eta = re.search(r"<\s*(?:(\d+):)?(\d{1,2}):(\d{2}(?:\.\d+)?)", value)
    if tqdm_eta:
        hours = int(tqdm_eta.group(1) or 0)
        return hours * 3600 + int(tqdm_eta.group(2)) * 60 + float(tqdm_eta.group(3))
    parts = re.findall(r"(\d+(?:\.\d+)?)\s*(h|hr|hours?|m|min|minutes?|s|sec|seconds?)", value, re.I)
    if not parts:
        return None
    seconds = 0.0
    for raw, unit in parts:
        unit = unit.lower()
        seconds += float(raw) * (3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1)
    return seconds


def _format_elapsed(seconds: float) -> str:
    whole = max(0, int(round(seconds)))
    hours, remainder = divmod(whole, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours} hr {minutes} min {seconds} sec"
    if minutes:
        return f"{minutes} min {seconds} sec"
    return f"{seconds} sec"


def _process_resource_stats(pid: int) -> dict | None:
    """Read a process's resident memory and accumulated CPU time without a new dependency."""
    try:
        result = subprocess.run(
            ["ps", "-o", "time=", "-o", "rss=", "-p", str(int(pid))],
            capture_output=True, text=True, timeout=2, check=False,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return None
        fields = result.stdout.split()
        if len(fields) < 2:
            return None
        cpu_text, rss_kb = fields[0], int(fields[1])
        parts = cpu_text.split(":")
        cpu_seconds = float(parts[-1])
        if len(parts) >= 2:
            cpu_seconds += int(parts[-2]) * 60
        if len(parts) >= 3:
            cpu_seconds += int(parts[-3]) * 3600
        return {"cpu_seconds": cpu_seconds, "rss_mb": round(rss_kb / 1024, 1)}
    except (OSError, subprocess.SubprocessError, TypeError, ValueError, IndexError):
        return None


def _system_memory_snapshot() -> dict:
    """Return total RAM and an explicitly approximate available-memory estimate."""
    snapshot: dict[str, int | str | None] = {
        "total_mb": None,
        "available_estimate_mb": None,
        "availability_method": "unavailable",
    }
    try:
        page_size = int(os.sysconf("SC_PAGE_SIZE"))
        total_pages = int(os.sysconf("SC_PHYS_PAGES"))
        snapshot["total_mb"] = round(page_size * total_pages / (1024 * 1024))
    except (OSError, ValueError, AttributeError):
        pass
    if sys.platform == "darwin":
        try:
            result = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=2, check=False)
            page_match = re.search(r"page size of (\d+) bytes", result.stdout)
            page_size = int(page_match.group(1)) if page_match else int(os.sysconf("SC_PAGE_SIZE"))
            page_labels = {"Pages free", "Pages inactive", "Pages speculative", "Pages purgeable"}
            available_pages = 0
            for line in result.stdout.splitlines():
                label, sep, raw = line.partition(":")
                if sep and label.strip() in page_labels:
                    match = re.search(r"([\d.]+)", raw)
                    if match:
                        available_pages += int(float(match.group(1)))
            if result.returncode == 0:
                snapshot["available_estimate_mb"] = round(available_pages * page_size / (1024 * 1024))
                snapshot["availability_method"] = "vm_stat free+inactive+speculative+purgeable pages; approximate"
        except (OSError, subprocess.SubprocessError, ValueError, AttributeError):
            pass
    return snapshot


def _video_pipeline_state(phase: str, percent: int, skip_review: bool = False) -> list[dict]:
    if phase == "failed":
        active_index = min(4, max(0, next((index for index, boundary in enumerate((5, 11, 77, 92, 100)) if percent < boundary), 4)))
    elif phase == "cancelled":
        active_index = min(4, max(0, next((index for index, boundary in enumerate((5, 11, 77, 92, 100)) if percent < boundary), 4)))
    else:
        active_index = next((index for index, (key, _label) in enumerate(VIDEO_PIPELINE_STEPS) if key == phase), len(VIDEO_PIPELINE_STEPS))
    return [
        {"id": key, "label": label, "status": "skipped" if skip_review and key == "review" else "complete" if index < active_index or phase == "complete" else "failed" if index == active_index and phase == "failed" else "cancelled" if index == active_index and phase == "cancelled" else "active" if index == active_index else "waiting"}
        for index, (key, label) in enumerate(VIDEO_PIPELINE_STEPS)
    ]


def _project_subtitles_enabled(project: dict) -> bool:
    manifest = project.get("manifest") if isinstance(project.get("manifest"), dict) else {}
    if manifest.get("character_video"):
        return False
    if "subtitles_requested" in manifest:
        return bool(manifest.get("subtitles_requested"))
    story_plan = manifest.get("story_plan") if isinstance(manifest.get("story_plan"), dict) else {}
    dialogues = story_plan.get("dialogues") if isinstance(story_plan.get("dialogues"), list) else []
    return bool(manifest.get("narration_requested") or any(isinstance(item, dict) and str(item.get("text") or "").strip() for item in dialogues))


def _subtitle_track_has_cues(subtitle_track: str) -> bool:
    """Return whether a WebVTT track contains timed captions, not just its header."""
    return any("-->" in line for line in subtitle_track.splitlines())


def _application_location() -> Path:
    executable = Path(sys.executable).resolve()
    for parent in (executable, *executable.parents):
        if parent.suffix.lower() == ".app":
            return parent
    return executable.parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]


def _llama_server_executable(settings: Settings | None = None) -> Path | None:
    """Resolve the configured, Tauri-packaged, or PATH llama.cpp server."""
    binary = "llama-server.exe" if os.name == "nt" else "llama-server"
    configured = str((settings.data.get("llama_server_path") if settings else "") or "").strip()
    candidates = [configured, os.environ.get("TARA_LLAMA_SERVER", ""), shutil.which("llama-server") or ""]
    if getattr(sys, "frozen", False):
        app = _application_location()
        resources = app / "Contents" / "Resources" if app.suffix.lower() == ".app" else app / "resources"
        candidates.append(str(resources / "llama" / binary))
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate).expanduser()
        if path.is_file():
            return path
    return None


class ChatService:
    def __init__(self, settings: Settings, *, speaker_provider: SpeakerEmbeddingProvider | None = None):
        self.settings = settings
        self.speaker_provider = speaker_provider or SherpaOnnxSpeakerEmbeddingProvider()
        self.model_provider = provider_for_model(settings)
        self.video_projects = VideoProjects(DATA_DIR / "video-projects.sqlite")
        self.response_mode = settings.data.get("response_mode", "casual")
        if self.response_mode not in {"casual", "formal"}:
            self.response_mode = "casual"
        self.voice_input_mode = str(settings.data.get("voice_input_mode", "profiles"))
        if self.voice_input_mode not in {"profiles", "open"}:
            self.voice_input_mode = "profiles"
        self.lock = threading.RLock()
        self.jobs: dict[str, dict] = {}
        self.video_jobs: dict[str, dict] = {}
        self._video_queue = []
        self._video_queue_condition = threading.Condition(self.lock)
        self._video_slot_busy = False
        from tara.video_job_store import VideoJobStore
        self._video_job_store = VideoJobStore(DATA_DIR / "video-jobs.sqlite")
        self.model_install_state_path = DATA_DIR / "model-installs.json"
        self.model_install_jobs: dict[str, dict] = self._load_model_install_jobs()
        self._model_install_processes: dict[str, subprocess.Popen] = {}
        self._video_processes: dict[str, subprocess.Popen] = {}
        self._video_run_metrics: dict[str, dict] = {}
        self._model_discovery_running = False
        self.confirmations: dict[str, dict] = {}
        self.stopping = False
        self.active_profile_id = ""
        self.default_user_id = "default"
        self.active_language = str(settings.data.get("active_language", "en"))
        if self.active_language not in LANGUAGES:
            self.active_language = "en"
        self.server = None
        self._enrollment_tokens: dict[str, tuple[str, str, str, float, bool, bool]] = {}
        self._recover_interrupted_video_jobs()
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            profile = memory.default_speaker_profile()
            if profile:
                self.default_user_id = profile["id"]
                self.active_profile_id = profile["id"] if profile["enrolled"] else ""
                memory.move_default_user_data(self.default_user_id)
            if self.voice_input_mode == "open":
                self.active_profile_id = ""
        finally:
            memory.close()
        self._mark_interrupted_model_installs()
        # Packaged desktop launches perform an overdue scan in the background;
        # source/API sessions trigger it when discovery settings are opened.
        if getattr(sys, "frozen", False) and os.environ.get("TARA_TAURI_WORKER") != "1":
            self.model_discovery_snapshot()

    def set_speech_output_mode(self, mode: str) -> str:
        if mode not in {"always", "voice_only"}:
            raise ValueError("Choose whether Tara always speaks or speaks only during voice conversations.")
        with self.lock:
            self.settings.data["speech_output_mode"] = mode
            self.settings.save()
        return mode

    def set_theme(self, theme: str) -> str:
        if theme not in {"light", "dark", "system"}:
            raise ValueError("Choose Light, Dark, or System theme.")
        with self.lock:
            self.settings.data["theme"] = theme
            self.settings.save()
        return theme

    def set_response_mode(self, mode: str) -> str:
        if mode not in {"casual", "formal"}:
            raise ValueError("Choose casual or formal reply style.")
        with self.lock:
            self.response_mode = mode
            self.settings.data["response_mode"] = mode
            self.settings.save()
        return mode

    def _model_context_limit(self, model_name: str | None = None) -> int | None:
        name = model_name or self.settings.model
        limit = (provider_for_model(self.settings, name).context_limit(name)
                 if str(name).startswith("llama.cpp:")
                 else ollama_model_context_limit(self.settings.ollama_host, name))
        try:
            curated = next((item for item in model_setup_catalog(self.settings.data).get("text_models", []) if item.get("name") == name), None)
            recommended_limit = int(curated.get("recommended_context_window") or 0) if curated else 0
        except (OSError, RuntimeError, TypeError, ValueError):
            recommended_limit = 0
        if recommended_limit > 0:
            return min(limit, recommended_limit) if limit else recommended_limit
        return limit

    def _model_provider_host(self, model_name: str | None = None) -> str:
        name = model_name or self.settings.model
        if str(name).startswith("llama.cpp:"):
            return str(self.settings.data.get("llama_cpp_host") or "http://127.0.0.1:11435")
        return self.settings.ollama_host

    def set_context_settings(self, data: dict) -> dict:
        model_limit = self._model_context_limit()
        windows = set(context_window_options(model_limit, self.settings.context_window))
        try:
            window = int(data.get("context_window"))
        except (TypeError, ValueError):
            raise ValueError("Choose a supported context window.")
        history = str(data.get("conversation_history_limit", "all"))
        if window not in windows:
            suffix = f" for {self.settings.model} (maximum {model_limit:,} tokens)" if model_limit else " for the active model"
            raise ValueError("Choose a context window supported" + suffix + ".")
        if history not in {"all", "6", "12", "24"}:
            raise ValueError("Choose a supported conversation history range.")
        with self.lock:
            self.settings.data["context_window"] = window
            self.settings.data["context_window_preference"] = window
            self.settings.data["conversation_history_limit"] = history
            self.settings.save()
        return {"context_window": window, "context_window_model_limit": model_limit, "conversation_history_limit": history}

    def _adapt_context_window_to_active_model(self, *, persist: bool = True) -> int | None:
        """Clamp the effective window to the active model while retaining the user's preference."""
        limit = self._model_context_limit()
        if limit is None:
            return None
        preferred_value = self.settings.data.get("context_window_preference")
        preferred = int(preferred_value or self.settings.context_window)
        effective = min(preferred, limit)
        if persist:
            if preferred_value is None:
                self.settings.data["context_window_preference"] = preferred
            if self.settings.data.get("context_window") != effective or preferred_value is None:
                self.settings.data["context_window"] = effective
                self.settings.save()
        return limit

    def set_voice_input_mode(self, mode: str, password: str) -> str:
        if mode not in {"profiles", "open"}:
            raise ValueError("Choose profile matching or open voice input mode.")
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.verify_admin_password(password):
                raise ValueError("The admin password is incorrect.")
            profile = memory.default_speaker_profile()
        finally:
            memory.close()
        self.voice_input_mode = mode
        self.settings.data["voice_input_mode"] = mode
        if mode == "open":
            self.active_profile_id = ""
        else:
            self.active_profile_id = profile["id"] if profile and profile["enrolled"] else ""
        self.settings.data["active_language"] = self.active_language
        self.settings.save()
        return mode

    def settings_snapshot(self) -> dict:
        context_limit = self._adapt_context_window_to_active_model(persist=False)
        video_models = model_registry(self.settings.data)
        # Model usage is checked only when the user opens AI models. Settings
        # refreshes elsewhere must not poll Ollama's loaded-model endpoint.
        model_setup = self.model_setup_snapshot(check_usage=False)
        runtime_health = self.health()
        video_model_files_ready = any(
            item.get("weights_available") and item.get("text_encoder_available")
            for item in video_models if item.get("id") in {"ltx23_mlx_q4", "ltx25_mlx_q8"}
        )
        video_runtime_ready = any(
            item.get("runtime_available")
            for item in video_models if item.get("id") in {"ltx23_mlx_q4", "ltx25_mlx_q8"}
        )
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            model_path = str(self.settings.data.get("speaker_verification_model", ""))
            installed = installed_macos_voices()
            return {
                "approvals": memory.approvals(),
                "web_permissions": memory.web_permissions(),
                "web_search": {
                    "provider": self.settings.data.get("web_search_provider", "google"),
                    "country": self.settings.data.get("web_search_country", "IN"),
                    "google_cx": self.settings.data.get("web_search_google_cx", ""),
                    "google_configured": bool(self.settings.data.get("web_search_google_key_configured", False)),
                    "brave_configured": bool(self.settings.data.get("web_search_brave_key_configured", False)),
                },
                "skills": memory.skills(),
                "mcp_servers": self.mcp_server_status(),
                "voices": [
                    {
                        **voice,
                        "preview_label": voice_preview_phrases(voice["name"], voice["locale"])[1],
                    }
                    for voice in memory.voice_library(installed)
                ],
                "primary_voice": memory.primary_voice_profile(),
                "speaker_profiles": memory.speaker_profiles(),
                "admin": memory.admin_status(),
                "languages": LANGUAGES,
                "primary_profile_id": next((p["id"] for p in memory.speaker_profiles() if p["is_primary"]), ""),
                "active_profile_id": self.active_profile_id,
                "speech_recognition_language": self.active_language,
                "voice_input_mode": self.voice_input_mode,
                "speaker_model": model_status(model_path),
                "application_location": str(_application_location()),
                "platform": sys.platform,
                "runtime_location": str(_application_location() / "Contents" / "Frameworks"),
                "runtime_package_path": str(DATA_DIR / "runtime"),
                "python_runtime_version": f"{sys.version_info.major}.{sys.version_info.minor}",
                "model_directory": str(DATA_DIR / "models"),
                "selected_voice": self.settings.voice_name,
                "speech_output_mode": self.settings.data.get("speech_output_mode", "always"),
                "theme": self.settings.data.get("theme", "system"),
                "context_window": min(
                    int(self.settings.data.get("context_window_preference") or self.settings.context_window),
                    context_limit,
                ) if context_limit else self.settings.context_window,
                "context_window_preference": int(self.settings.data.get("context_window_preference") or self.settings.context_window),
                "context_window_model_limit": context_limit,
                "context_window_options": context_window_options(context_limit, self.settings.context_window),
                "conversation_history_limit": self.settings.data.get("conversation_history_limit", "all"),
                "output_directories": self.settings.output_directories,
                "image_generation_url": self.settings.image_generation_url,
                "video_models": video_models,
                "model_setup": model_setup,
                "software_readiness": {
                    "local_model_provider": {
                        "ready": bool(runtime_health.get("ollama_ready") or runtime_health.get("llama_cpp_ready")),
                        "provider": runtime_health.get("model_provider", ""),
                        "model": runtime_health.get("model", ""),
                        "ollama_installed": bool(runtime_health.get("ollama_installed")),
                        "llama_cpp_installed": bool(runtime_health.get("llama_cpp_installed")),
                    },
                    "media_tools": {
                        "ready": bool(ffmpeg_executable() and shutil.which("ffprobe")),
                        "ffmpeg": bool(ffmpeg_executable()),
                        "ffprobe": bool(shutil.which("ffprobe")),
                    },
                    "video_runtime": {"ready": video_runtime_ready},
                    "video_model_files": {"ready": video_model_files_ready},
                },
                "ai_model_capabilities": capability_model_catalog(self.settings, available_ollama_model_info(self.settings)),
                "video_working_directory": str(Path(self.settings.data.get("video_working_directory") or DATA_DIR / "video-work").expanduser()),
                "ltx_model_path": str(self.settings.data.get("ltx_model_path") or DEFAULT_LTX_MODEL),
                "ltx_runtime_path": str(self.settings.data.get("ltx_runtime_path") or DEFAULT_LTX_CLI),
                "ltx_text_encoder_path": str(self.settings.data.get("ltx_text_encoder_path") or DEFAULT_GEMMA_MODEL),
                "ltx_terms_acknowledged": bool(self.settings.data.get("ltx_terms_acknowledged")),
            }
        finally:
            memory.close()

    def model_discovery_snapshot(self) -> dict:
        """Return discovery preferences and kick off an overdue monthly scan."""
        enabled = self.settings.data.get("model_discovery_enabled", True) is True
        interval = self.settings.data.get("model_discovery_interval_days", 30)
        if isinstance(interval, bool) or not isinstance(interval, int) or not 1 <= interval <= 365:
            interval = 30
        last_checked = self.settings.data.get("model_discovery_last_checked_at", "")
        try:
            discovery_schema = int(self.settings.data.get("model_discovery_schema", 0) or 0)
        except (TypeError, ValueError):
            discovery_schema = 0
        due = not last_checked or discovery_schema < 2
        if last_checked:
            try:
                checked = datetime.fromisoformat(str(last_checked).replace("Z", "+00:00"))
                if checked.tzinfo is None:
                    checked = checked.replace(tzinfo=timezone.utc)
                due = (datetime.now(timezone.utc) - checked).total_seconds() >= interval * 86400
            except (TypeError, ValueError):
                due = True
        if enabled and due and os.environ.get("TARA_TAURI_WORKER") != "1":
            self._start_model_discovery()
        return {
            "enabled": enabled,
            "interval_days": interval,
            "last_checked_at": last_checked,
            "status": self.settings.data.get("model_discovery_status", "not_checked"),
            "report": self.settings.data.get("model_discovery_report"),
            "specifications": system_specifications(),
            "installed_models": available_ollama_models(self.settings),
            "ollama_installed": bool(shutil.which("ollama") or Path("/opt/homebrew/bin/ollama").is_file() or Path("/usr/local/bin/ollama").is_file() or Path("/Applications/Ollama.app/Contents/Resources/ollama").is_file()),
            "llama_cpp_installed": _llama_server_executable(self.settings) is not None,
            "llama_cpp_models": llama_cpp_models(self.settings),
            "running": self._model_discovery_running,
        }

    def set_model_discovery(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Provide a monthly model discovery action.")
        action = str(data.get("action") or "")
        if action == "pause":
            self.settings.data["model_discovery_enabled"] = False
            self.settings.data["model_discovery_status"] = "paused"
            self.settings.save()
        elif action == "resume":
            self.settings.data["model_discovery_enabled"] = True
            self.settings.save()
        elif action == "skip":
            self.settings.data["model_discovery_last_checked_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            self.settings.data["model_discovery_status"] = "skipped"
            self.settings.save()
        elif action == "check_now":
            self._start_model_discovery(force=True)
        elif action == "set_interval":
            interval = data.get("interval_days")
            if isinstance(interval, bool) or not isinstance(interval, int) or not 1 <= interval <= 365:
                raise ValueError("Choose a discovery interval from 1 to 365 days.")
            self.settings.data["model_discovery_interval_days"] = interval
            self.settings.save()
        else:
            raise ValueError("Choose check_now, pause, resume, skip, or set_interval.")
        return self.model_discovery_snapshot()

    def store_model_discovery_report(self, report: dict) -> dict:
        """Persist a catalog report fetched by the Rust network broker."""
        if not isinstance(report, dict) or not isinstance(report.get("candidates"), list):
            raise ValueError("Tara received an invalid model catalog report.")
        candidates = [item for item in report["candidates"] if isinstance(item, dict)]
        if len(candidates) > 500:
            raise ValueError("Tara received too many model catalog results.")
        safe_report = {
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "source": "Hugging Face Hub public model API (fetched through Tara's Rust broker)",
            "source_urls": [url for url in report.get("source_urls", []) if isinstance(url, str) and url.startswith("https://huggingface.co/api/models?")][:9],
            "candidates": candidates,
            "errors": [item for item in report.get("errors", []) if isinstance(item, dict)][:7],
            "notice": "License tags, popularity, and recency are catalog metadata, not proof of quality or Tara compatibility. Verify each model card and license before use.",
        }
        for candidate in safe_report["candidates"]:
            for variant in candidate.get("gguf_variants", []):
                if not isinstance(variant, dict):
                    continue
                size = max(0, int(variant.get("size_bytes") or candidate.get("estimated_storage_bytes") or 0))
                variant["size_bytes"] = size
                variant["download_gb"] = round(size / (1024 ** 3), 1) if size else None
                variant["minimum_memory_gb"] = max(4, int(size / (1024 ** 3) * 1.25 + 2.99)) if size else None
        with self.lock:
            self.settings.data["model_discovery_report"] = safe_report
            self.settings.data["model_discovery_schema"] = 3
            self.settings.data["model_discovery_last_checked_at"] = safe_report["checked_at"]
            self.settings.data["model_discovery_status"] = "partial" if safe_report["errors"] else "complete"
            self.settings.data.pop("model_discovery_error", None)
            self.settings.save()
        return self.model_discovery_snapshot()

    def model_gguf_install_plan(self, data: dict) -> dict:
        """Resolve an install request against the last Rust-fetched Hub report."""
        if not isinstance(data, dict) or data.get("accepted_terms") is not True:
            raise ValueError("Review the model card and license and confirm before downloading.")
        repo = str(data.get("repo") or "").strip()
        quant = str(data.get("quant") or "").upper()
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            raise ValueError("Choose a valid Hugging Face model repository.")
        if not re.fullmatch(r"(?:Q[2-8](?:_K(?:_[SML])?|_[0-9])|IQ[1-4]_[A-Z]{1,3})", quant):
            raise ValueError("Choose a supported GGUF quantization from the catalog.")
        report = self.settings.data.get("model_discovery_report") or {}
        candidate = next((item for item in report.get("candidates", []) if item.get("id") == repo and item.get("task") in {"Text generation", "Image-text-to-text"}), None)
        variant = next((item for item in (candidate or {}).get("gguf_variants", []) if item.get("quant") == quant), None)
        if not candidate or candidate.get("license") not in PERMISSIVE_LICENSES or not variant:
            raise ValueError("This model is not in Tara's latest verified, permissively licensed GGUF catalog. Refresh discovery and review its model card.")
        files = variant.get("files") if isinstance(variant.get("files"), list) else []
        if not files or any(not isinstance(item, dict) or not item.get("sha256") for item in files):
            raise ValueError("The Hub did not publish SHA-256 metadata for every GGUF file, so Tara cannot verify this download.")
        vision = data.get("vision") is True
        projectors = candidate.get("vision_projectors") if isinstance(candidate.get("vision_projectors"), list) else []
        projector = next((item for item in projectors if isinstance(item, dict) and item.get("sha256")), None) if vision else None
        if vision and not projector:
            raise ValueError("This repository does not include a verified llama.cpp vision projector.")
        specs = system_specifications()
        size_bytes = int(variant.get("size_bytes") or 0) + int((projector or {}).get("size_bytes") or 0)
        size_gb = max(0.1, round(size_bytes / (1024 ** 3), 1))
        minimum_memory = max(4, int(size_gb * 1.25 + 2.99))
        if specs["memory_gb"] < minimum_memory:
            raise ValueError(f"This model needs about {minimum_memory} GB memory; this device has {specs['memory_gb']} GB.")
        if specs["free_disk_gb"] < size_gb + 2:
            raise ValueError(f"This model needs about {size_gb + 2} GB free disk space.")
        if not (os.environ.get("TARA_LLAMA_SERVER") and Path(os.environ["TARA_LLAMA_SERVER"]).is_file()) and not shutil.which("llama-server"):
            raise ValueError("Tara's bundled llama.cpp runtime is missing. Reinstall the current Tara build and try again.")
        model_id = f"{repo.replace('/', '--')}-{quant.lower()}"
        if any(item.get("id") == model_id for item in llama_cpp_models(self.settings)):
            raise ValueError("This GGUF model is already installed in llama.cpp.")
        output = Path.home() / ".tara" / "models" / "llama_cpp" / model_id
        if os.environ.get("TARA_DATA_DIR"):
            output = Path(os.environ["TARA_DATA_DIR"]).expanduser() / "models" / "llama_cpp" / model_id
        return {"id": model_id, "repo": repo, "quant": quant, "name": f"{repo} · {quant}",
                "output_dir": str(output), "files": files, "vision_projector": projector,
                "size_bytes": size_bytes, "size_gb": size_gb, "minimum_memory_gb": minimum_memory}

    def register_llama_gguf_model(self, data: dict) -> dict:
        if not isinstance(data, dict) or not isinstance(data.get("id"), str):
            raise ValueError("Tara received invalid GGUF model registration data.")
        root = (Path(os.environ.get("TARA_DATA_DIR", Path.home() / ".tara")).expanduser() / "models" / "llama_cpp").resolve()
        model_dir = Path(str(data.get("model_dir") or "")).expanduser().resolve()
        if root not in model_dir.parents or not model_dir.is_dir():
            raise ValueError("The downloaded GGUF model directory is outside Tara's local model library.")
        files = data.get("files")
        if not isinstance(files, list) or not files:
            raise ValueError("The downloaded GGUF model has no verified files to register.")
        record = {"id": data["id"], "name": str(data.get("name") or data["id"]),
                  "path": str(data.get("path") or ""), "sha256": str(data.get("sha256") or ""),
                  "files": files, "capabilities": ["text_generation"], "context_length": None}
        model_path = Path(record["path"]).resolve()
        if model_dir not in model_path.parents or not model_path.is_file() or len(record["sha256"]) != 64:
            raise ValueError("The downloaded GGUF model did not pass path and checksum validation.")
        with model_path.open("rb") as model_file:
            if hashlib.file_digest(model_file, "sha256").hexdigest() != record["sha256"].lower():
                raise ValueError("The downloaded GGUF model checksum did not match its registration data.")
        for item in files:
            if not isinstance(item, dict):
                raise ValueError("The downloaded GGUF file list is invalid.")
            verified_path = Path(str(item.get("path") or "")).resolve()
            expected_hash = str(item.get("sha256") or "").lower()
            if model_dir not in verified_path.parents or not verified_path.is_file() or not re.fullmatch(r"[0-9a-f]{64}", expected_hash):
                raise ValueError("A downloaded GGUF shard failed path validation.")
            with verified_path.open("rb") as shard_file:
                if hashlib.file_digest(shard_file, "sha256").hexdigest() != expected_hash:
                    raise ValueError("A downloaded GGUF shard failed checksum validation.")
        projector = data.get("vision_projector")
        if isinstance(projector, dict):
            record["mmproj_path"] = str(projector.get("path") or "")
            record["mmproj_sha256"] = str(projector.get("sha256") or "")
            projector_path = Path(record["mmproj_path"]).resolve()
            if model_dir not in projector_path.parents or not projector_path.is_file():
                raise ValueError("The vision projector failed path and checksum validation.")
            with projector_path.open("rb") as projector_file:
                if hashlib.file_digest(projector_file, "sha256").hexdigest() != record["mmproj_sha256"].lower():
                    raise ValueError("The vision projector failed path and checksum validation.")
            record["capabilities"].append("vision")
        models = llama_cpp_models(self.settings)
        models = [item for item in models if item.get("id") != record["id"]]
        models.append(record)
        self.settings.data.setdefault("model_default", self.settings.model)
        self.settings.data["llama_cpp_models"] = models
        self.settings.data["model"] = f"llama.cpp:{record['id']}"
        self.settings.data.setdefault("model_capabilities", {})["text_generation"] = f"llama.cpp:{record['id']}"
        if "vision" in record["capabilities"]:
            self.settings.data["model_capabilities"]["video_quality_review"] = f"llama.cpp:{record['id']}"
        self.settings.save()
        # Registration can change the active provider while this ChatService
        # instance is already alive. Refresh the provider used by health and
        # runtime checks so the UI moves from Loading to Ready when the server
        # has loaded the newly selected GGUF.
        self.model_provider = provider_for_model(self.settings)
        return {"registered": True, "model_id": record["id"], "model": record}

    def llama_gguf_removal_plan(self, data: dict) -> dict:
        model_id = str((data or {}).get("model_id") or "")
        model = next((item for item in llama_cpp_models(self.settings) if item.get("id") == model_id), None)
        if not model:
            raise ValueError("Choose an installed llama.cpp GGUF model to remove.")
        assignments = [self.settings.model, *(str(value) for value in (self.settings.data.get("model_capabilities") or {}).values())]
        if f"llama.cpp:{model_id}" in assignments:
            raise ValueError("This model is assigned to a Tara capability. Select another model before removing it.")
        return {"model": model, "model_id": model_id, "model_dir": str(Path(model["path"]).resolve().parent)}

    def unregister_llama_gguf_model(self, data: dict) -> dict:
        model_id = str((data or {}).get("model_id") or "")
        plan = self.llama_gguf_removal_plan({"model_id": model_id})
        self.settings.data["llama_cpp_models"] = [item for item in llama_cpp_models(self.settings) if item.get("id") != model_id]
        self.settings.save()
        return {"removed": True, "model_id": model_id, "model": plan["model"]}

    def _start_model_discovery(self, force: bool = False) -> bool:
        with self.lock:
            if self._model_discovery_running or (not force and self.settings.data.get("model_discovery_enabled", True) is not True):
                return False
            self._model_discovery_running = True
            self.settings.data["model_discovery_status"] = "checking"
            self.settings.save()
        try:
            threading.Thread(target=self._run_model_discovery, daemon=True, name="tara-model-discovery").start()
            return True
        except Exception as exc:
            with self.lock:
                self._model_discovery_running = False
                self.settings.data["model_discovery_status"] = "error"
                self.settings.data["model_discovery_error"] = str(exc)[:500]
                self.settings.save()
            return False

    def _run_model_discovery(self) -> None:
        try:
            report = discover_open_model_candidates()
            for candidate in report.get("candidates", []):
                for variant in candidate.get("gguf_variants", []):
                    size = max(0, int(variant.get("size_bytes") or candidate.get("estimated_storage_bytes") or 0))
                    variant["size_bytes"] = size
                    variant["download_gb"] = round(size / (1024 ** 3), 1) if size else None
                    variant["minimum_memory_gb"] = max(4, int(size / (1024 ** 3) * 1.25 + 2.99)) if size else None
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            with self.lock:
                self.settings.data["model_discovery_report"] = report
                self.settings.data["model_discovery_schema"] = 2
                self.settings.data["model_discovery_last_checked_at"] = now
                self.settings.data["model_discovery_status"] = "partial" if report.get("errors") else "complete"
                self.settings.data.pop("model_discovery_error", None)
                self.settings.save()
        except Exception as exc:
            with self.lock:
                self.settings.data["model_discovery_last_checked_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                self.settings.data["model_discovery_status"] = "error"
                self.settings.data["model_discovery_error"] = str(exc)[:500]
                self.settings.save()
        finally:
            with self.lock:
                self._model_discovery_running = False

    def video_project_list(self) -> dict:
        projects = self.video_projects.list()
        with self.lock:
            active = {
                job["project_id"]: job["job_id"]
                for job in self.video_jobs.values()
                if job.get("status") in {"queued", "running", "cancelling", "finalizing"}
            }
        for project in projects:
            project["active_job_id"] = active.get(project["id"], "")
        selected_model = selected_video_model(self.settings.data)
        return {"projects": projects, "models": model_registry(self.settings.data),
                "selected_model_id": selected_model["id"],
                "generation_enabled": bool(selected_model["generation_enabled"])}

    def _recover_interrupted_video_jobs(self) -> None:
        """Turn stale generating manifests into visible, retryable interruptions."""
        try:
            for project in self.video_projects.list():
                if project.get("status") != "generating":
                    continue
                manifest = project.get("manifest") if isinstance(project.get("manifest"), dict) else {}
                state = dict(manifest.get("generation_state") or {})
                state.update(
                    status="interrupted",
                    progress="Tara closed before this generation finished. The saved prompt is ready to run again.",
                    updated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    estimated_remaining_seconds=None,
                )
                self.video_projects.set_generation_state(project["id"], state)
                self.video_projects.mark_video_generation_failed(project["id"])
        except (OSError, ValueError, RuntimeError):
            # Recovery must not prevent Tara from starting if a stale manifest
            # cannot be repaired; the project remains available for inspection.
            log_exception("service", "_recover_interrupted_video_jobs:except:901")
            return

    def create_video_project(self, data: dict) -> dict:
        return create_project(self.video_projects, self.settings, data, getattr(self, "media_library", None))

    def update_video_project(self, project_id: str, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Provide video project details.")
        output_path = str(self.settings.output_path("videos", "") or "")
        prepared = _attach_video_character_profiles(self.settings, data)
        current = self.video_projects.get(project_id)
        if current and not data.get("refresh_character_snapshots"):
            manifest = current.get("manifest", {})
            stored_ids = list(manifest.get("character_ids", []))
            stored_profiles = list(manifest.get("character_profiles", []))
            requested_ids = list(data.get("character_ids", []))
            if stored_profiles and requested_ids in (stored_ids, []):
                prepared["character_ids"] = stored_ids
                prepared["character_profiles"] = stored_profiles
        if current and not data.get("refresh_story_plan"):
            manifest = current.get("manifest", {})
            prepared["story_plan"] = manifest.get("story_plan")
            prepared["story_plan_prompt_original"] = manifest.get("story_plan_prompt_original", "")
        prepared = resolve_brief_references(prepared, getattr(self, "media_library", None))
        prepared = resolve_character_references(prepared, getattr(self, "media_library", None))
        prepared = resolve_episode_reference(self.settings, prepared, getattr(self, "media_library", None))
        return self.video_projects.update(project_id, prepared, output_path)

    def save_video_subtitles(self, project_id: str, export_index: int, content: str) -> dict:
        project = self.video_projects.get(project_id)
        if project is None:
            raise ValueError("That saved video project was not found.")
        exports = project["manifest"].get("exports", [])
        if export_index < 0 or export_index >= len(exports):
            raise ValueError("Choose a generated video version first.")
        export = exports[export_index]
        if export.get("execution_mode") == "fast":
            raise ValueError("Fast mode videos do not support subtitles.")
        if export.get("created_by", "tara") == "external":
            raise ValueError("Subtitle editing is available for videos generated by Tara.")
        video_path = Path(str(export.get("path") or "")).expanduser()
        if not video_path.is_file():
            raise ValueError("The video file is not available at its saved location.")
        track = validate_srt(content)
        ensure_selectable_tracks(video_path, track)
        subtitle_path = write_srt_sidecar(video_path, track)
        score = subtitle_track_score(project, track)
        updated = self.video_projects.update_export_subtitles(project_id, export_index, track, subtitle_path, score)
        return {"project": updated, "export": updated["manifest"]["exports"][export_index]}

    def delete_video_project(self, project_id: str, delete_media_files: bool = False) -> dict:
        project = self.video_projects.get(project_id)
        if project is None:
            self.video_projects.delete(project_id)  # raises the store's not-found error
        if project["status"] not in {"draft", "generated"}:
            self.video_projects.delete(project_id)  # raises the active-job error

        media_to_delete: list[Path] = []
        skipped_media: list[str] = []
        if delete_media_files:
            references = []
            for export in project["manifest"].get("exports", []):
                if isinstance(export, dict) and export.get("path"):
                    references.append(str(export["path"]))
                if isinstance(export, dict) and export.get("subtitle_path"):
                    references.append(str(export["subtitle_path"]))
            for asset in project["manifest"].get("assets", []):
                if isinstance(asset, str):
                    references.append(asset)
                elif isinstance(asset, dict):
                    value = asset.get("path") or asset.get("file_path")
                    if value:
                        references.append(str(value))

            roots = []
            for value in (self.settings.output_directories.get("videos", ""), self.settings.data.get("video_working_directory") or DATA_DIR / "video-work"):
                if value:
                    root = Path(value).expanduser().resolve()
                    if root not in roots:
                        roots.append(root)
            for raw_path in dict.fromkeys(references):
                candidate = Path(raw_path).expanduser()
                if candidate.suffix.lower() not in VIDEO_MEDIA_SUFFIXES or not candidate.is_absolute():
                    skipped_media.append(raw_path)
                    continue
                if candidate.is_symlink():
                    skipped_media.append(raw_path)
                    continue
                resolved = candidate.resolve()
                if not any(_path_is_within(resolved, root) for root in roots):
                    skipped_media.append(raw_path)
                    continue
                if resolved.is_file():
                    media_to_delete.append(resolved)

        self.video_projects.delete(project_id)
        deleted_media: list[str] = []
        failed_media: list[str] = []
        for path in media_to_delete:
            try:
                path.unlink()
                deleted_media.append(str(path))
            except OSError:
                log_exception("service", "delete_video_project:except:1000")
                failed_media.append(str(path))
        return {"deleted": True, "id": project_id, "deleted_media_files": deleted_media, "kept_media_files": skipped_media, "failed_media_files": failed_media}

    def generate_video_prompt(self, data: dict) -> str:
        return generate_video_prompt(self.settings, data)

    def generate_video_story_plan(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Provide a video brief.")
        from tara.video_episodes import analyze_brief_images, analyze_episode_source, brief_video_ids
        media = getattr(self, "media_library", None)
        sources = brief_video_ids(data)
        contexts = [analyze_episode_source(self.settings, source, media)["profile"] for source in sources]
        images = analyze_brief_images(self.settings, data.get("brief_reference_image_ids") or [], media)
        data = {**data, "episode_reference": contexts, "reference_images_context": images}
        plan = generate_video_story_plan(self.settings, data)
        profiles = [
            item for item in video_characters(self.settings)
            if item["id"] in set(data.get("character_ids", []))
        ]
        return {"story_plan": plan, "prompt": render_video_story_plan(plan, profiles)}

    def generate_video_section_prompt(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Provide a generated project and section brief.")
        project = self.video_projects.get(str(data.get("project_id", "")))
        if project is None or project["status"] != "generated":
            raise ValueError("Choose a Tara-generated video project before planning a section.")
        try:
            export_index = int(data.get("export_index", -1))
            start, end = float(data.get("start", -1)), float(data.get("end", -1))
        except (TypeError, ValueError):
            log_exception("service", "generate_video_section_prompt:except:1024")
            raise ValueError("Enter valid section times in seconds.") from None
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start or end - start > 5:
            raise ValueError("Choose a valid section up to 5 seconds long.")
        exports = project["manifest"].get("exports", [])
        if export_index < 0 or export_index >= len(exports) or exports[export_index].get("created_by", "tara") != "tara":
            raise ValueError("Choose a video generated and recorded by Tara.")
        project = dict(_video_export_context(project, exports[export_index]))
        brief = str(data.get("prompt", "")).strip()
        if len(brief) < 3 or len(brief) > 4000:
            raise ValueError("Describe the desired section in 3 to 4,000 characters.")
        context = (
            "Write a self-contained story plan for the selected section only. Preserve the structured shot order, scene "
            "details, dialogue, and cast in existing_story_plan, and use the following text prompt as additional visual context:\n"
            + project["prompt"][:8000]
            + f"\n\nThe selected section lasts {end-start:.2f} seconds. "
            + "The section must lead naturally from the existing scene and use the same character designs. "
            + f"User's requested change: {brief}"
        )
        profiles = project["manifest"].get("character_profiles", [])
        story_plan = project["manifest"].get("story_plan")
        plan = generate_video_story_plan(
            self.settings,
            {"prompt": context, "target_duration": end - start, "aspect_ratio": project["aspect_ratio"], "frame_rate": project["frame_rate"], "existing_story_plan": story_plan,
             "category": None if project["manifest"].get("character_video") else project["manifest"].get("category")},
            character_profiles=profiles,
            minimum_duration=0.25,
        )
        return {"story_plan": plan, "prompt": render_video_story_plan(plan, profiles)}

    def video_character_list(self) -> dict:
        return {"characters": video_characters(self.settings)}

    def video_language_settings(self) -> dict:
        # Video language availability follows Tara's language catalog, not the
        # installed macOS TTS voices. Video dialogue/narration is generated
        # from the selected language instructions, independently of voice setup.
        available = list(LANGUAGES)
        supported = [code for code in self.settings.data.get("video_supported_languages", []) if code in available]
        default_language = str(self.settings.data.get("video_default_language", "")).lower()
        if default_language not in supported:
            default_language = ""
        return {"available_languages": available, "supported_languages": supported, "default_language": default_language}

    def set_video_supported_language(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Choose a language from Tara's language catalog.")
        code = str(data.get("language", "")).strip().lower()
        enabled = data.get("enabled") is True
        make_default = data.get("default") is True
        available = self.video_language_settings()["available_languages"]
        if code not in available:
            raise ValueError("Choose a language from Tara's language catalog.")
        supported = {value for value in self.settings.data.get("video_supported_languages", []) if value in available}
        if enabled or make_default:
            supported.add(code)
        else:
            supported.discard(code)
        self.settings.data["video_supported_languages"] = sorted(supported)
        if make_default:
            self.settings.data["video_default_language"] = code
        elif not enabled and self.settings.data.get("video_default_language") == code:
            self.settings.data["video_default_language"] = next(iter(sorted(supported)), "")
            if not self.settings.data["video_default_language"]:
                self.settings.data.pop("video_default_language", None)
        elif enabled and self.settings.data.get("video_default_language") not in supported:
            self.settings.data["video_default_language"] = code
        self.settings.save()
        return self.video_language_settings()

    def video_character_bin(self) -> dict:
        return {"characters": video_character_bin(self.settings)}

    def save_video_character(self, data: dict) -> dict:
        return save_video_character(self.settings, data)

    def start_character_video_generation(self, character_id: str) -> dict:
        character = next((item for item in video_characters(self.settings) if item["id"] == character_id), None)
        if character is None:
            raise ValueError("That saved character was not found.")
        specs = character.get("video_specs") if isinstance(character.get("video_specs"), dict) else {}
        prompt = (
            f"Create a clean character reference video featuring only {character['name']}. "
            f"Visual identity: {character['description']}. "
            f"Character acting and dialogue style: {character.get('dialogue_style') or 'natural, expressive, and consistent'}. "
            f"Character voice: {character.get('voice_name') or 'none'}. "
            f"Voice direction: {character.get('voice_description') or 'none'}. "
            f"Character video guidance: {character.get('video_guidance') or 'Show a clear full-body view, then a calm three-quarter view, with a simple uncluttered background.'} "
            "Keep the same face, body proportions, colors, clothing, and accessories throughout. Show a slow, subtle turn and natural idle motion. "
            "No text, captions, logos, additional characters, cuts, or scene changes."
        )
        project = self.create_video_project({
            "title": f"Character - {character['name']}", "mode": "script", "prompt": prompt,
            "target_duration": 4, "aspect_ratio": specs.get("aspect_ratio", "9:16"),
            "frame_rate": specs.get("frame_rate", "24"), "resolution": specs.get("resolution", "576p"),
            "character_ids": [character_id], "generation_flow": "fast",
            "character_video": True,
        })
        job = self.start_video_generation(project["id"], character_id=character_id, execution_mode="fast")
        return {**job, "project_id": project["id"]}

    def delete_video_character(self, character_id: str) -> dict:
        delete_video_character(self.settings, character_id)
        return {"deleted": True, "id": character_id}

    def move_video_character_to_bin(self, character_id: str) -> dict:
        move_video_character_to_bin(self.settings, character_id)
        return {"moved": True, "id": character_id}

    def restore_video_character(self, character_id: str) -> dict:
        return {"character": restore_video_character(self.settings, character_id)}

    def permanently_delete_video_character(self, character_id: str) -> dict:
        permanently_delete_video_character(self.settings, character_id)
        return {"deleted": True, "id": character_id}

    def set_video_settings(self, data: dict) -> dict:
        return save_video_settings(self.settings, data, DATA_DIR)

    def set_model_capabilities(self, data: dict) -> dict:
        requested = data.get("assignments") if isinstance(data, dict) else None
        uninstalling = {str(job.get("model_id", "")).removeprefix("ollama:") for job in self.model_install_jobs.values() if job.get("kind") == "ollama_uninstall" and job.get("status") in {"queued", "running"}}
        if isinstance(requested, dict) and any(str(value).removeprefix("ollama:") in uninstalling for value in requested.values()):
            raise ValueError("Tara is removing this model. Wait for removal to finish before assigning it.")
        assignments = save_capability_models(self.settings, data, available_ollama_model_info(self.settings))
        self.model_provider = provider_for_model(self.settings)
        if data.get("restore_defaults") is True or (isinstance(data.get("assignments"), dict) and "text_generation" in data["assignments"]):
            self._adapt_context_window_to_active_model()
        return assignments

    def model_setup_snapshot(self, *, check_usage: bool = True) -> dict:
        """Show detected requirements, adapter status, and optional Hub authentication."""
        result = model_setup_catalog(self.settings.data)
        token_file = Path.home() / ".cache" / "huggingface" / "token"
        result["huggingface_auth_configured"] = bool(
            os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN") or token_file.is_file()
        )
        latest_job = next(reversed(self.model_install_jobs.values()), None)
        result["active_install"] = ({key: value for key, value in latest_job.items() if key not in {"target", "retry_payload"}} if latest_job else None)
        if result["active_install"] is not None:
            result["active_install"]["resumable"] = bool(latest_job.get("retry_payload"))
        result["installer_runtime"] = str(Path(self.settings.data.get("ltx_runtime_path") or DEFAULT_LTX_CLI).expanduser().parent)
        text_models = available_ollama_model_info(self.settings)
        selected_is_llama = self.settings.model.startswith("llama.cpp:")
        selected_llama_id = self.settings.model.removeprefix("llama.cpp:") if selected_is_llama else ""
        registered_llama_models = llama_cpp_models(self.settings)
        running_models = self._running_ollama_models() if check_usage else None
        llama_running_models = (
            self.model_provider.running_models()
            if check_usage and selected_is_llama else None
        )
        result["text_model"] = {
            "runner_installed": bool(shutil.which("ollama") or Path("/opt/homebrew/bin/ollama").is_file() or Path("/Applications/Ollama.app/Contents/Resources/ollama").is_file()),
            "selected": self.settings.model,
            "available": (any(item["id"] == selected_llama_id for item in registered_llama_models)
                          if selected_is_llama else any(item["name"] == self.settings.model for item in text_models)),
            "installed_models": [item["name"] for item in text_models],
            "running_models": sorted(running_models) if running_models is not None else None,
            "usage_status_verified": running_models is not None,
            "suggested": result.get("text_models", []),
            "provider": "llama.cpp" if selected_is_llama else "ollama",
        }
        result["llama_cpp"] = {
            "runtime_installed": bool(self.settings.data.get("llama_server_path") or shutil.which("llama-server")),
            "models": registered_llama_models,
            "selected": selected_llama_id,
            "running_models": sorted(llama_running_models) if llama_running_models is not None else [],
        }
        return result

    def start_model_install(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Choose a supported Tara model to install.")
        model_catalog = model_setup_catalog(self.settings.data)
        allowed_text_models = {f"ollama:{item['id']}": item for item in model_catalog.get("text_models", []) if item.get("adapter_available")}
        if data.get("model_id") == "hf_gguf":
            return self._start_discovered_gguf_install(data, model_catalog)
        if data.get("model_id") not in {"ltx23_mlx_q4", "ltx25_mlx_q8", *allowed_text_models}:
            raise ValueError("Choose a supported Tara video model to install.")
        model_id = data["model_id"]
        if model_id in allowed_text_models:
            model_info = allowed_text_models[model_id]
            specs = model_catalog["specifications"]
            ollama = ollama_for(self.settings).executable
            if not ollama:
                raise ValueError("Install Ollama from https://ollama.com/download/mac, then reopen Tara to install a chat model.")
            if specs["memory_gb"] < model_info["memory_gb"] or specs["free_disk_gb"] < model_info["size_gb"] + 2:
                raise ValueError(f"This machine needs {model_info['memory_gb']} GB memory and {model_info['size_gb'] + 2} GB free disk for {model_info['name']}.")
            if model_info["name"] in available_ollama_models(self.settings):
                raise ValueError("This text model is already installed.")
            job_id = uuid.uuid4().hex
            job = {"job_id": job_id, "model_id": model_id, "model_name": model_info["name"], "status": "queued", "phase": "preflight", "progress_percent": 2,
                   "progress": f"Checking requirements and preparing {model_info['name']}…", "download_gb": model_info["size_gb"]}
            with self.lock:
                if any(item.get("status") in {"queued", "running"} for item in self.model_install_jobs.values()):
                    raise ValueError("A model download is already in progress.")
                job.update(kind="ollama_pull", retry_payload={"model_id": model_id, "accepted_terms": True})
                self.model_install_jobs[job_id] = job
                self._persist_model_install_jobs()
            threading.Thread(target=self._run_ollama_model_install, args=(job_id, ollama, model_info["id"]), daemon=True).start()
            return dict(job)
        if data.get("accepted_terms") is not True:
            raise ValueError("Review the selected model license and confirm before downloading.")
        model = next(item for item in model_catalog["models"] if item["id"] == model_id)
        if model.get("installer") == "huggingface_bucket_sync":
            bucket_id = str(data.get("bucket_id") or model.get("bucket_id") or "").strip()
            if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", bucket_id):
                raise ValueError("Enter a Hugging Face bucket ID in namespace/name format.")
            model["bucket_id"] = bucket_id
        if not model["compatible"]:
            raise ValueError("Tara blocked this install because this machine does not meet the model requirements: " + " ".join(model["issues"]))
        if model["installed"]:
            raise ValueError("This model pack is already installed.")
        token_file = Path.home() / ".cache" / "huggingface" / "token"
        if not (os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN") or token_file.is_file()):
            raise ValueError("This Hugging Face model is access-gated. Sign in and accept its license, then run `hf auth login` in Tara’s MLX runtime before downloading.")
        if model_id == "ltx25_mlx_q8":
            self.settings.data["ltx25_terms_acknowledged"] = time.time()
        elif model_id == "ltx23_mlx_q4":
            acknowledge_model_terms(self.settings, {"ltx": True, "gemma": True})
        if model.get("installer") == "huggingface_bucket_sync":
            self.settings.data.setdefault("model_sources", {})[model_id] = model["bucket_id"]
            self.settings.save()
        cli_path = Path(str(self.settings.data.get("ltx_runtime_path") or DEFAULT_LTX_CLI)).expanduser()
        hf_cli = cli_path.parent / "hf"
        if not hf_cli.is_file():
            raise ValueError("The Hugging Face download adapter is missing from Tara’s isolated MLX runtime.")
        output = Path(model["default_path"]).expanduser()
        output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        job_id = uuid.uuid4().hex
        job = {"job_id": job_id, "model_id": model_id, "model_name": model["name"], "status": "queued", "phase": "preflight", "progress_percent": 2,
               "progress": f"Checking requirements and preparing {model['name']}…", "download_gb": model["size_gb"], "target": str(output)}
        with self.lock:
            if any(item.get("status") in {"queued", "running"} for item in self.model_install_jobs.values()):
                raise ValueError("A model download is already in progress.")
            job.update(kind="huggingface_snapshot", retry_payload={"model_id": model_id, "accepted_terms": True, **({"bucket_id": model.get("bucket_id")} if model.get("bucket_id") else {})})
            self.model_install_jobs[job_id] = job
            self._persist_model_install_jobs()
        thread = threading.Thread(
            target=self._run_model_install,
            args=(job_id, hf_cli, model.get("repo", ""), model.get("revision", ""), output, model_id,
                  model.get("installer", "huggingface_snapshot"), model.get("bucket_id", "")),
            daemon=True,
        )
        thread.start()
        return {key: value for key, value in job.items() if key != "target"}

    def _start_discovered_gguf_install(self, data: dict, model_catalog: dict) -> dict:
        """Pull a reviewed, permissively licensed Hugging Face GGUF through Ollama."""
        repo = str(data.get("repo") or "").strip()
        quant = str(data.get("quant") or "").upper()
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            raise ValueError("Choose a valid Hugging Face model repository.")
        if not re.fullmatch(r"(?:Q[2-8](?:_K(?:_[SML])?|_[0-9])|IQ[1-4]_[A-Z]{1,3})", quant):
            raise ValueError("Choose a supported GGUF quantization from the catalog.")
        report = self.settings.data.get("model_discovery_report") or {}
        candidate = next((item for item in report.get("candidates", []) if item.get("id") == repo and item.get("task") in {"Text generation", "Image-text-to-text"}), None)
        variant = next((item for item in (candidate or {}).get("gguf_variants", []) if item.get("quant") == quant), None)
        if not candidate or candidate.get("task") not in {"Text generation", "Image-text-to-text"} or not variant or candidate.get("license") not in PERMISSIVE_LICENSES:
            raise ValueError("This GGUF is not in Tara’s verified open-model catalog. Refresh discovery and review its model card first.")
        if data.get("accepted_terms") is not True:
            raise ValueError("Review the model card and license, then confirm before downloading.")
        model_name = f"hf.co/{repo}:{quant}"
        specs = model_catalog["specifications"]
        size_bytes = int(variant.get("size_bytes") or candidate.get("estimated_storage_bytes") or 0)
        if size_bytes <= 0:
            raise ValueError("Tara could not estimate this quantization’s download size, so it cannot safely check memory and disk requirements.")
        size_gb = max(0.1, round(size_bytes / (1024 ** 3), 1))
        minimum_memory = max(4, int(size_gb * 1.25 + 2.99))
        if not specs["ollama_available"]:
            raise ValueError("Install and open Ollama, then return to Tara to download this model.")
        if specs["memory_gb"] < minimum_memory:
            raise ValueError(f"This model needs about {minimum_memory} GB of unified memory for its selected quantization; this machine has {specs['memory_gb']} GB.")
        if specs["free_disk_gb"] < size_gb + 2:
            raise ValueError(f"This model needs about {size_gb + 2} GB of free disk for download and installation.")
        if model_name in available_ollama_models(self.settings):
            raise ValueError("This model is already installed in Ollama.")
        ollama = next((path for path in (shutil.which("ollama"), "/opt/homebrew/bin/ollama", "/usr/local/bin/ollama", "/Applications/Ollama.app/Contents/Resources/ollama") if path and Path(path).is_file()), None)
        if not ollama:
            raise ValueError("Tara could not locate the Ollama command-line tool. Reinstall or open Ollama, then try again.")
        job_id = uuid.uuid4().hex
        job = {"job_id": job_id, "model_id": f"hf_gguf:{repo}:{quant}", "model_name": model_name, "kind": "ollama_pull", "status": "queued", "phase": "preflight", "progress_percent": 2,
               "progress": f"Checking requirements and preparing {model_name}…", "download_gb": size_gb,
               "retry_payload": {"model_id": "hf_gguf", "repo": repo, "quant": quant, "accepted_terms": True}}
        with self.lock:
            if any(item.get("status") in {"queued", "running", "cancelling"} for item in self.model_install_jobs.values()):
                raise ValueError("A model download is already in progress.")
            self.model_install_jobs[job_id] = job
            self._persist_model_install_jobs()
        threading.Thread(target=self._run_ollama_model_install, args=(job_id, Path(ollama), model_name), daemon=True).start()
        return {key: value for key, value in job.items() if key not in {"target", "retry_payload"}}

    def _load_model_install_jobs(self) -> dict[str, dict]:
        try:
            payload = json.loads(self.model_install_state_path.read_text(encoding="utf-8"))
            jobs = payload.get("jobs", {}) if isinstance(payload, dict) else {}
            return {str(key): value for key, value in jobs.items() if isinstance(value, dict)}
        except (OSError, json.JSONDecodeError, AttributeError, TypeError):
            return {}

    def _persist_model_install_jobs(self) -> None:
        """Atomically checkpoint transfer jobs; Ollama/HF retain partial blobs for restart recovery."""
        try:
            self.model_install_state_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = {"version": 1, "jobs": dict(list(self.model_install_jobs.items())[-30:])}
            temporary = self.model_install_state_path.with_suffix(".tmp")
            temporary.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
            try:
                temporary.chmod(0o600)
            except OSError:
                pass
            os.replace(temporary, self.model_install_state_path)
        except OSError:
            # Downloads remain valid even if progress metadata cannot be checkpointed.
            pass

    def _update_model_install(self, job_id: str, **fields) -> None:
        with self.lock:
            if job_id in self.model_install_jobs:
                self.model_install_jobs[job_id].update(fields)
                self._persist_model_install_jobs()

    def _update_model_pull_progress(self, job_id: str, message: str) -> None:
        current = self.model_install_jobs.get(job_id, {})
        percent = int(current.get("progress_percent", 10))
        phase = "download"
        lowered = message.lower()
        match = re.search(r"(\d+(?:\.\d+)?)\s*%", message)
        if match:
            percent = max(percent, min(83, 10 + round(float(match.group(1)) * 0.73)))
        if any(word in lowered for word in ("verifying", "verified", "digest")):
            phase, percent = "verify", max(percent, 86)
        if any(word in lowered for word in ("writing manifest", "success")):
            phase, percent = "configure", max(percent, 94)
        self._update_model_install(job_id, progress=message[-400:], phase=phase, progress_percent=min(percent, 98))

    def _mark_interrupted_model_installs(self) -> None:
        changed = False
        for job in self.model_install_jobs.values():
            if job.get("status") in {"queued", "running", "cancelling"}:
                job.update(status="interrupted", progress="Tara restarted during this transfer. Your partial download is retained; resume to continue.")
                changed = True
            elif job.get("status") == "uninstalling":
                job.update(status="interrupted", progress="Tara restarted during removal. Check the installed model list before retrying.")
                changed = True
        if changed:
            self._persist_model_install_jobs()

    def _run_ollama_model_install(self, job_id: str, ollama: Path | str | None, model_name: str) -> None:
        try:
            provider = OllamaProvider(self.settings.ollama_host, executable=ollama) if ollama else self.model_provider
            def progress(message: str) -> bool:
                with self.lock:
                    job = self.model_install_jobs.get(job_id)
                    if not job or job.get("status") == "cancelling":
                        return False
                    if job.get("status") == "queued":
                        job.update(status="running", phase="download", progress_percent=max(10, int(job.get("progress_percent", 0))), progress=f"Downloading {model_name} from Ollama…")
                    if message:
                        self._update_model_pull_progress(job_id, message)
                    return True
            def track_process(process: subprocess.Popen | None) -> None:
                with self.lock:
                    if process is None:
                        self._model_install_processes.pop(job_id, None)
                    else:
                        self._model_install_processes[job_id] = process
                    if process and self.model_install_jobs.get(job_id, {}).get("status") == "cancelling":
                        self._terminate_model_process(process)
            provider.install(model_name, on_progress=progress, on_process=track_process)
            self._update_model_install(job_id, phase="verify", progress_percent=88, progress="Verifying that Ollama completed and registered the model…")
            if model_name not in available_ollama_models(self.settings):
                raise RuntimeError("Ollama finished the transfer but Tara could not find the installed model in its local model list.")
            self._update_model_install(job_id, phase="configure", progress_percent=95, progress="Selecting the verified model for Tara chat and adapting its context window…")
            self.settings.data["model"] = model_name
            self.settings.data.setdefault("model_capabilities", {})["text_generation"] = f"ollama:{model_name}"
            self._adapt_context_window_to_active_model()
            self.settings.save()
            with self.lock:
                self.model_install_jobs[job_id].update(status="complete", phase="ready", progress_percent=100, progress=f"{model_name} is installed, configured, and ready for Tara chat without restarting.")
                self._persist_model_install_jobs()
        except Exception as exc:
            with self.lock:
                if job_id in self.model_install_jobs:
                    current = self.model_install_jobs[job_id]
                    if current.get("status") == "cancelling":
                        current.update(status="cancelled", progress="Download cancelled. Partial files can resume on the next attempt.")
                    else:
                        current.update(status="failed", progress=str(exc)[-800:])
                    self._persist_model_install_jobs()
        finally:
            with self.lock:
                self._model_install_processes.pop(job_id, None)

    @staticmethod
    def _terminate_model_process(process: subprocess.Popen) -> None:
        """Stop the installer process group so transfer helpers do not outlive Tara."""
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except (OSError, ProcessLookupError):
            process.terminate()

    def _run_model_install(
        self, job_id: str, hf_cli: Path, repo: str, revision: str, output: Path,
        model_id: str, installer: str = "huggingface_snapshot", bucket_id: str = "",
    ) -> None:
        try:
            if installer == "huggingface_bucket_sync":
                if not bucket_id or "/" not in bucket_id:
                    raise RuntimeError("The Hugging Face bucket source is missing or invalid.")
                command = [str(hf_cli), "buckets", "sync", f"hf://buckets/{bucket_id}", str(output), "--verbose"]
                initial_progress = f"Syncing the MLX model pack from Hugging Face bucket {bucket_id}…"
            else:
                command = [str(hf_cli), "download", repo, "--revision", revision, "--local-dir", str(output)]
                initial_progress = "Downloading pinned model components from Hugging Face…"
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, start_new_session=True)
            with self.lock:
                self._model_install_processes[job_id] = process
                if self.model_install_jobs[job_id].get("status") == "cancelling":
                    self._terminate_model_process(process)
                else:
                    self.model_install_jobs[job_id].update(status="running", phase="download", progress_percent=max(10, int(self.model_install_jobs[job_id].get("progress_percent", 0))), progress=initial_progress)
                    self._persist_model_install_jobs()
            assert process.stdout is not None
            for line in process.stdout:
                message = line.strip()
                if message:
                    with self.lock:
                        if job_id in self.model_install_jobs:
                            match = re.search(r"(\d+(?:\.\d+)?)\s*%", message)
                            current = int(self.model_install_jobs[job_id].get("progress_percent", 10))
                            percent = max(current, min(83, 10 + round(float(match.group(1)) * 0.73))) if match else current
                            self.model_install_jobs[job_id].update(progress=message[-400:], progress_percent=percent)
                            self._persist_model_install_jobs()
            code = process.wait()
            if code:
                if installer == "huggingface_bucket_sync":
                    raise RuntimeError("Hugging Face bucket sync failed. Confirm the saved token has read access to the selected bucket; partial files can be resumed.")
                raise RuntimeError("Hugging Face download failed. Confirm your account has access and run `hf auth login` in Tara’s MLX runtime. The partial download can be resumed.")
            self._update_model_install(job_id, phase="verify", progress_percent=88, progress="Checking downloaded model files and integrity…")
            self.settings.data["ltx25_model_path" if model_id == "ltx25_mlx_q8" else "ltx_model_path"] = str(output)
            self.settings.save()
            installed = next(item for item in model_registry(self.settings.data) if item["id"] == model_id)
            if not installed["weights_available"]:
                raise RuntimeError("The downloaded model pack did not pass Tara’s integrity checks. Partial files remain available for diagnosis or retry.")
            self._update_model_install(job_id, phase="configure", progress_percent=95, progress="Enabling the verified video model and related capabilities in Tara…")
            capabilities = self.settings.data.setdefault("model_capabilities", {})
            capabilities.update(video_generation=model_id, video_upscaling=model_id, video_section_update=model_id)
            if installed.get("text_encoder_available"):
                capabilities["video_text_encoder"] = "ltx25_gemma4" if model_id == "ltx25_mlx_q8" else "gemma3_12b_it_4bit"
            self.settings.save()
            with self.lock:
                self.model_install_jobs[job_id].update(status="complete", phase="ready", progress_percent=100, progress="Model downloaded, verified, configured, and ready for video generation without restarting.")
                self._persist_model_install_jobs()
        except Exception as exc:
            with self.lock:
                if job_id in self.model_install_jobs:
                    current = self.model_install_jobs[job_id]
                    if current.get("status") == "cancelling":
                        current.update(status="cancelled", progress="Download cancelled. Partial files can resume on the next attempt.")
                    else:
                        current.update(status="failed", progress=str(exc)[-800:])
                    self._persist_model_install_jobs()
        finally:
            with self.lock:
                self._model_install_processes.pop(job_id, None)

    def model_install_job(self, job_id: str) -> dict:
        with self.lock:
            job = self.model_install_jobs.get(job_id)
            if not job:
                raise ValueError("That model setup job was not found.")
            return {key: value for key, value in job.items() if key not in {"target", "retry_payload"}}

    def resume_model_install(self, job_id: str) -> dict:
        with self.lock:
            job = self.model_install_jobs.get(job_id)
            if not job or job.get("status") not in {"interrupted", "failed", "cancelled"}:
                raise ValueError("This model download cannot be resumed.")
            payload = job.get("retry_payload")
        if not isinstance(payload, dict):
            raise ValueError("This download has no saved resume information.")
        model_name = str(job.get("model_name") or "")
        if job.get("kind") == "ollama_pull" and model_name in available_ollama_models(self.settings):
            self.settings.data["model"] = model_name
            self.settings.data.setdefault("model_capabilities", {})["text_generation"] = f"ollama:{model_name}"
            self._adapt_context_window_to_active_model()
            self.settings.save()
            with self.lock:
                job.update(status="complete", phase="ready", progress_percent=100, progress="Model was already complete; Tara configured it for chat without restarting.")
                self._persist_model_install_jobs()
            return {key: value for key, value in job.items() if key not in {"target", "retry_payload"}}
        return self.start_model_install(payload)

    def start_model_uninstall(self, data: dict) -> dict:
        name = str((data or {}).get("model_name") or "").strip()
        installed = available_ollama_models(self.settings)
        if not name or name not in installed:
            raise ValueError("Choose an installed Ollama model to remove.")
        model_ref = f"ollama:{name}"
        configured = [self.settings.model]
        configured.extend(str(value) for value in (self.settings.data.get("model_capabilities") or {}).values())
        if name in configured or model_ref in configured:
            raise ValueError("This model is assigned to an active Tara capability. Select another model first, then remove it.")
        running = self._running_ollama_models()
        if running is None:
            raise ValueError("Tara could not verify whether Ollama is using this model. Check that Ollama is running, then try again.")
        if name in running:
            raise ValueError("Ollama is currently using this model. Wait until it is unloaded, then try removal again.")
        ollama = ollama_for(self.settings).executable
        if not ollama:
            raise ValueError("Tara could not locate the Ollama command-line tool.")
        job_id = uuid.uuid4().hex
        job = {"job_id": job_id, "model_id": model_ref, "model_name": name, "kind": "ollama_uninstall", "status": "queued", "phase": "preflight", "progress_percent": 2, "progress": "Checking that Tara and Ollama are not using this model…"}
        with self.lock:
            if any(item.get("status") in {"queued", "running", "cancelling"} for item in self.model_install_jobs.values()):
                raise ValueError("A model operation is already in progress.")
            self.model_install_jobs[job_id] = job
            self._persist_model_install_jobs()
        threading.Thread(target=self._run_ollama_model_uninstall, args=(job_id, ollama, name), daemon=True).start()
        return dict(job)

    def _running_ollama_models(self) -> set[str] | None:
        return ollama_for(self.settings).running_models()

    def _run_ollama_model_uninstall(self, job_id: str, ollama: Path | str | None, model_name: str) -> None:
        try:
            provider = OllamaProvider(self.settings.ollama_host, executable=ollama) if ollama else self.model_provider
            running = self._running_ollama_models()
            if running is None:
                raise RuntimeError("Tara could not verify that Ollama is not using this model. Keep the model installed and try again when Ollama is reachable.")
            if model_name in running:
                raise RuntimeError("Ollama began using this model before removal started. Wait until it is unloaded, then try again.")
            def progress(message: str) -> None:
                with self.lock:
                    if job_id in self.model_install_jobs:
                        job = self.model_install_jobs[job_id]
                        job.update(status="running", phase="download", progress_percent=15,
                                   progress=(message[-400:] or f"Removing {model_name} and its local model files…"))
                        self._persist_model_install_jobs()
            def track_process(process: subprocess.Popen | None) -> None:
                with self.lock:
                    if process is None:
                        self._model_install_processes.pop(job_id, None)
                    else:
                        self._model_install_processes[job_id] = process
            provider.remove(model_name, on_progress=progress, on_process=track_process)
            with self.lock:
                self.model_install_jobs[job_id].update(phase="verify", progress_percent=88, progress="Verifying that the model was removed from Ollama…")
                self._persist_model_install_jobs()
            if model_name in available_ollama_models(self.settings):
                raise RuntimeError("Ollama reported success, but the model is still present in its installed model list.")
            if self.settings.data.get("model_default") == model_name:
                self.settings.data["model_default"] = self.settings.model
                self.settings.save()
            with self.lock:
                self.model_install_jobs[job_id].update(status="complete", phase="ready", progress_percent=100, progress="Model removed from Ollama and its local files were deleted.")
                self._persist_model_install_jobs()
        except Exception as exc:
            with self.lock:
                if job_id in self.model_install_jobs:
                    self.model_install_jobs[job_id].update(status="failed", progress=str(exc)[-800:])
                    self._persist_model_install_jobs()
        finally:
            with self.lock:
                self._model_install_processes.pop(job_id, None)

    def cancel_model_install(self, job_id: str) -> dict:
        with self.lock:
            job = self.model_install_jobs.get(job_id)
            process = self._model_install_processes.get(job_id)
            if not job or job.get("status") not in {"queued", "running"}:
                raise ValueError("That model download is no longer active.")
            job.update(status="cancelling", progress="Stopping the model download. Partial files will remain resumable.")
            self._persist_model_install_jobs()
            if process and process.poll() is None:
                self._terminate_model_process(process)
            return {"job_id": job_id, "status": job["status"]}

    def acknowledge_video25_model_terms(self, accepted: bool) -> dict:
        if accepted is not True:
            raise ValueError("Review and accept the LTX-2.x Community License before enabling LTX-2.5.")
        model = next(item for item in model_registry(self.settings.data) if item["id"] == "ltx25_mlx_q8")
        if not model["weights_available"]:
            raise ValueError("Download and verify the LTX-2.5 model pack before accepting its use in Tara.")
        self.settings.data["ltx25_terms_acknowledged"] = time.time()
        self.settings.save()
        return {"acknowledged": True}

    def acknowledge_video_model_terms(self, data: dict) -> dict:
        return acknowledge_model_terms(self.settings, data)

    def start_video_generation(self, project_id: str, character_id: str = "", comparison: bool = False, execution_mode: str = "current") -> dict:
        if not isinstance(execution_mode, str) or execution_mode not in {"current", "fast"}:
            raise ValueError("Choose a supported generation flow.")
        fast = execution_mode == "fast"
        project = self.video_projects.get(project_id)
        if project is None:
            raise ValueError("That saved project was not found.")
        if project["manifest"].get("character_video"):
            fast = True
            execution_mode = "fast"
        if comparison and (project["status"] != "generated" or float(project["target_duration"]) > 6):
            raise ValueError("Comparison runs require a generated project of at most 6 seconds.")
        if project["status"] != "draft" and not comparison:
            raise ValueError("Only a saved draft can be generated.")
        output_directory = self.settings.output_directories.get("videos", "")
        if not output_directory:
            raise ValueError("Choose a writable Videos export location in Tara Settings before generating a video.")
        safe_title = re.sub(r"[^A-Za-z0-9_-]+", "-", project["title"]).strip("-")[:48] or "video"
        output_path = Path(output_directory).expanduser() / f"{safe_title}-{uuid.uuid4().hex[:8]}.mp4"
        render_manifest = resolve_character_references(project["manifest"], getattr(self, "media_library", None))
        render_manifest = resolve_episode_reference(self.settings, render_manifest, getattr(self, "media_library", None))
        render_project = {**project, "status": "draft", "manifest": render_manifest}
        if fast:
            manifest = dict(render_project["manifest"])
            plan = dict(manifest.get("story_plan") or {})
            if not manifest.get("lip_synced_requested"):
                plan["dialogues"] = []
            if not manifest.get("narration_requested"):
                plan["narration"] = []
            manifest.update(subtitles_requested=False, story_plan=plan)
            render_project["manifest"] = manifest
        command = video_generation_command(self.settings.data, render_project, output_path)
        if fast:
            manifest = render_project["manifest"]
            audio_options = {
                "synchronized character dialogue": bool(manifest.get("lip_synced_requested")),
                "off screen narration": bool(manifest.get("narration_requested")),
                "ambient sound": bool(manifest.get("ambience_requested")),
            }
            enabled = ", ".join(name for name, active in audio_options.items() if active) or "none"
            disabled = ", ".join(name for name, active in audio_options.items() if not active) or "none"
            prompt_index = command.index("--prompt") + 1
            command[prompt_index] = (
                f"Fast mode audio constraints. Enabled: {enabled}. Disabled: {disabled}. "
                "Use only enabled audio types. No subtitles, captions or on screen text.\n\n"
                + command[prompt_index]
            )
            from tara.video_rules import enforce_rule_block, rule_type_for_manifest
            command[prompt_index] = enforce_rule_block(command[prompt_index], rule_type_for_manifest(manifest))
            if not any(audio_options.values()) and "--no-audio" not in command:
                command.append("--no-audio")
        job_id = uuid.uuid4().hex
        selected_model = selected_video_model(self.settings.data)
        if fast and selected_model["id"] != "ltx25_mlx_q8" and any(
            render_project["manifest"].get(key) for key in ("narration_requested", "ambience_requested", "lip_synced_requested")
        ):
            raise ValueError("Select LTX-2.5 to generate the requested audio in Fast mode.")
        if comparison and selected_model["id"] != "ltx25_mlx_q8":
            raise ValueError("Select LTX-2.5 for both comparison flows in Settings.")
        from tara.video_comparison import comparison_fingerprint
        fingerprint = comparison_fingerprint(project, selected_model["id"])
        width, height = video_dimensions(render_project)
        frame_count = video_output_frame_count(float(project["target_duration"]), int(project["frame_rate"]))
        started_clock = time.monotonic()
        started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        baseline = _video_generation_baseline(width, height, frame_count, int(project["frame_rate"]))
        if not baseline:
            render_estimate = max(60.0, frame_count / 24 * 45 * (width * height / (576 * 320)) ** 0.7)
            baseline = (render_estimate, max(30.0, render_estimate * 0.12))
        if fast and baseline:
            baseline = (baseline[0], min(baseline[1], 5.0))
        job = {"job_id": job_id, "project_id": project_id, "kind": "generation", "execution_mode": execution_mode, "character_id": character_id, "model_name": selected_model["name"], "cancel_requested": False, "status": "queued", "phase": "prepare", "current_operation": "Preparing project", "progress_percent": 2, "pipeline_steps": _video_pipeline_state("prepare", 2, fast), "operation_log": [], "progress": f"Queued local {selected_model['name']} generation.", "output_path": str(output_path), "elapsed_seconds": 0.0, "estimated_remaining_seconds": baseline[0] + baseline[1] if baseline else None, "frame_count": frame_count}
        with self.lock:
            if any(item["project_id"] == project_id and item["status"] in {"queued", "running", "cancelling", "finalizing"} for item in self.video_jobs.values()):
                raise ValueError("This project already has a video generation job in progress.")
            self.video_projects.mark_video_generating(project_id)
            self.video_jobs[job_id] = job
            self._video_run_metrics[job_id] = {
                "project_id": project_id,
                "execution_mode": execution_mode,
                "story_fingerprint": hashlib.sha256(" ".join(project["prompt"].split()).encode("utf-8")).hexdigest(),
                "approach": "prompt_only" if fast else "post_generation_review",
                "started_at": started_at,
                "started_clock": started_clock,
                "stage_started": {"prepare": started_clock},
                "stage_seconds": {},
                "width": width,
                "height": height,
                "frame_count": frame_count,
                "model_id": selected_model["id"],
                "comparison_fingerprint": fingerprint,
                "baseline_render_seconds": baseline[0] if baseline else None,
                "baseline_post_render_seconds": baseline[1] if baseline else None,
                "render_progress_fraction": 0.0,
                "project_duration_seconds": float(project["target_duration"]),
                "frame_rate": int(project["frame_rate"]),
                "resource_stop_event": threading.Event(),
                "resource_previous_stats": {},
            }
        self._video_run_event(job_id, "generation_started", width=width, height=height, frame_count=frame_count, model_id=selected_model["id"], current_operation="Preparing project")
        self._video_run_event(job_id, "job_prepared", width=width, height=height, frame_count=frame_count, frame_rate=int(project["frame_rate"]), duration_seconds=float(project["target_duration"]), model_id=selected_model["id"])
        try:
            try:
                self._sample_video_resources(job_id)
                with self.lock:
                    stop_event = self._video_run_metrics[job_id]["resource_stop_event"]
                threading.Thread(target=self._video_resource_sampler, args=(job_id, stop_event), daemon=True, name=f"tara-video-resources-{job_id[:8]}").start()
            except Exception as resource_exc:
                log_exception("service", "start_video_generation:except:1694")
                self._video_run_event(job_id, "resource_sampler_start_error", error_type=type(resource_exc).__name__)
            self._start_queued_video_job(job_id, self._run_video_generation, job_id, command, output_path, render_project)
        except Exception as exc:
            log_exception("service", "start_video_generation:except:1697")
            elapsed_seconds = round(time.monotonic() - started_clock, 3)
            with self.lock:
                job.update(status="failed", phase="failed", current_operation="Generation failed to start", progress=f"Could not start local generation after {_format_elapsed(elapsed_seconds)}: {exc}", elapsed_seconds=elapsed_seconds, generation_duration_seconds=elapsed_seconds, estimated_remaining_seconds=0)
            self.video_projects.mark_video_generation_failed(project_id)
            self._video_run_event(job_id, "generation_failed", error_type=type(exc).__name__)
            self._persist_video_pipeline_state(job_id, force=True)
            raise
        return {"job_id": job_id, "status": job["status"], "execution_mode": execution_mode, "started_at": started_at, "elapsed_seconds": 0, "estimated_remaining_seconds": job["estimated_remaining_seconds"], "frame_count": frame_count, "frame_rate": int(project["frame_rate"])}

    def start_video_section_update(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Provide a generated project and section details.")
        if data.get("review_only") is True:
            return self.start_video_reanalysis(data)
        project_id = str(data.get("project_id", ""))
        project = self.video_projects.get(project_id)
        if project is None or project["status"] != "generated":
            raise ValueError("Only Tara-generated videos in Saved projects can be updated.")
        try:
            export_index = int(data.get("export_index", -1))
            start, end = float(data.get("start", -1)), float(data.get("end", -1))
        except (TypeError, ValueError):
            log_exception("service", "start_video_section_update:except:1719")
            raise ValueError("Enter valid start and end times in seconds.") from None
        prompt = str(data.get("prompt", "")).strip()
        story_plan = data.get("story_plan")
        if not isinstance(story_plan, dict) or not isinstance(story_plan.get("shots"), list) or not story_plan["shots"]:
            raise ValueError("Generate a structured Tara section plan before updating the video.")
        exports = project["manifest"].get("exports", [])
        if export_index < 0 or export_index >= len(exports) or exports[export_index].get("created_by", "tara") != "tara":
            raise ValueError("Choose a video generated and recorded by Tara.")
        project = _video_export_context(project, exports[export_index])
        source = Path(exports[export_index].get("path", "")).expanduser().resolve()
        export_root = Path(self.settings.output_directories.get("videos", "")).expanduser().resolve()
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start or end - start > 5 or len(prompt) < 3 or len(prompt) > 20_000:
            raise ValueError("Choose a valid section up to 5 seconds and enter a replacement visual description.")
        try:
            plan_duration = float(story_plan.get("duration_seconds"))
        except (TypeError, ValueError):
            log_exception("service", "start_video_section_update:except:1735")
            raise ValueError("The structured section plan is missing its duration.") from None
        if abs(plan_duration - (end - start)) > 0.05:
            raise ValueError("The structured section plan does not match the selected time range. Generate it again.")
        try:
            source.relative_to(export_root)
        except ValueError:
            log_exception("service", "start_video_section_update:except:1741")
            raise ValueError("The selected export is outside Tara's configured Videos library.") from None
        if source.suffix.lower() != ".mp4" or not source.is_file():
            raise ValueError("The selected Tara video export is missing or is not an MP4.")
        selected_model = selected_video_model(self.settings.data)
        if not selected_model["generation_enabled"]:
            raise ValueError(selected_model["message"])
        try:
            probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height,r_frame_rate", "-of", "json", str(source)], capture_output=True, text=True, check=True, timeout=30)
            metadata = json.loads(probe.stdout)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            raise ValueError("Could not inspect the selected video. Check that FFprobe is installed and the file is readable.") from exc
        duration = float(metadata.get("format", {}).get("duration", 0))
        if duration <= 0 or end > duration:
            raise ValueError("The selected section must fit within the generated video duration.")
        profile_lines = []
        for profile in project["manifest"].get("character_profiles", []):
            if isinstance(profile, dict) and profile.get("name") and profile.get("description"):
                profile_lines.append(f"- {profile['name']}: {profile['description']}")
                if profile.get("dialogue_style"):
                    profile_lines.append(f"  Dialogue style: {profile['dialogue_style']}")
        character_locks = "\n".join(profile_lines) if profile_lines else "Use the character bible in the original story plan without changing character designs."
        section_generation_prompt = (
            "Render only this generated, time-coded section plan, preserving every shot and dialogue cue. "
            "Structured storyboard data:\n" + json.dumps(story_plan, ensure_ascii=False)[:8000]
            + "\n\nRendered section plan:\n" + prompt[:7000] + "\n\nConfigured character locks:\n" + character_locks[:5000]
            + "\n\nOriginal story and art-direction context:\n" + project["prompt"][:3500]
            + "\nKeep continuity with adjacent shots, established cast, wardrobe, setting, and camera style."
        )
        streams = [s for s in metadata.get("streams", []) if s.get("width") and s.get("height")]
        if not streams:
            raise ValueError("Could not read the video dimensions from this Tara export.")
        project["frame_rate"] = _parse_frame_rate(streams[0].get("r_frame_rate"), project["frame_rate"])
        project["aspect_ratio"] = "16:9" if int(streams[0]["width"]) >= int(streams[0]["height"]) else "9:16"
        project["width"], project["height"] = int(streams[0]["width"]), int(streams[0]["height"])
        outdir = source.parent
        output_path = outdir / f"{source.stem}-section-update-{uuid.uuid4().hex[:8]}.mp4"
        job_id = uuid.uuid4().hex
        job = {"job_id": job_id, "project_id": project_id, "kind": "section_update", "cancel_requested": False, "status": "queued", "progress": "Queued section update; the original video will be preserved.", "output_path": str(output_path)}
        with self.lock:
            if any(item["project_id"] == project_id and item["status"] in {"queued", "running", "cancelling", "finalizing"} for item in self.video_jobs.values()):
                raise ValueError("This project already has a video job in progress.")
            self.video_jobs[job_id] = job
        args = (job_id, project, export_index, source, start, end, prompt, output_path, duration, int(streams[0]["width"]), int(streams[0]["height"]), section_generation_prompt, story_plan, bool(data.get("story_plan_text_edited", False)))
        try:
            self._start_queued_video_job(job_id, self._run_video_section_update, *args)
        except Exception as exc:
            log_exception("service", "start_video_section_update:except:1784")
            with self.lock: job.update(status="failed", progress=f"Could not start section update: {exc}")
            raise ValueError(f"Could not start the section update: {exc}") from exc
        return {"job_id": job_id, "status": "queued"}

    def start_video_reanalysis(self, data: dict) -> dict:
        """Review a saved export against its frozen prompt and settings."""
        project = self.video_projects.get(str(data.get("project_id", "")))
        if not project or project["status"] != "generated":
            raise ValueError("Choose a Tara-generated video project.")
        try:
            index = int(data.get("export_index", -1))
        except (TypeError, ValueError):
            log_exception("service", "start_video_reanalysis:except:1796")
            raise ValueError("Choose a generated video version.") from None
        exports = project["manifest"].get("exports", [])
        if index < 0 or index >= len(exports) or exports[index].get("created_by", "tara") != "tara":
            raise ValueError("Choose a generated video version.")
        source = Path(exports[index].get("path", "")).expanduser().resolve()
        root = Path(self.settings.output_directories.get("videos", "")).expanduser().resolve()
        if not source.is_relative_to(root) or source.suffix.lower() != ".mp4" or not source.is_file():
            raise ValueError("The saved video is missing or outside Tara's Videos library.")
        context = _video_export_context(project, exports[index])
        policy = (exports[index].get("generation_snapshot") or {}).get("review_policy") or exports[index].get("quality_review") or {}
        output = source.with_name(f"{source.stem}-review-{uuid.uuid4().hex[:8]}.mp4")
        job_id = uuid.uuid4().hex
        job = {"job_id": job_id, "project_id": project["id"], "kind": "reanalysis", "cancel_requested": False,
               "status": "queued", "progress": "Queued review of the saved video.", "output_path": str(output)}
        with self.lock:
            if any(item["project_id"] == project["id"] and item["status"] in {"queued", "running", "cancelling", "finalizing"} for item in self.video_jobs.values()):
                raise ValueError("This project already has a video job in progress.")
            self.video_jobs[job_id] = job
        def run():
            try:
                with self.lock:
                    job["status"] = "running" if not job.get("cancel_requested") else "cancelling"
                self._check_video_cancelled(job_id)
                shutil.copyfile(source, output)
                review = self._review_updated_video(job_id, context, output, context["prompt"], policy)
                self._check_video_cancelled(job_id)
                _record_video_review(review)
                if not review.get("review_complete") and not review.get("unapproved_timestamps"):
                    review["unapproved_timestamps"] = [{"start_seconds": 0, "end_seconds": context["target_duration"]}]
                _record_subtitle_review(review)
                track = validate_srt(exports[index].get("subtitle_track") or "")
                from tara.video_rules import requested_video_audio
                tracks = ensure_selectable_tracks(output, track or None, requested_video_audio(context.get("manifest") or {}))
                if track:
                    write_srt_sidecar(output, track)
                review["single_file_export"] = str(output)
                review["audio_track_source"] = tracks["audio_source"]
                self._begin_video_commit(job_id)
                updated = self.video_projects.record_video_reanalysis(project["id"], index, str(output), review, track)
                with self.lock:
                    job.update(status="complete", progress="Review saved as a new version. Original preserved.", exports=updated["manifest"]["exports"])
            except VideoJobCancelled:
                log_exception("service", "start_video_reanalysis.run:except:1835")
                output.unlink(missing_ok=True)
                self._finish_video_cancel(job_id)
            except Exception as exc:
                log_exception("service", "start_video_reanalysis.run:except:1838")
                output.unlink(missing_ok=True)
                with self.lock:
                    job.update(status="failed", progress=str(exc)[-1500:])
        self._start_queued_video_job(job_id, run)
        return {"job_id": job_id, "status": "queued"}

    def _start_queued_video_job(self, job_id, function, *args):
        """Serialize local generation and review work in submission order."""
        from tara.video_slot import try_acquire_video_slot
        with self._video_queue_condition:
            self._video_job_store.save(self.video_jobs[job_id])
            completed = [key for key, job in self.video_jobs.items()
                         if job.get("status") in {"complete", "failed", "cancelled"}]
            for key in completed[:-100]:
                self.video_jobs.pop(key, None)
            self._video_queue.append(job_id)

        def run():
            acquired = False
            slot = None
            try:
                with self._video_queue_condition:
                    while True:
                        job = self.video_jobs.get(job_id, {})
                        if job.get("cancel_requested"):
                            break
                        if not self._video_slot_busy and self._video_queue[0] == job_id:
                            slot = try_acquire_video_slot()
                            if slot is not None:
                                self._video_queue.pop(0)
                                self._video_slot_busy = acquired = True
                                break
                        self._video_queue_condition.wait(timeout=0.25)
                if acquired:
                    with self.lock:
                        if not self.video_jobs[job_id].get("cancel_requested"):
                            self.video_jobs[job_id]["status"] = "running"
                        self._video_job_store.save(self.video_jobs[job_id])
                    function(*args)
                else:
                    self._finish_video_cancel(job_id)
            except Exception as exc:
                log_exception("service", "_start_queued_video_job")
                with self.lock:
                    job = self.video_jobs.get(job_id)
                    if job:
                        job.update(status="failed", progress=f"Could not run the video job: {exc}")
                if job and job.get("kind", "generation") == "generation":
                    try:
                        self.video_projects.mark_video_generation_failed(job["project_id"])
                    except Exception:
                        log_exception("service", "_start_queued_video_job:restore")
            finally:
                if slot is not None:
                    slot.close()
                with self._video_queue_condition:
                    if job_id in self._video_queue:
                        self._video_queue.remove(job_id)
                    if acquired:
                        self._video_slot_busy = False
                    self._video_queue_condition.notify_all()
                    if job_id in self.video_jobs:
                        try:
                            self._video_job_store.save(self.video_jobs[job_id])
                        except Exception:
                            log_exception("service", "_start_queued_video_job:save")

        try:
            threading.Thread(target=run, daemon=True, name=f"tara-video-{job_id[:8]}").start()
        except Exception:
            with self._video_queue_condition:
                self._video_queue.remove(job_id)
                self._video_queue_condition.notify_all()
            raise

    def _run_video_section_update(self, job_id, project, export_index, source, start, end, prompt, output_path, duration, width, height, generation_prompt=None, story_plan=None, story_plan_text_edited=False):
        generation_prompt = generation_prompt or prompt
        with self.lock:
            if job_id not in self.video_jobs: return
            self.video_jobs[job_id].update(status="running" if not self.video_jobs[job_id].get("cancel_requested") else "cancelling", progress="Extracting a frame from the selected Tara video…")
        try:
            self._check_video_cancelled(job_id)
            validate_video_rules(self.settings, project, generation_prompt,
                                 cancelled=lambda: bool(self.video_jobs.get(job_id, {}).get("cancel_requested")))
            self._check_video_cancelled(job_id)
            work_root = Path(self.settings.data.get("video_working_directory") or DATA_DIR).expanduser()
            work_root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="tara-video-section-", dir=str(work_root)) as tmp:
                tmp = Path(tmp)
                frame, generated, normalized = tmp / "reference.png", tmp / "section.mp4", tmp / "section-normalized.mp4"
                subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-i", str(source), "-frames:v", "1", "-y", str(frame)], check=True, capture_output=True)
                command = video_section_update_command(self.settings.data, project, source, start, end, generation_prompt, frame, generated)
                process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, start_new_session=True)
                self._register_video_process(job_id, process)
                tail = []
                assert process.stdout is not None
                for line in process.stdout:
                    msg = line.strip()
                    if msg:
                        tail = (tail + [msg])[-8:]
                        with self.lock:
                            if job_id in self.video_jobs: self.video_jobs[job_id]["progress"] = msg[:400]
                code = process.wait()
                self._clear_video_process(job_id, process)
                self._check_video_cancelled(job_id)
                if code or not generated.is_file(): raise RuntimeError("\n".join(tail[-4:]) or f"LTX exited with status {code}.")
                fps = project["frame_rate"]
                subprocess.run(["ffmpeg", "-v", "error", "-i", str(generated), "-vf", f"fps={fps},scale={width}:{height},setsar=1", "-t", str(end-start), "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-y", str(normalized)], check=True, capture_output=True)
                self._check_video_cancelled(job_id)
                pieces = []
                inputs = []
                if start > 0:
                    pieces.append(f"[0:v]trim=duration={start},setpts=PTS-STARTPTS[a];")
                    inputs.append("[a]")
                inputs.append("[1:v]")
                if end < duration:
                    pieces.append(f"[0:v]trim=start={end}:duration={duration-end},setpts=PTS-STARTPTS[c];")
                    inputs.append("[c]")
                filtergraph = "".join(pieces) + "".join(inputs) + f"concat=n={len(inputs)}:v=1:a=0[outv]"
                subprocess.run(["ffmpeg", "-v", "error", "-i", str(source), "-i", str(normalized), "-filter_complex", filtergraph, "-map", "[outv]", "-map", "0:a?", "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-c:a", "aac", "-y", str(output_path)], check=True, capture_output=True)
            self._check_video_cancelled(job_id)
            quality_review = self._review_updated_video(job_id, project, output_path, generation_prompt)
            _record_video_review(quality_review)
            if _project_subtitles_enabled(project):
                _record_subtitle_review(quality_review)
            saved_track = validate_srt(project.get("manifest", {}).get("exports", [])[export_index].get("subtitle_track", ""))
            from tara.video_rules import requested_video_audio
            track_result = ensure_selectable_tracks(output_path, saved_track if _project_subtitles_enabled(project) else None,
                                                    requested_video_audio(project.get("manifest") or {}))
            if saved_track and _project_subtitles_enabled(project):
                write_srt_sidecar(output_path, saved_track)
            quality_review["embedded_tracks"] = ["video"] + (["audio"] if track_result["audio_source"] in {"rendered", "silent_fallback"} else []) + (["subtitle"] if track_result["subtitle_source"] == "embedded" else [])
            quality_review["single_file_export"] = str(output_path)
            quality_review["burned_subtitles_detected"] = False
            quality_review["audio_track_source"] = track_result["audio_source"]
            self._begin_video_commit(job_id)
            updated = self.video_projects.record_video_segment_update(project["id"], export_index, str(output_path), start, end, prompt, quality_review=quality_review, story_plan=story_plan, story_plan_text_edited=story_plan_text_edited, subtitle_track=saved_track if _project_subtitles_enabled(project) else "")
            state = " Updated video needs attention." if quality_review.get("status") == "attention" else ""
            with self.lock: self.video_jobs[job_id].update(status="complete", progress="Updated video saved as a new Tara version. Original preserved." + state, output_path=str(output_path), exports=updated["manifest"]["exports"], quality_review=quality_review)
        except (VideoJobCancelled, InterruptedError):
            log_exception("service", "_run_video_section_update:except:1902")
            self._finish_video_cancel(job_id)
        except Exception as exc:
            log_exception("service", "_run_video_section_update:except:1904")
            process = self._video_processes.get(job_id)
            if process is not None:
                self._clear_video_process(job_id, process)
            try:
                Path(output_path).unlink(missing_ok=True)
            except OSError:
                log_exception("service", "_run_video_section_update:except:1910")
                pass
            with self.lock:
                if job_id in self.video_jobs: self.video_jobs[job_id].update(status="failed", progress=str(exc)[-1500:])

    def _review_updated_video(self, job_id, project, output_path, prompt, review_policy=None):
        """Apply the configured reviewer/retake policy to a section-updated Tara export."""
        catalog = capability_model_catalog(self.settings, available_ollama_model_info(self.settings))
        capability = next((item for item in catalog["capabilities"] if item["id"] == "video_quality_review"), {})
        selected = str(capability.get("selected") or "")
        threshold, limit = int(catalog.get("review_approval_percent", 95)), int(catalog.get("review_max_iterations", 3))
        if isinstance(review_policy, dict):
            saved_threshold = review_policy.get("approval_percent")
            if isinstance(saved_threshold, int) and not isinstance(saved_threshold, bool) and 0 <= saved_threshold <= 100:
                threshold = saved_threshold
            saved_limit = review_policy.get("max_attempts", review_policy.get("max_iterations"))
            if isinstance(saved_limit, int) and not isinstance(saved_limit, bool) and 1 <= saved_limit <= 10:
                limit = min(3, saved_limit)
            saved_model = review_policy.get("model")
            if isinstance(saved_model, str) and saved_model.startswith(("ollama:", "llama.cpp:")):
                selected = saved_model
        result = {"status": "unavailable", "frames_checked": 0, "transitions_checked": 0, "anomalies": [], "repair_attempts": 0, "approval_percent": threshold, "max_iterations": limit}
        if not selected.startswith(("ollama:", "llama.cpp:")):
            return result
        model = selected.split(":", 1)[1] if selected.startswith("ollama:") else selected
        def progress(message):
            self._check_video_cancelled(job_id)
            with self.lock:
                if job_id in self.video_jobs: self.video_jobs[job_id]["progress"] = message
        try:
            progress("Reviewing the updated video frame by frame…")
            cast_context = video_cast_context(project)
            result = review_video_file(output_path, prompt, model, self._model_provider_host(model), progress, threshold, cast_context,
                                       video_type=rule_type_for_manifest(project.get("manifest") or {}),
                                       story_plan=(project.get("manifest") or {}).get("story_plan"), review_mode="targeted")
            self._check_video_cancelled(job_id)
            result = self._select_video_versions(job_id, output_path, project, prompt, model, threshold,
                                                 limit, cast_context, progress, result)
            if result.get("anomalies"):
                result["status"] = "attention"
            elif result.get("repair_attempts", 0):
                result["status"] = "repaired"
        except (VideoReviewError, OSError, ValueError, subprocess.SubprocessError) as exc:
            log_exception("service", "_review_updated_video:except:2016")
            result.update(status="attention" if isinstance(result.get("score"), int) else "unavailable", approval_percent=threshold, max_iterations=limit, error=str(exc)[:800])
        return result

    def _select_video_versions(self, job_id, output_path, project, prompt, model, threshold,
                               limit, cast_context, progress, initial, track_stages=False):
        """Select each unit from its original and at most two independently scored retakes."""
        from tara.diagnostics import LoggedProcess
        from tara.video_versions import select_scored_versions

        def check_cancel():
            self._check_video_cancelled(job_id)

        def unit_action(action, window, version, detail=None):
            start, end = int(window["start_pixel_frame"]), int(window["end_pixel_frame"])
            detail = detail or {"completed": 0, "total": end - start, "unit": "frames",
                                "start_frame": start, "end_frame": end}
            data = {**detail, "kind": "review" if action == "Reviewing" else "retake",
                    "version": version, "target_start_frame": start, "target_end_frame": end}
            with self.lock:
                job = self.video_jobs.get(job_id)
                if job is not None:
                    job["unit_progress"] = data
                    job["frame_progress"] = data
                    job["current_operation"] = f"{action} version {version} · frames {start + 1}–{end}"
            if track_stages:
                self._video_run_event(job_id, "unit_progress", action=action, **data)

        def generate(base, window, version):
            check_cancel()
            start = int(window["start_pixel_frame"])
            dest = work / f"retake-{start}-{version}.mp4"
            evidence = "; ".join(str(e) for e in window.get("evidence", [])[:8])
            directive = (
                "Never render subtitles, captions, dialogue or narration text into frames. "
                "Preserve the original cast, clothing, setting, props and camera continuity. "
                "Repair only this temporal window. Review evidence: " + evidence[:1800] + "\n\n"
            )
            from tara.video_rules import rule_type_for_manifest
            command = video_retake_command(self.settings.data, base, int(window["start_frame"]),
                                           int(window["end_frame"]), directive + prompt[:20000 - len(directive)], dest,
                                           rule_type_for_manifest(project.get("manifest") or {}))
            command.extend(["--seed", str(4100 + version)])
            progress(f"Generating version {version} of the flagged video section…")
            unit_action("Generating", window, version)
            if track_stages:
                self._video_run_stage(job_id, "retake_render", "start", iteration=version - 1)
            process = LoggedProcess(command, "video_retake")
            self._register_video_process(job_id, process)
            try:
                while process.poll() is None:
                    check_cancel()
                    time.sleep(0.25)
            finally:
                if process.poll() is None:
                    try:
                        os.killpg(process.pid, signal.SIGTERM)
                        process.wait(timeout=3)
                    except (ProcessLookupError, subprocess.TimeoutExpired):
                        if process.poll() is None:
                            os.killpg(process.pid, signal.SIGKILL)
                            process.wait()
                self._clear_video_process(job_id, process)
                if track_stages:
                    self._video_run_stage(job_id, "retake_render", "finish", iteration=version - 1,
                                          exit_code=process.returncode)
            check_cancel()
            return dest if process.returncode == 0 and dest.is_file() and dest.stat().st_size else None

        def score(path, window, baseline, version):
            check_cancel()
            progress("Scoring the new version of the flagged section once…")
            unit_action("Reviewing", window, version, {"completed": 0, "total": 0, "unit": "pairs",
                                                       "start_frame": int(window["start_pixel_frame"]),
                                                       "end_frame": int(window["end_pixel_frame"])})
            if track_stages:
                self._video_run_stage(job_id, "retake_review", "start")
            try:
                return review_video_file(path, prompt, model, self._model_provider_host(model), progress,
                                         threshold, cast_context,
                                         [(int(window["start_pixel_frame"]), int(window["end_pixel_frame"]))], baseline,
                                         original_video=output_path,
                                         video_type=rule_type_for_manifest(project.get("manifest") or {}),
                                         story_plan=(project.get("manifest") or {}).get("story_plan"),
                                         on_detail=lambda detail: unit_action("Reviewing", window, version, detail))
            finally:
                if track_stages:
                    self._video_run_stage(job_id, "retake_review", "finish")

        root = Path(self.settings.data.get("video_working_directory") or DATA_DIR / "video-work").expanduser()
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="tara-video-versions-", dir=str(root)) as temp:
            work = Path(temp)
            try:
                result, regions, history, attempts = select_scored_versions(
                    output_path, initial, threshold, limit, generate, score, check_cancel)
            finally:
                with self.lock:
                    if job_id in self.video_jobs:
                        self.video_jobs[job_id].pop("unit_progress", None)
                        self.video_jobs[job_id]["frame_progress"] = None
                    if job_id in self._video_run_metrics:
                        self._video_run_metrics[job_id]["review_frames_total"] = 0
            result.update(repair_attempts=attempts, max_iterations=limit, version_selection=history,
                          best_regions=[{k: v for k, v in region.items() if k != "source_path"} for region in regions])
            result["final_review"] = {key: result[key] for key in (
                "status", "score", "prompt_match_score", "prompt_match_threshold", "approval_percent",
                "frames_checked", "transitions_checked", "anomalies")}
            if regions:
                check_cancel()
                progress("Assembling selected video sections…")
                assembled = work / "selected.mp4"
                resolution = initial["resolution"]
                stitch_best_regions(output_path, regions, assembled, initial.get("frame_count", initial["frames_checked"]),
                                    initial["frame_rate"], resolution["width"], resolution["height"])
                check_cancel()
                staged = output_path.with_name(f".{output_path.stem}.reviewed-{job_id}.mp4")
                try:
                    shutil.copy2(assembled, staged)
                    os.replace(staged, output_path)
                finally:
                    staged.unlink(missing_ok=True)
            return result

    def _score_video_audio(self, path: Path, requested: bool) -> tuple[int | None, dict]:
        from tara.video_tracks import score_video_audio
        return score_video_audio(path, requested)

    def _run_video_generation(self, job_id: str, command: list[str], output_path: Path, project: dict) -> None:
        with self.lock:
            job = self.video_jobs.get(job_id)
            if not job:
                return
        try:
            self._check_video_cancelled(job_id)
            self._set_video_progress(job_id, "prepare", 3, "Checking mandatory video rules…")
            validate_video_rules(self.settings, project,
                                 cancelled=lambda: bool(self.video_jobs.get(job_id, {}).get("cancel_requested")))
            self._check_video_cancelled(job_id)
            self._video_run_stage(job_id, "prepare", "finish")
            self._video_run_stage(job_id, "load_model", "start")
            self._set_video_progress(job_id, "load_model", 5, f"Loading local {job.get('model_name', 'LTX')} model weights…")
            output_path.parent.mkdir(parents=True, exist_ok=True)
            self._video_run_stage(job_id, "ltx_render", "start")
            return_code, tail = self._run_video_process_with_progress(job_id, command)
            self._video_run_stage(job_id, "ltx_render", "finish", exit_code=return_code)
            self._check_video_cancelled(job_id)
            if return_code != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
                raise RuntimeError("\n".join(tail[-4:]) or f"LTX-2.3 exited with status {return_code}.")
            from tara.video_tracks import conform_video_length
            def run_conform(command):
                with tempfile.TemporaryFile() as errors:
                    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                               stderr=errors, start_new_session=True)
                    self._register_video_process(job_id, process)
                    try:
                        while process.poll() is None:
                            self._check_video_cancelled(job_id)
                            time.sleep(0.2)
                        self._check_video_cancelled(job_id)
                        if process.returncode:
                            errors.seek(0)
                            raise subprocess.CalledProcessError(process.returncode, command, stderr=errors.read()[-1000:])
                    finally:
                        if process.poll() is None:
                            self._terminate_video_process(job_id, process)
                        self._clear_video_process(job_id, process)
            with self.lock:
                project = self.video_projects.get(self.video_jobs[job_id]["project_id"])
            conform_video_length(output_path, video_output_frame_count(float(project["target_duration"]), int(project["frame_rate"])),
                                 int(project["frame_rate"]), run_command=run_conform,
                                 width=video_dimensions(project)[0],
                                 height=video_dimensions(project)[1])
            with self.lock:
                if job_id in self.video_jobs:
                    total_frames = int(self._video_run_metrics.get(job_id, {}).get("frame_count", 0))
                    self.video_jobs[job_id]["frame_progress"] = {"kind": "rendered", "completed": total_frames, "total": total_frames}
            self._set_video_progress(job_id, "render", 76, "Video frames generated. Preparing export…" if self.video_jobs[job_id].get("execution_mode") == "fast" else "Video frames generated. Preparing visual review…")
            project_id = self.video_jobs[job_id]["project_id"]
            project = self.video_projects.get(project_id)
            include_subtitles = self.video_jobs[job_id].get("execution_mode") != "fast" and _project_subtitles_enabled(project)
            self._video_run_stage(job_id, "subtitle_track", "start", requested=include_subtitles)
            subtitle_track = build_subtitle_track(project) if include_subtitles else ""
            if not _subtitle_track_has_cues(subtitle_track):
                subtitle_track = ""
            self._video_run_stage(job_id, "subtitle_track", "finish", cues=len(subtitle_track.splitlines()) if subtitle_track else 0, requested=include_subtitles)
            subtitle_path = ""
            fast = self.video_jobs[job_id].get("execution_mode") == "fast"
            if fast:
                approval_percent = 0
                quality_review = {"status": "not_requested", "frames_checked": 0, "transitions_checked": 0,
                                  "anomalies": [], "repair_attempts": 0}
                self._video_run_event(job_id, "review_skipped", operation="Fast mode: visual review and retakes skipped")
            else:
                catalog = capability_model_catalog(self.settings, available_ollama_model_info(self.settings))
                review_capability = next((item for item in catalog["capabilities"] if item["id"] == "video_quality_review"), {})
                selected_review_model = str(review_capability.get("selected") or "")
                approval_percent = int(catalog.get("review_approval_percent", 95))
                max_iterations = int(catalog.get("review_max_iterations", 3))
                quality_review = {"status": "unavailable", "frames_checked": 0, "transitions_checked": 0, "anomalies": [], "repair_attempts": 0, "approval_percent": approval_percent, "max_iterations": max_iterations}
                if selected_review_model.startswith(("ollama:", "llama.cpp:")):
                    review_model = selected_review_model.split(":", 1)[1] if selected_review_model.startswith("ollama:") else selected_review_model
                    self._video_run_event(job_id, "reviewer_configured", model=review_model, approval_percent=approval_percent, max_iterations=max_iterations)
                    self._video_run_stage(job_id, "initial_review", "start")
                    last_review_bucket = -1
                    def update_review_progress(message):
                        nonlocal last_review_bucket
                        self._check_video_cancelled(job_id)
                        match = re.search(r"(?:video frames|key moments:)\s+(\d+)/(\d+)", message, re.I)
                        if match:
                            completed, total = int(match.group(1)), max(1, int(match.group(2)))
                            with self.lock:
                                metrics = self._video_run_metrics.get(job_id)
                                if metrics is not None:
                                    metrics["review_frames_done"] = completed
                                    metrics["review_frames_total"] = total
                                    metrics["review_progress_clock"] = time.monotonic()
                                job = self.video_jobs.get(job_id)
                                if job is not None:
                                    job["frame_progress"] = {"kind": "review", "completed": completed, "total": total}
                            percent = 78 + 13 * min(1.0, completed / total)
                            bucket = min(10, int(completed / total * 10))
                            if bucket > last_review_bucket:
                                last_review_bucket = bucket
                                self._video_run_event(job_id, "review_progress", operation="Review generated frames", frames_completed=completed, frames_total=total, progress_percent=round(completed / total * 100, 1))
                        else:
                            percent = None
                        self._set_video_progress(job_id, "review", percent, message)
                    def initial_detail(detail):
                        with self.lock:
                            job = self.video_jobs.get(job_id)
                            if job is not None:
                                data = {**detail, "kind": "review", "version": 1}
                                job["unit_progress"] = data
                                job["frame_progress"] = data
                                job["current_operation"] = f"Reviewing original · frames {detail['start_frame'] + 1}–{detail['end_frame']}"
                    try:
                        self._set_video_progress(job_id, "review", 78, "Reviewing adjacent video frames with Tara’s local vision model…")
                        cast_context = video_cast_context(project)
                        quality_review = review_video_file(output_path, project["prompt"], review_model, self._model_provider_host(review_model), update_review_progress, approval_percent, cast_context,
                            on_detail=initial_detail, video_type=rule_type_for_manifest(project.get("manifest") or {}),
                            story_plan=(project.get("manifest") or {}).get("story_plan"), review_mode="targeted")
                        with self.lock:
                            if job_id in self.video_jobs:
                                self.video_jobs[job_id].pop("unit_progress", None)
                        self._video_run_stage(job_id, "initial_review", "finish", frames_checked=quality_review.get("frames_checked", 0), transitions_checked=quality_review.get("transitions_checked", 0), score=quality_review.get("score"), prompt_match_score=quality_review.get("prompt_match_score"), prompt_match_threshold=approval_percent)
                        self._video_run_event(job_id, "initial_review_complete", anomalies=len(quality_review.get("anomalies", [])))
                        quality_review = self._select_video_versions(
                            job_id, output_path, project, project["prompt"], review_model, approval_percent,
                            max_iterations, cast_context, update_review_progress, quality_review, track_stages=True,
                        )
                        if quality_review.get("anomalies"):
                            quality_review["status"] = "attention"
                            if quality_review["repair_attempts"] >= max_iterations and not quality_review.get("repair_error"):
                                quality_review["repair_error"] = f"The clip still scored below the approval requirements after {max_iterations} versions; best-scoring frames were retained."
                        elif quality_review["repair_attempts"]:
                            quality_review["status"] = "repaired"
                    except (VideoReviewError, OSError, ValueError, subprocess.SubprocessError) as review_exc:
                        log_exception("service", "_run_video_generation:except:2256")
                        self._video_run_close_open_stages(job_id)
                        self._video_run_event(job_id, "review_error", error_type=type(review_exc).__name__)
                        had_score = isinstance(quality_review.get("score"), int)
                        quality_review.update(
                            status="attention" if had_score else "unavailable",
                            frames_checked=quality_review.get("frames_checked", 0),
                            transitions_checked=quality_review.get("transitions_checked", 0),
                            anomalies=quality_review.get("anomalies", []),
                            repair_attempts=quality_review.get("repair_attempts", 0),
                            approval_percent=approval_percent,
                            max_iterations=max_iterations,
                            error=str(review_exc)[:800],
                        )
                else:
                    self._video_run_event(job_id, "reviewer_unavailable", selected_model=selected_review_model or None, approval_percent=approval_percent, max_iterations=max_iterations)
                    self._set_video_progress(job_id, "review", 91, "Visual review is unavailable; saving the best available video…")
                _record_video_review(quality_review, approval_percent)
                if _subtitle_track_has_cues(subtitle_track):
                    if quality_review.get("status") == "unavailable":
                        # The WebVTT captions remain a selectable track; the renderer is
                        # instructed never to burn text into frames. An unavailable local
                        # reviewer must not discard a complete optional-subtitle export.
                        quality_review["subtitle_free_review_status"] = "unavailable"
                        quality_review["subtitle_free_review_note"] = "The visual reviewer could not verify the frames; captions remain in a separate track."
                    else:
                        _record_subtitle_review(quality_review)
            from tara.video_rules import requested_video_audio
            audio_requested = requested_video_audio(project["manifest"])
            self._video_run_stage(job_id, "final_export", "start")
            self._set_video_progress(job_id, "export", 92, "Finalizing the video and selectable tracks…")
            self._video_run_stage(job_id, "mux_tracks", "start", subtitle_requested=bool(subtitle_track))
            if fast:
                from tara.video_tracks import finalize_fast_video
                track_result = finalize_fast_video(output_path, audio_requested)
            else:
                track_result = ensure_selectable_tracks(output_path, subtitle_track or None, audio_requested)
            self._video_run_stage(job_id, "mux_tracks", "finish", audio_source=track_result.get("audio_source"), subtitle_source=track_result.get("subtitle_source"))
            if not fast:
                self._video_run_stage(job_id, "audio_review", "start", audio_requested=audio_requested)
            audio_score, audio_review = (None, {"status": "not_requested"}) if fast else self._score_video_audio(output_path, audio_requested or track_result["audio_source"] == "rendered")
            if not fast:
                self._video_run_stage(job_id, "audio_review", "finish", audio_score=audio_score, audio_present=bool(audio_review.get("present")))
            self._set_video_progress(job_id, "export", 96, "Checking audio and subtitle tracks…")
            audio_review["track_source"] = track_result["audio_source"]
            audio_review["single_file"] = True
            quality_review["embedded_tracks"] = ["video"] + (["audio"] if track_result["audio_source"] in {"rendered", "silent_fallback"} else []) + (["subtitle"] if track_result["subtitle_source"] == "embedded" else [])
            quality_review["single_file_export"] = str(output_path)
            quality_review["burned_subtitles_detected"] = None if fast else False
            subtitle_score = subtitle_track_score(project, subtitle_track) if subtitle_track else None
            quality_review.update(audio_score=audio_score, audio_review=audio_review,
                                  subtitle_score=subtitle_score,
                                  subtitle_review_method="SRT cue timing and planned dialogue coverage" if subtitle_track else "No subtitle cues were requested or available for this video.")
            self._begin_video_commit(job_id)
            if subtitle_track and track_result.get("subtitle_source") == "embedded":
                subtitle_path = write_srt_sidecar(output_path, subtitle_track)
            self._video_run_stage(job_id, "save_project_export", "start")
            self.video_projects.record_video_export(project_id, str(output_path), quality_review,
                                                    subtitle_track, str(subtitle_path) if subtitle_track else "",
                                                    comparison=self._comparison_metrics(job_id),
                                                    **({"execution_mode": "fast"} if fast else {}))
            self._set_video_progress(job_id, "export", 98, "Saving the generated video to your library…")
            generated_media = None
            try:
                from tara.media_library import register_generated_file
                generated_media = register_generated_file(output_path, output_path.name, "video")
            except Exception:
                log_exception("service", "_run_video_generation:except:2317")
                pass
            character_id = str(self.video_jobs.get(job_id, {}).get("character_id") or "")
            if character_id and generated_media:
                with self.lock:
                    profiles = video_characters(self.settings)
                    for profile in profiles:
                        if profile["id"] == character_id:
                            profile["generated_media_id"] = generated_media["id"]
                    self.settings.data["video_characters"] = profiles
                    self.settings.save()
            if not fast:
                self.settings.data["video_generation_validated"] = True
            self.settings.save()
            self._video_run_stage(job_id, "save_project_export", "finish", export_recorded=True)
            self._video_run_stage(job_id, "final_export", "finish")
            with self.lock:
                score_text = f" Continuity {quality_review['score']}/100 (threshold {quality_review['approval_percent']}%)." if isinstance(quality_review.get("score"), int) else ""
                prompt_text = f" Prompt match {quality_review['prompt_match_score']}% (required {approval_percent}%; model estimate)." if isinstance(quality_review.get("prompt_match_score"), int) else ""
                status_text = {"passed": "Frame review passed.", "repaired": f"Frame review passed after {quality_review.get('repair_attempts', 0)} retake(s).", "attention": "Frame review is still below the approval threshold; inspect the saved clip.", "unavailable": "Local frame review was unavailable; inspect the saved clip.", "not_requested": "Fast mode: visual review and retakes skipped."}.get(quality_review.get("status"), "Frame review completed.")
                track_scores = f" Audio {quality_review['audio_score']}/100." if isinstance(quality_review.get("audio_score"), int) else ""
                track_scores += f" Subtitles {quality_review['subtitle_score']}/100." if isinstance(quality_review.get("subtitle_score"), int) else ""
                status_text += score_text + prompt_text + track_scores
                elapsed_seconds = round(time.monotonic() - self._video_run_metrics[job_id]["started_clock"], 3)
                total_frames = int(self._video_run_metrics[job_id].get("frame_count", 0))
                self.video_jobs[job_id].update(status="complete", phase="complete", current_operation="Generation complete", progress_percent=100, pipeline_steps=_video_pipeline_state("complete", 100, fast), progress=f"Video generated in {_format_elapsed(elapsed_seconds)}. {status_text}", output_path=str(output_path), quality_review=quality_review, elapsed_seconds=elapsed_seconds, generation_duration_seconds=elapsed_seconds, estimated_remaining_seconds=0, frame_progress={"kind": "rendered", "completed": total_frames, "total": total_frames})
                self._video_run_event(job_id, "generation_complete", quality_status=quality_review.get("status"), score=quality_review.get("score"), prompt_match_score=quality_review.get("prompt_match_score"), audio_score=quality_review.get("audio_score"), subtitle_score=quality_review.get("subtitle_score"), subtitle_free_review_status=quality_review.get("subtitle_free_review_status"), prompt_match_threshold=approval_percent, transitions_checked=quality_review.get("transitions_checked", 0), repair_attempts=quality_review.get("repair_attempts", 0))
            self._persist_video_pipeline_state(job_id, force=True)
        except (VideoJobCancelled, InterruptedError):
            log_exception("service", "_run_video_generation:except:2344")
            self._finish_video_cancel(job_id)
        except Exception as exc:
            log_exception("service", "_run_video_generation:except:2346")
            process = self._video_processes.get(job_id)
            if process is not None:
                self._clear_video_process(job_id, process)
            # Do not leave an unreviewed or un-muxed candidate looking like an export.
            try:
                output_path.unlink(missing_ok=True)
            except OSError:
                log_exception("service", "_run_video_generation:except:2353")
                pass
            self.video_projects.mark_video_generation_failed(self.video_jobs[job_id]["project_id"])
            with self.lock:
                if job_id in self.video_jobs:
                    metrics = self._video_run_metrics.get(job_id, {})
                    elapsed_seconds = round(time.monotonic() - metrics["started_clock"], 3) if metrics.get("started_clock") else float(self.video_jobs[job_id].get("elapsed_seconds", 0))
                    self.video_jobs[job_id].update(status="failed", phase="failed", current_operation="Generation failed", pipeline_steps=_video_pipeline_state("failed", float(self.video_jobs[job_id].get("progress_percent", 0)), self.video_jobs[job_id].get("execution_mode") == "fast"), progress=f"Generation failed after {_format_elapsed(elapsed_seconds)}. {str(exc)[-1400:]}", elapsed_seconds=elapsed_seconds, generation_duration_seconds=elapsed_seconds, estimated_remaining_seconds=None)
            self._video_run_close_open_stages(job_id)
            self._video_run_event(job_id, "generation_failed", error_type=type(exc).__name__)
            self._persist_video_pipeline_state(job_id, force=True)

    def _set_video_progress(self, job_id: str, phase: str, percent: float | None, message: str) -> None:
        with self.lock:
            job = self.video_jobs.get(job_id)
            if not job:
                return
            phase_order = {"prepare": 0, "load_model": 1, "render": 2, "review": 3, "export": 4, "complete": 5}
            current_phase = str(job.get("phase", "prepare"))
            if phase in phase_order and current_phase in phase_order and phase_order[phase] < phase_order[current_phase]:
                phase = current_phase
            current_percent = float(job.get("progress_percent", 0))
            percent = current_percent if percent is None else max(current_percent, min(99.0, max(0.0, float(percent))))
            if phase == "complete":
                percent = 100
            if job.get("cancel_requested"):
                job["status"] = "cancelling"
            elif job.get("status") == "queued":
                job["status"] = "running"
            metrics = self._video_run_metrics.get(job_id)
            if metrics and phase == "render":
                metrics.setdefault("render_started_clock", time.monotonic())
            elif metrics and phase == "review":
                metrics.setdefault("review_started_clock", time.monotonic())
            elif metrics and phase == "export":
                metrics.setdefault("export_started_clock", time.monotonic())
            lowered = message.casefold()
            if phase == "render":
                operation = next((label for needle, label in (("denois", "Denoising video latents"), ("upscal", "Upscaling video latents"), ("decod", "Decoding generated media"), ("encod", "Encoding prompt or media"), ("prompt", "Encoding prompt"), ("load", "Loading model components"), ("writ", "Writing candidate video")) if needle in lowered), "Generating video frames")
            elif phase == "load_model":
                operation = "Loading video model"
            elif phase == "review":
                operation = "Reviewing frames and continuity"
                if "assembl" in lowered:
                    operation = "Assembling selected sections"
                elif "retake" in lowered or "regenerat" in lowered:
                    operation = "Regenerating flagged frames"
                elif "recheck" in lowered or "rechecking" in lowered:
                    operation = "Checking assembled retakes"
            elif phase == "export":
                operation = "Finalizing and verifying export"
                if "subtitle" in lowered:
                    operation = "Building subtitle track"
                elif "audio" in lowered or "track" in lowered:
                    operation = "Verifying audio and subtitle tracks"
                elif "saving" in lowered:
                    operation = "Saving video to library"
            elif phase == "prepare":
                operation = "Preparing project"
            else:
                operation = message[:160]
            job.update(phase=phase, current_operation=operation, progress_percent=percent, pipeline_steps=_video_pipeline_state(phase, int(percent), job.get("execution_mode") == "fast"), progress=message[:500])
        self._persist_video_pipeline_state(job_id)

    def _persist_video_pipeline_state(self, job_id: str, *, force: bool = False) -> None:
        with self.lock:
            job = self.video_jobs.get(job_id)
            metrics = self._video_run_metrics.get(job_id)
            if not job:
                return
            now = time.monotonic()
            phase = str(job.get("phase", "prepare"))
            percent = float(job.get("progress_percent", 0))
            if metrics:
                previous = metrics.get("last_manifest_checkpoint")
                if not force and previous and previous[0] == phase and now - previous[1] < 8 and abs(percent - previous[2]) < 2:
                    return
                metrics["last_manifest_checkpoint"] = (phase, now, percent)
                elapsed = max(0.0, now - float(metrics.get("started_clock", now)))
            elif force:
                elapsed = max(0.0, float(job.get("elapsed_seconds", 0)))
            else:
                return
            state = {
                "job_id": job_id,
                "execution_mode": str(job.get("execution_mode", "current")),
                "status": str(job.get("status", "running")),
                "phase": phase,
                "progress": str(job.get("progress", ""))[:500],
                "progress_percent": round(percent, 1),
                "pipeline_steps": job.get("pipeline_steps", []),
                "current_operation": job.get("current_operation", ""),
                "operation_log": job.get("operation_log", [])[-500:],
                "resource_snapshot": job.get("resource_snapshot"),
                "frame_progress": job.get("frame_progress"),
                "elapsed_seconds": round(elapsed, 1),
                "estimated_remaining_seconds": job.get("estimated_remaining_seconds"),
                "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            project_id = str(job.get("project_id", ""))
        if project_id:
            try:
                self.video_projects.set_generation_state(project_id, state)
            except (OSError, ValueError, RuntimeError):
                log_exception("service", "_persist_video_pipeline_state:except:2454")
                pass

    def _run_video_process_with_progress(self, job_id: str, command: list[str]) -> tuple[int, list[str]]:
        """Run the renderer on a pseudo-terminal so its real step progress reaches the API."""
        master, slave = pty.openpty()
        process = None
        tail: list[str] = []
        pending = ""
        load_model_finished = False
        last_logged_render_bucket = -1
        env = dict(os.environ)
        env.setdefault("TERM", "dumb")
        env.setdefault("COLUMNS", "120")
        try:
            process = subprocess.Popen(
                command, stdin=subprocess.DEVNULL, stdout=slave, stderr=slave,
                bufsize=0, start_new_session=True, env=env,
            )
            os.close(slave)
            self._register_video_process(job_id, process)
            self._set_video_progress(job_id, "load_model", 5, "Launching the local generation pipeline…")

            def finish_model_loading() -> None:
                nonlocal load_model_finished
                if load_model_finished:
                    return
                self._video_run_stage(job_id, "load_model", "finish")
                load_model_finished = True

            def accept_line(raw: str) -> None:
                nonlocal last_logged_render_bucket
                message = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw).strip()
                if not message:
                    return
                tail.append(message)
                del tail[:-12]
                percent_match = re.search(r"(\d{1,3}(?:\.\d+)?)%\|", message)
                step_match = re.search(r"\b(\d+)\s*/\s*(\d+)\s*\[", message)
                if not percent_match and not step_match:
                    log_event("ltx", "renderer_output", "line", job_id=job_id, text=message)
                lowered = message.casefold()
                sample_fraction = None
                if percent_match:
                    sample_fraction = max(0.0, min(1.0, float(percent_match.group(1)) / 100))
                if step_match and int(step_match.group(2)) > 0:
                    sample_fraction = max(0.0, min(1.0, int(step_match.group(1)) / int(step_match.group(2))))
                if sample_fraction is not None and ("denois" in lowered or step_match):
                    finish_model_loading()
                    bucket = min(20, int(sample_fraction * 20))
                    if bucket > last_logged_render_bucket:
                        last_logged_render_bucket = bucket
                        self._video_run_event(job_id, "render_progress", operation="Denoise video latents", progress_percent=round(sample_fraction * 100, 1))
                    with self.lock:
                        metrics = self._video_run_metrics.get(job_id)
                        if metrics:
                            metrics["render_progress_fraction"] = max(float(metrics.get("render_progress_fraction", 0)), sample_fraction)
                            eta = _parse_duration_seconds(message)
                            if eta is not None and ("<" in message or re.search(r"remaining", message, re.I)):
                                metrics["renderer_eta_seconds"] = eta
                    self._set_video_progress(job_id, "render", 12 + sample_fraction * 64, message)
                elif re.search(r"remaining", message, re.I) and (eta := _parse_duration_seconds(message)) is not None:
                    with self.lock:
                        metrics = self._video_run_metrics.get(job_id)
                        if metrics:
                            metrics["renderer_eta_seconds"] = eta
                            baseline_render = metrics.get("baseline_render_seconds")
                            render_elapsed = max(0.0, time.monotonic() - float(metrics.get("render_started_clock", time.monotonic())))
                            if baseline_render:
                                metrics["render_progress_fraction"] = max(float(metrics.get("render_progress_fraction", 0)), min(0.94, render_elapsed / max(1.0, float(baseline_render))))
                    self._set_video_progress(job_id, "render", 12, message)
                elif message.startswith("[") and "]" in message:
                    label = message[1:message.find("]")].casefold()
                    if "load" in label:
                        self._video_run_event(job_id, "renderer_operation", operation="Load model components")
                        self._set_video_progress(job_id, "load_model", 8, message)
                    elif "decod" in label:
                        self._video_run_event(job_id, "renderer_operation", operation="Decode generated media")
                        finish_model_loading()
                        with self.lock:
                            metrics = self._video_run_metrics.get(job_id)
                            if metrics is not None:
                                metrics["render_postprocess_started"] = True
                                metrics["renderer_eta_seconds"] = None
                            job = self.video_jobs.get(job_id)
                            if job is not None:
                                job["estimated_remaining_seconds"] = max(5.0, float((metrics or {}).get("baseline_post_render_seconds") or 15.0))
                                job["frame_progress"] = None
                        self._set_video_progress(job_id, "render", 75, message)
                    elif "denois" in lowered or "encod" in lowered or "prompt" in lowered:
                        finish_model_loading()
                        operation = "Encode prompt" if "prompt" in lowered or "encod" in lowered else "Denoise video latents"
                        self._video_run_event(job_id, "renderer_operation", operation=operation)
                        self._set_video_progress(job_id, "render", 12, message)
                    else:
                        with self.lock:
                            if job_id in self.video_jobs:
                                self.video_jobs[job_id]["progress"] = message[:500]

            while True:
                self._check_video_cancelled(job_id)
                readable, _, _ = select.select([master], [], [], 0.25)
                if readable:
                    try:
                        chunk = os.read(master, 8192)
                    except OSError:
                        log_exception("service", "_run_video_process_with_progress:except:2557")
                        break
                    if not chunk:
                        break
                    pending += chunk.decode("utf-8", errors="replace")
                    pieces = re.split(r"[\r\n]", pending)
                    pending = pieces.pop()
                    for piece in pieces:
                        accept_line(piece)
                elif process.poll() is not None:
                    break
            if pending:
                accept_line(pending)
            return_code = process.wait()
            finish_model_loading()
            return return_code, tail
        except BaseException:
            log_exception("service", "_run_video_process_with_progress:except:2573")
            if process is not None and process.poll() is None:
                self._terminate_video_process(job_id, process)
                process.wait()
            raise
        finally:
            if process is not None:
                self._clear_video_process(job_id, process)
            for descriptor in (master, slave):
                try:
                    os.close(descriptor)
                except OSError:
                    log_exception("service", "_run_video_process_with_progress:except:2584")
                    pass

    def _video_resource_sampler(self, job_id: str, stop_event: threading.Event) -> None:
        """Sample host and worker resources during video work, then exit with the job."""
        while not stop_event.wait(15):
            try:
                self._sample_video_resources(job_id)
            except Exception as exc:
                log_exception("service", "_video_resource_sampler:except:2592")
                self._video_run_event(job_id, "resource_sample_error", error_type=type(exc).__name__)

    def _sample_video_resources(self, job_id: str) -> None:
        with self.lock:
            metrics = self._video_run_metrics.get(job_id)
            job = self.video_jobs.get(job_id)
            if metrics is None or job is None:
                return
            phase = str(job.get("phase", "prepare"))
            renderer = self._video_processes.get(job_id)
            renderer_pid = renderer.pid if renderer and renderer.poll() is None else None
            previous = dict(metrics.get("resource_previous_stats", {}))
        now = time.monotonic()
        process_rows = {"worker": _process_resource_stats(os.getpid())}
        if renderer_pid:
            process_rows["renderer"] = _process_resource_stats(renderer_pid)
        snapshot = {
            "sampled_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "phase": phase,
            "cpu_count": os.cpu_count(),
            "gpu_memory_mb": None,
            "gpu_memory_method": "not exposed by the active local runtime",
            "processes": {},
        }
        snapshot.update(_system_memory_snapshot())
        for name, stats in process_rows.items():
            if not stats:
                continue
            prior = previous.get(name)
            elapsed = now - float(prior["sampled_clock"]) if prior else 0.0
            cpu_percent = None
            if prior and elapsed > 0:
                cpu_percent = round(max(0.0, stats["cpu_seconds"] - float(prior["cpu_seconds"])) / elapsed * 100, 1)
            snapshot["processes"][name] = {"rss_mb": stats["rss_mb"], "cpu_percent_interval": cpu_percent}
            stats["sampled_clock"] = now
        with self.lock:
            metrics = self._video_run_metrics.get(job_id)
            job = self.video_jobs.get(job_id)
            if metrics is None or job is None:
                return
            metrics["resource_previous_stats"] = process_rows
            observations = metrics.setdefault("comparison_resources", {"sample_count": 0})
            observations["sample_count"] += 1
            available = snapshot.get("available_estimate_mb")
            if isinstance(available, (int, float)):
                observations["min_available_mb"] = min(observations.get("min_available_mb", available), available)
            for name, row in snapshot["processes"].items():
                rss = row.get("rss_mb")
                if isinstance(rss, (int, float)):
                    key = f"peak_{name}_rss_mb"
                    observations[key] = max(observations.get(key, rss), rss)
            job["resource_snapshot"] = snapshot
        self._video_run_event(job_id, "resource_sample", phase=phase, resource_snapshot=snapshot)

    def _comparison_metrics(self, job_id):
        with self.lock:
            metrics = self._video_run_metrics.get(job_id) or {}
            stages = dict(metrics.get("stage_seconds") or {})
            now = time.monotonic()
            for name, since in (metrics.get("stage_started") or {}).items():
                stages[name] = stages.get(name, 0) + max(0, now - since)
            return {"fingerprint": metrics.get("comparison_fingerprint"), "model_id": metrics.get("model_id"),
                    "total_seconds": round(max(0, now - metrics.get("started_clock", now)), 3),
                    "prepare_seconds": stages.get("prepare"), "render_seconds": stages.get("ltx_render"),
                    "review_seconds": sum(stages.get(k, 0) for k in ("initial_review", "retake_render", "retake_review", "assembled_review")),
                    "export_seconds": stages.get("final_export"),
                    "resources": dict(metrics.get("comparison_resources") or {}),
                    "basis": "Wall time through export registration; media indexing may finish afterward."}

    def _video_run_event(self, job_id: str, event: str, **fields) -> None:
        """Append privacy-conscious operation diagnostics; never make logging a render dependency."""
        with self.lock:
            metrics = self._video_run_metrics.get(job_id)
            if metrics is None:
                return
            safe_fields = {
                key: value for key, value in fields.items()
                if (not any(token in key.casefold() for token in ("content", "token", "secret", "password", "credential", "path", "body"))
                    and not ("prompt" in key.casefold() and key not in {"prompt_match_score", "prompt_match_threshold"}))
                and key not in {"error", "message", "command", "stdout", "stderr"}
            }
            log_event("video_pipeline", event, "recorded", job_id=job_id,
                      project_id=metrics["project_id"], details=safe_fields)
            row = {
                "schema_version": 1,
                "event": event,
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "job_id": job_id,
                "project_id": metrics["project_id"],
                "execution_mode": metrics.get("execution_mode", "current"),
                "story_fingerprint": metrics["story_fingerprint"],
                "approach": metrics["approach"],
                "project_duration_seconds": metrics["project_duration_seconds"],
                "frame_rate": metrics["frame_rate"],
                "stage_seconds": dict(metrics["stage_seconds"]),
                **safe_fields,
            }
            if event in {"generation_complete", "generation_failed", "generation_cancelled"}:
                row["total_seconds"] = round(time.monotonic() - metrics["started_clock"], 3)
                metrics["finished_at"] = row["timestamp"]
            try:
                DATA_DIR.mkdir(parents=True, exist_ok=True)
                with (DATA_DIR / "video-generation-runs.jsonl").open("a", encoding="utf-8") as log:
                    log.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
            except OSError:
                log_exception("service", "_video_run_event:except:2695")
                pass
            job = self.video_jobs.get(job_id)
            if job is not None:
                operation_log = job.setdefault("operation_log", [])
                operation_log.append({key: row[key] for key in ("event", "timestamp") if key in row} | safe_fields)
                del operation_log[:-500]
            if event in {"generation_complete", "generation_failed", "generation_cancelled"}:
                stop_event = metrics.get("resource_stop_event")
                if isinstance(stop_event, threading.Event):
                    stop_event.set()
                self._video_run_metrics.pop(job_id, None)
        self._persist_video_pipeline_state(job_id)

    def _video_run_stage(self, job_id: str, stage: str, action: str, **fields) -> None:
        with self.lock:
            metrics = self._video_run_metrics.get(job_id)
            if metrics is None:
                return
            if action == "start":
                metrics["stage_started"][stage] = time.monotonic()
            elif action == "finish":
                started = metrics["stage_started"].pop(stage, None)
                if started is not None:
                    elapsed = round(time.monotonic() - started, 3)
                    metrics["stage_seconds"][stage] = round(metrics["stage_seconds"].get(stage, 0.0) + elapsed, 3)
                    fields["elapsed_seconds"] = elapsed
        self._video_run_event(job_id, f"{stage}_{action}", **fields)

    def _video_run_close_open_stages(self, job_id: str) -> None:
        with self.lock:
            metrics = self._video_run_metrics.get(job_id)
            open_stages = list(metrics.get("stage_started", {})) if metrics else []
        for stage in open_stages:
            self._video_run_stage(job_id, stage, "finish", interrupted=True)

    def video_job(self, job_id: str) -> dict | None:
        with self.lock:
            job = self.video_jobs.get(job_id)
            if not job:
                saved = self._video_job_store.get(job_id)
                if saved:
                    saved["progress"] = "Saved job history. Open the project for its video versions."
                return saved
            snapshot = dict(job)
            snapshot["processing_mode"] = "serial" if job.get("status") in {"queued", "running"} else "idle"
            snapshot["processing_measuring"] = False
            metrics = self._video_run_metrics.get(job_id)
            if metrics and job.get("status") not in {"complete", "failed", "cancelled"}:
                elapsed = max(0.0, time.monotonic() - metrics["started_clock"])
                phase = str(job.get("phase", "prepare"))
                if phase == "render":
                    render_started = float(metrics.get("render_started_clock", metrics["started_clock"]))
                    render_elapsed = max(0.0, time.monotonic() - render_started)
                    baseline_render = metrics.get("baseline_render_seconds")
                    fraction = float(metrics.get("render_progress_fraction", 0.0))
                    postprocessing = bool(metrics.get("render_postprocess_started"))
                    if postprocessing:
                        fraction = max(fraction, 0.94)
                    elif baseline_render:
                        fraction = max(fraction, min(0.94, render_elapsed / max(1.0, float(baseline_render))))
                    elif metrics.get("renderer_eta_seconds") is not None and render_elapsed > 0:
                        renderer_eta = max(0.0, float(metrics["renderer_eta_seconds"]))
                        fraction = max(fraction, min(0.94, render_elapsed / (render_elapsed + renderer_eta)))
                    remaining_render = max(0.0, float(baseline_render) * (1 - fraction)) if baseline_render and not postprocessing else None
                    renderer_eta = None if postprocessing else metrics.get("renderer_eta_seconds")
                    total_frames = int(metrics.get("frame_count", 0))
                    job["frame_progress"] = None if postprocessing else {"kind": "render_estimate", "completed": round(total_frames * fraction), "total": total_frames}
                    if renderer_eta is not None:
                        remaining_render = min(remaining_render, float(renderer_eta)) if remaining_render is not None else float(renderer_eta)
                    elif fraction > 0.02 and remaining_render is None:
                        remaining_render = render_elapsed * (1 - fraction) / fraction
                    if postprocessing:
                        job["progress_percent"] = max(float(job.get("progress_percent", 75)), 75.0)
                        job["pipeline_steps"] = _video_pipeline_state("render", int(job["progress_percent"]), job.get("execution_mode") == "fast")
                        job["estimated_remaining_seconds"] = max(5.0, float(metrics.get("baseline_post_render_seconds") or 15.0))
                    elif remaining_render is not None:
                        estimated_post = float(metrics.get("baseline_post_render_seconds") or 0)
                        if job.get("execution_mode") == "fast":
                            estimated_post = 5.0
                        elif not estimated_post:
                            estimated_total_render = float(baseline_render or (render_elapsed + remaining_render))
                            estimated_post = max(30.0, estimated_total_render * 0.12)
                        metrics["estimated_post_render_seconds"] = estimated_post
                        job["progress_percent"] = max(float(job.get("progress_percent", 12)), min(74.0, 12 + fraction * 64))
                        job["pipeline_steps"] = _video_pipeline_state("render", int(job["progress_percent"]), job.get("execution_mode") == "fast")
                        job["estimated_remaining_seconds"] = remaining_render + estimated_post
                elif phase == "review":
                    review_elapsed = max(0.0, time.monotonic() - float(metrics.get("review_started_clock", time.monotonic())))
                    post = max(1.0, float(metrics.get("baseline_post_render_seconds") or metrics.get("estimated_post_render_seconds") or 60.0))
                    # Pairwise visual review has no reliable duration bound; do
                    # not turn an expired render-based estimate into a false 0s.
                    job["estimated_remaining_seconds"] = max(5.0, post - review_elapsed, review_elapsed * 0.15)
                    if metrics.get("review_frames_total"):
                        frames_done = int(metrics.get("review_frames_done", 0))
                        frames_total = int(metrics["review_frames_total"])
                        review_fraction = min(1.0, frames_done / max(1, frames_total))
                        job["progress_percent"] = max(float(job.get("progress_percent", 78)), min(91.0, 78 + review_fraction * 13))
                        job["pipeline_steps"] = _video_pipeline_state("review", int(job["progress_percent"]), job.get("execution_mode") == "fast")
                        job["frame_progress"] = job.get("unit_progress") or {"kind": "review", "completed": frames_done, "total": frames_total}
                elif phase == "export":
                    export_elapsed = max(0.0, time.monotonic() - float(metrics.get("export_started_clock", time.monotonic())))
                    post = max(1.0, float(metrics.get("baseline_post_render_seconds") or metrics.get("estimated_post_render_seconds") or 60.0))
                    fraction = min(0.95, export_elapsed / post)
                    job["progress_percent"] = max(float(job.get("progress_percent", 92)), min(98.0, 92 + fraction * 6))
                    job["pipeline_steps"] = _video_pipeline_state("export", job["progress_percent"], job.get("execution_mode") == "fast")
                    job["estimated_remaining_seconds"] = max(5.0, post - export_elapsed, export_elapsed * 0.15)
                snapshot["elapsed_seconds"] = round(elapsed, 1)
                snapshot["estimated_remaining_seconds"] = job.get("estimated_remaining_seconds")
                snapshot["progress_percent"] = job.get("progress_percent", snapshot.get("progress_percent"))
                snapshot["pipeline_steps"] = job.get("pipeline_steps", snapshot.get("pipeline_steps"))
                snapshot["frame_progress"] = job.get("frame_progress", snapshot.get("frame_progress"))
                snapshot["current_operation"] = job.get("current_operation", snapshot.get("current_operation", ""))
                snapshot["operation_log"] = list(job.get("operation_log", []))[-500:]
                snapshot["resource_snapshot"] = job.get("resource_snapshot")
            return snapshot

    def cancel_video_job(self, job_id: str) -> dict:
        """Request cancellation and return immediately while the worker stops its process."""
        with self.lock:
            job = self.video_jobs.get(job_id)
            if job is None:
                raise ValueError("That video job was not found or has expired.")
            if job.get("status") == "cancelling":
                return dict(job)
            if job.get("status") not in {"queued", "running"}:
                raise ValueError("Only a queued or running video job can be cancelled.")
            job["cancel_requested"] = True
            job["status"] = "cancelling"
            job["current_operation"] = "Stopping generation safely"
            job["progress"] = "Cancellation requested. Stopping the local process…"
            process = self._video_processes.get(job_id)
            snapshot = dict(job)
        self._video_run_event(job_id, "cancellation_requested", current_operation="Stopping generation safely")
        if process is not None:
            try:
                threading.Thread(target=self._terminate_video_process, args=(job_id, process), daemon=True, name=f"tara-video-cancel-{job_id[:8]}").start()
            except Exception:
                log_exception("service", "cancel_video_job:except:2827")
                self._terminate_video_process(job_id, process)
        return snapshot

    def _terminate_video_process(self, job_id: str, process: subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except (AttributeError, OSError):
            log_exception("service", "_terminate_video_process:except:2836")
            try:
                process.terminate()
            except (AttributeError, OSError):
                log_exception("service", "_terminate_video_process:except:2839")
                pass
        try:
            process.wait(timeout=3)
        except (subprocess.TimeoutExpired, TypeError):
            log_exception("service", "_terminate_video_process:except:2843")
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (AttributeError, OSError):
                log_exception("service", "_terminate_video_process:except:2846")
                try:
                    process.kill()
                except (AttributeError, OSError):
                    log_exception("service", "_terminate_video_process:except:2849")
                    pass
        with self.lock:
            if self._video_processes.get(job_id) is process:
                self._video_processes.pop(job_id, None)

    def _register_video_process(self, job_id: str, process: subprocess.Popen) -> None:
        with self.lock:
            self._video_processes[job_id] = process
            cancel_requested = bool(self.video_jobs.get(job_id, {}).get("cancel_requested"))
        if cancel_requested:
            try:
                threading.Thread(target=self._terminate_video_process, args=(job_id, process), daemon=True).start()
            except Exception:
                log_exception("service", "_register_video_process:except:2862")
                self._terminate_video_process(job_id, process)

    def _clear_video_process(self, job_id: str, process: subprocess.Popen) -> None:
        with self.lock:
            if self._video_processes.get(job_id) is process:
                self._video_processes.pop(job_id, None)

    def _check_video_cancelled(self, job_id: str) -> None:
        with self.lock:
            if self.video_jobs.get(job_id, {}).get("cancel_requested"):
                raise VideoJobCancelled("Video job cancelled by the user.")

    def _begin_video_commit(self, job_id: str) -> None:
        """Atomically close the cancellation window before publishing the completed export."""
        with self.lock:
            job = self.video_jobs.get(job_id)
            if job is None:
                raise VideoJobCancelled("Video job is no longer active.")
            if job.get("cancel_requested"):
                raise VideoJobCancelled("Video job cancelled by the user.")
            job.update(status="finalizing", progress="Generation complete; saving the video to Saved projects…")

    def _finish_video_cancel(self, job_id: str) -> None:
        with self.lock:
            job = self.video_jobs.get(job_id)
            if not job:
                return
            project_id = job["project_id"]
            output_path = Path(job["output_path"])
            kind = job.get("kind", "generation")
            self._video_processes.pop(job_id, None)
        try:
            output_path.unlink(missing_ok=True)
        except OSError:
            log_exception("service", "_finish_video_cancel:except:2896")
            pass
        if kind == "generation":
            try:
                self.video_projects.mark_video_generation_failed(project_id)
            except ValueError:
                log_exception("service", "_finish_video_cancel:except:2901")
                pass
        with self.lock:
            if job_id in self.video_jobs:
                note = "Generation cancelled; the project is a draft again." if kind == "generation" else "Section update cancelled; the original video is preserved."
                metrics = self._video_run_metrics.get(job_id, {})
                elapsed_seconds = round(time.monotonic() - metrics["started_clock"], 3) if metrics.get("started_clock") else float(self.video_jobs[job_id].get("elapsed_seconds", 0))
                current = self.video_jobs[job_id]
                current.update(status="cancelled", phase="cancelled", current_operation="Generation cancelled", pipeline_steps=_video_pipeline_state("cancelled", float(current.get("progress_percent", 0)), current.get("execution_mode") == "fast"), progress=f"{note} Elapsed {_format_elapsed(elapsed_seconds)}.", output_path="", elapsed_seconds=elapsed_seconds, generation_duration_seconds=elapsed_seconds, estimated_remaining_seconds=None)
        if kind == "generation":
            self._video_run_close_open_stages(job_id)
            self._video_run_event(job_id, "generation_cancelled")
            self._persist_video_pipeline_state(job_id, force=True)

    def set_tts_voice(self, voice_name: str) -> None:
        if voice_name not in {voice["id"] for voice in installed_macos_voices()}:
            raise ValueError("Choose a voice currently installed in macOS.")
        self.settings.data.setdefault("voice", {})["voice"] = voice_name
        self.settings.save()

    def set_output_directories(self, directories: dict) -> dict[str, str]:
        if not isinstance(directories, dict):
            raise ValueError("Choose save locations for each file type.")
        current = self.settings.output_directories
        policy = FolderPolicy(self.settings.folders)
        cleaned: dict[str, str] = {}
        for file_type, default_path in current.items():
            raw = str(directories.get(file_type, default_path) or "").strip()
            if not raw:
                cleaned[file_type] = ""
                continue
            path = Path(raw).expanduser().resolve()
            if path.exists() and not path.is_dir():
                raise ValueError(f"{path} is a file. Choose a folder for {file_type} outputs.")
            if not policy.can_write(path):
                raise ValueError(f"{path} must be inside a folder already granted read-write access in Tara.")
            cleaned[file_type] = str(path)
        self.settings.data["output_directories"] = cleaned
        self.settings.save()
        return cleaned

    def set_image_generation_url(self, endpoint: str) -> str:
        endpoint = str(endpoint or "").strip().rstrip("/")
        if endpoint:
            parsed = urlparse(endpoint)
            if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password or parsed.path not in {"", "/"}:
                raise ValueError("Enter a local Stable Diffusion WebUI API address such as http://127.0.0.1:7860.")
            if parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
                raise ValueError("The image generator must run on this computer. Remote image endpoints are not supported.")
        self.settings.data["image_generation_url"] = endpoint
        self.settings.save()
        return endpoint or "http://127.0.0.1:7860"

    def set_speaker_model(self, model_path: str) -> dict:
        path = Path(model_path).expanduser().resolve()
        if path.suffix.lower() != ".onnx" or not path.is_file() or path.stat().st_size > 250_000_000:
            raise ValueError("Choose an existing local ONNX model file smaller than 250 MB.")
        model_hash = _file_sha256(path)
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            profiles = memory.speaker_profiles()
        finally:
            memory.close()
        current = str(self.settings.data.get("speaker_verification_model", ""))
        current_hash = str(self.settings.data.get("speaker_verification_model_sha256", ""))
        if any(profile["enrolled"] or profile["pending_languages"] for profile in profiles) and current_hash != model_hash:
            raise ValueError("Enrolled voice profiles are locked to their verification model weights. You can relink the same ONNX model, but cannot select different model contents after enrollment.")
        self.settings.data["speaker_verification_model"] = str(path)
        self.settings.data["speaker_verification_model_sha256"] = model_hash
        self.settings.save()
        return model_status(str(path))

    def begin_voice_enrollment(
        self, *, name: str, language: str, password: str = "", profile_id: str = "",
        initial_password: str = "", confirm_password: str = "", defer_authorization: bool = False,
    ) -> dict:
        status = model_status(str(self.settings.data.get("speaker_verification_model", "")))
        if not status["runtime_available"]:
            raise ValueError("Install sherpa-onnx locally to enable speaker enrollment. Tara will not install it over the network.")
        if not status.get("numpy_available", False):
            raise ValueError("Install NumPy locally to enable speaker enrollment. Tara will not install it over the network.")
        if not status["model_available"]:
            raise ValueError("Choose a local speaker embedding .onnx model in Settings first.")
        if _file_sha256(Path(status["model_path"])) != self.settings.data.get("speaker_verification_model_sha256"):
            raise ValueError("The local speaker model changed after it was selected. Select it again before enrollment.")
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.admin_status()["configured"] and not defer_authorization:
                if initial_password != confirm_password:
                    raise ValueError("The admin passwords do not match.")
            result = memory.begin_speaker_enrollment(
            name="", language=language, password=password,
                profile_id=profile_id, initial_password=initial_password,
                defer_authorization=defer_authorization,
            )
        finally:
            memory.close()
        if not self.active_profile_id or result["profile"]["is_primary"]:
            self.active_profile_id = result["profile"]["id"]
        token = secrets.token_urlsafe(32)
        self._enrollment_tokens[token] = (
            result["profile"]["id"], language,
            str(self.settings.data.get("speaker_verification_model_sha256", "")),
            time.monotonic() + 30 * 60, True, not bool(profile_id),
        )
        result["enrollment_token"] = token
        return result

    def enroll_voice_sample(self, wav_path: Path, profile_id: str, language: str, token: str) -> dict:
        enrollment = self._enrollment_tokens.get(token)
        if not enrollment or enrollment[:2] != (profile_id, language) or enrollment[3] < time.monotonic():
            raise ValueError("This enrollment session is invalid or expired. Authenticate again in Settings.")
        model_path = str(self.settings.data.get("speaker_verification_model", ""))
        model_hash = _file_sha256(Path(model_path)) if model_path else ""
        if enrollment[2] != model_hash:
            self._enrollment_tokens.pop(token, None)
            raise ValueError("The speaker model changed during enrollment. Start this enrollment again.")
        embedding = self.speaker_provider.embedding_from_wav(wav_path, model_path)
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            result = memory.add_speaker_sample(profile_id, language, embedding, model_hash, required_samples=3)
            if result["complete"]:
                if len(enrollment) < 5 or not enrollment[4]:
                    self._enrollment_tokens.pop(token, None)
                else:
                    result["needs_save"] = True
                    result["needs_name"] = enrollment[5]
            return result
        finally:
            memory.close()

    def name_enrolled_profile(
        self, profile_id: str, name: str, token: str, *, password: str = "",
        initial_password: str = "", confirm_password: str = "",
    ) -> dict:
        enrollment = self._enrollment_tokens.get(token)
        if not enrollment or enrollment[0] != profile_id or enrollment[3] < time.monotonic() or len(enrollment) < 5 or not enrollment[4]:
            raise ValueError("This profile naming session is invalid or expired.")
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            profile = memory.complete_speaker_enrollment(
                profile_id, name, password=password,
                initial_password=initial_password, confirm_password=confirm_password,
                is_new=enrollment[5],
            )
            self._enrollment_tokens.pop(token, None)
            return profile
        finally:
            memory.close()

    def cancel_voice_enrollment(self, profile_id: str, language: str, token: str) -> None:
        enrollment = self._enrollment_tokens.get(token)
        if not enrollment or enrollment[0] != profile_id or enrollment[1] != language or enrollment[3] < time.monotonic():
            raise ValueError("This voice enrollment session has expired.")
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            memory.cancel_speaker_enrollment(profile_id, language, discard_profile=bool(enrollment[5]))
            self._enrollment_tokens.pop(token, None)
            if enrollment[5] and self.active_profile_id == profile_id:
                profile = memory.default_speaker_profile()
                self.active_profile_id = profile["id"] if profile and profile["enrolled"] else ""
        finally:
            memory.close()

    def export_speaker_profile(self, profile_id: str, password: str) -> dict:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.verify_admin_password(password):
                raise ValueError("The admin password is incorrect.")
            return memory.export_speaker_profile(profile_id)
        finally:
            memory.close()

    def export_speaker_enrollment(self, profile_id: str, language: str, password: str) -> dict:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.verify_admin_password(password):
                raise ValueError("The admin password is incorrect.")
            return memory.export_speaker_enrollment(profile_id, language)
        finally:
            memory.close()

    def rename_speaker_profile(self, profile_id: str, name: str, password: str) -> dict:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.verify_admin_password(password):
                raise ValueError("The admin password is incorrect.")
            return memory.rename_speaker_profile(profile_id, name)
        finally:
            memory.close()

    def delete_speaker_profile(self, profile_id: str, password: str) -> None:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.verify_admin_password(password):
                raise ValueError("The admin password is incorrect.")
            memory.delete_speaker_profile(profile_id)
            if self.active_profile_id == profile_id:
                profile = memory.default_speaker_profile()
                self.active_profile_id = profile["id"] if profile and profile["enrolled"] else ""
            profile = memory.default_speaker_profile()
            self.default_user_id = profile["id"] if profile else "default"
        finally:
            memory.close()

    def delete_speaker_enrollment(self, profile_id: str, language: str, password: str) -> dict:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.verify_admin_password(password):
                raise ValueError("The admin password is incorrect.")
            profile = memory.delete_speaker_enrollment(profile_id, language)
        finally:
            memory.close()
        if self.active_profile_id == profile_id and not profile["enrolled"]:
            self.active_profile_id = ""
        return profile

    def identify_voice(self, wav_path: Path, language: str | None = None) -> dict:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            status = self.speaker_provider.model_status(str(self.settings.data.get("speaker_verification_model", "")))
            if not status["runtime_available"] or not status.get("numpy_available", False) or not status["model_available"]:
                raise ValueError("Voice input is locked until the local speaker-verification runtime and ONNX model are installed.")
            model_hash = _file_sha256(Path(status["model_path"]))
            if model_hash != self.settings.data.get("speaker_verification_model_sha256"):
                raise ValueError("The local speaker model changed after enrollment. Restore the selected model before using voice input.")
            vector = self.speaker_provider.embedding_from_wav(wav_path, status["model_path"])
            profile, matched_language, _score = memory.identify_speaker(
                vector, model_hash, float(self.settings.data.get("speaker_match_threshold", 0.52)), language=language
            )
            if not profile:
                raise UnknownSpeakerError("Voice ignored: it did not match an enrolled voice profile. You can still type to Tara.")
            return {"profile": profile, "language": matched_language}
        finally:
            memory.close()

    def verify_voice(self, wav_path: Path) -> dict:
        match = self.identify_voice(wav_path)
        profile = match["profile"]
        self.active_profile_id = profile["id"]
        return match

    def preview_speaker_enrollment(self, wav_path: Path, profile_id: str, language: str) -> dict:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            expected = next((item for item in memory.speaker_profiles() if item["id"] == profile_id), None)
            if not expected or language not in expected["languages"]:
                raise ValueError("Choose a completed language enrollment to preview.")
        finally:
            memory.close()
        match = self.identify_voice(wav_path, language=language)
        return {
            "matched": match["profile"]["id"] == profile_id,
            "profile_name": match["profile"]["name"],
            "language": language,
        }

    def set_primary_profile(self, profile_id: str, password: str) -> dict:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            profile = memory.set_primary_speaker(profile_id, password)
        finally:
            memory.close()
        if self.voice_input_mode == "profiles":
            self.active_profile_id = profile_id
        self.default_user_id = profile_id
        return profile

    def transfer_admin(self, profile_id: str, password: str) -> dict:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            return memory.transfer_admin(profile_id, password)
        finally:
            memory.close()

    def change_admin_password(self, current_password: str, new_password: str) -> None:
        if not 8 <= len(new_password) <= 20:
            raise ValueError("The new password must be 8–20 characters long.")
        if not re.search(r"[A-Z]", new_password):
            raise ValueError("The new password must include an uppercase letter.")
        if not re.search(r"[a-z]", new_password):
            raise ValueError("The new password must include a lowercase letter.")
        if not re.search(r"[0-9]", new_password):
            raise ValueError("The new password must include a number.")
        if not re.search(r"[^A-Za-z0-9]", new_password):
            raise ValueError("The new password must include a special character.")
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            memory.change_admin_password(current_password, new_password)
        finally:
            memory.close()

    def set_speech_recognition_language(self, language: str) -> str:
        get_language(language)
        with self.lock:
            self.active_language = language
            self.settings.data["active_language"] = language
            self.settings.save()
        return language

    def _switch_language_if_requested(self, text: str) -> None:
        target = detect_language_switch(text, list(LANGUAGES))
        if target:
            self.set_speech_recognition_language(target)

    def _enrolled_language_names(self, profile_id: str) -> list[str]:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            profile = next((item for item in memory.speaker_profiles() if item["id"] == profile_id), None)
            return [get_language(code)["name"] for code in profile["languages"]] if profile else []
        finally:
            memory.close()

    def preview_voice(self, voice_name: str) -> None:
        voice = next((voice for voice in installed_macos_voices() if voice["id"] == voice_name), None)
        if not voice:
            raise ValueError("That macOS voice is no longer installed.")
        greeting, label = voice_preview_phrases(voice["name"], voice["locale"])
        threading.Thread(target=Voice(voice_name, self.settings.voice_rate).speak,
                         args=(f"{greeting} {label}",), daemon=True).start()

    def _language_voice(self, language_code: str) -> str:
        preferred = self.settings.voice_name
        tts_locale = get_language(language_code)["tts"]
        installed = installed_macos_voices()
        selected = next((item for item in installed if item["id"] == preferred), None)
        if selected and selected["locale"] == tts_locale:
            return preferred
        localized = next((item["id"] for item in installed if item["locale"] == tts_locale), None)
        return localized or preferred

    def set_approval(self, approval_key: str, enabled: bool) -> None:
        if approval_key.startswith(("internet.search:", "internet.fetch:", "skill.download:")):
            raise ValueError("Web access is managed by protocol permissions; per-URL approvals are disabled.")
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            approval = next((item for item in memory.approvals() if item["key"] == approval_key), None)
            if approval is None:
                raise ValueError("That approval is not in Tara's list.")
            memory.set_approval(approval_key, approval["label"], enabled)
        finally:
            memory.close()

    def set_web_permission(self, permission: str, enabled: bool) -> None:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            memory.set_web_permission(permission, enabled)
        finally:
            memory.close()

    def set_web_search_settings(self, payload: dict) -> None:
        provider = str(payload.get("provider", "google")).strip().lower()
        if provider not in {"google", "brave", "disabled"}:
            raise ValueError("Choose Google Custom Search, Brave Search, or Disabled.")
        country = str(payload.get("country", "IN")).strip().upper()
        if len(country) != 2 or not country.isalpha():
            raise ValueError("Country must be a two-letter code, such as IN or US.")
        cx = str(payload.get("google_cx", "")).strip()
        if len(cx) > 256 or any(ord(ch) < 32 for ch in cx):
            raise ValueError("Google Search Engine ID is invalid.")
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            credential = payload.get("api_key")
            if credential:
                credential_provider = "google" if provider == "google" else "brave"
                memory.web_search_credentials(credential_provider, key=str(credential))
                self.settings.data[f"web_search_{credential_provider}_key_configured"] = True
            if payload.get("clear_key") is True:
                credential_provider = "google" if provider == "google" else "brave"
                memory.web_search_credentials(credential_provider, clear=True)
                self.settings.data[f"web_search_{credential_provider}_key_configured"] = False
        finally:
            memory.close()
        self.settings.data["web_search_provider"] = provider
        self.settings.data["web_search_country"] = country
        self.settings.data["web_search_google_cx"] = cx
        self.settings.save()

    def set_skill(self, skill_id: str, enabled: bool) -> None:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            memory.set_skill_enabled(skill_id, enabled)
        finally:
            memory.close()

    def mcp_server_status(self) -> list[dict]:
        results = []
        for item in self.settings.data.get("mcp_servers") or []:
            if not isinstance(item, dict):
                continue
            server = {"id": str(item.get("id") or ""), "name": str(item.get("name") or "MCP server"), "url": str(item.get("url") or ""), "enabled": bool(item.get("enabled", True))}
            if os.environ.get("TARA_TAURI_WORKER") == "1":
                server.update(status="disabled", tool_count=0, tools=[])
                results.append(server)
                continue
            try:
                details = MCPClient.inspect_server(server["name"], server["url"])
                server.update(status="connected", tool_count=details["tool_count"], tools=details["tools"])
            except (MCPError, OSError, ValueError) as exc:
                server.update(status="unavailable", tool_count=0, tools=[], error=str(exc)[:240])
            results.append(server)
        return results

    def add_mcp_server(self, name: str, url: str) -> dict:
        name = " ".join(name.split())[:80]
        if not name:
            raise ValueError("Enter a name for this MCP server.")
        url = validate_server_url(url)
        details = MCPClient.inspect_server(name, url)
        base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:18] or "server"
        servers = self.settings.data.setdefault("mcp_servers", [])
        if any(str(item.get("url", "")).rstrip("/") == url for item in servers if isinstance(item, dict)):
            raise ValueError("That MCP URL is already connected.")
        server_id, suffix = base, 2
        existing = {str(item.get("id", "")) for item in servers if isinstance(item, dict)}
        while server_id in existing:
            server_id = f"{base[:14]}_{suffix}"
            suffix += 1
        server = {"id": server_id, "name": name, "url": url, "enabled": True}
        servers.append(server)
        self.settings.save()
        return {**server, "status": "connected", "tool_count": details["tool_count"], "tools": details["tools"]}

    def remove_mcp_server(self, server_id: str) -> None:
        servers = self.settings.data.get("mcp_servers") or []
        remaining = [item for item in servers if not (isinstance(item, dict) and str(item.get("id")) == server_id)]
        if len(remaining) == len(servers):
            raise ValueError("That MCP connection is not in Tara's settings.")
        self.settings.data["mcp_servers"] = remaining
        self.settings.save()

    def download_skill(self, url: str, name: str) -> str:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.skill_enabled("internet_read"):
                raise ValueError("Enable Internet reading in Settings before downloading a skill.")
            if urlparse(url).scheme not in {"http", "https"}:
                raise ValueError("Tara downloads skills from public HTTP or HTTPS URLs.")
            from tara.tools import _validate_web_url
            _parsed, private_host = _validate_web_url(url)
            memory.authorize_web_request(url, "GET", private_host=private_host)

            def authorize_redirect(target: str, method: str, *, private_host: bool = False) -> str:
                from tara.tools import _validate_web_url
                _target, target_private = _validate_web_url(target)
                return memory.authorize_web_request(target, method, private_host=target_private)

            body = _read_public_url(url, 32_000, authorize=authorize_redirect)
            if b"\0" in body:
                raise ValueError("Only plain-text skill instructions can be added.")
            content = body.decode("utf-8", errors="replace")
            if "<html" in content[:1000].lower():
                parser = _ReadableText(); parser.feed(content); content = "\n".join(parser.parts)
            if not content.strip():
                raise ValueError("That page has no readable skill instructions.")
            return memory.add_skill(name, content, url)
        finally:
            memory.close()

    def current_user_id(self) -> str:
        if self.voice_input_mode == "profiles" and self.active_profile_id:
            return self.active_profile_id
        return self.default_user_id

    def create_conversation(self, kind: str = "chat", title: str = "New Chat", conversation_id: str = "") -> dict:
        if conversation_id and not re.fullmatch(r"[a-f0-9]{32}", conversation_id):
            raise ValueError("The video conversation identifier is invalid.")
        conversation_id = conversation_id or uuid.uuid4().hex
        kind = "video" if kind == "video" else "chat"
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            created = memory.create_conversation(conversation_id, title, self.current_user_id(), kind=kind)
        finally:
            memory.close()
        return created

    def conversations(self) -> list[dict]:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            return memory.conversations(self.current_user_id())
        finally:
            memory.close()

    def prepare_conversation_id(self, conversation_id: str) -> str:
        if not re.fullmatch(r"(?:[a-f0-9]{16,64}|video_[a-f0-9]{16,64}|default)", conversation_id):
            return uuid.uuid4().hex
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            owner = memory.conversation_user(conversation_id)
            return uuid.uuid4().hex if owner is not None and owner != self.current_user_id() else conversation_id
        finally:
            memory.close()

    def delete_conversation(self, conversation_id: str) -> dict:
        if not re.fullmatch(r"(?:[a-f0-9]{16,64}|video_[a-f0-9]{16,64}|default)", conversation_id):
            raise ValueError("Choose a saved conversation to delete.")
        linked_projects = [project for project in self.video_projects.list()
                           if project.get("manifest", {}).get("conversation_id") == conversation_id]
        if any(project.get("status") not in {"draft", "generated"} for project in linked_projects):
            raise ValueError("A video conversation with an active generation cannot be deleted.")
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            memory.user_id = self.current_user_id()
            episodes = memory.conversation_history(conversation_id)
            outcomes = [episode["outcome"] for episode in episodes]
            outcomes.extend(version.get("assistant", "") for episode in episodes for version in episode.get("versions", []))
            if not memory.delete_conversation(conversation_id, self.current_user_id()):
                raise ValueError("That saved conversation no longer exists.")
            for project in linked_projects:
                self.video_projects.delete(project["id"])
            return {"deleted": True, "id": conversation_id, "temporary_artifacts_removed": discard_chat_artifacts(outcomes), "video_projects_removed": len(linked_projects)}
        finally:
            memory.close()

    def rename_conversation(self, conversation_id: str, title: str) -> dict:
        if not re.fullmatch(r"(?:[a-f0-9]{16,64}|video_[a-f0-9]{16,64}|default)", conversation_id):
            raise ValueError("Choose a saved conversation to rename.")
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.rename_conversation(conversation_id, title, self.current_user_id()):
                raise ValueError("That saved conversation no longer exists.")
            return next(item for item in memory.conversations(self.current_user_id()) if item["id"] == conversation_id)
        finally:
            memory.close()

    def merge_conversations(self, source_id: str, target_id: str) -> dict:
        if not all(re.fullmatch(r"(?:[a-f0-9]{16,64}|video_[a-f0-9]{16,64}|default)", item) for item in (source_id, target_id)):
            raise ValueError("Choose two saved conversations to merge.")
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.merge_conversations(source_id, target_id, self.current_user_id()):
                raise ValueError("One of those conversations no longer exists.")
            return next(item for item in memory.conversations(self.current_user_id()) if item["id"] == target_id)
        finally:
            memory.close()

    def history(self, conversation_id: str = "default") -> list[dict]:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            memory.user_id = self.current_user_id()
            episodes = memory.conversation_history(limit=10_000, conversation_id=conversation_id)
            history = []
            for episode in episodes:
                safe_actions = []
                has_web_action = any(action.get("tool") in {"web_search", "web_fetch"} for action in episode["actions"])
                for action in episode["actions"]:
                    tool = action.get("tool", "action")
                    item = {"tool": tool, "result": "", "arguments": {}}
                    if tool in {"web_search", "web_fetch"}:
                        arguments = action.get("arguments") or {}
                        item.update({
                            "provider": redact_trace_text(str(arguments.get("provider", "web")), 60),
                            "query": redact_trace_text(str(arguments.get("query", "")), 180),
                            "url": display_public_url(str(arguments.get("request_url", arguments.get("url", "")))),
                            "result": web_trace_summary(tool, arguments, str(action.get("result", ""))),
                        })
                    elif tool in {"write_file", "make_directory", "create_project"}:
                        item["result"] = redact_trace_text(str(action.get("result", "")), 240)
                    safe_actions.append(item)
                history.append({
                    "id": episode["id"],
                    "user": episode["user_text"],
                    "assistant": clean_web_output(episode["outcome"]) if has_web_action else episode["outcome"],
                    "created_at": episode["created_at"],
                    "duration_seconds": episode.get("duration_seconds", 0),
                    "actions": safe_actions,
                    "versions": [
                        {"user": version.get("user", ""), "assistant": version.get("assistant", ""),
                         "created_at": version.get("created_at", episode["created_at"]),
                         "duration_seconds": version.get("duration_seconds", 0)}
                        for version in episode.get("versions", [])
                    ],
                })
            return history
        finally:
            memory.close()

    def delete_message_pair(self, conversation_id: str, episode_id: int) -> dict:
        if not re.fullmatch(r"(?:[a-f0-9]{16,64}|video_[a-f0-9]{16,64}|default)", conversation_id):
            raise ValueError("Choose a saved conversation first.")
        if episode_id <= 0:
            raise ValueError("Choose a saved message pair to delete.")
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            memory.user_id = self.current_user_id()
            episodes = memory.conversation_history(conversation_id)
            episode = next((item for item in episodes if int(item["id"]) == episode_id), None)
            if episode is None:
                raise ValueError("That saved message pair no longer exists.")
            deleted_conversation = memory.delete_episode(episode_id, conversation_id, self.current_user_id())
            if deleted_conversation is None:
                raise ValueError("That saved message pair no longer exists.")
            all_outcomes = [episode["outcome"], *(version.get("assistant", "") for version in episode.get("versions", []))]
            removed = discard_chat_artifacts(all_outcomes)
            return {"deleted": True, "conversation_id": conversation_id, "episode_id": episode_id, "conversation_deleted": deleted_conversation, "temporary_artifacts_removed": removed}
        finally:
            memory.close()

    def memories(self) -> dict:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            memory.user_id = self.current_user_id()
            actions = []
            for episode in memory.recent_action_entries(user_id=self.current_user_id()):
                actions.append({
                    "id": episode["id"],
                    "request": episode["user_text"],
                    "actions": [
                        {
                            "tool": action.get("tool", "action"),
                            "result": action.get("result", "")[:240]
                            if action.get("tool") in {"write_file", "make_directory", "create_project"}
                            else "",
                        }
                        for action in episode["actions"]
                    ],
                    "outcome": episode["outcome"],
                })
            return {"facts": memory.teaching_entries(limit=200, user_id=self.current_user_id()), "recent_actions": actions}
        finally:
            memory.close()

    def remember(self, fact: str) -> int:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            return memory.remember(fact, self.current_user_id())
        finally:
            memory.close()

    def update_memory_fact(self, fact_id: int, text: str) -> None:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.update_teaching(fact_id, text, self.current_user_id()):
                raise ValueError("That remembered fact no longer exists.")
        finally:
            memory.close()

    def delete_memory_fact(self, fact_id: int) -> None:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.delete_teaching(fact_id, self.current_user_id()):
                raise ValueError("That remembered fact no longer exists.")
        finally:
            memory.close()

    def delete_recent_action(self, episode_id: int) -> None:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.delete_recent_action(episode_id, self.current_user_id()):
                raise ValueError("That recent action no longer exists.")
        finally:
            memory.close()

    def health(self) -> dict:
        llama_cpp_ready = False
        if self.settings.model.startswith("llama.cpp:"):
            running = self.model_provider.running_models()
            llama_cpp_ready = bool(running and self.settings.model.removeprefix("llama.cpp:") in running)
            model_provider = "llama.cpp"
            ollama_ready = False
        else:
            ollama_ready = self.settings.model in available_ollama_models(self.settings)
            model_provider = "ollama"
        return {
            "ok": not self.stopping,
            "name": self.settings.name,
            "model": self.settings.model,
            "ollama_ready": ollama_ready,
            "ollama_installed": bool(ollama_for(self.settings).executable),
            "llama_cpp_ready": llama_cpp_ready,
            "llama_cpp_installed": _llama_server_executable(self.settings) is not None,
            "model_provider": model_provider,
        }

    def start_turn(self, text: str, conversation_id: str = "default", speak_reply: bool = False, attachments=None, edit_episode_id: int | None = None) -> str:
        text = text.strip()
        prepared_attachments = prepare_attachments(attachments)
        if not text and not prepared_attachments:
            raise ValueError("Type or say something first.")
        if not text:
            text = "Please review the attached file(s)."
        if len(text) > MAX_TEXT:
            raise ValueError(f"Messages are limited to {MAX_TEXT:,} characters.")
        if edit_episode_id is not None:
            memory = Memory(DATA_DIR / "memory.sqlite")
            try:
                memory.user_id = self.current_user_id()
                if memory.episode_outcome(int(edit_episode_id), conversation_id, memory.user_id) is None:
                    raise ValueError("That message pair no longer exists and cannot be edited.")
            finally:
                memory.close()
        self._switch_language_if_requested(text)
        with self.lock:
            if self.stopping:
                raise RuntimeError("Tara is stopping. Restart the app to continue.")
            job_id = uuid.uuid4().hex
            self.jobs[job_id] = {
                "status": "working",
                "events": [],
                "cancel": threading.Event(),
                "speech_interrupt": threading.Event(),
                "incoming": queue.Queue(),
                "agent": None,
                "profile_id": self.active_profile_id if self.voice_input_mode == "profiles" else "",
                "user_id": self.current_user_id(),
                "speak_reply": bool(speak_reply),
                "attachments": prepared_attachments,
                "language": self.active_language,
                "conversation_id": conversation_id if re.fullmatch(r"(?:[a-f0-9]{16,64}|video_[a-f0-9]{16,64}|default)", conversation_id) else "default",
                "edit_episode_id": int(edit_episode_id) if edit_episode_id is not None else None,
            }
            self._emit(job_id, "status", text="Tara is thinking…")
        threading.Thread(target=self._run_turn, args=(job_id, text), daemon=True).start()
        return job_id

    def interrupt_or_start_turn(self, job_id: str, text: str, conversation_id: str = "default", speak_reply: bool = False) -> dict:
        """Treat voice as an interruption while a turn runs, otherwise start the next turn.

        Hands-free transcription can finish just after a reply completes. Keep the
        status check and decision atomic so late speech is not discarded.
        """
        text = text.strip()
        if not text:
            raise ValueError("Say or type the update you want Tara to use.")
        if len(text) > MAX_TEXT:
            raise ValueError(f"Updates are limited to {MAX_TEXT:,} characters.")
        with self.lock:
            job = self.jobs.get(job_id) if job_id else None
            if job and job["user_id"] != self.current_user_id():
                raise ValueError("This reply belongs to another user. Wait for it to finish, then start a new chat.")
            if job and job["status"] != "done":
                agent = job.get("agent")
                if agent is not None:
                    agent.add_direction(text)
                else:
                    job["incoming"].put(text)
                job["speak_reply"] = bool(job.get("speak_reply") or speak_reply)
                job["speech_interrupt"].set()
                for pending in self.confirmations.values():
                    if pending.get("job_id") == job_id:
                        pending["decision"] = "interrupt"
                        pending["signal"].set()
                self._emit(job_id, "direction_queued", text="Tara heard your update and will adjust the remaining work.")
                return {"queued": True}
            target_conversation = (job or {}).get("conversation_id") or conversation_id or "default"
            next_job_id = self.start_turn(text, target_conversation, speak_reply=speak_reply)
            return {"queued": False, "job_id": next_job_id, "conversation_id": target_conversation}

    def interrupt(self, job_id: str, text: str) -> None:
        text = text.strip()
        if not text:
            raise ValueError("Say or type the update you want Tara to use.")
        if len(text) > MAX_TEXT:
            raise ValueError(f"Updates are limited to {MAX_TEXT:,} characters.")
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or job["status"] == "done":
                raise ValueError("That turn has already finished. Send a new message instead.")
            if job["user_id"] != self.current_user_id():
                raise ValueError("This reply belongs to another user. Wait for it to finish, then start a new chat.")
            agent = job.get("agent")
            if agent is not None:
                agent.add_direction(text)
            else:
                job["incoming"].put(text)
            job["speech_interrupt"].set()
            for pending in self.confirmations.values():
                if pending.get("job_id") == job_id:
                    pending["decision"] = "interrupt"
                    pending["signal"].set()
            self._emit(job_id, "direction_queued", text="Tara heard your update and will adjust the remaining work.")

    def cancel_turn(self, job_id: str) -> dict:
        with self.lock:
            job = self.jobs.get(job_id)
            if not job or job["status"] == "done":
                return {"cancelled": False, "message": "That turn has already finished."}
            if job["user_id"] != self.current_user_id():
                raise ValueError("This reply belongs to another user.")
            job["cancel"].set()
            job["speech_interrupt"].set()
            for pending in self.confirmations.values():
                if pending.get("job_id") == job_id:
                    pending["decision"] = "cancel"
                    pending["signal"].set()
            agent = job.get("agent")
            if agent is not None:
                agent.interruptions.put_nowait("\0cancel")
            self._emit(job_id, "status", text="Stopping Tara…")
            return {"cancelled": True}

    def _emit(self, job_id: str, event_type: str, **data) -> None:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                return
            job["events"].append({"seq": len(job["events"]) + 1, "type": event_type, **data})

    def _request_confirmation(self, job_id: str, question: str, approval_key: str, approval_label: str) -> bool:
        tauri_worker = os.environ.get("TARA_TAURI_WORKER") == "1"
        if tauri_worker:
            from tara.broker_client import request_authorization

            result = request_authorization("authorization.confirm_once", {
                "question": str(question)[:6000],
                "scope": str(approval_key)[:256],
                "label": str(approval_label)[:240],
            })
            return result.get("ok") is True
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            enabled = memory.approval_enabled(approval_key)
            exists = memory.approval_exists(approval_key)
        finally:
            memory.close()
        if enabled:
            return True
        confirmation_id = uuid.uuid4().hex
        signal = threading.Event()
        pending = {"signal": signal, "decision": "cancel", "job_id": job_id}
        with self.lock:
            self.confirmations[confirmation_id] = pending
        self._emit(job_id, "confirmation", confirmation_id=confirmation_id, question=question,
                   approval_key=approval_key, approval_label=approval_label,
                   approval_disabled=exists, allow_always=True)
        answered = signal.wait(timeout=300)
        with self.lock:
            self.confirmations.pop(confirmation_id, None)
        decision = pending["decision"]
        if answered and decision in {"always", "reenable"}:
            memory = Memory(DATA_DIR / "memory.sqlite")
            try:
                memory.set_approval(approval_key, approval_label, True)
            finally:
                memory.close()
        return answered and decision in {"once", "always", "reenable"}

    def answer_confirmation(self, confirmation_id: str, decision: str | bool) -> bool:
        with self.lock:
            pending = self.confirmations.get(confirmation_id)
            if pending is None:
                return False
            if isinstance(decision, bool):
                decision = "once" if decision else "cancel"
            if decision not in {"once", "always", "reenable", "cancel"}:
                return False
            if os.environ.get("TARA_TAURI_WORKER") == "1" and decision in {"always", "reenable"}:
                return False
            pending["decision"] = decision
            pending["signal"].set()
            return True

    def _run_turn(self, job_id: str, text: str) -> None:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            job = self.jobs[job_id]
            memory.user_id = job["user_id"]
            agent = Agent(
                self.settings,
                memory,
                lambda question, key, label: self._request_confirmation(job_id, question, key, label),
                response_mode=self.response_mode,
                interruptions=job["incoming"],
                conversation_id=job["conversation_id"],
                edit_episode_id=job.get("edit_episode_id"),
            )
            with self.lock:
                job["agent"] = agent
            completed = False
            while not job["cancel"].is_set():
                reply = agent.handle(
                    text,
                    progress=lambda event: self._emit(job_id, event.pop("type"), **event),
                    cancelled=job["cancel"].is_set,
                    attachments=job.get("attachments") or [],
                )
                with self.lock:
                    directions = agent.drain_directions()
                    job["speech_interrupt"].clear()
                if directions:
                    for direction in directions:
                        self._switch_language_if_requested(direction)
                    job["language"] = self.active_language
                    text = "Please revise the remaining response based on these new directions: " + "\n".join(directions)
                    continue
                if job["cancel"].is_set():
                    break
                self._emit(job_id, "reply", text=reply)
                if job["speak_reply"] or self.settings.data.get("speech_output_mode", "always") == "always":
                    self._emit(job_id, "status", text="Tara is speaking…")
                    try:
                        Voice(self.settings.voice_name, self.settings.voice_rate).speak(
                            reply, cancel_event=job["speech_interrupt"]
                        )
                    except Exception as speech_error:
                        self._emit(job_id, "speech_error", text=f"Tara’s reply is ready, but macOS could not play it: {speech_error}")
                with self.lock:
                    directions = agent.drain_directions()
                    job["speech_interrupt"].clear()
                    cancelled = job["cancel"].is_set()
                    if not directions and not cancelled:
                        # Mark completion while holding the same lock used by
                        # interrupt_or_start_turn. A direction arriving at the
                        # end of a reply now either gets queued before this
                        # check or starts a new turn after the job is done.
                        job["status"] = "done"
                        self._emit(job_id, "complete")
                        completed = True
                if directions and not cancelled:
                    for direction in directions:
                        self._switch_language_if_requested(direction)
                    job["language"] = self.active_language
                    text = "The user interrupted your spoken reply with this direction. Respond to it now: " + "\n".join(directions)
                    self._emit(job_id, "status", text="Tara is adjusting to your update…")
                    continue
                break
            if not completed:
                with self.lock:
                    job["status"] = "done"
                    if job["cancel"].is_set():
                        self._emit(job_id, "cancelled", text="Tara stopped this turn.")
                    else:
                        self._emit(job_id, "complete")
        except Exception as exc:
            with self.lock:
                if job_id in self.jobs:
                    self.jobs[job_id]["status"] = "done"
                self._emit(job_id, "error", text=str(exc))
        finally:
            memory.close()
            with self.lock:
                if job_id in self.jobs:
                    self.jobs[job_id]["status"] = "done"

    def job_update(self, job_id: str, cursor: int) -> dict | None:
        with self.lock:
            job = self.jobs.get(job_id)
            if job is None:
                return None
            return {
                "status": job["status"],
                "events": job["events"][cursor:],
                "cursor": len(job["events"]),
            }

    def stop(self) -> None:
        with self.lock:
            self.stopping = True
            for job in self.jobs.values():
                job["cancel"].set()
                job["speech_interrupt"].set()
            for pending in self.confirmations.values():
                pending["approved"] = False
                pending["signal"].set()


