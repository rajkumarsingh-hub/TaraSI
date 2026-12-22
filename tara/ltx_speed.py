"""Machine-local, measured LTX speed settings."""
import hashlib
import json
import os
import platform
import subprocess
from pathlib import Path


def culinary_scene_seconds(resolution):
    """Keep high resolution LTX shots within the memory budget of smaller Macs."""
    if resolution not in {"448p", "576p"} or platform.system() != "Darwin":
        return 20
    try:
        memory = int(subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "hw.memsize"], text=True, timeout=5).strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return 20
    if memory <= 32 * 1024**3:
        return 5 if resolution == "448p" else 4
    return 20


def speed_key(cli, model):
    try:
        chip = subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string", "hw.memsize"],
            text=True, timeout=5).strip()
        model = Path(model).resolve()
        paths = [Path(cli).resolve(), model]
        paths.extend(p for p in (model / "transformer-distilled.safetensors",
                                  model / "text_encoder.safetensors", model / "embedded_config.json") if p.exists())
        identities = [(str(p), p.stat().st_mtime_ns, p.stat().st_size) for p in paths]
        return hashlib.sha256(json.dumps([platform.machine(), chip, identities]).encode()).hexdigest()
    except (OSError, subprocess.SubprocessError):
        return None


def measured_dtype(cli, model, data_dir):
    try:
        report = json.loads((Path(data_dir) / "ltx-speed-profile.json").read_text())
        key = speed_key(cli, model)
        if (key and report.get("key") == key and report.get("approved") is True
                and report.get("dtype") == "float16" and float(report.get("speed_gain_percent", 0)) >= 5):
            return "float16"
    except (OSError, ValueError, TypeError):
        pass
    return None


def render_environment(command, data_dir):
    env = os.environ.copy()
    if "--model" in command:
        # Only a matching, quality-approved benchmark may override runtime precision.
        env.pop("LTX2_COMPUTE_DTYPE", None)
        # The decoder's default half-memory budget can still exhaust Metal
        # during its transient allocations on a 24 GB unified-memory Mac.
        try:
            memory = int(subprocess.check_output(["/usr/sbin/sysctl", "-n", "hw.memsize"],
                                                 text=True, timeout=5).strip())
            env.setdefault("LTX2_VAE_DECODE_BUDGET_GB", str(max(2, min(8, memory // 1024**3 // 6))))
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
        model = command[command.index("--model") + 1]
        dtype = measured_dtype(command[0], model, data_dir)
        if dtype:
            env["LTX2_COMPUTE_DTYPE"] = dtype
    return env
