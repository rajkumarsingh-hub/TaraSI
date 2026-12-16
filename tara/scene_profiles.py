"""Stable hardware and model identities for reusable scene benchmarks."""

from __future__ import annotations

from tara.diagnostics import log_exception

import hashlib
import json
import platform
import subprocess
import time
from pathlib import Path

from tara.video import DEFAULT_LTX25_MODEL, DEFAULT_LTX_CLI, LTX25_PACK_FILE_SIZES

_gpu_cache = (0.0, None)


def _hash(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _sysctl(name):
    try:
        return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True,
                              check=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        log_exception("scene_profiles", "_sysctl:except:26")
        return None


def hardware_profile(force_refresh=False):
    global _gpu_cache
    if platform.system() != "Darwin":
        return None
    gpu = _gpu_cache[1]
    if force_refresh or time.monotonic() - _gpu_cache[0] > 60 or gpu is None:
        try:
            data = subprocess.run(["system_profiler", "SPDisplaysDataType", "-json"],
                                  capture_output=True, text=True, check=True, timeout=10)
            gpu = sorted([{"model": row.get("sppci_model") or row.get("_name"),
                           "cores": row.get("sppci_cores"), "bus": row.get("sppci_bus")}
                          for row in json.loads(data.stdout).get("SPDisplaysDataType", [])],
                         key=lambda row: str(row["model"]))
            _gpu_cache = (time.monotonic(), gpu)
        except (OSError, ValueError, subprocess.SubprocessError):
            log_exception("scene_profiles", "hardware_profile:except:44")
            gpu = None
    profile = {"architecture": platform.machine(), "machine_model": _sysctl("hw.model"),
               "chip": _sysctl("machdep.cpu.brand_string"), "memory_bytes": _sysctl("hw.memsize"),
               "cpu_cores": _sysctl("hw.ncpu"), "physical_cores": _sysctl("hw.physicalcpu"),
               "performance_cores": _sysctl("hw.perflevel0.physicalcpu"),
               "efficiency_cores": _sysctl("hw.perflevel1.physicalcpu"), "gpus": gpu}
    if not all(profile[key] for key in ("architecture", "machine_model", "chip", "memory_bytes", "cpu_cores")) or not gpu:
        return None
    return profile


def _stat(path, root=None, hash_content=False):
    try:
        stat = path.stat()
        result = [str(path.relative_to(root)) if root else str(path), stat.st_size, stat.st_mtime_ns]
        if hash_content and stat.st_size <= 1024 * 1024:
            result.append(hashlib.sha256(path.read_bytes()).hexdigest())
        return result
    except (OSError, ValueError):
        log_exception("scene_profiles", "_stat:except:63")
        return None


def scene_profile(settings, project=None, force_hardware_refresh=False):
    hardware = hardware_profile(force_refresh=force_hardware_refresh)
    if not hardware:
        return {"hardware": None, "hardware_fingerprint": None, "benchmark_key": None}
    hardware_hash = _hash(hardware)
    result = {"hardware": hardware, "hardware_fingerprint": hardware_hash, "benchmark_key": None}
    if not project:
        return result
    model = Path(str(settings.data.get("ltx25_model_path") or DEFAULT_LTX25_MODEL)).expanduser().resolve()
    cli = Path(str(settings.data.get("ltx_runtime_path") or DEFAULT_LTX_CLI)).expanduser().resolve()
    model_files = [_stat(model / name, model, name.endswith(".json")) for name in sorted(LTX25_PACK_FILE_SIZES)]
    if not all(model_files) or not cli.is_file():
        return result
    runtime_files = [_stat(cli, hash_content=True)]
    # Editable MLX installs can change without changing the CLI entry point.
    runtime_root = cli.parent.parent.parent
    for pattern in ("packages/ltx-*/src/**/*.py", ".venv/lib/python*/site-packages/*mlx*.dist-info/METADATA"):
        for path in sorted(runtime_root.glob(pattern)):
            runtime_files.append(_stat(path, runtime_root, hash_content=True))
    if not all(runtime_files):
        return result
    manifest = project.get("manifest") or {}
    story = manifest.get("story_plan") or {}
    audio = any(manifest.get(k) for k in ("narration_requested", "lip_synced_requested", "ambience_requested")) or bool(story.get("dialogues"))
    config = {"model": "ltx25_mlx_q8", "resolution": manifest.get("resolution") or "320p",
              "aspect_ratio": project.get("aspect_ratio"), "frame_rate": project.get("frame_rate"),
              "audio_requested": audio, "os_version": platform.mac_ver()[0],
              "model_fingerprint": _hash([str(model), model_files]),
              "runtime_fingerprint": _hash([runtime_files, platform.machine()]),
              "benchmark_version": 1}
    result.update(configuration=config, benchmark_key=_hash([hardware_hash, config]))
    return result
