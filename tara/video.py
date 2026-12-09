"""Local video workflow foundation: capability discovery and durable projects."""

from __future__ import annotations

import json
import hashlib
import math
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import threading
import time
import uuid
import ctypes
from pathlib import Path
from tara.model_providers import llama_cpp_models, ollama_for, provider_for_model

TARA_HOME = Path.home() / ".tara"
DEFAULT_LTX_MODEL = TARA_HOME / "models" / "ltx-2.3-mlx-q4"
DEFAULT_LTX25_MODEL = TARA_HOME / "models" / "ltx-2.5-mlx-q8"
DEFAULT_GEMMA_MODEL = TARA_HOME / "models" / "gemma-3-12b-it-4bit"
DEFAULT_LTX_CLI = TARA_HOME / "runtime" / "ltx-2-mlx-src" / ".venv" / "bin" / "ltx-2-mlx"
MAX_VIDEO_GENERATION_SECONDS = 30

# Exact file sizes from the pinned Tara LTX-2.5 bucket pack. A bucket sync can
# leave sparse or partially written non-empty files after an interrupted Xet
# range download, so existence alone is not a readiness check.
LTX25_PACK_FILE_SIZES = {
    "LICENSE": 34441,
    "audio_vae.safetensors": 106510732,
    "chat_template.jinja": 17466,
    "connector.safetensors": 4032375032,
    "duration_head.safetensors": 3808466,
    "embedded_config.json": 2557,
    "generation_config.json": 255,
    "ltx-2.5-22b-distilled-lora-450-bf16.safetensors": 8899889568,
    "processor_config.json": 1382,
    "quantize_config.json": 213,
    "spatial_upscaler_x2_v1_0.safetensors": 995745336,
    "spatial_upscaler_x2_v1_0_config.json": 275,
    "split_model.json": 1028,
    "temporal_upscaler_x2_v1_0.safetensors": 261945832,
    "temporal_upscaler_x2_v1_0_config.json": 273,
    "text_encoder.safetensors": 16013053557,
    "text_encoder_config.json": 4377,
    "tokenizer.json": 32169626,
    "tokenizer_config.json": 2749,
    "transformer-dev.safetensors": 20595222296,
    "transformer-distilled.safetensors": 20595222296,
    "vae_decoder_av.safetensors": 834306032,
    "vae_decoder_conv.safetensors": 814351176,
    "vae_encoder_av.safetensors": 637886994,
    "vae_encoder_conv.safetensors": 637887026,
    "vocoder.safetensors": 258315824,
}


def model_registry(settings: dict) -> list[dict]:
    """Report the separately installed MLX runtime, weights, and license gate."""
    model_path = Path(str(settings.get("ltx_model_path") or DEFAULT_LTX_MODEL)).expanduser()
    gemma_path = Path(str(settings.get("ltx_text_encoder_path") or DEFAULT_GEMMA_MODEL)).expanduser()
    cli_path = Path(str(settings.get("ltx_runtime_path") or DEFAULT_LTX_CLI)).expanduser()
    runtime_available = cli_path.is_file()
    model_present = all((model_path / name).is_file() for name in (
        "config.json", "connector.safetensors", "transformer-distilled-1.1.safetensors",
        "vae_encoder.safetensors", "vae_decoder.safetensors", "spatial_upscaler_x2_v1_1.safetensors",
    ))
    text_encoder_present = _gemma_checkpoint_available(gemma_path)
    ffmpeg = shutil.which("ffmpeg")
    apple_silicon = platform.system() == "Darwin" and platform.machine() == "arm64"
    if not apple_silicon:
        ltx_status = "incompatible"
        ltx_message = "LTX-2.3 MLX requires a compatible Apple Silicon Mac."
    elif not runtime_available:
        ltx_status = "missing_runtime"
        ltx_message = "Install the isolated Tara MLX runtime for LTX-2.3 before generating video."
    elif not model_present:
        ltx_status = "missing_weights"
        ltx_message = "The LTX-2.3 MLX Q4 weights are missing or incomplete."
    elif not text_encoder_present:
        ltx_status = "missing_text_encoder"
        ltx_message = "The local Gemma 3 text encoder is missing or incomplete."
    elif not settings.get("ltx_terms_acknowledged"):
        ltx_status = "license_required"
        ltx_message = "Review and accept the LTX-2 and Gemma model terms in Local setup to enable generation."
    elif not ffmpeg:
        ltx_status = "missing_ffmpeg"
        ltx_message = "FFmpeg is required for video assembly."
    elif not settings.get("video_generation_validated"):
        ltx_status = "ready_for_test"
        ltx_message = "Local generation is ready for an extended validation render (up to 30 seconds)."
    else:
        ltx_status = "available"
        ltx_message = "Local LTX-2.3 MLX Q4 generation is available."
    ltx25_path = Path(str(settings.get("ltx25_model_path") or DEFAULT_LTX25_MODEL)).expanduser()
    model25_present = _ltx25_mlx_pack_available(ltx25_path)
    runtime25_available = runtime_available
    if runtime_available:
        try:
            runtime_help = subprocess.run([str(cli_path), "generate", "--help"], capture_output=True, text=True, timeout=5)
            runtime25_available = runtime_help.returncode == 0 and "--auto-duration" in runtime_help.stdout
        except (OSError, subprocess.SubprocessError):
            runtime25_available = False
    terms25_acknowledged = bool(settings.get("ltx25_terms_acknowledged"))
    memory_gb = system_specifications()["memory_gb"]
    if not apple_silicon:
        status25, message25 = "incompatible", "LTX-2.5 MLX requires an Apple Silicon Mac."
    elif memory_gb < 16:
        status25, message25 = "incompatible", f"LTX-2.5 MLX int8 needs at least 16 GB unified memory; this machine has {memory_gb} GB."
    elif not runtime25_available:
        status25, message25 = "missing_runtime", "Install a Tara MLX runtime that supports LTX-2.5."
    elif not model25_present:
        status25, message25 = "missing_weights", "The LTX-2.5 MLX int8 model pack is not installed or is incomplete."
    elif not terms25_acknowledged:
        status25, message25 = "license_required", "Review and accept the LTX-2.x model terms before using this checkpoint."
    elif not ffmpeg:
        status25, message25 = "missing_ffmpeg", "FFmpeg is required for video assembly."
    else:
        status25, message25 = "available", "Local LTX-2.5 MLX int8 generation is available with low-memory mode."
    return [
        {
            "id": "ltx23_mlx_q4", "name": "LTX-2.3 MLX Q4", "provider": "local",
            "tasks": ["text_to_video", "image_to_video"], "status": ltx_status,
            "runtime_available": runtime_available, "weights_available": model_present,
            "text_encoder_available": text_encoder_present, "license_acknowledged": bool(settings.get("ltx_terms_acknowledged")),
            "ffmpeg_available": bool(ffmpeg), "model_path": str(model_path) if model_present else "",
            "runtime_path": str(cli_path) if runtime_available else "",
            "generation_enabled": ltx_status in {"ready_for_test", "available"},
            "message": ltx_message,
        },
        {
            "id": "ltx25_mlx_q8", "name": "LTX-2.5 MLX int8", "provider": "local",
            "tasks": ["text_to_video", "image_to_video", "audio_video"], "status": status25,
            "runtime_available": runtime25_available, "weights_available": model25_present,
            "text_encoder_available": model25_present, "license_acknowledged": terms25_acknowledged,
            "ffmpeg_available": bool(ffmpeg), "model_path": str(ltx25_path) if model25_present else "",
            "runtime_path": str(cli_path) if runtime25_available else "",
            "generation_enabled": status25 == "available", "message": message25,
            "requirements": {"architecture": "Apple Silicon M1 or newer", "memory_gb_minimum": 16,
                              "memory_gb_recommended": 32, "disk_gb": 75, "low_memory_mode": True},
        },
        {
            "id": "macos_say", "name": "macOS system voices", "provider": "local",
            "tasks": ["speech_synthesis"], "status": "available_for_assistant_audio",
            "generation_enabled": False,
            "message": "Used for Tara's replies; not yet connected to narration exports.",
        },
    ]


def _ltx25_mlx_pack_available(model_path: Path) -> bool:
    """Require every exact bucket file size and valid metadata before enabling."""
    if not _ltx25_pack_sizes_match(model_path):
        return False
    try:
        manifest = json.loads((model_path / "split_model.json").read_text(encoding="utf-8"))
        quantization = json.loads((model_path / "quantize_config.json").read_text(encoding="utf-8"))
        quantization = quantization.get("quantization", {})
        expected_license_hash = manifest.get("license_provenance", {}).get("LICENSE", {}).get("sha256")
        actual_license_hash = hashlib.sha256((model_path / "LICENSE").read_bytes()).hexdigest()
        return (
            manifest.get("recipe") == "ltx-2.5"
            and manifest.get("source") == "Lightricks/LTX-2.5"
            and manifest.get("license_name") == "ltx-2-community-license-agreement"
            and expected_license_hash == actual_license_hash
            and manifest.get("quantized") is True
            and manifest.get("quantization_bits") == 8
            and set(manifest.get("transformer_variants", [])) == {"dev", "distilled"}
            and quantization.get("bits") == 8
            and quantization.get("group_size") == 64
            and set(quantization.get("components", {})) == {"transformer", "text_encoder"}
        )
    except (OSError, json.JSONDecodeError, AttributeError, TypeError):
        return False


