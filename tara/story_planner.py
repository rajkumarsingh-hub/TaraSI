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
                env=env, timeout=max(5, timeout))
        except subprocess.TimeoutExpired as exc:
            # Respect the caller's budget so the quality-gated fallback
            # (or compact retry) runs instead of a multi-minute wait.
            raise TimeoutError("Local Gemma story planning timed out.") from exc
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


def selected_planner_model(settings) -> str:
    """Planner model from the UI capability assignment, else chat model.

    The AI-models screen stores the user's text-generation choice in
    ``model_capabilities``; honour it even if the chat model setting
    has not been re-synced, so a faster planner model chosen in the UI
    is the one that actually writes prompts.
    """
    assignments = getattr(settings, "data", {}).get("model_capabilities") or {}
    assigned = str(assignments.get("text_generation") or "").strip()
    return assigned or str(settings.model)


class _PlannerProvider:
    """Add planning context (operation + assigned model) to provider errors.

    A bare provider failure (e.g. llama.cpp HTTP 500) otherwise reaches
    the user without saying it happened while writing the story/prompt
    plan, or which Text-generation assignment caused it.
    """

    def __init__(self, provider, model):
        self._provider = provider
        self._model = model

    def chat(self, payload, timeout=180):
        try:
            return self._provider.chat(payload, timeout)
        except (RuntimeError, TimeoutError, OSError) as exc:
            raise RuntimeError(
                f"Story/prompt planning failed using Text generation model "
                f"'{self._model}': {exc} Retry, or assign a smaller text "
                "model to Text generation in AI models settings.") from exc

    def __getattr__(self, name):
        return getattr(self._provider, name)


def story_planner(settings):
    """Keep the chat selection intact; route the tiny SmolVLM to a text planner."""
    from tara.model_providers import provider_for_model
    selected = selected_planner_model(settings)
    if not (selected.startswith("llama.cpp:") and "smolvlm" in selected.casefold()):
        return _PlannerProvider(provider_for_model(settings, selected), selected), selected
    fallback = local_mlx_story_planner(settings)
    if not fallback:
        raise ValueError("SmolVLM is a small vision model and cannot reliably write story JSON. "
                         "Select a capable text model in AI models or restore the local Gemma 3 planner runtime.")
    planner, label = fallback
    return _PlannerProvider(planner, label), label


def planner_guidance(model: str) -> str:
    """Warn when the assigned planner model is likely slow for planning.

    Planning is a small structured-JSON job; a large chat model adds
    load/prefill latency without better storyboards. The UI assignment
    is always honoured -- this only guides the user to a faster choice.
    """
    import re
    name = str(model or "")
    match = re.search(r"(\d+(?:\.\d+)?)\s*b\b", name, re.I)
    if match and float(match.group(1)) >= 14:
        return (f"{name} is a large model for prompt planning and may be "
                "slow; a smaller text model (about 3B-8B) assigned to "
                "Text generation in AI models usually plans much faster")
    if "12b" in name.casefold() or "gemma 3 12b" in name.casefold():
        return ("the local Gemma 3 12B planner is slow to load; a smaller "
                "installed text model (about 3B-8B) assigned to Text "
                "generation in AI models usually plans much faster")
    return ""
