"""Local structured story planner for chat models unsuitable for long JSON."""
import json
import os
from pathlib import Path
import subprocess
import sys


class MlxStoryPlanner:
    def __init__(self, python, model_path):
        self.python = python
        self.model_path = model_path

    def chat(self, payload, timeout=180):
        root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
        script = root / "scripts" / "tara-mlx-story-planner.py"
        env = {**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}
        try:
            result = subprocess.run(
                [str(self.python), str(script), str(self.model_path)],
                input=json.dumps(payload, ensure_ascii=False), capture_output=True, text=True,
                env=env, timeout=max(timeout, 900))
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("Local Gemma story planning timed out. Try a shorter brief or duration.") from exc
        if result.returncode:
            raise RuntimeError("Local Gemma story planner failed: " + result.stderr[-1200:])
        try:
            return json.loads(result.stdout)
        except ValueError as exc:
            raise RuntimeError("Local Gemma story planner returned an unreadable response.") from exc


def local_mlx_story_planner(settings):
    """Return the installed offline planner when its runtime is available."""
    from tara.video import DEFAULT_GEMMA_MODEL, DEFAULT_LTX_CLI, _gemma_checkpoint_available
    model = Path(settings.data.get("ltx_text_encoder_path") or DEFAULT_GEMMA_MODEL).expanduser()
    cli = Path(settings.data.get("ltx_runtime_path") or DEFAULT_LTX_CLI).expanduser()
    python = cli.with_name("python")
    if not python.is_file() or not _gemma_checkpoint_available(model):
        return None
    return MlxStoryPlanner(python, model), "local MLX Gemma 3 12B"


def story_planner(settings):
    """Keep the chat selection intact; route the tiny SmolVLM to a text planner."""
    from tara.model_providers import provider_for_model
    selected = str(settings.model)
    if not (selected.startswith("llama.cpp:") and "smolvlm" in selected.casefold()):
        return provider_for_model(settings), selected
    fallback = local_mlx_story_planner(settings)
    if not fallback:
        raise ValueError("SmolVLM is a small vision model and cannot reliably write story JSON. "
                         "Select a capable text model in AI models or restore the local Gemma 3 planner runtime.")
    return fallback
