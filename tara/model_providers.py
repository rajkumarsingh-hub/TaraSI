"""Provider contracts and local model runtime adapters.

The rest of Tara talks to models through this module. Provider IDs and the
existing ``ollama:<model>`` model references are intentionally stable.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Protocol


class ModelProvider(Protocol):
    """Chat, vision, discovery, context, and lifecycle contract for a model runtime."""

    provider_id: str

    def chat(self, payload: dict, timeout: float = 90) -> dict: ...
    def generate(self, payload: dict, timeout: float = 180) -> dict: ...
    def stream_chat(self, payload: dict, timeout: float = 180,
                    cancelled: Callable[[], bool] | None = None) -> Iterator[dict]: ...
    def discover(self) -> list[dict]: ...
    def show(self, model: str, timeout: float = 2) -> dict | None: ...
    def running_models(self) -> set[str] | None: ...
    def context_limit(self, model: str, timeout: float = 2) -> int | None: ...
    def install(self, model: str, on_progress: Callable[[str], bool | None] | None = None,
                on_process: Callable[[subprocess.Popen | None], None] | None = None) -> None: ...
    def remove(self, model: str, on_progress: Callable[[str], None] | None = None,
               on_process: Callable[[subprocess.Popen | None], None] | None = None) -> None: ...


class OllamaProvider:
    """Ollama adapter for its local HTTP API and managed CLI lifecycle."""

    provider_id = "ollama"
    context_cache_seconds = 300

    def __init__(self, host: str = "http://127.0.0.1:11434", executable: str | Path | None = None):
        self.host = str(host or "http://127.0.0.1:11434").rstrip("/")
        self.executable = str(executable) if executable else self._find_executable()
        self._context_cache: dict[str, tuple[float, int | None]] = {}

    @staticmethod
    def _find_executable() -> str | None:
        candidates = (shutil.which("ollama"), "/opt/homebrew/bin/ollama", "/usr/local/bin/ollama",
                      "/Applications/Ollama.app/Contents/Resources/ollama")
        return next((p for p in candidates if p and Path(p).is_file()), None)

    def _request(self, path: str, payload: dict | None = None, timeout: float = 2) -> dict:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = urllib.request.Request(
            f"{self.host}{path}", data=data,
            headers={"Content-Type": "application/json"} if data is not None else {},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
        if not isinstance(body, dict):
            raise ValueError("Ollama returned an invalid response envelope.")
        if body.get("error"):
            raise RuntimeError(str(body["error"]))
        return body

    def chat(self, payload: dict, timeout: float = 90) -> dict:
        return self._request("/api/chat", payload, timeout)

    def generate(self, payload: dict, timeout: float = 180) -> dict:
        return self._request("/api/generate", payload, timeout)

    def stream_chat(self, payload: dict, timeout: float = 180,
                    cancelled: Callable[[], bool] | None = None) -> Iterator[dict]:
        request = urllib.request.Request(
            f"{self.host}/api/chat", data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            for raw_line in response:
                if cancelled and cancelled():
                    break
                if not raw_line.strip():
                    continue
                body = json.loads(raw_line.decode("utf-8"))
                if not isinstance(body, dict):
                    raise ValueError("Ollama returned an invalid chat event.")
                if body.get("error"):
                    raise RuntimeError(str(body["error"]))
                yield body

    def discover(self) -> list[dict]:
        body = self._request("/api/tags", timeout=1.5)
        models = body.get("models", [])
        return [item for item in models if isinstance(item, dict)] if isinstance(models, list) else []

    def show(self, model: str, timeout: float = 2) -> dict | None:
        try:
            return self._request("/api/show", {"model": model}, timeout)
        except (OSError, urllib.error.URLError, TimeoutError, ValueError, RuntimeError,
                json.JSONDecodeError, UnicodeDecodeError):
            return None

    def running_models(self) -> set[str] | None:
        try:
            rows = self._request("/api/ps", timeout=1.5).get("models", [])
            return {str(row.get("name") or row.get("model") or "").strip()
                    for row in rows if isinstance(row, dict)}
        except (OSError, urllib.error.URLError, TimeoutError, ValueError, RuntimeError,
                json.JSONDecodeError, UnicodeDecodeError):
            return None

    def context_limit(self, model: str, timeout: float = 2) -> int | None:
        model = str(model or "").strip()
        if not model:
            return None
        import time
        now = time.monotonic()
        cached = self._context_cache.get(model)
        if cached and cached[0] > now:
            return cached[1]
        detail = self.show(model, timeout)
        info = detail.get("model_info", {}) if isinstance(detail, dict) else {}
        values = [int(v) for key, v in info.items()
                  if str(key).split(".")[-1] == "context_length"
                  and isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0] if isinstance(info, dict) else []
        limit = min(values) if values else None
        self._context_cache[model] = (now + (self.context_cache_seconds if limit else 10), limit)
        return limit

    def _run_lifecycle(self, action: str, model: str,
                       on_progress: Callable[[str], bool | None] | None = None,
                       on_process: Callable[[subprocess.Popen | None], None] | None = None) -> None:
        if not self.executable:
            raise RuntimeError("Tara could not locate the Ollama command-line tool.")
        process = subprocess.Popen([self.executable, action, model], stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, bufsize=1, start_new_session=True)
        if on_process:
            on_process(process)
        try:
            assert process.stdout is not None
            for line in process.stdout:
                if on_progress and on_progress(line.strip()) is False and process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=2)
                    raise InterruptedError(f"Ollama {action} was cancelled.")
            if process.wait():
                raise RuntimeError(f"Ollama could not {action} {model}.")
        finally:
            if on_process:
                on_process(None)

    def install(self, model: str, on_progress: Callable[[str], bool | None] | None = None,
                on_process: Callable[[subprocess.Popen | None], None] | None = None) -> None:
        self._run_lifecycle("pull", model, on_progress, on_process)

    def remove(self, model: str, on_progress: Callable[[str], None] | None = None,
               on_process: Callable[[subprocess.Popen | None], None] | None = None) -> None:
        self._run_lifecycle("rm", model, on_progress, on_process)


def provider_for(provider_id: str, host: str = "http://127.0.0.1:11434") -> ModelProvider:
    """Resolve a stable provider ID to its adapter."""
    if provider_id == "ollama":
        return OllamaProvider(host)
    raise ValueError(f"Unsupported model provider: {provider_id}")


def ollama_for(settings: Any) -> OllamaProvider:
    """Build the configured Ollama adapter without changing persisted settings."""
    return OllamaProvider(getattr(settings, "ollama_host", None))