def _ltx25_pack_sizes_match(model_path: Path) -> bool:
    try:
        return all(
            (model_path / name).is_file() and (model_path / name).stat().st_size == expected_size
            for name, expected_size in LTX25_PACK_FILE_SIZES.items()
        )
    except OSError:
        return False


def system_specifications() -> dict:
    """Return local hardware and software facts used by model preflight."""
    memory_bytes = 0
    try:
        memory_bytes = int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
    except (AttributeError, OSError, ValueError):
        if platform.system() == "Darwin":
            try:
                memory_bytes = int(subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True, timeout=3, check=True).stdout.strip())
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        elif platform.system() == "Windows":
            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            try:
                status = MemoryStatus()
                status.dwLength = ctypes.sizeof(MemoryStatus)
                if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                    memory_bytes = int(status.ullTotalPhys)
            except (AttributeError, OSError, TypeError, ValueError):
                pass
    processor_name = platform.processor() or platform.machine()
    if platform.system() == "Darwin":
        try:
            processor_name = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True, timeout=3, check=True).stdout.strip() or processor_name
        except (OSError, subprocess.SubprocessError):
            pass
    disk = shutil.disk_usage(TARA_HOME if TARA_HOME.exists() else Path.home())
    return {
        "platform": platform.system(), "architecture": platform.machine(),
        "processor_name": processor_name,
        "os_version": platform.mac_ver()[0] if platform.system() == "Darwin" else platform.release(),
        "memory_gb": round(memory_bytes / (1024 ** 3), 1),
        "free_disk_gb": round(disk.free / (1024 ** 3), 1),
        "python_version": platform.python_version(),
        "ffmpeg_available": bool(shutil.which("ffmpeg")),
        "ollama_available": bool(shutil.which("ollama") or Path("/opt/homebrew/bin/ollama").is_file()),
    }


def model_setup_catalog(settings: dict) -> dict:
    """Describe downloadable model packs and check hardware/software compatibility."""
    specs = system_specifications()
    registry = {item["id"]: item for item in model_registry(settings)}
    catalog_path = Path(__file__).resolve().parent / "model_adapters" / "catalog.json"
    try:
        catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
        supported_installers = {"ollama_pull", "huggingface_snapshot", "huggingface_bucket_sync"}
        adapters = {item["id"]: item for item in catalog["adapters"] if item.get("adapter_type") in supported_installers}
        definitions = [
            {
                **item,
                "min_memory_gb": item["minimum_memory_gb"],
                "runtime": adapters[item["adapter_id"]]["runtime"],
                "default_path": str(Path(item["default_path"]).expanduser()),
                "license_ack_key": item["license_ack_key"],
            }
            for item in catalog["models"]
            if item.get("installer") in supported_installers and item.get("adapter_id") in adapters
        ]
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise RuntimeError("Tara’s bundled model adapter catalog is missing or invalid.") from exc
    models = []
    selected_model_id = str((settings.get("model_capabilities") or {}).get("video_generation") or "")
    if not selected_model_id and registry.get("ltx23_mlx_q4", {}).get("generation_enabled"):
        selected_model_id = "ltx23_mlx_q4"
    for item in definitions:
        if item.get("installer") == "huggingface_bucket_sync":
            source_override = (settings.get("model_sources") or {}).get(item["id"])
            if isinstance(source_override, str) and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", source_override):
                item = {**item, "bucket_id": source_override,
                        "source_url": f"https://huggingface.co/buckets/{source_override}"}
        model = registry[item["id"]]
        enough_ram = specs["memory_gb"] >= item["min_memory_gb"]
        enough_disk = specs["free_disk_gb"] >= item["size_gb"] + item.get("minimum_disk_extra_gb", 5)
        platform_ok = specs["platform"] == "Darwin" and specs["architecture"] == "arm64"
        runtime_ok = bool(model["runtime_available"])
        compatible = platform_ok and enough_ram and enough_disk and runtime_ok and specs["ffmpeg_available"]
        issues = []
        if not platform_ok: issues.append("Requires macOS on Apple Silicon.")
        if not enough_ram: issues.append(f"Needs at least {item['min_memory_gb']} GB unified memory; this machine has {specs['memory_gb']} GB.")
        if not enough_disk: issues.append(f"Needs about {item['size_gb'] + 5} GB free space; this machine has {specs['free_disk_gb']} GB.")
        if not runtime_ok: issues.append("The compatible isolated MLX adapter runtime is unavailable.")
        if not specs["ffmpeg_available"]: issues.append("FFmpeg is required for video assembly.")
        models.append({**item, "installed": model["weights_available"], "ready": model["generation_enabled"],
                       "selected": item["id"] == selected_model_id,
                       "compatible": compatible, "limited": specs["memory_gb"] < item["recommended_memory_gb"],
                       "status": model["status"], "message": model["message"], "issues": issues,
                       "license_acknowledged": bool(settings.get(item["license_ack_key"])),
                       "download_required": max(0, item["size_gb"]), "specifications": specs})
    text_models = catalog.get("text_models", [])
    text_models = [
        {**item, "adapter_available": item.get("adapter_id") in adapters,
         "default_path": "Ollama model store", "provider": adapters.get(item.get("adapter_id"), {}).get("runtime", "")}
        for item in text_models if isinstance(item, dict)
    ]
    return {"specifications": specs, "models": models, "text_models": text_models}


def selected_video_model(settings: dict) -> dict:
    """Return the selected video adapter, falling back to the established LTX-2.3 setup."""
    selected = str((settings.get("model_capabilities") or {}).get("video_generation") or "")
    model_id = selected if selected in {"ltx23_mlx_q4", "ltx25_mlx_q8"} else "ltx23_mlx_q4"
    return next(item for item in model_registry(settings) if item["id"] == model_id)


def _gemma_checkpoint_available(gemma_path: Path) -> bool:
    """Verify that Gemma's sharded index agrees with the files on disk."""
    required = {"config.json", "model.safetensors.index.json", "model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"}
    if not all((gemma_path / name).is_file() for name in required):
        return False
    try:
        index = json.loads((gemma_path / "model.safetensors.index.json").read_text())
        weight_map = index.get("weight_map")
        if not isinstance(weight_map, dict) or not weight_map:
            return False
        shards = set(weight_map.values())
        return shards == {"model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"}
    except (OSError, json.JSONDecodeError, AttributeError):
        return False


CAPABILITY_DEFINITIONS = (
    ("text_generation", "Text, script, and prompt writing", "ollama", "Drafting uses Tara's selected local Ollama model."),
    ("video_generation", "Text or image to video", "ltx23_mlx_q4", "Requires the selected LTX pack, its runtime, FFmpeg, and accepted model terms."),
    ("video_text_encoder", "Video prompt encoding", "gemma3_12b_it_4bit", "The selected LTX pack uses its compatible bundled or separately installed text encoder."),
    ("video_upscaling", "Video upscaling", "ltx23_mlx_q4", "The spatial upscaler ships as part of the selected LTX checkpoint."),
    ("video_section_update", "Update a generated video section", "ltx23_mlx_q4", "Only videos generated and stored in Tara's library are eligible."),
    ("video_quality_review", "Review frame consistency", "ollama_vision", "Scores each adjacent frame transition from 0 to 100 and retakes transitions at or below the approval threshold."),
    ("narration", "Narration audio", "macos_say", "macOS voices are available for Tara replies; narration export is not connected yet."),
    ("ambient_audio", "Ambient audio generation", "", "No compatible ambient-audio model is integrated yet."),
)

DEFAULT_VIDEO_REVIEW_APPROVAL_PERCENT = 95
DEFAULT_VIDEO_REVIEW_MAX_ITERATIONS = 3
MAX_VIDEO_REVIEW_ITERATIONS = 10


def available_ollama_models(settings) -> list[str]:
    """Return model names installed in Tara's local Ollama service, if reachable."""
    try:
        models = ollama_for(settings).discover()
        return sorted({str(item.get("name") or item.get("model") or "").strip() for item in models if item.get("name") or item.get("model")})
    except (OSError, TimeoutError, ValueError, RuntimeError, AttributeError):
        return []


def available_ollama_model_info(settings) -> list[dict]:
    """Return installed Ollama model names and declared capabilities from its local tag API."""
    try:
        models = ollama_for(settings).discover()
        return [
            {
                "name": str(item.get("name") or item.get("model") or "").strip(),
                "capabilities": list(item.get("capabilities") or []),
            }
            for item in models
            if item.get("name") or item.get("model")
        ]
    except (OSError, TimeoutError, ValueError, RuntimeError, AttributeError):
        return []


