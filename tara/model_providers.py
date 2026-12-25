"""Provider contracts and local model runtime adapters.

The rest of Tara talks to models through this module. Provider IDs and the
existing ``ollama:<model>`` model references are intentionally stable.
"""

from __future__ import annotations

import json
import ipaddress
import shutil
import subprocess
import urllib.error
import urllib.parse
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


class LlamaCppProvider:
    """llama.cpp ``llama-server`` adapter using its OpenAI-compatible local API.

    Model files are registered by the desktop runtime manager. This adapter only
    invokes the already supervised loopback server.
    """

    provider_id = "llama.cpp"

    def __init__(self, host: str = "http://127.0.0.1:11435", model_id: str = "",
                 models: list[dict] | None = None):
        self.host = str(host or "http://127.0.0.1:11435").rstrip("/")
        parsed = urllib.parse.urlsplit(self.host)
        hostname = (parsed.hostname or "").lower()
        try:
            is_loopback = hostname == "localhost" or ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            is_loopback = False
        if parsed.scheme != "http" or not is_loopback or parsed.username or parsed.password or parsed.path not in {"", "/"}:
            raise ValueError("llama.cpp must use a local loopback HTTP endpoint.")
        self.model_id = model_id.removeprefix("llama.cpp:")
        self.models = [item for item in (models or []) if isinstance(item, dict)]
        self._models_by_id = {str(item.get("id") or ""): item for item in self.models}

    @staticmethod
    def _openai_payload(payload: dict, model_id: str) -> dict:
        messages = []
        for original in payload.get("messages") or []:
            if not isinstance(original, dict):
                continue
            message = {key: value for key, value in original.items() if key not in {"images", "thinking"}}
            images = original.get("images") or []
            if images:
                content = message.get("content") or ""
                parts = [{"type": "text", "text": str(content)}] if content else []
                for image in images:
                    encoded = str(image or "")
                    if encoded.startswith("data:image/"):
                        image_url = encoded
                    else:
                        image_url = f"data:image/jpeg;base64,{encoded}"
                    parts.append({"type": "image_url", "image_url": {"url": image_url}})
                message["content"] = parts
            messages.append(message)
        options = payload.get("options") or {}
        request = {
            "model": model_id or str(payload.get("model") or "local-model"),
            "messages": messages,
            "stream": bool(payload.get("stream", False)),
            "temperature": options.get("temperature", 0.4),
        }
        if options.get("num_predict"):
            request["max_tokens"] = options["num_predict"]
        if payload.get("tools"):
            request["tools"] = payload["tools"]
        if isinstance(payload.get("format"), dict):
            request["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "tara_story_plan", "strict": True, "schema": payload["format"],
            }}
        elif payload.get("format") == "json":
            request["response_format"] = {"type": "json_object"}
        if payload.get("keep_alive"):
            # llama-server keeps its selected model resident for the lifetime of
            # the supervised process; Ollama's per-request unload option has no
            # equivalent.
            pass
        return request

    @staticmethod
    def _ollama_message(choice: dict) -> dict:
        message = choice.get("message") or choice.get("delta") or {}
        calls = []
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            calls.append({"function": {
                "name": function.get("name", ""),
                "arguments": function.get("arguments", ""),
            }})
        response = {"role": message.get("role") or "assistant", "content": message.get("content") or ""}
        if calls:
            response["tool_calls"] = calls
        reasoning = message.get("reasoning_content") or message.get("reasoning")
        if reasoning:
            response["thinking"] = reasoning
        return response

    def _request(self, payload: dict, timeout: float) -> dict:
        body = json.dumps(self._openai_payload(payload, self.model_id)).encode("utf-8")
        request = urllib.request.Request(
            f"{self.host}/v1/chat/completions", data=body,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            result = json.loads(response.read().decode("utf-8"))
        if not isinstance(result, dict) or result.get("error"):
            detail = result.get("error") if isinstance(result, dict) else "invalid response envelope"
            raise RuntimeError(f"llama.cpp chat failed: {detail}")
        choices = result.get("choices") or []
        if not choices or not isinstance(choices[0], dict):
            raise ValueError("llama.cpp returned no chat choice.")
        return {"message": self._ollama_message(choices[0]), "done": True,
                "done_reason": choices[0].get("finish_reason"),
                "eval_count": (result.get("usage") or {}).get("completion_tokens")}

    def chat(self, payload: dict, timeout: float = 90) -> dict:
        return self._request(payload, timeout)

    def generate(self, payload: dict, timeout: float = 180) -> dict:
        text = str(payload.get("prompt") or "")
        result = self.chat({"model": self.model_id, "stream": False, "messages": [{"role": "user", "content": text}], "options": payload.get("options", {})}, timeout)
        return {"response": result["message"].get("content", ""), "done": True}

    def stream_chat(self, payload: dict, timeout: float = 180,
                    cancelled: Callable[[], bool] | None = None) -> Iterator[dict]:
        body = self._openai_payload(payload, self.model_id)
        body["stream"] = True
        request = urllib.request.Request(
            f"{self.host}/v1/chat/completions", data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "Accept": "text/event-stream"},
        )
        with urllib.request.urlopen(request, timeout=timeout) as response:
            for raw_line in response:
                if cancelled and cancelled():
                    break
                line = raw_line.decode("utf-8").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    continue
                event = json.loads(data)
                choices = event.get("choices") if isinstance(event, dict) else None
                if choices and isinstance(choices[0], dict):
                    yield {"message": self._ollama_message(choices[0]), "done": bool(choices[0].get("finish_reason"))}

    def discover(self) -> list[dict]:
        return [dict(item, provider=self.provider_id, installed=True) for item in self.models]

    def show(self, model: str, timeout: float = 2) -> dict | None:
        item = self._models_by_id.get(model.removeprefix("llama.cpp:"))
        if not item:
            return None
        return {"capabilities": list(item.get("capabilities") or []),
                "model_info": {"general.context_length": item.get("context_length")}}

    def running_models(self) -> set[str] | None:
        request = urllib.request.Request(f"{self.host}/health")
        try:
            with urllib.request.urlopen(request, timeout=1.5) as response:
                if response.status == 200 and self.model_id:
                    return {self.model_id}
        except (OSError, TimeoutError, urllib.error.URLError):
            return None
        return set()

    def context_limit(self, model: str, timeout: float = 2) -> int | None:
        item = self._models_by_id.get(model.removeprefix("llama.cpp:"))
        value = item.get("context_length") if item else None
        return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else None

    def install(self, model: str, on_progress: Callable[[str], bool | None] | None = None,
                on_process: Callable[[subprocess.Popen | None], None] | None = None) -> None:
        raise RuntimeError("llama.cpp model downloads must use Tara's authorized desktop model manager.")

    def remove(self, model: str, on_progress: Callable[[str], None] | None = None,
               on_process: Callable[[subprocess.Popen | None], None] | None = None) -> None:
        raise RuntimeError("llama.cpp model removal must use Tara's authorized desktop model manager.")


