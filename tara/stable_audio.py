"""Stable Audio 3 sound effects runtime, isolated from Tara's Python environment."""
import os
import shutil
import subprocess
import time
from pathlib import Path

from tara.atomic_io import atomic_write_json
from tara.config import DATA_DIR

ROOT = DATA_DIR / "models" / "stable-audio-3-small-sfx"
VENV = DATA_DIR / "runtime" / "stable-audio-3"
RUNTIME_COMMIT = "4007b6f2987bcb760626c2b4ae3e3541753984e9"
SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "stable_audio_runtime.py"


def uv_path():
    return shutil.which("uv") or next((str(p) for p in (
        Path("/opt/homebrew/bin/uv"), Path.home() / ".local/bin/uv") if p.is_file()), None)


def python_path():
    return VENV / "bin" / "python"


def ready():
    return (ROOT / ".ready").is_file() and python_path().is_file() and SCRIPT.is_file()


def install_commands():
    uv = uv_path()
    if not uv:
        raise ValueError("Install uv from https://docs.astral.sh/uv/getting-started/installation/ before installing Stable Audio.")
    return [
        ("Preparing isolated audio runtime", [uv, "venv", "--allow-existing", "--python", "3.11", str(VENV)]),
        ("Installing Stable Audio 3 dependencies", [uv, "pip", "install", "--python", str(python_path()),
          f"https://github.com/Stability-AI/stable-audio-3/archive/{RUNTIME_COMMIT}.zip"]),
        ("Downloading and preparing Stable Audio 3", [str(python_path()), str(SCRIPT), "prepare", str(ROOT)]),
    ]


def generate_jobs(jobs, directory, check_cancel):
    """Generate the requested clips in one model session."""
    if not ready():
        return False
    directory = Path(directory)
    job_file = directory / "stable-jobs.json"
    atomic_write_json(job_file, jobs)
    env = {**os.environ, "HF_HUB_OFFLINE": "1"}
    process = subprocess.Popen([str(python_path()), str(SCRIPT), "generate", str(ROOT), "--jobs", str(job_file)],
                               env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 3600
        while process.poll() is None:
            check_cancel()
            if time.monotonic() > deadline:
                raise RuntimeError("Stable Audio generation timed out.")
            time.sleep(0.25)
        return process.returncode == 0 and all(Path(job["path"]).is_file() for job in jobs)
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
