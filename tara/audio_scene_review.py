"""Optional local Qwen2-Audio review of storyboard sound effects."""
import json
import os
from pathlib import Path
import sys

from tara.config import DATA_DIR


def qwen_audio_model():
    """Find a complete local checkpoint; never initiate a download during review."""
    candidates = [Path(os.environ["TARA_QWEN_AUDIO_MODEL"]).expanduser()] if os.getenv("TARA_QWEN_AUDIO_MODEL") else []
    candidates.append(DATA_DIR / "audio-review/models/qwen2-audio-4bit")
    candidates.append(DATA_DIR / "models" / "qwen2-audio-7b-instruct-4bit")
    cache = Path(os.getenv("HF_HUB_CACHE", str(Path.home() / ".cache/huggingface/hub")))
    repo = cache / "models--mlx-community--Qwen2-Audio-7B-Instruct-4bit"
    try:
        revision = (repo / "refs/main").read_text().strip()
        if revision and all(c in "0123456789abcdef" for c in revision):
            candidates.append(repo / "snapshots" / revision)
    except OSError:
        pass
    for path in candidates:
        try:
            config = json.loads((path / "config.json").read_text())
            if config.get("model_type") != "qwen2_audio":
                continue
            index = path / "model.safetensors.index.json"
            files = (set(json.loads(index.read_text())["weight_map"].values()) if index.is_file() else
                     {"weights.safetensors"} if (path / "weights.safetensors").is_file() else {"model.safetensors"})
            if all((path / name).is_file() and (path / name).stat().st_size > 0 for name in files):
                return path
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def review_runtime():
    binary = DATA_DIR / "runtime/character-voice/bin/python"
    script = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "scripts/qwen_audio_review.py"
    model = qwen_audio_model()
    return (binary, script, model) if binary.is_file() and script.is_file() and model else None