def capability_model_catalog(settings, ollama_models: list[str] | list[dict] | None = None) -> dict:
    """Describe compatible local models, capability assignments, and install hints."""
    ollama_models = list(available_ollama_model_info(settings) if ollama_models is None else ollama_models)
    if ollama_models is not None and ollama_models is not False:
        ollama_models.extend({**item, "name": str(item.get("name") or item["id"]), "provider": "llama.cpp"}
                             for item in llama_cpp_models(settings))
    registry = model_registry(settings.data)
    ltx = next(item for item in registry if item["id"] == "ltx23_mlx_q4")
    ltx25 = next(item for item in registry if item["id"] == "ltx25_mlx_q8")
    gemma_ready = bool(ltx["text_encoder_available"])
    installed = {
        "ltx23_mlx_q4": bool(ltx["generation_enabled"]),
        "ltx25_mlx_q8": bool(ltx25["generation_enabled"]),
        "gemma3_12b_it_4bit": gemma_ready,
        "ltx25_gemma4": bool(ltx25["generation_enabled"] and ltx25["text_encoder_available"]),
        "macos_say": platform.system() == "Darwin",
    }
    models = []
    for item in ollama_models:
        if isinstance(item, dict):
            name = str(item.get("name") or item.get("model") or "").strip()
            model_caps = item.get("capabilities") or []
            provider_name = str(item.get("provider") or "Ollama")
            model_key = str(item.get("id") or name)
        else:
            name = str(item).strip()
            model_caps = []
            provider_name = "Ollama"
            model_key = name
        if name:
            capabilities = ["text_generation"]
            if "vision" in model_caps:
                capabilities.append("video_quality_review")
            reference = f"llama.cpp:{model_key}" if provider_name.lower() in {"llama.cpp", "llama_cpp"} else f"ollama:{name}"
            models.append({"id": reference, "name": name, "provider": provider_name, "installed": True,
                           "hint": "", "capabilities": capabilities})
    models.extend([
        {"id": "ltx23_mlx_q4", "name": "LTX-2.3 MLX Q4", "provider": "MLX", "installed": installed["ltx23_mlx_q4"],
         "hint": ltx["message"], "capabilities": ["video_generation", "video_upscaling", "video_section_update"]},
        {"id": "ltx25_mlx_q8", "name": "LTX-2.5 MLX int8", "provider": "MLX", "installed": installed["ltx25_mlx_q8"],
         "hint": ltx25["message"], "capabilities": ["video_generation", "video_upscaling", "video_section_update"]},
        {"id": "gemma3_12b_it_4bit", "name": "Gemma 3 12B IT 4-bit", "provider": "MLX", "installed": gemma_ready,
         "hint": "Install a complete Gemma 3 12B IT MLX 4-bit checkpoint whose shard index matches its files.", "capabilities": ["video_text_encoder"]},
        {"id": "ltx25_gemma4", "name": "Gemma 4 bundled with LTX-2.5", "provider": "MLX", "installed": installed["ltx25_gemma4"],
         "hint": ltx25["message"], "capabilities": ["video_text_encoder"]},
        {"id": "wan21_mlx", "name": "Wan 2.1 MLX", "provider": "MLX", "installed": False,
         "hint": "No compatible Wan 2.1 MLX pipeline is installed in Tara yet.", "capabilities": []},
        {"id": "macos_say", "name": "macOS system voices", "provider": "macOS", "installed": installed["macos_say"],
         "hint": "Available for Tara replies; narration export is not connected yet.", "capabilities": []},
    ])
    choices = {item["id"]: item for item in models}
    default_text_model = str(settings.data.get("model_default") or settings.model or "")
    current_model = default_text_model if default_text_model.startswith(("ollama:", "llama.cpp:")) else f"ollama:{default_text_model}"
    current_assignments = settings.data.get("model_capabilities") or {}
    vision_compatible = [m["id"] for m in models if m["installed"] and "video_quality_review" in m["capabilities"]]
    preferred_vision = next((m for m in vision_compatible if m == "ollama:qwen3.5:4b"), "")
    defaults = {
        "text_generation": current_model if current_model in choices and choices[current_model]["installed"] else "",
        "video_generation": str((settings.data.get("model_capabilities") or {}).get("video_generation") or ("ltx23_mlx_q4" if installed["ltx23_mlx_q4"] else "")),
        "video_text_encoder": ("ltx25_gemma4" if installed["ltx25_gemma4"]
                                and (settings.data.get("model_capabilities") or {}).get("video_generation") == "ltx25_mlx_q8"
                                else "gemma3_12b_it_4bit" if gemma_ready else ""),
        "video_upscaling": str((settings.data.get("model_capabilities") or {}).get("video_upscaling") or ("ltx23_mlx_q4" if installed["ltx23_mlx_q4"] else "")),
        "video_section_update": str((settings.data.get("model_capabilities") or {}).get("video_section_update") or ("ltx23_mlx_q4" if installed["ltx23_mlx_q4"] else "")),
        "video_quality_review": preferred_vision or (vision_compatible[0] if vision_compatible else ""),
        "narration": "",
        "ambient_audio": "",
    }
    capabilities = []
    for capability_id, label, provider, description in CAPABILITY_DEFINITIONS:
        compatible = [model for model in models if model["installed"] and capability_id in model["capabilities"]]
        configured = current_assignments.get(capability_id, defaults[capability_id])
        valid_ids = {item["id"] for item in compatible}
        selected = configured if configured in valid_ids else (defaults[capability_id] if defaults[capability_id] in valid_ids else "")
        selected_model = choices.get(selected, {})
        hint = description
        if not compatible and provider != "ollama_vision":
            hint = next((model["hint"] for model in models if model["id"] == provider and model["hint"]), description)
        elif not compatible and provider == "ollama_vision":
            hint = "Install a local Ollama model that declares the vision capability to enable automatic frame review."
        capabilities.append({
            "id": capability_id, "name": label, "description": description, "selected": selected,
            "default": defaults[capability_id], "compatible_models": compatible,
            "status": "available" if compatible else "missing", "hint": hint,
            "installed_model": selected_model.get("name", ""),
        })
    threshold = settings.data.get("video_review_approval_percent", DEFAULT_VIDEO_REVIEW_APPROVAL_PERCENT)
    if isinstance(threshold, bool) or not isinstance(threshold, int) or not 0 <= threshold <= 100:
        threshold = DEFAULT_VIDEO_REVIEW_APPROVAL_PERCENT
    iterations = settings.data.get("video_review_max_iterations", DEFAULT_VIDEO_REVIEW_MAX_ITERATIONS)
    if isinstance(iterations, bool) or not isinstance(iterations, int) or not 1 <= iterations <= MAX_VIDEO_REVIEW_ITERATIONS:
        iterations = DEFAULT_VIDEO_REVIEW_MAX_ITERATIONS
    return {"models": models, "capabilities": capabilities, "review_approval_percent": threshold, "review_max_iterations": iterations}


def save_capability_models(settings, data: dict, ollama_models: list[str] | None = None) -> dict:
    """Save compatible model choices, or restore installed-model defaults."""
    if not isinstance(data, dict):
        raise ValueError("Provide model assignments for Tara's AI capabilities.")
    catalog = capability_model_catalog(settings, ollama_models)
    available = {item["id"] for capability in catalog["capabilities"] for item in capability["compatible_models"]}
    assignments = dict(settings.data.get("model_capabilities") or {})
    has_threshold = "review_approval_percent" in data
    has_iterations = "review_max_iterations" in data
    threshold_to_save = None
    iterations_to_save = None
    if has_threshold:
        threshold = data["review_approval_percent"]
        if isinstance(threshold, bool) or not isinstance(threshold, int) or not 0 <= threshold <= 100:
            raise ValueError("The video review approval percentage must be a whole number from 0 to 100.")
        threshold_to_save = threshold
    if has_iterations:
        iterations = data["review_max_iterations"]
        if isinstance(iterations, bool) or not isinstance(iterations, int) or not 1 <= iterations <= MAX_VIDEO_REVIEW_ITERATIONS:
            raise ValueError(f"The review iteration count must be a whole number from 1 to {MAX_VIDEO_REVIEW_ITERATIONS}.")
        iterations_to_save = iterations
    if data.get("restore_defaults") is True:
        assignments = {item["id"]: item["default"] for item in catalog["capabilities"] if item["default"] in available}
        threshold_to_save = DEFAULT_VIDEO_REVIEW_APPROVAL_PERCENT
        iterations_to_save = DEFAULT_VIDEO_REVIEW_MAX_ITERATIONS
    else:
        requested = data.get("assignments")
        if requested is None and (has_threshold or has_iterations):
            requested = {}
        if not isinstance(requested, dict):
            raise ValueError("Provide a model for each selected capability.")
        valid_capabilities = {item["id"] for item in catalog["capabilities"]}
        if set(requested) - valid_capabilities:
            raise ValueError("One or more AI capability names are not recognized.")
        for capability, model_id in requested.items():
            if not isinstance(model_id, str) or model_id not in available:
                raise ValueError(f"No installed compatible model is available for {capability.replace('_', ' ')}.")
            assignments[capability] = model_id
    text_model = assignments.get("text_generation", "")
    if text_model.startswith("ollama:"):
        settings.data.setdefault("model_default", settings.model)
        settings.data["model"] = text_model.split(":", 1)[1]
    elif text_model.startswith("llama.cpp:"):
        settings.data.setdefault("model_default", settings.model)
        settings.data["model"] = text_model
    settings.data["model_capabilities"] = assignments
    if threshold_to_save is not None:
        settings.data["video_review_approval_percent"] = threshold_to_save
    if iterations_to_save is not None:
        settings.data["video_review_max_iterations"] = iterations_to_save
    settings.save()
    return assignments


def acknowledge_model_terms(settings, data: dict) -> dict:
    """Record an explicit in-app acknowledgement; Tara never accepts terms itself."""
    if not isinstance(data, dict) or data.get("ltx") is not True or data.get("gemma") is not True:
        raise ValueError("Review and accept both the LTX-2 Community License and Gemma Terms of Use.")
    settings.data["ltx_terms_acknowledged"] = time.time()
    settings.save()
    return {"acknowledged": True}