def provider_for(provider_id: str, host: str = "http://127.0.0.1:11434", *,
                 model_id: str = "", models: list[dict] | None = None) -> ModelProvider:
    """Resolve a stable provider ID to its adapter."""
    if provider_id == "ollama":
        return OllamaProvider(host)
    if provider_id == "llama.cpp":
        return LlamaCppProvider(host, model_id, models)
    raise ValueError(f"Unsupported model provider: {provider_id}")


def ollama_for(settings: Any) -> OllamaProvider:
    """Build the configured Ollama adapter without changing persisted settings."""
    return OllamaProvider(getattr(settings, "ollama_host", None))


def llama_cpp_models(settings: Any) -> list[dict]:
    """Read only registered local GGUF models from the user's app settings."""
    values = getattr(settings, "data", {}).get("llama_cpp_models", [])
    if isinstance(values, dict):
        values = [dict(value, id=key) for key, value in values.items() if isinstance(value, dict)]
    if not isinstance(values, list):
        return []
    return [item for item in values if isinstance(item, dict) and isinstance(item.get("id"), str)]


def provider_for_model(settings: Any, model: str | None = None) -> ModelProvider:
    """Resolve a model through the live runtime supervisor on every inference."""
    model_ref = str(model or getattr(settings, "model", "") or "")
    return ManagedModelProvider(settings, model_ref)


def provider_for_endpoint(host: str, model: str):
    """Resolve review requests that carry a model reference and legacy host."""
    if model.startswith("llama.cpp:"):
        from tara.runtime import runtime_settings
        return provider_for_model(runtime_settings(), model)
    return OllamaProvider(host)


class ManagedModelProvider:
    """Keep metadata cheap; acquire the correct engine for each inference."""

    def __init__(self, settings, model):
        self.settings = settings
        self.model = model
        self.provider_id = ("openai-server" if model.startswith("runtime:") else
                            "llama.cpp" if model.startswith("llama.cpp:") else "ollama")
        self.spec = {}
        if self.provider_id == "openai-server":
            from tara.runtime_catalog import local_runtimes
            self.spec = local_runtimes().get(model, {})
            self.metadata = None
            return
        self.metadata = provider_for(
            self.provider_id,
            settings.data.get("llama_cpp_host", "http://127.0.0.1:11435")
            if self.provider_id == "llama.cpp" else settings.ollama_host,
            model_id=model, models=llama_cpp_models(settings))

    def _payload(self, payload):
        if self.provider_id == "ollama":
            return {**payload, "model": self.model.removeprefix("ollama:")}
        return payload

    def chat(self, payload, timeout=90):
        from tara.runtime import runtime_for
        with runtime_for(self.settings).lease(self.model) as provider:
            return provider.chat(self._payload(payload), timeout)

    def generate(self, payload, timeout=180):
        from tara.runtime import runtime_for
        with runtime_for(self.settings).lease(self.model) as provider:
            return provider.generate(self._payload(payload), timeout)

    def stream_chat(self, payload, timeout=180, cancelled=None):
        from tara.runtime import runtime_for
        with runtime_for(self.settings).lease(self.model, cancelled=cancelled or (lambda: False)) as provider:
            yield from provider.stream_chat(self._payload(payload), timeout, cancelled)

    def running_models(self):
        if self.provider_id in {"llama.cpp", "openai-server"}:
            from tara.runtime import runtime_for
            return runtime_for(self.settings).running_models()
        return self.metadata.running_models()

    def context_limit(self, model, timeout=2):
        if self.provider_id == "openai-server":
            value = self.spec.get("context_length")
            return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None
        return self.metadata.context_limit(model, timeout)

    def show(self, model, timeout=2):
        if self.provider_id == "openai-server":
            return {"capabilities": self.spec.get("capabilities", []),
                    "model_info": {"general.context_length": self.context_limit(model)}}
        return self.metadata.show(model, timeout)

    def __getattr__(self, name):
        return getattr(self.metadata, name)
