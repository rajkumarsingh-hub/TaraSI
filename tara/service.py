"""Conversation and permission service used by Tara's native desktop UI."""

from __future__ import annotations

from tara.diagnostics import log_exception, log_event
from tara import host_jobs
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
    prepare_prop_continuity,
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
    return not manifest.get("character_video") and manifest.get("subtitles_requested") is True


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


from tara.video_service import VideoServiceMixin
from tara.model_service import ModelServiceMixin


class ChatService(VideoServiceMixin, ModelServiceMixin):
    def __init__(self, settings: Settings, *, speaker_provider: SpeakerEmbeddingProvider | None = None):
        self.settings = settings
        from tara.video import capture_model_defaults
        capture_model_defaults(settings)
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
        self._video_reset_lock = threading.Lock()
        self._video_job_finished = {}
        self._resetting_video_projects = set()
        self._planning_video_projects = set()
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
                 if str(name).startswith(("llama.cpp:", "runtime:"))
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
            if os.environ.get("TARA_TAURI_WORKER") == "1":
                self.settings.authorize_voice_mode(mode, password)
            elif not memory.verify_admin_password(password):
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
                        "ready": bool(runtime_health.get("ollama_ready") or runtime_health.get("llama_cpp_ready") or runtime_health.get("configured_ready")),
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
        curated_id = data.get("curated_id")
        if curated_id:
            catalog = json.loads((Path(__file__).resolve().parent / "model_adapters" / "catalog.json").read_text())
            entry = next((item for item in catalog["text_models"] if item["id"] == curated_id and item.get("gguf")), None)
            manifest = (entry or {}).get("gguf") or {}
            if not entry or manifest.get("repo") != repo or manifest.get("quant") != quant:
                raise ValueError("Choose a verified Tara GGUF model.")
            specs = system_specifications()
            size_bytes = sum(item["size_bytes"] for item in manifest["files"])
            size_gb = round(size_bytes / (1024 ** 3), 1)
            if specs["memory_gb"] < entry["memory_gb"] or specs["free_disk_gb"] < max(size_gb, entry["size_gb"]) + 2:
                raise ValueError("This device needs more memory or free disk space for this model.")
            if not (os.environ.get("TARA_LLAMA_SERVER") and Path(os.environ["TARA_LLAMA_SERVER"]).is_file()) and not shutil.which("llama-server"):
                raise ValueError("Tara's bundled llama.cpp runtime is missing. Reinstall the current Tara build and try again.")
            model_id = f"{repo.replace('/', '--')}-{quant.lower()}"
            if any(item.get("id") == model_id for item in llama_cpp_models(self.settings)):
                raise ValueError("This GGUF model is already installed in llama.cpp.")
            root = Path(os.environ.get("TARA_DATA_DIR", Path.home() / ".tara")).expanduser()
            return {"id": model_id, "repo": repo, "quant": quant, "name": entry["name"],
                    "revision": manifest["revision"], "source_prefix": quant,
                    "output_dir": str(root / "models" / "llama_cpp" / model_id),
                    "files": manifest["files"], "vision_projector": None,
                    "size_bytes": size_bytes, "size_gb": size_gb, "minimum_memory_gb": entry["memory_gb"]}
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
        runtime = self.activate_model_runtime()
        return {"registered": True, "model_id": record["id"], "model": record, "runtime": runtime}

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





















    def set_model_capabilities(self, data: dict) -> dict:
        requested = data.get("assignments") if isinstance(data, dict) else None
        uninstalling = {str(job.get("model_id", "")).removeprefix("ollama:") for job in self.model_install_jobs.values() if job.get("kind") == "ollama_uninstall" and job.get("status") in {"queued", "running"}}
        if isinstance(requested, dict) and any(str(value).removeprefix("ollama:") in uninstalling for value in requested.values()):
            raise ValueError("Tara is removing this model. Wait for removal to finish before assigning it.")
        assignments = save_capability_models(self.settings, data, available_ollama_model_info(self.settings))
        self.model_provider = provider_for_model(self.settings)
        if data.get("restore_defaults") is True or (isinstance(data.get("assignments"), dict) and "text_generation" in data["assignments"]):
            self._adapt_context_window_to_active_model()
            self.activate_model_runtime()
        return assignments

    def activate_model_runtime(self):
        """Refresh the service adapter and activate the selected engine live."""
        from tara.runtime import activate_selected_model
        self.model_provider = provider_for_model(self.settings)
        return activate_selected_model(self.settings)














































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

    def create_conversation(self, kind: str = "chat", title: str = "New Chat", conversation_id: str = "", binned_ids=None) -> dict:
        if conversation_id and not re.fullmatch(r"[a-f0-9]{32}", conversation_id):
            raise ValueError("The video conversation identifier is invalid.")
        conversation_id = conversation_id or uuid.uuid4().hex
        kind = "video" if kind == "video" else "chat"
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            created = memory.create_conversation(conversation_id, title, self.current_user_id(), kind=kind, binned_ids=binned_ids)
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
            user_id = self.current_user_id()
            memory.user_id = user_id
            owner = memory.conversation_user(conversation_id)
            if owner is not None and owner != user_id:
                raise ValueError("That saved conversation belongs to another profile.")
            episodes = memory.conversation_history(conversation_id)
            outcomes = [episode["outcome"] for episode in episodes]
            outcomes.extend(version.get("assistant", "") for episode in episodes for version in episode.get("versions", []))
            conversation_deleted = memory.delete_conversation(conversation_id, user_id)
            # Bin entries are kept in local storage, so a conversation may
            # already be gone while its linked project record remains. Treat
            # missing records as an idempotent delete and still remove linked
            # projects; this lets users clear stale Bin entries safely.
            for project in linked_projects:
                self.video_projects.delete(project["id"])
            return {"deleted": True, "id": conversation_id,
                    "conversation_deleted": conversation_deleted,
                    "temporary_artifacts_removed": discard_chat_artifacts(outcomes),
                    "video_projects_removed": len(linked_projects)}
        finally:
            memory.close()

    def rename_conversation(self, conversation_id: str, title: str, binned_ids=None) -> dict:
        if not re.fullmatch(r"(?:[a-f0-9]{16,64}|video_[a-f0-9]{16,64}|default)", conversation_id):
            raise ValueError("Choose a saved conversation to rename.")
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.rename_conversation(conversation_id, title, self.current_user_id(), binned_ids=binned_ids):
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
        from tara.runtime import runtime_for
        llama_cpp_ready = False
        configured_ready = False
        if self.settings.model.startswith("runtime:"):
            configured_ready = self.settings.model in (self.model_provider.running_models() or set())
            model_provider = "configured local engine"
            ollama_ready = False
        elif self.settings.model.startswith("llama.cpp:"):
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
            "configured_ready": configured_ready,
            "runtime_state": runtime_for(self.settings).model_state(self.settings.model),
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
            job_id = host_jobs.create("chat")
            host_jobs.transition(job_id, "running")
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
            host_jobs.cancel(job_id)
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
            # Packaged actions use a typed host operation. Generic worker
            # supplied confirmation text cannot grant authority.
            return False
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
                    events = self.jobs[job_id]["events"]
                    terminal = "failed" if any(e["type"] == "error" for e in events) else (
                        "cancelled" if self.jobs[job_id]["cancel"].is_set() else "complete")
                    host_jobs.transition(job_id, terminal)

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