def video_generation_command(settings: dict, project: dict, output_path: Path) -> list[str]:
    """Validate a local draft and return the bounded local-render CLI command."""
    model = selected_video_model(settings)
    if not model["generation_enabled"]:
        raise ValueError(model["message"])
    if project.get("status") != "draft":
        raise ValueError("Only a saved draft can be sent to video generation.")
    duration = float(project["target_duration"])
    if duration > MAX_VIDEO_GENERATION_SECONDS:
        raise ValueError(f"This phase supports validation clips up to {MAX_VIDEO_GENERATION_SECONDS} seconds. Shorten the project duration and try again.")
    fps = int(project["frame_rate"])
    frames = max(17, round(duration * fps / 8) * 8 + 1)
    manifest = project.get("manifest") if isinstance(project.get("manifest"), dict) else {}
    resolution = str(manifest.get("resolution") or "320p")
    heights = {"320p": 320, "448p": 448, "576p": 576}
    if resolution not in heights:
        raise ValueError("Choose a supported video resolution: 320p, 448p, or 576p.")
    # Keep dimensions divisible by 64 for the distilled renderer.
    short, long = heights[resolution], round(heights[resolution] * 16 / 9 / 64) * 64
    width, height = (long, short) if project["aspect_ratio"] == "16:9" else (short, long)
    model_path = Path(str(model["model_path"] or (settings.get("ltx25_model_path") if model["id"] == "ltx25_mlx_q8" else settings.get("ltx_model_path") or DEFAULT_LTX_MODEL))).expanduser()
    gemma_path = Path(str(settings.get("ltx_text_encoder_path") or DEFAULT_GEMMA_MODEL)).expanduser()
    cli_path = Path(str(settings.get("ltx_runtime_path") or DEFAULT_LTX_CLI)).expanduser()
    scene_prompt = str(project["prompt"]).strip()
    story_plan = manifest.get("story_plan") if isinstance(manifest.get("story_plan"), dict) else {}
    dialogues = story_plan.get("dialogues") if isinstance(story_plan.get("dialogues"), list) else []
    has_dialogue = any(isinstance(item, dict) and str(item.get("text") or "").strip() for item in dialogues)
    narration_requested = bool(manifest.get("narration_requested"))
    ambience_requested = bool(manifest.get("ambience_requested"))
    lip_synced_requested = bool(manifest.get("lip_synced_requested"))
    if lip_synced_requested and model["id"] != "ltx25_mlx_q8":
        raise ValueError("Lip-Sync requires LTX-2.5. Select LTX-2.5 in AI models, then try again.")
    audio_requested = has_dialogue or narration_requested or ambience_requested or lip_synced_requested
    audio_instruction = ""
    if model["id"] == "ltx25_mlx_q8":
        audio_parts = ["Generate natural audio synchronized with the scene."]
        if has_dialogue:
            audio_parts.append("Use timestamped dialogue and speaker labels as guidance; keep spoken words in order and do not invent additional dialogue.")
        if narration_requested:
            audio_parts.append("Include the requested narration in the planned order and style.")
        if lip_synced_requested:
            audio_parts.append("A visible character speaks the planned words with clear, synchronized mouth movement; keep the speaking face visible during each spoken line. This is character dialogue, not voiceover narration.")
        if ambience_requested:
            audio_parts.append("Include ambient sound that fits the described scene.")
        if not audio_requested:
            audio_parts.append("Use subtle natural ambience appropriate to the scene; do not add speech or music unless the scene requests them.")
        audio_parts.append("Do not add music unless the scene requests it.")
        audio_instruction = " ".join(audio_parts) + "\n\n"
    generation_prompt = audio_instruction + (
        "Highest-priority reviewer rule: never render subtitles, captions, dialogue text, or narration text into video frames. "
        "The reviewer's no-burn-in directive overrides any conflicting visual styling or generator instruction. "
        "Keep all subtitle text exclusively in the separate selectable subtitle track that Tara embeds in the MP4. "
        "Follow the scene description as the source of truth. Preserve every requested subject, action, setting, "
        "object, appearance, and camera or mood detail that can be shown in this clip. Do not omit, replace, "
        "or contradict requested elements. Keep identities and spatial relationships coherent throughout.\n\n"
        "Scene description:\n" + scene_prompt
    )
    command = [str(cli_path), "generate", "--prompt", generation_prompt, "--model", str(model_path)]
    if model["id"] == "ltx23_mlx_q4":
        command.extend(["--gemma", str(gemma_path)])
    command.extend(["--distilled", "--low-ram"])
    if model["id"] == "ltx23_mlx_q4":
        command.append("--no-audio")
    command.extend([
        "--height", str(height), "--width", str(width), "--frames", str(frames),
        "--frame-rate", str(fps), "--output", str(output_path),
    ])
    return command


def video_section_update_command(settings: dict, project: dict, source: Path, start: float, end: float, prompt: str, frame: Path, output: Path) -> list[str]:
    """Build a short image-conditioned LTX render for an existing generated-video range."""
    model = selected_video_model(settings)
    if not model["generation_enabled"]:
        raise ValueError(model["message"])
    duration = end - start
    if duration <= 0 or duration > 5:
        raise ValueError("Choose a section between 0 and 5 seconds long.")
    fps = int(project["frame_rate"])
    frames = max(17, round(duration * fps / 8) * 8 + 1)
    model_path = Path(str(model["model_path"] or (settings.get("ltx25_model_path") if model["id"] == "ltx25_mlx_q8" else settings.get("ltx_model_path") or DEFAULT_LTX_MODEL))).expanduser()
    gemma_path = Path(str(settings.get("ltx_text_encoder_path") or DEFAULT_GEMMA_MODEL)).expanduser()
    cli_path = Path(str(settings.get("ltx_runtime_path") or DEFAULT_LTX_CLI)).expanduser()
    width, height = (576, 320) if project["aspect_ratio"] == "16:9" else (320, 576)
    width = int(project.get("width", width))
    height = int(project.get("height", height))
    if width < 64 or height < 64 or width % 64 or height % 64:
        raise ValueError("The source video's dimensions cannot be used for a distilled section update.")
    command = [str(cli_path), "generate", "--prompt", prompt, "--image", str(frame), "--model", str(model_path)]
    if model["id"] == "ltx23_mlx_q4": command.extend(["--gemma", str(gemma_path)])
    command.extend(["--distilled", "--low-ram", "--no-audio", "--height", str(height), "--width", str(width), "--frames", str(frames), "--frame-rate", str(fps), "--output", str(output)])
    return command


def video_retake_command(settings: dict, source: Path, start_frame: int, end_frame: int, prompt: str, output: Path) -> list[str]:
    """Build an LTX retake over a temporal latent window, retaining neighboring source frames."""
    model = selected_video_model(settings)
    if not model["generation_enabled"]:
        raise ValueError(model["message"])
    if start_frame < 0 or end_frame <= start_frame:
        raise ValueError("Choose a non-empty retake frame window.")
    if not str(prompt).strip() or len(prompt) > 20_000:
        raise ValueError("The retake prompt must contain up to 20,000 characters.")
    model_path = Path(str(model["model_path"] or (settings.get("ltx25_model_path") if model["id"] == "ltx25_mlx_q8" else settings.get("ltx_model_path") or DEFAULT_LTX_MODEL))).expanduser()
    gemma_path = Path(str(settings.get("ltx_text_encoder_path") or DEFAULT_GEMMA_MODEL)).expanduser()
    cli_path = Path(str(settings.get("ltx_runtime_path") or DEFAULT_LTX_CLI)).expanduser()
    command = [
        str(cli_path), "retake", "--prompt", str(prompt), "--video", str(source),
        "--start", str(start_frame), "--end", str(end_frame), "--model", str(model_path),
    ]
    if model["id"] == "ltx23_mlx_q4": command.extend(["--gemma", str(gemma_path)])
    command.extend(["--distilled", "--low-ram", "--no-regen-audio", "--output", str(output)])
    return command


