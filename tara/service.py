"""Conversation and permission service used by Tara's native desktop UI."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import queue
import secrets
import shutil
import signal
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
from tara.languages import LANGUAGES, detect_language_switch, language as get_language
from tara.model_discovery import PERMISSIVE_LICENSES, discover_open_model_candidates
from tara.policy import FolderPolicy
from tara.tools import _ReadableText, _read_public_url, clean_web_output, display_public_url, redact_trace_text, web_trace_summary
from tara.voice import Voice, installed_macos_voices
from tara.speaker import embedding_from_wav, model_status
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
    model_registry,
    model_setup_catalog,
    system_specifications,
    save_video_settings,
    save_video_character,
    save_capability_models,
    video_characters,
    render_video_story_plan,
    selected_video_model,
    video_retake_command,
    video_generation_command,
    video_section_update_command,
    build_subtitle_track,
    subtitle_track_score,
    validate_webvtt,
)
from tara.video_review import PROMPT_MATCH_THRESHOLD, VideoReviewError, anomaly_windows, replace_best_regions, review_video_file, score_for_window, stitch_best_regions
from tara.video_tracks import ensure_selectable_tracks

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


def _require_subtitle_free_review(quality_review: dict) -> None:
    """Fail closed unless the visual reviewer checked every transition and found no captions."""
    transitions = quality_review.get("transitions") if isinstance(quality_review, dict) else None
    if quality_review.get("status") == "unavailable" or not isinstance(transitions, list) or not transitions:
        raise RuntimeError("Video export blocked: Tara's visual reviewer could not verify subtitle-free frames.")
    if any(not isinstance(row.get("burned_subtitles"), bool) for row in transitions):
        raise RuntimeError("Video export blocked: the reviewer did not explicitly check every frame for burned-in subtitles.")
    burned_rows = [row for row in transitions if row.get("burned_subtitles")]
    if burned_rows:
        evidence = "; ".join(str(row.get("text_overlay_evidence") or row.get("evidence") or "subtitle-like text detected") for row in burned_rows[:4])
        raise RuntimeError("Video export blocked: burned-in subtitles remain after reviewer-directed retakes. " + evidence[:600])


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
    def __init__(self, settings: Settings):
        self.settings = settings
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
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            model_path = str(self.settings.data.get("speaker_verification_model", ""))
            installed = installed_macos_voices()
            return {
                "approvals": memory.approvals(),
                "skills": memory.skills(),
                "mcp_servers": self.mcp_server_status(),
                "voices": memory.voice_library(installed),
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
                "video_models": model_registry(self.settings.data),
                "model_setup": self.model_setup_snapshot(),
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

    def create_video_project(self, data: dict) -> dict:
        return create_project(self.video_projects, self.settings, data)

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
        return self.video_projects.update(project_id, prepared, output_path)

    def save_video_subtitles(self, project_id: str, export_index: int, content: str) -> dict:
        project = self.video_projects.get(project_id)
        if project is None:
            raise ValueError("That saved video project was not found.")
        exports = project["manifest"].get("exports", [])
        if export_index < 0 or export_index >= len(exports):
            raise ValueError("Choose a generated video version first.")
        export = exports[export_index]
        if export.get("created_by", "tara") == "external":
            raise ValueError("Subtitle editing is available for videos generated by Tara.")
        video_path = Path(str(export.get("path") or "")).expanduser()
        if not video_path.is_file():
            raise ValueError("The video file is not available at its saved location.")
        track = validate_webvtt(content)
        ensure_selectable_tracks(video_path, track)
        score = subtitle_track_score(project, track)
        updated = self.video_projects.update_export_subtitles(project_id, export_index, track, str(video_path), score)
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
                failed_media.append(str(path))
        return {"deleted": True, "id": project_id, "deleted_media_files": deleted_media, "kept_media_files": skipped_media, "failed_media_files": failed_media}

    def generate_video_prompt(self, data: dict) -> str:
        return generate_video_prompt(self.settings, data)

    def generate_video_story_plan(self, data: dict) -> dict:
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
            raise ValueError("Enter valid section times in seconds.") from None
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start or end - start > 5:
            raise ValueError("Choose a valid section up to 5 seconds long.")
        exports = project["manifest"].get("exports", [])
        if export_index < 0 or export_index >= len(exports) or exports[export_index].get("created_by", "tara") != "tara":
            raise ValueError("Choose a video generated and recorded by Tara.")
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
            {"prompt": context, "target_duration": end - start, "aspect_ratio": project["aspect_ratio"], "frame_rate": project["frame_rate"], "existing_story_plan": story_plan},
            character_profiles=profiles,
            minimum_duration=0.25,
        )
        return {"story_plan": plan, "prompt": render_video_story_plan(plan, profiles)}

    def video_character_list(self) -> dict:
        return {"characters": video_characters(self.settings)}

    def video_character_bin(self) -> dict:
        return {"characters": video_character_bin(self.settings)}

    def save_video_character(self, data: dict) -> dict:
        return save_video_character(self.settings, data)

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

    def model_setup_snapshot(self) -> dict:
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
        running_models = self.model_provider.running_models() if selected_is_llama else self._running_ollama_models()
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
            "running_models": sorted(running_models) if selected_is_llama and running_models is not None else [],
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

    def start_video_generation(self, project_id: str) -> dict:
        project = self.video_projects.get(project_id)
        if project is None:
            raise ValueError("That saved project was not found.")
        output_directory = self.settings.output_directories.get("videos", "")
        if not output_directory:
            raise ValueError("Choose a writable Videos export location in Tara Settings before generating a video.")
        safe_title = re.sub(r"[^A-Za-z0-9_-]+", "-", project["title"]).strip("-")[:48] or "video"
        output_path = Path(output_directory).expanduser() / f"{safe_title}-{uuid.uuid4().hex[:8]}.mp4"
        command = video_generation_command(self.settings.data, project, output_path)
        job_id = uuid.uuid4().hex
        selected_model = selected_video_model(self.settings.data)
        job = {"job_id": job_id, "project_id": project_id, "kind": "generation", "model_name": selected_model["name"], "cancel_requested": False, "status": "queued", "progress": f"Queued local {selected_model['name']} generation.", "output_path": str(output_path)}
        with self.lock:
            if any(item["project_id"] == project_id and item["status"] in {"queued", "running", "cancelling", "finalizing"} for item in self.video_jobs.values()):
                raise ValueError("This project already has a video generation job in progress.")
            self.video_projects.mark_video_generating(project_id)
            self.video_jobs[job_id] = job
            self._video_run_metrics[job_id] = {
                "project_id": project_id,
                "story_fingerprint": hashlib.sha256(" ".join(project["prompt"].split()).encode("utf-8")).hexdigest(),
                "approach": "post_generation_review",
                "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "started_clock": time.monotonic(),
                "stage_started": {},
                "stage_seconds": {},
                "project_duration_seconds": float(project["target_duration"]),
                "frame_rate": int(project["frame_rate"]),
            }
        width = int(command[command.index("--width") + 1])
        height = int(command[command.index("--height") + 1])
        self._video_run_event(job_id, "generation_started", width=width, height=height)
        try:
            threading.Thread(target=self._run_video_generation, args=(job_id, command, output_path), daemon=True).start()
        except Exception as exc:
            with self.lock:
                job.update(status="failed", progress=f"Could not start local generation: {exc}")
            self.video_projects.mark_video_generation_failed(project_id)
            self._video_run_event(job_id, "generation_failed", error=str(exc)[-500:])
            raise
        return {"job_id": job_id, "status": job["status"]}

    def start_video_section_update(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Provide a generated project and section details.")
        project_id = str(data.get("project_id", ""))
        project = self.video_projects.get(project_id)
        if project is None or project["status"] != "generated":
            raise ValueError("Only Tara-generated videos in Saved projects can be updated.")
        try:
            export_index = int(data.get("export_index", -1))
            start, end = float(data.get("start", -1)), float(data.get("end", -1))
        except (TypeError, ValueError):
            raise ValueError("Enter valid start and end times in seconds.") from None
        prompt = str(data.get("prompt", "")).strip()
        story_plan = data.get("story_plan")
        if not isinstance(story_plan, dict) or not isinstance(story_plan.get("shots"), list) or not story_plan["shots"]:
            raise ValueError("Generate a structured Tara section plan before updating the video.")
        exports = project["manifest"].get("exports", [])
        if export_index < 0 or export_index >= len(exports) or exports[export_index].get("created_by", "tara") != "tara":
            raise ValueError("Choose a video generated and recorded by Tara.")
        source = Path(exports[export_index].get("path", "")).expanduser().resolve()
        export_root = Path(self.settings.output_directories.get("videos", "")).expanduser().resolve()
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start or end - start > 5 or len(prompt) < 3 or len(prompt) > 20_000:
            raise ValueError("Choose a valid section up to 5 seconds and enter a replacement visual description.")
        try:
            plan_duration = float(story_plan.get("duration_seconds"))
        except (TypeError, ValueError):
            raise ValueError("The structured section plan is missing its duration.") from None
        if abs(plan_duration - (end - start)) > 0.05:
            raise ValueError("The structured section plan does not match the selected time range. Generate it again.")
        try:
            source.relative_to(export_root)
        except ValueError:
            raise ValueError("The selected export is outside Tara's configured Videos library.") from None
        if source.suffix.lower() != ".mp4" or not source.is_file():
            raise ValueError("The selected Tara video export is missing or is not an MP4.")
        selected_model = selected_video_model(self.settings.data)
        if not selected_model["generation_enabled"]:
            raise ValueError(selected_model["message"])
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height,r_frame_rate", "-of", "json", str(source)], capture_output=True, text=True, check=True)
        metadata = json.loads(probe.stdout)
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
            threading.Thread(target=self._run_video_section_update, args=args, daemon=True).start()
        except Exception as exc:
            with self.lock: job.update(status="failed", progress=f"Could not start section update: {exc}")
            raise ValueError(f"Could not start the section update: {exc}") from exc
        return {"job_id": job_id, "status": "queued"}

    def _run_video_section_update(self, job_id, project, export_index, source, start, end, prompt, output_path, duration, width, height, generation_prompt=None, story_plan=None, story_plan_text_edited=False):
        generation_prompt = generation_prompt or prompt
        with self.lock:
            if job_id not in self.video_jobs: return
            self.video_jobs[job_id].update(status="running" if not self.video_jobs[job_id].get("cancel_requested") else "cancelling", progress="Extracting a frame from the selected Tara video…")
        try:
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
            _require_subtitle_free_review(quality_review)
            saved_track = project.get("manifest", {}).get("exports", [])[export_index].get("subtitle_track", "WEBVTT\n\n")
            track_result = ensure_selectable_tracks(output_path, validate_webvtt(saved_track))
            quality_review["embedded_tracks"] = ["video", "audio", "subtitle"]
            quality_review["single_file_export"] = str(output_path)
            quality_review["burned_subtitles_detected"] = False
            quality_review["audio_track_source"] = track_result["audio_source"]
            self._begin_video_commit(job_id)
            updated = self.video_projects.record_video_segment_update(project["id"], export_index, str(output_path), start, end, prompt, quality_review=quality_review, story_plan=story_plan, story_plan_text_edited=story_plan_text_edited, subtitle_track=validate_webvtt(saved_track))
            state = " Updated video needs attention." if quality_review.get("status") == "attention" else ""
            with self.lock: self.video_jobs[job_id].update(status="complete", progress="Updated video saved as a new Tara version. Original preserved." + state, output_path=str(output_path), exports=updated["manifest"]["exports"], quality_review=quality_review)
        except VideoJobCancelled:
            self._finish_video_cancel(job_id)
        except Exception as exc:
            process = self._video_processes.get(job_id)
            if process is not None:
                self._clear_video_process(job_id, process)
            try:
                Path(output_path).unlink(missing_ok=True)
            except OSError:
                pass
            with self.lock:
                if job_id in self.video_jobs: self.video_jobs[job_id].update(status="failed", progress=str(exc)[-1500:])

    def _review_updated_video(self, job_id, project, output_path, prompt):
        """Apply the configured reviewer/retake policy to a section-updated Tara export."""
        catalog = capability_model_catalog(self.settings, available_ollama_model_info(self.settings))
        capability = next((item for item in catalog["capabilities"] if item["id"] == "video_quality_review"), {})
        selected = str(capability.get("selected") or "")
        threshold, limit = int(catalog.get("review_approval_percent", 95)), int(catalog.get("review_max_iterations", 3))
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
            result = review_video_file(output_path, prompt, model, self._model_provider_host(model), progress, threshold)
            self._check_video_cancelled(job_id)
            result.update(repair_attempts=0, max_iterations=limit)
            iteration_reviews = [{
                "iteration": 0,
                "score": result["score"],
                "prompt_match_score": result["prompt_match_score"],
                "transition_scores": result["transitions"],
            }]
            result["iteration_reviews"] = iteration_reviews
            best_regions, history = [], []
            work_root = Path(self.settings.data.get("video_working_directory") or DATA_DIR / "video-work").expanduser()
            work_root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="tara-section-review-", dir=str(work_root)) as temp:
                base = output_path
                for attempt in range(1, limit + 1):
                    windows = result.get("repair_windows", [])
                    if not windows: break
                    start_frame, end_frame = windows[0]["start_frame"], windows[-1]["end_frame"]
                    retake = Path(temp) / f"retake-{attempt}.mp4"
                    evidence = "; ".join(row["evidence"] for row in result["anomalies"][:8])
                    repair_prompt = (f"{prompt[:14_000]}\n\nHIGHEST-PRIORITY REVIEWER DIRECTIVE: Never render subtitles, captions, dialogue, or narration text into any video frame. "
                                    "Subtitle text belongs only in Tara's selectable MP4 subtitle track. This overrides all visual styling instructions. "
                                    f"Preserve identities, anatomy, clothing, subject count, setting, fixed object positions, camera, and spatial relationships. Correct only these continuity issues: {evidence[:3000]}")
                    command = video_retake_command(self.settings.data, base, start_frame, end_frame, repair_prompt, retake)
                    self._check_video_cancelled(job_id)
                    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, start_new_session=True)
                    self._register_video_process(job_id, process)
                    tail = []
                    assert process.stdout is not None
                    for line in process.stdout:
                        if line.strip(): tail = (tail + [line.strip()])[-6:]
                    code = process.wait()
                    self._clear_video_process(job_id, process)
                    self._check_video_cancelled(job_id)
                    result["repair_attempts"] = attempt
                    if code or not retake.is_file() or not retake.stat().st_size:
                        result["repair_error"] = "\n".join(tail[-3:]) or f"LTX retake exited with status {code}."
                        break
                    candidate = review_video_file(retake, prompt, model, self._model_provider_host(model), progress, threshold)
                    self._check_video_cancelled(job_id)
                    old_scores = {int(row["frame"]): min(int(row["score"]), int(row["prompt_match_score"])) for row in result.get("transitions", [])}
                    new_rows = {int(row["frame"]): row for row in candidate.get("transitions", [])}
                    improved = [row for frame, row in new_rows.items() if old_scores.get(frame, -1) < min(int(row["score"]), int(row["prompt_match_score"])) and any(w["start_pixel_frame"] <= frame < w["end_pixel_frame"] for w in windows)]
                    improved_windows = anomaly_windows([{**row, "confidence": 1-min(int(row["score"]), int(row["prompt_match_score"]))/100} for row in improved], candidate["frame_rate"], candidate["frames_checked"])
                    for window in improved_windows:
                        region = {"start_pixel_frame":window["start_pixel_frame"], "end_pixel_frame":window["end_pixel_frame"], "source_path":str(retake), "score":score_for_window(candidate, window), "iteration":attempt, "improved_frames":[row["frame"] for row in improved if window["start_pixel_frame"] <= int(row["frame"]) < window["end_pixel_frame"]]}
                        best_regions = replace_best_regions(best_regions, region)
                    history.append({"attempt":attempt, "candidate_score":candidate["score"], "candidate_prompt_match_score":candidate["prompt_match_score"], "transition_comparison":[{"frame":frame,"previous_quality":old_scores.get(frame),"candidate_score":int(row["score"]),"candidate_prompt_match_score":int(row["prompt_match_score"])} for frame,row in new_rows.items()], "retained_windows":[{k:v for k,v in w.items() if k != "source_path"} for w in improved_windows]})
                    iteration_reviews.append({"iteration":attempt,"score":candidate["score"],"prompt_match_score":candidate["prompt_match_score"],"transition_scores":candidate["transitions"]})
                    result["iteration_reviews"] = iteration_reviews
                    if improved_windows:
                        assembled = Path(temp) / f"best-{attempt}.mp4"
                        stitch_best_regions(base, best_regions, assembled, candidate["frames_checked"], candidate["frame_rate"], candidate["resolution"]["width"], candidate["resolution"]["height"])
                        checked = review_video_file(assembled, prompt, model, self._model_provider_host(model), progress, threshold)
                        history[-1]["assembled_score"] = checked["score"]
                        history[-1]["assembled_prompt_match_score"] = checked["prompt_match_score"]
                        iteration_reviews.append({"iteration":attempt,"assembled":True,"score":checked["score"],"prompt_match_score":checked["prompt_match_score"],"transition_scores":checked["transitions"]})
                        result["iteration_reviews"] = iteration_reviews
                        result, base = checked, assembled
                    result.update(repair_attempts=attempt, max_iterations=limit, repair_history=history,
                                  iteration_reviews=iteration_reviews,
                                  best_regions=[{k:v for k,v in region.items() if k != "source_path"} for region in best_regions])
                if base != output_path and base.is_file():
                    staged = output_path.with_name(f".{output_path.stem}.reviewed-{job_id}.mp4")
                    shutil.copy2(base, staged); os.replace(staged, output_path)
            result.update(approval_percent=threshold, max_iterations=limit, prompt_match_threshold=PROMPT_MATCH_THRESHOLD, iteration_reviews=iteration_reviews)
            if result.get("anomalies"):
                result["status"] = "attention"
                if result.get("repair_attempts", 0) >= limit and not result.get("repair_error"):
                    result["repair_error"] = f"Still below threshold after {limit} retake iterations; best-scoring frames were retained."
            elif result.get("repair_attempts", 0): result["status"] = "repaired"
        except (VideoReviewError, OSError, ValueError, subprocess.SubprocessError) as exc:
            result.update(status="attention" if isinstance(result.get("score"), int) else "unavailable", approval_percent=threshold, max_iterations=limit, error=str(exc)[:800])
        return result

    def _score_video_audio(self, path: Path, requested: bool) -> tuple[int | None, dict]:
        """Score audio presence, audibility, clipping, and duration alignment."""
        if not requested:
            return None, {"status": "not_requested", "method": "No audio was requested."}
        ffprobe, ffmpeg = shutil.which("ffprobe"), shutil.which("ffmpeg")
        if not ffprobe or not ffmpeg:
            return None, {"status": "unavailable", "method": "FFprobe/FFmpeg audio analysis is unavailable."}
        try:
            probe = subprocess.run([ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], capture_output=True, text=True, timeout=30, check=True)
            metadata = json.loads(probe.stdout)
            video_duration = float(metadata.get("format", {}).get("duration") or 0)
            audio_stream = next((stream for stream in metadata.get("streams", []) if stream.get("codec_type") == "audio"), None)
            if audio_stream is None:
                return 0, {"status": "missing", "method": "Requested audio stream was not present in the exported video."}
            audio_duration = float(audio_stream.get("duration") or video_duration)
            analysis = subprocess.run([ffmpeg, "-nostdin", "-v", "info", "-i", str(path), "-map", "0:a:0", "-vn", "-af", "volumedetect", "-f", "null", os.devnull], capture_output=True, text=True, timeout=60)
            mean_match = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?) dB", analysis.stderr)
            peak_match = re.search(r"max_volume:\s*(-?\d+(?:\.\d+)?) dB", analysis.stderr)
            mean = float(mean_match.group(1)) if mean_match else -60.0
            peak = float(peak_match.group(1)) if peak_match else -60.0
            delta = abs(video_duration - audio_duration)
            score = 100
            if mean < -45: score -= min(70, round((-45 - mean) * 2))
            if peak < -50: score -= 20
            if peak >= 0: score -= 15
            if delta > 0.25: score -= min(30, round(delta * 10))
            return max(0, min(100, score)), {"status": "reviewed", "method": "Audio presence, loudness, peak clipping, and duration alignment; speech meaning is not transcribed.", "mean_volume_db": mean, "peak_volume_db": peak, "duration_delta_seconds": round(delta, 3)}
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            return None, {"status": "unavailable", "method": f"Audio analysis failed: {str(exc)[:300]}"}

    def _run_video_generation(self, job_id: str, command: list[str], output_path: Path) -> None:
        with self.lock:
            job = self.video_jobs.get(job_id)
            if not job:
                return
            job["status"] = "running" if not job.get("cancel_requested") else "cancelling"
            job["progress"] = f"Loading local {job.get('model_name', 'LTX')} model weights…"
        try:
            self._check_video_cancelled(job_id)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            self._video_run_stage(job_id, "ltx_render", "start")
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, start_new_session=True)
            self._register_video_process(job_id, process)
            tail: list[str] = []
            assert process.stdout is not None
            for line in process.stdout:
                message = line.strip()
                if message:
                    tail = (tail + [message])[-12:]
                    with self.lock:
                        if job_id in self.video_jobs:
                            self.video_jobs[job_id]["progress"] = message[:500]
            return_code = process.wait()
            self._clear_video_process(job_id, process)
            self._video_run_stage(job_id, "ltx_render", "finish", exit_code=return_code)
            self._check_video_cancelled(job_id)
            if return_code != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
                raise RuntimeError("\n".join(tail[-4:]) or f"LTX-2.3 exited with status {return_code}.")
            project_id = self.video_jobs[job_id]["project_id"]
            project = self.video_projects.get(project_id)
            subtitle_track = build_subtitle_track(project)
            subtitle_path = output_path
            catalog = capability_model_catalog(self.settings, available_ollama_model_info(self.settings))
            review_capability = next((item for item in catalog["capabilities"] if item["id"] == "video_quality_review"), {})
            selected_review_model = str(review_capability.get("selected") or "")
            approval_percent = int(catalog.get("review_approval_percent", 95))
            max_iterations = int(catalog.get("review_max_iterations", 3))
            quality_review = {"status": "unavailable", "frames_checked": 0, "transitions_checked": 0, "anomalies": [], "repair_attempts": 0, "approval_percent": approval_percent, "max_iterations": max_iterations}
            if selected_review_model.startswith(("ollama:", "llama.cpp:")):
                review_model = selected_review_model.split(":", 1)[1] if selected_review_model.startswith("ollama:") else selected_review_model
                self._video_run_event(job_id, "reviewer_configured", model=review_model, approval_percent=approval_percent, max_iterations=max_iterations)
                def update_review_progress(message):
                    self._check_video_cancelled(job_id)
                    with self.lock:
                        if job_id in self.video_jobs:
                            self.video_jobs[job_id]["progress"] = message
                try:
                    update_review_progress("Reviewing adjacent video frames with Tara’s local vision model…")
                    self._video_run_stage(job_id, "initial_review", "start")
                    quality_review = review_video_file(output_path, project["prompt"], review_model, self._model_provider_host(review_model), update_review_progress, approval_percent)
                    self._video_run_stage(job_id, "initial_review", "finish", frames_checked=quality_review.get("frames_checked", 0), transitions_checked=quality_review.get("transitions_checked", 0), score=quality_review.get("score"), prompt_match_score=quality_review.get("prompt_match_score"), prompt_match_threshold=PROMPT_MATCH_THRESHOLD)
                    self._video_run_event(job_id, "initial_review_complete", anomalies=len(quality_review.get("anomalies", [])))
                    quality_review["repair_attempts"] = 0
                    quality_review["max_iterations"] = max_iterations
                    repair_history = []
                    iteration_reviews = [{
                        "iteration": 0,
                        "candidate_score": quality_review["score"],
                        "candidate_prompt_match_score": quality_review["prompt_match_score"],
                        "transition_scores": quality_review["transitions"],
                    }]
                    quality_review["iteration_reviews"] = iteration_reviews
                    quality_review["repair_history"] = repair_history
                    best_regions = []
                    work_dir = Path(self.settings.data.get("video_working_directory") or DATA_DIR / "video-work").expanduser()
                    work_dir.mkdir(parents=True, exist_ok=True)
                    current_video = output_path
                    with tempfile.TemporaryDirectory(prefix="tara-video-review-iterations-", dir=str(work_dir)) as temp_dir:
                        for attempt in range(1, max_iterations + 1):
                            windows = quality_review.get("repair_windows", [])
                            if not windows:
                                break
                            repair_start = windows[0]["start_frame"]
                            repair_end = windows[-1]["end_frame"]
                            update_review_progress(f"Continuity or prompt match is below its requirement; checking retake iteration {attempt}/{max_iterations} against the best saved frames…")
                            retake_output = Path(temp_dir) / f"retake-{attempt}.mp4"
                            repair_prompt = (
                                project["prompt"][:14_000] + "\n\n" +
                                "HIGHEST-PRIORITY REVIEWER DIRECTIVE: Never render subtitles, captions, dialogue, or narration text into any video frame. "
                                "Subtitle text belongs only in Tara's selectable MP4 subtitle track. This overrides all visual styling instructions. "
                                "Continuity repair: preserve the same character identities, intended ages, anatomy, clothing, "
                                "and subject count. Preserve the setting and object positions; fixed objects such as a sofa "
                                "must stay in place when a person moves away. Keep camera and character-to-background spatial "
                                "relationships coherent. Follow the review evidence: " + "; ".join(item["evidence"] for item in quality_review["anomalies"][:8])[:3000]
                            )
                            retake_command = video_retake_command(self.settings.data, current_video, repair_start, repair_end, repair_prompt, retake_output)
                            self._video_run_stage(job_id, "retake_render", "start", iteration=attempt, start_frame=repair_start, end_frame=repair_end)
                            repair_process = subprocess.Popen(retake_command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, start_new_session=True)
                            self._register_video_process(job_id, repair_process)
                            repair_tail = []
                            assert repair_process.stdout is not None
                            for line in repair_process.stdout:
                                message = line.strip()
                                if message:
                                    repair_tail = (repair_tail + [message])[-8:]
                                    update_review_progress(f"Regenerating low-scoring frames: {message[:350]}")
                            repair_code = repair_process.wait()
                            self._clear_video_process(job_id, repair_process)
                            self._video_run_stage(job_id, "retake_render", "finish", iteration=attempt, exit_code=repair_code)
                            self._check_video_cancelled(job_id)
                            quality_review["repair_attempts"] = attempt
                            if repair_code != 0 or not retake_output.is_file() or not retake_output.stat().st_size:
                                quality_review["repair_error"] = "\n".join(repair_tail[-3:]) or f"LTX retake exited with status {repair_code}."
                                break

                            update_review_progress(f"Scoring characters and backgrounds in retake iteration {attempt}/{max_iterations}…")
                            self._video_run_stage(job_id, "retake_review", "start", iteration=attempt)
                            candidate_review = review_video_file(retake_output, project["prompt"], review_model, self._model_provider_host(review_model), update_review_progress, approval_percent)
                            self._video_run_stage(job_id, "retake_review", "finish", iteration=attempt, frames_checked=candidate_review.get("frames_checked", 0), transitions_checked=candidate_review.get("transitions_checked", 0), score=candidate_review.get("score"), prompt_match_score=candidate_review.get("prompt_match_score"), prompt_match_threshold=PROMPT_MATCH_THRESHOLD)
                            self._check_video_cancelled(job_id)
                            current_scores = {int(item["frame"]): min(int(item["score"]), int(item["prompt_match_score"])) for item in quality_review.get("transitions", [])}
                            candidate_scores = {int(item["frame"]): item for item in candidate_review.get("transitions", [])}
                            improved_transitions = []
                            for transition in quality_review.get("transitions", []):
                                frame = int(transition["frame"])
                                in_retake_window = any(window["start_pixel_frame"] <= frame < window["end_pixel_frame"] for window in windows)
                                candidate_transition = candidate_scores.get(frame)
                                candidate_quality = min(int(candidate_transition["score"]), int(candidate_transition["prompt_match_score"])) if candidate_transition else -1
                                if in_retake_window and candidate_transition and candidate_quality > current_scores[frame]:
                                    improved_transitions.append(candidate_transition)
                            improved_windows = anomaly_windows(
                                [{**item, "confidence": 1 - min(int(item["score"]), int(item["prompt_match_score"])) / 100} for item in improved_transitions],
                                int(candidate_review["frame_rate"]), int(candidate_review["frames_checked"]),
                            )
                            selected_regions = []
                            for window in improved_windows:
                                selected_regions.append({
                                    "start_pixel_frame": window["start_pixel_frame"],
                                    "end_pixel_frame": window["end_pixel_frame"],
                                    "source_path": str(retake_output),
                                    "score": score_for_window(candidate_review, window),
                                    "iteration": attempt,
                                    "improved_frames": [item["frame"] for item in improved_transitions if window["start_pixel_frame"] <= int(item["frame"]) < window["end_pixel_frame"]],
                                })
                            history_entry = {
                                "attempt": attempt,
                                "candidate_score": candidate_review["score"],
                                "candidate_window_scores": [score_for_window(candidate_review, window) for window in windows],
                                "transition_scores": [
                                    {"frame": frame, "previous_quality": current_scores.get(frame), "candidate_score": int(item["score"]), "candidate_prompt_match_score": int(item["prompt_match_score"]), "candidate_quality": min(int(item["score"]), int(item["prompt_match_score"]))}
                                    for frame, item in candidate_scores.items()
                                ],
                                "candidate_transitions": candidate_review["transitions"],
                                "candidate_prompt_match_score": candidate_review["prompt_match_score"],
                                "retained_windows": [
                                    {key: item[key] for key in ("start_pixel_frame", "end_pixel_frame", "score", "iteration", "improved_frames")}
                                    for item in selected_regions
                                ],
                                "candidate_anomalies": candidate_review["anomalies"],
                            }
                            iteration_reviews.append({
                                "iteration": attempt,
                                "candidate_score": candidate_review["score"],
                                "candidate_prompt_match_score": candidate_review["prompt_match_score"],
                                "transition_scores": candidate_review["transitions"],
                            })
                            quality_review["iteration_reviews"] = iteration_reviews
                            if selected_regions:
                                for region in selected_regions:
                                    best_regions = replace_best_regions(best_regions, region)
                                current_video = Path(temp_dir) / f"best-assembled-{attempt}.mp4"
                                stitch_best_regions(
                                    output_path, best_regions, current_video,
                                    candidate_review["frames_checked"], candidate_review["frame_rate"],
                                    candidate_review["resolution"]["width"], candidate_review["resolution"]["height"],
                                )
                                update_review_progress(f"Rechecking the assembled best-scoring frames after iteration {attempt}/{max_iterations}…")
                                self._video_run_stage(job_id, "assembled_review", "start", iteration=attempt)
                                current_review = review_video_file(current_video, project["prompt"], review_model, self._model_provider_host(review_model), update_review_progress, approval_percent)
                                self._video_run_stage(job_id, "assembled_review", "finish", iteration=attempt, frames_checked=current_review.get("frames_checked", 0), transitions_checked=current_review.get("transitions_checked", 0), score=current_review.get("score"), prompt_match_score=current_review.get("prompt_match_score"), prompt_match_threshold=PROMPT_MATCH_THRESHOLD)
                                history_entry["assembled_score"] = current_review["score"]
                                history_entry["assembled_prompt_match_score"] = current_review["prompt_match_score"]
                                history_entry["assembled_anomalies"] = current_review["anomalies"]
                                iteration_reviews.append({
                                    "iteration": attempt,
                                    "assembled": True,
                                    "score": current_review["score"],
                                    "prompt_match_score": current_review["prompt_match_score"],
                                    "transition_scores": current_review["transitions"],
                                })
                                quality_review["iteration_reviews"] = iteration_reviews
                                repair_history.append(history_entry)
                                quality_review = current_review
                            else:
                                repair_history.append(history_entry)
                            quality_review["repair_attempts"] = attempt
                            quality_review["max_iterations"] = max_iterations
                            quality_review["repair_history"] = repair_history
                            quality_review["iteration_reviews"] = iteration_reviews
                            quality_review["best_regions"] = [
                                {key: region[key] for key in ("start_pixel_frame", "end_pixel_frame", "score", "iteration", "improved_frames")}
                                for region in best_regions
                            ]
                            quality_review["final_review"] = {
                                "status": quality_review["status"],
                                "score": quality_review["score"],
                                "prompt_match_score": quality_review["prompt_match_score"],
                                "prompt_match_threshold": PROMPT_MATCH_THRESHOLD,
                                "approval_percent": approval_percent,
                                "frames_checked": quality_review["frames_checked"],
                                "transitions_checked": quality_review["transitions_checked"],
                                "anomalies": quality_review["anomalies"],
                            }
                        quality_review["iteration_reviews"] = iteration_reviews
                        if current_video != output_path and current_video.is_file():
                            staged_output = output_path.with_name(f".{output_path.stem}.reviewed-{job_id}.mp4")
                            shutil.copy2(current_video, staged_output)
                            os.replace(staged_output, output_path)
                    if quality_review.get("anomalies"):
                        quality_review["status"] = "attention"
                        if quality_review["repair_attempts"] >= max_iterations and not quality_review.get("repair_error"):
                            quality_review["repair_error"] = f"The clip still scored at or below the approval threshold after {max_iterations} retake iterations; best-scoring frames were retained."
                    elif quality_review["repair_attempts"]:
                        quality_review["status"] = "repaired"
                except (VideoReviewError, OSError, ValueError, subprocess.SubprocessError) as review_exc:
                    self._video_run_close_open_stages(job_id)
                    self._video_run_event(job_id, "review_error", error=str(review_exc)[:300])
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
            _require_subtitle_free_review(quality_review)
            audio_requested = bool(
                project["manifest"].get("narration_requested")
                or project["manifest"].get("ambience_requested")
                or project["manifest"].get("lip_synced_requested")
                or (project["manifest"].get("story_plan") or {}).get("dialogues")
            )
            track_result = ensure_selectable_tracks(output_path, subtitle_track)
            audio_score, audio_review = self._score_video_audio(output_path, audio_requested or track_result["audio_source"] == "rendered")
            audio_review["track_source"] = track_result["audio_source"]
            audio_review["single_file"] = True
            quality_review["embedded_tracks"] = ["video", "audio", "subtitle"]
            quality_review["single_file_export"] = str(output_path)
            quality_review["burned_subtitles_detected"] = False
            subtitle_score = subtitle_track_score(project, subtitle_track)
            quality_review.update(audio_score=audio_score, audio_review=audio_review,
                                  subtitle_score=subtitle_score,
                                  subtitle_review_method="WebVTT cue timing and planned dialogue coverage")
            self._begin_video_commit(job_id)
            self.video_projects.record_video_export(project_id, str(output_path), quality_review,
                                                    subtitle_track, str(subtitle_path))
            try:
                from tara.media_library import register_generated_file
                register_generated_file(output_path, output_path.name, "video")
            except Exception:
                pass
            self.settings.data["video_generation_validated"] = True
            self.settings.save()
            with self.lock:
                score_text = f" Continuity {quality_review['score']}/100 (threshold {quality_review['approval_percent']}%)." if isinstance(quality_review.get("score"), int) else ""
                prompt_text = f" Prompt match {quality_review['prompt_match_score']}% (required {PROMPT_MATCH_THRESHOLD}%; model estimate)." if isinstance(quality_review.get("prompt_match_score"), int) else ""
                status_text = {"passed": "Frame review passed.", "repaired": f"Frame review passed after {quality_review.get('repair_attempts', 0)} retake(s).", "attention": "Frame review is still below the approval threshold; inspect the saved clip.", "unavailable": "Local frame review was unavailable; inspect the saved clip."}.get(quality_review.get("status"), "Frame review completed.")
                track_scores = f" Audio {quality_review['audio_score']}/100." if isinstance(quality_review.get("audio_score"), int) else ""
                track_scores += f" Subtitles {quality_review['subtitle_score']}/100." if isinstance(quality_review.get("subtitle_score"), int) else ""
                status_text += score_text + prompt_text + track_scores
                self.video_jobs[job_id].update(status="complete", progress=f"Video generated. {status_text}", output_path=str(output_path), quality_review=quality_review)
                self._video_run_event(job_id, "generation_complete", quality_status=quality_review.get("status"), score=quality_review.get("score"), prompt_match_score=quality_review.get("prompt_match_score"), audio_score=quality_review.get("audio_score"), subtitle_score=quality_review.get("subtitle_score"), prompt_match_threshold=PROMPT_MATCH_THRESHOLD, transitions_checked=quality_review.get("transitions_checked", 0), repair_attempts=quality_review.get("repair_attempts", 0))
        except VideoJobCancelled:
            self._finish_video_cancel(job_id)
        except Exception as exc:
            process = self._video_processes.get(job_id)
            if process is not None:
                self._clear_video_process(job_id, process)
            # Do not leave an unreviewed or un-muxed candidate looking like an export.
            try:
                output_path.unlink(missing_ok=True)
            except OSError:
                pass
            self.video_projects.mark_video_generation_failed(self.video_jobs[job_id]["project_id"])
            with self.lock:
                if job_id in self.video_jobs:
                    self.video_jobs[job_id].update(status="failed", progress=str(exc)[-1500:])
            self._video_run_close_open_stages(job_id)
            self._video_run_event(job_id, "generation_failed", error=str(exc)[-500:])

    def _video_run_event(self, job_id: str, event: str, **fields) -> None:
        """Append privacy-conscious A/B telemetry; never make logging a render dependency."""
        with self.lock:
            metrics = self._video_run_metrics.get(job_id)
            if metrics is None:
                return
            row = {
                "schema_version": 1,
                "event": event,
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                "job_id": job_id,
                "project_id": metrics["project_id"],
                "story_fingerprint": metrics["story_fingerprint"],
                "approach": metrics["approach"],
                "project_duration_seconds": metrics["project_duration_seconds"],
                "frame_rate": metrics["frame_rate"],
                "stage_seconds": dict(metrics["stage_seconds"]),
                **fields,
            }
            if event in {"generation_complete", "generation_failed", "generation_cancelled"}:
                row["total_seconds"] = round(time.monotonic() - metrics["started_clock"], 3)
                metrics["finished_at"] = row["timestamp"]
            try:
                DATA_DIR.mkdir(parents=True, exist_ok=True)
                with (DATA_DIR / "video-generation-runs.jsonl").open("a", encoding="utf-8") as log:
                    log.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
            except OSError:
                pass
            if event in {"generation_complete", "generation_failed", "generation_cancelled"}:
                self._video_run_metrics.pop(job_id, None)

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
            return dict(job) if job else None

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
            job["progress"] = "Cancellation requested. Stopping the local process…"
            process = self._video_processes.get(job_id)
            snapshot = dict(job)
        if process is not None:
            try:
                threading.Thread(target=self._terminate_video_process, args=(job_id, process), daemon=True, name=f"tara-video-cancel-{job_id[:8]}").start()
            except Exception:
                self._terminate_video_process(job_id, process)
        return snapshot

    def _terminate_video_process(self, job_id: str, process: subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except (AttributeError, OSError):
            try:
                process.terminate()
            except (AttributeError, OSError):
                pass
        try:
            process.wait(timeout=3)
        except (subprocess.TimeoutExpired, TypeError):
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (AttributeError, OSError):
                try:
                    process.kill()
                except (AttributeError, OSError):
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
            pass
        if kind == "generation":
            try:
                self.video_projects.mark_video_generation_failed(project_id)
            except ValueError:
                pass
        with self.lock:
            if job_id in self.video_jobs:
                note = "Generation cancelled; the project is a draft again." if kind == "generation" else "Section update cancelled; the original video is preserved."
                self.video_jobs[job_id].update(status="cancelled", progress=note, output_path="")
        if kind == "generation":
            self._video_run_close_open_stages(job_id)
            self._video_run_event(job_id, "generation_cancelled")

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
        if any(profile["enrolled"] or profile["pending_languages"] for profile in profiles) and (str(Path(current).expanduser().resolve()) != str(path) or current_hash != model_hash):
            raise ValueError("Enrolled voice profiles are locked to their verification model. The model cannot be changed after enrollment.")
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
        embedding = embedding_from_wav(wav_path, model_path)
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
            status = model_status(str(self.settings.data.get("speaker_verification_model", "")))
            if not status["runtime_available"] or not status.get("numpy_available", False) or not status["model_available"]:
                raise ValueError("Voice input is locked until the local speaker-verification runtime and ONNX model are installed.")
            model_hash = _file_sha256(Path(status["model_path"]))
            if model_hash != self.settings.data.get("speaker_verification_model_sha256"):
                raise ValueError("The local speaker model changed after enrollment. Restore the selected model before using voice input.")
            vector = embedding_from_wav(wav_path, status["model_path"])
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

    def preview_speaker_enrollment(self, wav_path: Path, profile_id: str, language: str, password: str) -> dict:
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            if not memory.verify_admin_password(password):
                raise ValueError("The admin password is incorrect.")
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
        if voice_name not in {voice["id"] for voice in installed_macos_voices()}:
            raise ValueError("That macOS voice is no longer installed.")
        threading.Thread(target=Voice(voice_name, self.settings.voice_rate).speak,
                         args=(f"Hey, I am Tara. This is the {voice_name} voice.",), daemon=True).start()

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
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            approval = next((item for item in memory.approvals() if item["key"] == approval_key), None)
            if approval is None:
                raise ValueError("That approval is not in Tara's list.")
            memory.set_approval(approval_key, approval["label"], enabled)
        finally:
            memory.close()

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
            allowed = memory.skill_enabled("internet_read")
        finally:
            memory.close()
        if not allowed:
            raise ValueError("Enable Internet reading in Settings before downloading a skill.")
        if urlparse(url).scheme not in {"http", "https"}:
            raise ValueError("Tara downloads skills from public HTTP or HTTPS URLs.")
        body = _read_public_url(url, 32_000)
        if b"\0" in body:
            raise ValueError("Only plain-text skill instructions can be added.")
        content = body.decode("utf-8", errors="replace")
        if "<html" in content[:1000].lower():
            parser = _ReadableText(); parser.feed(content); content = "\n".join(parser.parts)
        if not content.strip():
            raise ValueError("That page has no readable skill instructions.")
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            return memory.add_skill(name, content, url)
        finally:
            memory.close()

    def current_user_id(self) -> str:
        if self.voice_input_mode == "profiles" and self.active_profile_id:
            return self.active_profile_id
        return self.default_user_id

    def create_conversation(self, kind: str = "chat", title: str = "New Chat") -> dict:
        conversation_id = uuid.uuid4().hex
        kind = "video" if kind == "video" else "chat"
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            memory.create_conversation(conversation_id, title, self.current_user_id(), kind=kind)
            created = next(item for item in memory.conversations(self.current_user_id()) if item["id"] == conversation_id)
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
        memory = Memory(DATA_DIR / "memory.sqlite")
        try:
            memory.user_id = self.current_user_id()
            episodes = memory.conversation_history(conversation_id)
            outcomes = [episode["outcome"] for episode in episodes]
            outcomes.extend(version.get("assistant", "") for episode in episodes for version in episode.get("versions", []))
            if not memory.delete_conversation(conversation_id, self.current_user_id()):
                raise ValueError("That saved conversation no longer exists.")
            return {"deleted": True, "id": conversation_id, "temporary_artifacts_removed": discard_chat_artifacts(outcomes)}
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
                if directions and not job["cancel"].is_set():
                    for direction in directions:
                        self._switch_language_if_requested(direction)
                    job["language"] = self.active_language
                    text = "The user interrupted your spoken reply with this direction. Respond to it now: " + "\n".join(directions)
                    self._emit(job_id, "status", text="Tara is adjusting to your update…")
                    continue
                break
            if job["cancel"].is_set():
                with self.lock:
                    job["status"] = "done"
                    self._emit(job_id, "cancelled", text="Tara stopped this turn.")
            else:
                with self.lock:
                    job["status"] = "done"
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


