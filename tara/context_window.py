"""Discover Ollama model context limits and build valid Tara context choices."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request


CONTEXT_WINDOW_CHOICES = (8192, 16384, 32768, 65536, 131072, 262144)
_CONTEXT_CACHE: dict[tuple[str, str], tuple[float, int | None]] = {}


def ollama_model_context_limit(host: str, model: str, timeout: float = 2.0) -> int | None:
    """Return the model's declared context length from Ollama /api/show."""
    host = str(host or "http://127.0.0.1:11434").rstrip("/")
    model = str(model or "").strip()
    if not model:
        return None
    key = (host, model)
    cached = _CONTEXT_CACHE.get(key)
    now = time.monotonic()
    if cached and cached[0] > now:
        return cached[1]
    request = urllib.request.Request(
        f"{host}/api/show",
        data=json.dumps({"model": model}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    limit = None
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        model_info = payload.get("model_info", {}) if isinstance(payload, dict) else {}
        if isinstance(model_info, dict):
            values = [
                int(value) for name, value in model_info.items()
                if str(name).split(".")[-1] == "context_length"
                and isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
            ]
            if values:
                limit = min(values)
    except (OSError, urllib.error.URLError, TimeoutError, ValueError, TypeError, json.JSONDecodeError, UnicodeDecodeError):
        pass
    # Cache successful results for five minutes and unavailable metadata briefly.
    _CONTEXT_CACHE[key] = (now + (300 if limit else 10), limit)
    return limit


def context_window_options(model_limit: int | None, current: int | None = None) -> list[int]:
    """Offer standard choices up to the model cap, retaining a valid saved custom size."""
    options = list(CONTEXT_WINDOW_CHOICES) if model_limit is None or model_limit <= 0 else [
        value for value in CONTEXT_WINDOW_CHOICES if value <= model_limit
    ]
    if model_limit and model_limit > 0 and model_limit not in options:
        options.append(model_limit)
    if current and current > 0 and (model_limit is None or model_limit <= 0 or current <= model_limit) and current not in options:
        options.append(current)
    return sorted(options)