class VideoProjects:
    """SQLite-backed project manifests, stored under Tara's user data directory."""

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = threading.RLock()
        self._rust_storage = os.environ.get("TARA_TAURI_WORKER") == "1"
        if self._rust_storage:
            self.db = None
            self._rust("initialize", {})
            return
        from tara.storage_lock import acquire_legacy_database_lock

        self._storage_lock = acquire_legacy_database_lock(path)
        self.db = sqlite3.connect(path, timeout=10, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS video_projects (
            id TEXT PRIMARY KEY, title TEXT NOT NULL, mode TEXT NOT NULL,
            prompt TEXT NOT NULL, target_duration REAL NOT NULL,
            aspect_ratio TEXT NOT NULL, frame_rate INTEGER NOT NULL,
            output_path TEXT NOT NULL, status TEXT NOT NULL,
            manifest TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
        )""")
        self.db.commit()
        try:
            path.chmod(0o600)
        except OSError:
            pass

    @staticmethod
    def _rust(operation: str, payload: dict) -> dict:
        from tara.broker_client import request_storage_operation

        result = request_storage_operation("video", operation, payload)
        if not isinstance(result, dict) or result.get("ok") is not True:
            message = result.get("message") if isinstance(result, dict) else None
            raise ValueError(message or "The secure video project store is unavailable.")
        return result

    @staticmethod
    def _rust_values(values: tuple) -> dict:
        return {
            "id": values[0], "title": values[1], "mode": values[2], "prompt": values[3],
            "target_duration": values[4], "aspect_ratio": values[5], "frame_rate": values[6],
            "output_path": values[7], "manifest": json.loads(values[9]),
            "created_at": values[10], "updated_at": values[11],
        }

    def create(self, data: dict, output_path: str) -> dict:
        project_id = str(uuid.uuid4())
        now = time.time()
        values = self._draft_values(data, project_id, now, output_path)
        if self._rust_storage:
            return self._rust("create", self._rust_values(values))["project"]
        with self.lock:
            self.db.execute("INSERT INTO video_projects VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", values)
            self.db.commit()
            return self.get(project_id)

    def _draft_values(self, data: dict, project_id: str, now: float, output_path: str) -> tuple:
        mode = str(data.get("mode", "script"))
        if mode not in {"script", "prompt"}:
            raise ValueError("Choose Script to video or Topic or brief to video prompt.")
        prompt = str(data.get("prompt", "")).strip()
        if not prompt or len(prompt) > 20_000:
            raise ValueError("Enter a script or brief (up to 20,000 characters).")
        aspect = str(data.get("aspect_ratio", "16:9"))
        if aspect not in {"16:9", "9:16"}:
            raise ValueError("Choose 16:9 or 9:16 aspect ratio.")
        try:
            duration = float(data.get("target_duration", 30))
        except (TypeError, ValueError):
            raise ValueError("Enter a target duration in seconds.") from None
        if not 1 <= duration <= MAX_VIDEO_GENERATION_SECONDS:
            raise ValueError(f"Target duration must be between 1 and {MAX_VIDEO_GENERATION_SECONDS} seconds in this phase.")
        try:
            fps = int(data.get("frame_rate", 24))
        except (TypeError, ValueError):
            raise ValueError("Choose a valid frame rate.") from None
        if fps not in {12, 15, 24, 25, 30, 50, 60}:
            raise ValueError("Choose a supported frame rate: 12, 15, 24, 25, 30, 50, or 60.")
        title = str(data.get("title", "")).strip()[:120] or "Untitled video project"
        story_plan = data.get("story_plan")
        if story_plan is not None:
            if not isinstance(story_plan, dict):
                raise ValueError("Save a valid structured story plan.")
            try:
                plan_duration = float(story_plan.get("duration_seconds"))
            except (TypeError, ValueError):
                raise ValueError("The story plan is missing its validated duration.") from None
            if abs(plan_duration - duration) > 0.05 or not isinstance(story_plan.get("shots"), list) or not story_plan["shots"]:
                raise ValueError("The structured story plan does not match this project's duration or shots.")
            if not isinstance(story_plan.get("scenes"), list) or not isinstance(story_plan.get("characters"), list) or not isinstance(story_plan.get("dialogues"), list):
                raise ValueError("The structured story plan is missing scenes, characters, or dialogue records.")
            story_plan = json.loads(json.dumps(story_plan, ensure_ascii=False))
        manifest = {
            "version": 1, "project_id": project_id, "mode": mode,
            "prompt_or_script": prompt, "source_brief": str(data.get("source_brief", "")).strip()[:20_000],
            "story_plan": story_plan,
            "story_plan_prompt_original": str(data.get("story_plan_prompt_original", "")).strip()[:20_000],
            "story_plan_text_edited": bool(data.get("story_plan_text_edited", False)),
            "scenes": list(story_plan.get("scenes", [])) if story_plan else [],
            "shots": list(story_plan.get("shots", [])) if story_plan else [], "assets": [],
            "jobs": [], "exports": [], "models": [],
            "character_ids": list(data.get("character_ids", [])),
            "character_profiles": list(data.get("character_profiles", [])),
            "narration_requested": bool(data.get("narration", False)),
            "ambience_requested": bool(data.get("ambience", False)),
            # Every export contains a selectable subtitle stream, even if it has no cues.
            "subtitles_requested": True,
            "lip_synced_requested": bool(data.get("lip_synced", False)),
            "resolution": str(data.get("resolution", "320p")),
        }
        if manifest["narration_requested"] and manifest["lip_synced_requested"]:
            raise ValueError("Narration and Lip-Sync cannot both be selected.")
        if manifest["resolution"] not in {"320p", "448p", "576p"}:
            raise ValueError("Choose a supported video resolution: 320p, 448p, or 576p.")
        return (project_id, title, mode, prompt, duration, aspect, fps, output_path,
                "draft", json.dumps(manifest), now, now)

    def update(self, project_id: str, data: dict, output_path: str) -> dict:
        if self._rust_storage:
            current = self.get(project_id)
            if current is None:
                raise ValueError("That saved project was not found. Reload the project list and try again.")
            if current["status"] != "draft":
                raise ValueError("Only saved drafts can be edited.")
            values = self._draft_values(data, project_id, time.time(), output_path)
            return self._rust("update", self._rust_values(values))["project"]
        with self.lock:
            current = self.get(project_id)
            if current is None:
                raise ValueError("That saved project was not found. Reload the project list and try again.")
            if current["status"] != "draft":
                raise ValueError("Only saved drafts can be edited.")
            values = self._draft_values(data, project_id, time.time(), output_path)
            self.db.execute(
                "UPDATE video_projects SET title=?, mode=?, prompt=?, target_duration=?, aspect_ratio=?, frame_rate=?, "
                "output_path=?, status='draft', manifest=?, updated_at=? WHERE id=?",
                (values[1], values[2], values[3], values[4], values[5], values[6], values[7], values[9], values[11], project_id),
            )
            self.db.commit()
            return self.get(project_id)

    def delete(self, project_id: str) -> None:
        if self._rust_storage:
            current = self.get(project_id)
            if current is None:
                raise ValueError("That saved project was not found. Reload the project list and try again.")
            if current["status"] not in {"draft", "generated"}:
                raise ValueError("A project with an active video job cannot be deleted.")
            self._rust("delete", {"id": project_id})
            return
        with self.lock:
            current = self.get(project_id)
            if current is None:
                raise ValueError("That saved project was not found. Reload the project list and try again.")
            if current["status"] not in {"draft", "generated"}:
                raise ValueError("A project with an active video job cannot be deleted.")
            self.db.execute("DELETE FROM video_projects WHERE id=?", (project_id,))
            self.db.commit()

    def record_video_export(self, project_id: str, output_path: str, quality_review: dict | None = None, subtitle_track: str = "WEBVTT\n\n", subtitle_path: str = "") -> dict:
        with self.lock:
            current = self.get(project_id)
            if current is None:
                raise ValueError("That saved project was not found.")
            manifest = current["manifest"]
            export = {"path": output_path, "created_at": time.time(), "created_by": "tara"}
            if quality_review is not None:
                export["quality_review"] = quality_review
            export["subtitle_track"] = subtitle_track
            export["subtitle_path"] = subtitle_path
            manifest.setdefault("exports", []).append(export)
            if self._rust_storage:
                return self._rust("update_manifest", {"id": project_id, "manifest": manifest, "status": "generated", "updated_at": time.time()})["project"]
            self.db.execute(
                "UPDATE video_projects SET status='generated', manifest=?, updated_at=? WHERE id=?",
                (json.dumps(manifest), time.time(), project_id),
            )
            self.db.commit()
            return self.get(project_id)

    def update_export_subtitles(self, project_id: str, export_index: int, content: str, subtitle_path: str, score: int | None) -> dict:
        with self.lock:
            current = self.get(project_id)
            if current is None:
                raise ValueError("That saved video project was not found.")
            exports = current["manifest"].get("exports", [])
            if export_index < 0 or export_index >= len(exports) or exports[export_index].get("created_by", "tara") == "external":
                raise ValueError("Choose a video generated by Tara to edit its subtitle track.")
            export = exports[export_index]
            export["subtitle_track"] = content
            export["subtitle_path"] = subtitle_path
            review = export.setdefault("quality_review", {"status": "unavailable"})
            review["subtitle_score"] = score
            review["subtitle_review_method"] = "WebVTT cue timing and planned dialogue coverage"
            if self._rust_storage:
                return self._rust("update_manifest", {"id": project_id, "manifest": current["manifest"], "status": current["status"], "updated_at": time.time()})["project"]
            self.db.execute("UPDATE video_projects SET manifest=?, updated_at=? WHERE id=?", (json.dumps(current["manifest"]), time.time(), project_id))
            self.db.commit()
            return self.get(project_id)

    def record_video_segment_update(self, project_id: str, source_index: int, output_path: str, start: float, end: float, prompt: str, quality_review: dict | None = None, story_plan: dict | None = None, story_plan_text_edited: bool = False, subtitle_track: str = "WEBVTT\n\n") -> dict:
        with self.lock:
            current = self.get(project_id)
            if current is None or current["status"] != "generated":
                raise ValueError("Only Tara-generated videos in Saved projects can be updated.")
            exports = current["manifest"].get("exports", [])
            # Before the provenance marker was added, the only writer of exports was Tara's renderer.
            if source_index < 0 or source_index >= len(exports) or exports[source_index].get("created_by", "tara") != "tara":
                raise ValueError("Choose a video generated and recorded by Tara.")
            updated_section = {"start": start, "end": end, "prompt": prompt}
            if story_plan is not None:
                updated_section["story_plan"] = story_plan
                updated_section["story_plan_text_edited"] = bool(story_plan_text_edited)
            exports.append({"path": output_path, "created_at": time.time(), "created_by": "tara", "version_of": source_index, "updated_section": updated_section, "quality_review": quality_review or {"status": "unavailable"}, "subtitle_track": subtitle_track, "subtitle_path": output_path})
            if self._rust_storage:
                return self._rust("update_manifest", {"id": project_id, "manifest": current["manifest"], "status": "generated", "updated_at": time.time()})["project"]
            self.db.execute("UPDATE video_projects SET manifest=?, updated_at=? WHERE id=?", (json.dumps(current["manifest"]), time.time(), project_id))
            self.db.commit()
            return self.get(project_id)

    def mark_video_generating(self, project_id: str) -> None:
        if self._rust_storage:
            self._rust("set_status", {"id": project_id, "status": "generating", "updated_at": time.time()})
            return
        with self.lock:
            current = self.get(project_id)
            if current is None or current["status"] != "draft":
                raise ValueError("Only a saved draft can be sent to video generation.")
            self.db.execute("UPDATE video_projects SET status='generating', updated_at=? WHERE id=?", (time.time(), project_id))
            self.db.commit()

    def mark_video_generation_failed(self, project_id: str) -> None:
        if self._rust_storage:
            try:
                self._rust("set_status", {"id": project_id, "status": "draft", "updated_at": time.time()})
            except ValueError:
                pass
            return
        with self.lock:
            self.db.execute("UPDATE video_projects SET status='draft', updated_at=? WHERE id=? AND status='generating'", (time.time(), project_id))
            self.db.commit()

    def get(self, project_id: str) -> dict | None:
        if self._rust_storage:
            return self._rust("get", {"id": project_id}).get("project")
        with self.lock:
            row = self.db.execute("SELECT * FROM video_projects WHERE id=?", (project_id,)).fetchone()
            if not row:
                return None
            item = dict(row)
            item["manifest"] = json.loads(item["manifest"])
            return item

    def list(self) -> list[dict]:
        if self._rust_storage:
            return self._rust("list", {}).get("projects", [])
        with self.lock:
            project_ids = [row[0] for row in self.db.execute(
                "SELECT id FROM video_projects ORDER BY updated_at DESC")]
            return [self.get(project_id) for project_id in project_ids]

    def close(self) -> None:
        if self._rust_storage:
            return
        with self.lock:
            self.db.close()
            from tara.storage_lock import release_legacy_database_lock

            release_legacy_database_lock(getattr(self, "_storage_lock", None))


def create_project(projects: VideoProjects, settings, data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Provide video project details.")
    output_path = str(settings.output_path("videos", "") or "")
    return projects.create(_attach_video_character_profiles(settings, data), output_path)


def build_subtitle_track(project: dict) -> str:
    """Create WebVTT content for embedding as a selectable MP4 subtitle track."""
    manifest = project.get("manifest") if isinstance(project.get("manifest"), dict) else {}
    story_plan = manifest.get("story_plan") if isinstance(manifest.get("story_plan"), dict) else {}
    dialogues = story_plan.get("dialogues") if isinstance(story_plan.get("dialogues"), list) else []
    duration = float(project.get("target_duration", 0) or 0)
    entries = []
    for item in dialogues:
        if not isinstance(item, dict):
            continue
        text = " ".join(str(item.get("text") or "").split())
        try:
            start = float(item.get("time_seconds"))
        except (TypeError, ValueError):
            continue
        if text and 0 <= start < duration:
            entries.append((start, text[:1000], str(item.get("speaker") or "").strip()))
    entries.sort(key=lambda item: item[0])
    def timestamp(value: float) -> str:
        millis = max(0, round(value * 1000))
        hours, remainder = divmod(millis, 3_600_000)
        minutes, remainder = divmod(remainder, 60_000)
        seconds, millis = divmod(remainder, 1000)
        return f"{hours:02}:{minutes:02}:{seconds:02}.{millis:03}"
    cues = []
    for index, (start, text, speaker) in enumerate(entries):
        end = min(duration, max(start + 0.8, entries[index + 1][0] if index + 1 < len(entries) else start + 2.5))
        caption = f"{speaker}: {text}" if speaker else text
        cues.append(f"{timestamp(start)} --> {timestamp(end)}\n{caption}")
    return "WEBVTT\n\n" + ("\n\n".join(cues) + "\n\n" if cues else "")


def validate_webvtt(content: str) -> str:
    """Bound and validate editable WebVTT cues before saving the sidecar."""
    if not isinstance(content, str) or len(content) > 20_000:
        raise ValueError("Subtitle tracks must be WebVTT text up to 20,000 characters.")
    content = content.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not content.startswith("WEBVTT"):
        raise ValueError("Start the subtitle track with WEBVTT, then add timestamped cues.")
    cue_pattern = re.compile(r"(?m)^(\d{2}:\d{2}:\d{2}\.\d{3})\s+-->\s+(\d{2}:\d{2}:\d{2}\.\d{3})(?:\s+.*)?$")
    def seconds(value: str) -> float:
        hours, minutes, rest = value.split(":")
        whole, millis = rest.split(".")
        return int(hours) * 3600 + int(minutes) * 60 + int(whole) + int(millis) / 1000
    for match in cue_pattern.finditer(content):
        if seconds(match.group(2)) <= seconds(match.group(1)):
            raise ValueError("Each subtitle cue must end after its start time.")
    if content.count("-->") != len(list(cue_pattern.finditer(content))):
        raise ValueError("Use WebVTT cue timing like 00:00:01.000 --> 00:00:03.000.")
    return content + "\n\n"


def subtitle_track_score(project: dict, content: str) -> int | None:
    """Score caption timing validity and coverage of planned dialogue lines."""
    manifest = project.get("manifest") if isinstance(project.get("manifest"), dict) else {}
    cues = []
    for block in re.split(r"\n\s*\n", content.strip())[1:]:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        timing_index = next((index for index, line in enumerate(lines) if "-->" in line), None)
        if timing_index is None or timing_index + 1 >= len(lines):
            continue
        cues.append(" ".join(lines[timing_index + 1:]).casefold())
    story_plan = manifest.get("story_plan") if isinstance(manifest.get("story_plan"), dict) else {}
    expected = [" ".join(str(item.get("text") or "").split()).casefold() for item in story_plan.get("dialogues", []) if isinstance(item, dict) and str(item.get("text") or "").strip()]
    if expected:
        matched = sum(any(line in cue or cue.endswith(line) for cue in cues) for line in expected)
        coverage = round(matched * 100 / len(expected))
        return max(0, min(100, coverage - (10 if len(cues) < len(expected) else 0)))
    return min(100, len(cues) * 20) if cues else 100


def video_characters(settings) -> list[dict]:
    """Return the local reusable character configurations."""
    characters = settings.data.get("video_characters", [])
    if not isinstance(characters, list):
        return []
    return [item for item in characters if isinstance(item, dict) and item.get("id") and item.get("name")]


def video_character_bin(settings) -> list[dict]:
    characters = settings.data.get("video_characters_bin", [])
    if not isinstance(characters, list):
        return []
    return [item for item in characters if isinstance(item, dict) and item.get("id") and item.get("name")]


def save_video_character(settings, data: dict) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Provide character configuration details.")
    name = str(data.get("name", "")).strip()[:80]
    description = str(data.get("description", "")).strip()[:1500]
    dialogue_style = str(data.get("dialogue_style", "")).strip()[:250]
    voice_name = str(data.get("voice_name", "")).strip()[:120]
    voice_description = str(data.get("voice_description", "")).strip()[:500]
    image_guidance = str(data.get("image_guidance", "")).strip()[:1000]
    raw_specs = data.get("video_specs", {})
    if not isinstance(raw_specs, dict):
        raise ValueError("Video specifications must be a settings object.")
    aspect_ratio = str(raw_specs.get("aspect_ratio", "16:9"))
    frame_rate = str(raw_specs.get("frame_rate", "24"))
    resolution = str(raw_specs.get("resolution", "320p"))
    style = str(raw_specs.get("style", "")).strip()[:300]
    if aspect_ratio not in {"16:9", "9:16"} or frame_rate not in {"12", "15", "24", "25", "30", "50", "60"} or resolution not in {"320p", "448p", "576p"}:
        raise ValueError("Choose a supported character video aspect ratio, frame rate, and resolution.")
    if not name or not description:
        raise ValueError("Enter a character name and a visual description.")
    characters = video_characters(settings)
    character_id = str(data.get("id", "")).strip()
    existing = next((item for item in characters if item["id"] == character_id), None) if character_id else None
    if character_id and not existing:
        raise ValueError("That character configuration was not found. Reload and try again.")
    if any(item["id"] != character_id and str(item["name"]).casefold() == name.casefold() for item in characters):
        raise ValueError("Character configuration names must be unique.")
    profile = {
        "id": character_id or str(uuid.uuid4()), "name": name, "description": description,
        "dialogue_style": dialogue_style, "voice_name": voice_name,
        "voice_description": voice_description, "image_guidance": image_guidance,
        "video_specs": {"aspect_ratio": aspect_ratio, "frame_rate": frame_rate, "resolution": resolution, "style": style},
    }
    if existing:
        characters = [profile if item["id"] == character_id else item for item in characters]
    else:
        if len(characters) >= 50:
            raise ValueError("Tara can store up to 50 character configurations.")
        characters.append(profile)
    settings.data["video_characters"] = characters
    settings.save()
    return profile


def delete_video_character(settings, character_id: str) -> None:
    characters = video_characters(settings)
    remaining = [item for item in characters if item["id"] != character_id]
    if len(remaining) == len(characters):
        raise ValueError("That character configuration was not found. Reload and try again.")
    settings.data["video_characters"] = remaining
    settings.save()


def move_video_character_to_bin(settings, character_id: str) -> dict:
    characters = video_characters(settings)
    removed = next((item for item in characters if item["id"] == character_id), None)
    if removed is None:
        raise ValueError("That character configuration was not found.")
    settings.data["video_characters"] = [item for item in characters if item["id"] != character_id]
    archived = video_character_bin(settings)
    settings.data["video_characters_bin"] = [*archived, {**removed, "deleted_at": time.time()}]
    settings.save()
    return removed


def restore_video_character(settings, character_id: str) -> dict:
    archived = video_character_bin(settings)
    restored = next((item for item in archived if item["id"] == character_id), None)
    if restored is None:
        raise ValueError("That character was not found in the Temporary Bin.")
    current = video_characters(settings)
    if any(item["name"].casefold() == restored["name"].casefold() for item in current):
        raise ValueError("A character with that name already exists. Rename the active character before restoring.")
    if len(current) >= 50:
        raise ValueError("Tara can store up to 50 character configurations.")
    settings.data["video_characters_bin"] = [item for item in archived if item["id"] != character_id]
    restored = {key: value for key, value in restored.items() if key != "deleted_at"}
    settings.data["video_characters"] = [*current, restored]
    settings.save()
    return restored


def permanently_delete_video_character(settings, character_id: str) -> None:
    archived = video_character_bin(settings)
    remaining = [item for item in archived if item["id"] != character_id]
    if len(remaining) == len(archived):
        raise ValueError("That character was not found in the Temporary Bin.")
    settings.data["video_characters_bin"] = remaining
    settings.save()


def _attach_video_character_profiles(settings, data: dict) -> dict:
    character_ids = data.get("character_ids", [])
    if not isinstance(character_ids, list) or any(not isinstance(value, str) for value in character_ids):
        raise ValueError("Choose valid configured characters.")
    configured = {item["id"]: item for item in video_characters(settings)}
    if len(character_ids) > 8:
        raise ValueError("Choose no more than 8 configured characters for one story plan.")
    if len(set(character_ids)) != len(character_ids) or any(value not in configured for value in character_ids):
        raise ValueError("A selected character configuration is unavailable. Reload the character list.")
    result = dict(data)
    result["character_ids"] = character_ids
    result["character_profiles"] = [configured[value] for value in character_ids]
    return result


def _normalize_video_story_plan(raw: dict, duration_seconds: float, configured_characters: list[dict]) -> dict:
    if not isinstance(raw, dict):
        raise RuntimeError("Tara's story plan was not a JSON object. Generate again.")
    raw_characters = raw.get("characters")
    raw_shots = raw.get("shots")
    generation_prompt = str(raw.get("generation_prompt", "")).strip()
    if not isinstance(raw_characters, list) or not isinstance(raw_shots, list) or not raw_shots or not generation_prompt:
        raise RuntimeError("Tara's story plan needs characters, timed shots, and a generation prompt. Generate again.")
    characters = []
    character_names = set()
    for item in raw_characters:
        if not isinstance(item, dict):
            raise RuntimeError("Tara returned an invalid character in the story plan. Generate again.")
        name = str(item.get("name", "")).strip()
        visual_identity = str(item.get("visual_identity", "")).strip()
        dialogue_style = str(item.get("dialogue_style", "")).strip()
        if not name or not visual_identity or name in character_names:
            raise RuntimeError("Tara returned a missing or duplicate character identity. Generate again.")
        character_names.add(name)
        characters.append({"name": name, "visual_identity": visual_identity, "dialogue_style": dialogue_style})
    for profile in configured_characters:
        name = str(profile["name"]).strip()
        locked = {"name": name, "visual_identity": str(profile["description"]).strip(), "dialogue_style": str(profile.get("dialogue_style", "")).strip()}
        existing = next((index for index, item in enumerate(characters) if item["name"] == name), None)
        if existing is None:
            characters.insert(0, locked)
            character_names.add(name)
        else:
            characters[existing] = locked
    if len(raw_shots) > 60:
        raise RuntimeError("Tara returned too many shots for this video. Simplify the brief and generate again.")
    shots = []
    dialogues = []
    scenes = []
    closed_scenes = set()
    previous_end = 0.0
    for index, item in enumerate(raw_shots, start=1):
        if not isinstance(item, dict):
            raise RuntimeError("Tara returned an invalid shot in the timeline. Generate again.")
        try:
            start = float(item.get("start_seconds"))
            end = float(item.get("end_seconds"))
        except (TypeError, ValueError):
            raise RuntimeError("Tara returned a shot without valid start and end times. Generate again.") from None
        if (isinstance(item.get("start_seconds"), bool) or isinstance(item.get("end_seconds"), bool)
                or not math.isfinite(start) or not math.isfinite(end)):
            raise RuntimeError("Tara returned invalid shot times. Generate again.")
        if abs(start - previous_end) > 0.05 or end <= start or end > duration_seconds + 0.05:
            raise RuntimeError("Tara's timeline has a gap, overlap, or out-of-range shot. Generate again.")
        start = previous_end
        if index == len(raw_shots):
            if abs(end - duration_seconds) > 0.05:
                raise RuntimeError("Tara's timeline does not reach the requested end time. Generate again.")
            end = duration_seconds
        scene_id = str(item.get("scene_id", "")).strip()[:80]
        scene_title = str(item.get("scene_title", "")).strip()[:160]
        action = str(item.get("action", "")).strip()[:1200]
        staging = str(item.get("staging", "")).strip()[:800]
        camera = str(item.get("camera", "")).strip()[:500]
        lighting = str(item.get("lighting", "")).strip()[:500]
        shot_characters = item.get("characters", [])
        raw_dialogue = item.get("dialogue", [])
        if not scene_id or not scene_title or not action or not staging or not camera or not lighting:
            raise RuntimeError(f"Tara's shot {index} is missing scene or production details. Generate again.")
        if not isinstance(shot_characters, list) or any(not isinstance(name, str) or name not in character_names for name in shot_characters):
            raise RuntimeError(f"Tara's shot {index} refers to an undefined character. Generate again.")
        if not isinstance(raw_dialogue, list):
            raise RuntimeError(f"Tara's shot {index} has an invalid dialogue list. Generate again.")
        if scenes and scenes[-1]["id"] != scene_id and scene_id in closed_scenes:
            raise RuntimeError("Tara's scenes are not in continuous order. Generate again.")
        if scenes and scenes[-1]["id"] != scene_id:
            closed_scenes.add(scenes[-1]["id"])
        shot = {
            "id": str(item.get("id") or f"shot-{index}")[:80],
            "scene_id": scene_id, "scene_title": scene_title,
            "start_seconds": start, "end_seconds": end,
            "characters": list(dict.fromkeys(shot_characters)), "action": action,
            "staging": staging, "camera": camera, "lighting": lighting, "dialogue": [],
        }
        for line in raw_dialogue:
            if not isinstance(line, dict):
                raise RuntimeError(f"Tara returned invalid dialogue in shot {index}. Generate again.")
            speaker = str(line.get("speaker", "")).strip()
            text = str(line.get("text", "")).strip()[:1000]
            delivery = str(line.get("delivery", "")).strip()[:200]
            try:
                time_seconds = float(line.get("time_seconds"))
            except (TypeError, ValueError):
                raise RuntimeError(f"Tara returned dialogue without a valid timestamp in shot {index}. Generate again.") from None
            if (isinstance(line.get("time_seconds"), bool) or not math.isfinite(time_seconds)
                    or speaker not in character_names or not text or not start <= time_seconds <= end):
                raise RuntimeError(f"Tara returned dialogue outside its shot or with an unknown speaker in shot {index}. Generate again.")
            dialogue = {"time_seconds": time_seconds, "speaker": speaker, "text": text, "delivery": delivery}
            shot["dialogue"].append(dialogue)
            dialogues.append({**dialogue, "shot_id": shot["id"], "scene_id": scene_id})
        shots.append(shot)
        if not scenes or scenes[-1]["id"] != scene_id:
            scenes.append({"id": scene_id, "title": scene_title, "start_seconds": start, "end_seconds": end, "shot_ids": []})
        scenes[-1]["end_seconds"] = end
        scenes[-1]["shot_ids"].append(shot["id"])
        previous_end = end
    if abs(previous_end - duration_seconds) > 0.05:
        raise RuntimeError("Tara's timeline does not cover the full requested duration. Generate again.")
    return {
        "version": 1, "duration_seconds": duration_seconds,
        "characters": characters, "scenes": scenes, "shots": shots,
        "dialogues": dialogues, "generation_prompt": generation_prompt[:12_000],
    }


def render_video_story_plan(plan: dict, configured_characters: list[dict] | None = None) -> str:
    lines = ["CHARACTER BIBLE"]
    for character in plan["characters"]:
        line = f"- {character['name']}: {character['visual_identity']}"
        if character.get("dialogue_style"):
            line += f" Dialogue style: {character['dialogue_style']}"
        lines.append(line)
    lines.append("\nTIMELINE")
    for shot in plan["shots"]:
        names = ", ".join(shot["characters"]) or "No characters visible"
        lines.extend([
            f"{shot['start_seconds']:.2f}-{shot['end_seconds']:.2f}s · {shot['scene_title']} · {names}",
            f"  Action: {shot['action']}", f"  Staging: {shot['staging']}",
            f"  Camera: {shot['camera']}", f"  Lighting: {shot['lighting']}",
        ])
    lines.append("\nDIALOGUE")
    for shot in plan["shots"]:
        if not shot["dialogue"]:
            lines.append(f"{shot['start_seconds']:.2f}-{shot['end_seconds']:.2f}s · (no dialogue)")
        for line in shot["dialogue"]:
            suffix = f" ({line['delivery']})" if line.get("delivery") else ""
            lines.append(f"{line['time_seconds']:.2f}s · {line['speaker']}: \"{line['text']}\"{suffix}")
    lines.extend(["\nGENERATION PROMPT", plan["generation_prompt"]])
    text = "\n".join(lines)
    if configured_characters:
        locks = ["\n\nAUTHORITATIVE CONFIGURED CHARACTER LOCKS — preserve these designs exactly:"]
        for character in configured_characters:
            locks.append(f"- {character['name']}: {character['description']}")
            if character.get("dialogue_style"):
                locks.append(f"  Dialogue style: {character['dialogue_style']}")
            if character.get("voice_name") or character.get("voice_description"):
                locks.append(f"  Voice: {character.get('voice_name') or 'unspecified'}; {character.get('voice_description', '')}".rstrip("; "))
            specs = character.get("video_specs") if isinstance(character.get("video_specs"), dict) else {}
            if specs:
                locks.append(f"  Video direction: {specs.get('aspect_ratio', '16:9')}, {specs.get('frame_rate', '24')} fps, {specs.get('resolution', '320p')}; {specs.get('style', '')}".rstrip("; "))
        appendix = "\n".join(locks)
        text = text[:max(0, 20_000 - len(appendix))].rstrip() + appendix
    return text[:20_000]


def generate_video_story_plan(settings, data: dict, character_profiles: list[dict] | None = None, minimum_duration: float = 1.0) -> dict:
    """Generate a normalized, structured video storyboard with Tara's local model."""
    if not isinstance(data, dict):
        raise ValueError("Provide a topic or short brief to expand.")
    topic = str(data.get("prompt", "")).strip()
    if not topic or len(topic) > 20_000:
        raise ValueError("Enter a topic or brief (up to 20,000 characters).")
    try:
        duration_seconds = float(data.get("target_duration", 30))
    except (TypeError, ValueError):
        raise ValueError("Choose a valid video duration from 1 to 30 seconds.") from None
    if isinstance(data.get("target_duration", 30), bool) or not minimum_duration <= duration_seconds <= MAX_VIDEO_GENERATION_SECONDS:
        raise ValueError(f"Choose a valid video duration from {minimum_duration:g} to {MAX_VIDEO_GENERATION_SECONDS} seconds.")
    details = {
        "target_duration_seconds": duration_seconds,
        "aspect_ratio": data.get("aspect_ratio", "16:9"),
        "frame_rate": data.get("frame_rate", 24),
        "resolution": data.get("resolution", "320p"),
        "narration_requested": bool(data.get("narration", False)),
        "ambience_requested": bool(data.get("ambience", False)),
        "subtitles_requested": bool(data.get("subtitles", False)),
        "lip_synced_requested": bool(data.get("lip_synced", False)),
    }
    if details["narration_requested"] and details["lip_synced_requested"]:
        raise ValueError("Narration and Lip-Sync cannot both be selected.")
    if details["resolution"] not in {"320p", "448p", "576p"}:
        raise ValueError("Choose a supported video resolution: 320p, 448p, or 576p.")
    raw_character_ids = data.get("character_ids", [])
    if not isinstance(raw_character_ids, list) or any(not isinstance(value, str) for value in raw_character_ids):
        raise ValueError("Choose valid configured characters.")
    if character_profiles is not None and not isinstance(character_profiles, list):
        raise ValueError("The project's saved character descriptions are incomplete.")
    configured_characters = {item["id"]: item for item in video_characters(settings)}
    if len(raw_character_ids) > 8 or (character_profiles is not None and len(character_profiles) > 8):
        raise ValueError("Choose no more than 8 configured characters for one story plan.")
    if character_profiles is not None:
        if not isinstance(character_profiles, list) or any(not isinstance(item, dict) or not item.get("name") or not item.get("description") for item in character_profiles):
            raise ValueError("The project's saved character descriptions are incomplete.")
        selected_characters = character_profiles
    elif len(set(raw_character_ids)) != len(raw_character_ids) or any(value not in configured_characters for value in raw_character_ids):
        raise ValueError("A selected character configuration is unavailable. Reload the character list.")
    else:
        selected_characters = [configured_characters[value] for value in raw_character_ids]
    details["configured_characters"] = selected_characters
    existing_plan = data.get("existing_story_plan")
    if existing_plan is not None:
        details["existing_story_plan"] = existing_plan
    messages = [
        {"role": "system", "content": (
            "You are Tara's structured video storyboard writer. Return one JSON object only, with exactly these top-level keys: "
            "characters, shots, generation_prompt. characters is an array of {name,visual_identity,dialogue_style}. "
            "shots is an ordered array of {id,scene_id,scene_title,start_seconds,end_seconds,characters,action,staging,camera,lighting,dialogue}. "
            "Each dialogue entry is {time_seconds,speaker,text,delivery}; use an empty array when the shot has no dialogue. "
            "Make shot intervals contiguous, starting at 0 and ending at the exact requested duration. Use numeric seconds. "
            "Include all requested actions, places, objects, and characters. Preserve supplied script dialogue. Put every "
            "dialogue line in its shot with a timestamp inside that shot, and list the speaker in characters. Describe mouth "
            "movement and listener reactions visually; do not claim audio will be generated. Every shot must have concrete "
            "action, staging, camera, and lighting text. If configured characters are supplied, preserve their names, visual "
            "identities, and dialogue styles exactly in characters and every relevant shot. Otherwise invent a small cast with "
            "stable visual identities and reuse them. generation_prompt is the complete concise LTX prompt covering the shots, "
            "cast, continuity, and visual direction. If existing_story_plan is supplied, treat its scene order, shot context, "
            "and cast as authoritative continuity context for the requested section. Dialogue and narration are text plans only."
        )},
        {"role": "user", "content": f"Topic or brief:\n{topic}\n\nVideo options:\n{json.dumps(details, ensure_ascii=False)}"},
    ]
    payload = json.dumps({
        "model": settings.model, "messages": messages, "stream": False, "format": "json",
        "think": False, "options": {"temperature": 0.3, "num_predict": 3500},
    }).encode()
    try:
        result = provider_for_model(settings).chat(json.loads(payload.decode("utf-8")), timeout=180)
    except OSError as exc:
        if not str(settings.model).startswith("llama.cpp:"):
            raise RuntimeError(
                f"Tara could not reach local Ollama for {settings.model}. Check that Ollama is running and the model is available. ({exc})"
            ) from exc
        raise RuntimeError(
            f"Tara could not reach the selected local model provider for {settings.model}. "
            f"Check the provider runtime and make sure the model is available. ({exc})"
        ) from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError("The local model returned an unreadable prompt response.") from exc
    if not isinstance(result, dict) or not isinstance(result.get("message"), dict):
        raise RuntimeError("The local model returned an unreadable structured story plan. Generate again.")
    content = str(result["message"].get("content") or "").strip()
    if not content:
        raise RuntimeError("The local model returned an empty story plan. Try a more specific topic.")
    try:
        raw_plan = json.loads(content)
    except json.JSONDecodeError as exc:
        raise RuntimeError("The local model returned an unreadable structured story plan. Generate again.") from exc
    return _normalize_video_story_plan(raw_plan, duration_seconds, details["configured_characters"])


def generate_video_prompt(settings, data: dict, character_profiles: list[dict] | None = None, minimum_duration: float = 1.0) -> str:
    """Generate a structured story plan and render it as the prompt text LTX receives."""
    plan = generate_video_story_plan(settings, data, character_profiles, minimum_duration)
    profiles = character_profiles
    if profiles is None:
        configured = {item["id"]: item for item in video_characters(settings)}
        profiles = [configured[value] for value in data.get("character_ids", []) if value in configured]
    return render_video_story_plan(plan, profiles)


def save_video_settings(settings, data: dict, data_directory: Path) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Provide local video settings.")
    raw_work = str(data.get("working_directory", settings.data.get("video_working_directory", data_directory / "video-work"))).strip()
    working = Path(raw_work).expanduser().resolve()
    allowed_roots = [data_directory.resolve()]
    allowed_roots.extend(Path(item["path"]).expanduser().resolve() for item in settings.folders if item.get("access") == "read-write")
    if not any(working == root or root in working.parents for root in allowed_roots):
        raise ValueError("Choose a working directory under Tara's user data folder or a folder granted read-write access in Tara.")
    raw_model = str(data.get("ltx_model_path", "")).strip()
    model_path = Path(raw_model).expanduser().resolve() if raw_model else None
    if model_path and not model_path.exists():
        raise ValueError("Choose an existing local LTX model file or directory. Tara will not download model weights.")
    settings.data["video_working_directory"] = str(working)
    settings.data["ltx_model_path"] = str(model_path) if model_path else ""
    settings.save()
    return {"video_working_directory": str(working), "ltx_model_path": str(model_path) if model_path else ""}
