"""Manage the local Ollama process and its configured model."""

from __future__ import annotations

import subprocess
import time
import hashlib
import shutil
import os
from typing import Protocol
import urllib.error
import urllib.parse
import urllib.request
import json
import socket
import threading
import atexit
from contextlib import contextmanager
from pathlib import Path

from tara.model_providers import LlamaCppProvider, ollama_for

TARA_MODEL_ROOT = Path(os.environ.get("TARA_DATA_DIR", Path.home() / ".tara")).expanduser() / "models" / "llama_cpp"


class StatusSink(Protocol):
    def emit(self, status: str) -> None: ...


class LlamaCppRuntime:
    """Supervise one registered GGUF with llama-server bound to loopback only."""

    def __init__(self, settings, model=None):
        self.settings = settings
        self.model = str(model or settings.model)
        self.process: subprocess.Popen | None = None
        self.provider = LlamaCppProvider(
            settings.data.get("llama_cpp_host", "http://127.0.0.1:11435"),
            self.model,
            settings.data.get("llama_cpp_models", []),
        )
        self.executable = self._executable()

    def _executable(self) -> str | None:
        configured = str(self.settings.data.get("llama_server_path") or "").strip()
        packaged = str(os.environ.get("TARA_LLAMA_SERVER") or "").strip()
        candidates = [configured, packaged, shutil.which("llama-server")]
        return next((str(Path(path).expanduser()) for path in candidates
                     if path and Path(path).expanduser().is_file()), None)

    @staticmethod
    def _verified_model_path(record: dict, key: str = "path", digest_key: str = "sha256") -> Path:
        root = TARA_MODEL_ROOT.resolve()
        path = Path(str(record.get(key) or "")).expanduser().resolve()
        if root not in path.parents or not path.is_file() or path.stat().st_size <= 0:
            raise RuntimeError("The registered GGUF file is missing or outside Tara's model directory.")
        expected = str(record.get(digest_key) or "").lower()
        if len(expected) != 64 or any(char not in "0123456789abcdef" for char in expected):
            raise RuntimeError("Tara has no valid SHA-256 record for this GGUF file.")
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != expected:
            raise RuntimeError("The registered GGUF file failed its SHA-256 integrity check.")
        return path

    def start(self, status, *, isolated=False, cancelled=lambda: False) -> None:
        if isolated:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            self.provider.host = f"http://127.0.0.1:{port}"
        else:
            port = int(self.settings.data.get("llama_cpp_port", 11435))
        if not 1 <= port <= 65535:
            raise RuntimeError("Tara's llama.cpp port must be between 1 and 65535.")
        configured_port = urllib.parse.urlsplit(self.provider.host).port or 80
        if configured_port != port:
            raise RuntimeError("Tara's llama.cpp endpoint and supervised server port do not match.")
        model_id = self.model.removeprefix("llama.cpp:")
        records = self.settings.data.get("llama_cpp_models", [])
        if isinstance(records, dict):
            record = records.get(model_id)
        else:
            record = next((item for item in records if isinstance(item, dict) and item.get("id") == model_id), None)
        if not isinstance(record, dict):
            raise RuntimeError("The selected llama.cpp model is not registered in Tara's local model library.")
        if not self.executable:
            raise RuntimeError("Install the llama.cpp server runtime, then return to Tara to use this model.")
        model_path = self._verified_model_path(record)
        context = int(self.settings.context_window)
        if not 1 <= context <= 2_000_000:
            raise RuntimeError("Tara's llama.cpp context size is outside the supported range.")
        command = [self.executable, "--model", str(model_path), "--alias", model_id, "--host", "127.0.0.1",
                   "--port", str(port), "--ctx-size", str(context)]
        if record.get("mmproj_path"):
            command.extend(["--mmproj", str(self._verified_model_path(record, "mmproj_path", "mmproj_sha256"))])
        status.emit(f"Loading {model_id} into llama.cpp…")
        self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, start_new_session=(os.name != "nt"))
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if cancelled():
                self.stop()
                raise InterruptedError("Model loading cancelled.")
            if self.process.poll() is not None:
                raise RuntimeError("llama.cpp stopped while loading the selected model.")
            try:
                with urllib.request.urlopen(f"{self.provider.host}/health", timeout=1) as response:
                    if response.status == 200:
                        status.emit(f"Ready · llama.cpp · {model_id}")
                        return
            except (OSError, TimeoutError, urllib.error.URLError):
                time.sleep(0.25)
        self.stop()
        raise RuntimeError("llama.cpp did not become ready before the startup timeout.")

    def stop(self) -> None:
        process = self.process
        if not process or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
        self.process = None


@contextmanager
def vision_llama_provider(settings, model, cancelled=lambda: False):
    """Share the model server while keeping it alive for the review."""
    with runtime_for(settings).lease(model, cancelled=cancelled) as provider:
        yield provider


class _QuietStatus:
    def emit(self, _status):
        pass


class ConfiguredServer:
    """Supervise an explicitly configured OpenAI compatible local server."""

    def __init__(self, settings, ref):
        from tara.runtime_catalog import local_runtimes
        spec = local_runtimes().get(ref)
        if not spec or spec["kind"] != "openai-server" or not spec["ready"]:
            raise RuntimeError(f"{ref} needs an enabled server manifest, executable and model weights.")
        self.settings, self.spec = settings, spec
        self.process = None
        self.provider = None

    def start(self, status, *, isolated=True, cancelled=lambda: False):
        from tara.runtime_catalog import expand_arguments
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        host = f"http://127.0.0.1:{port}"
        model_id = str(self.spec.get("served_model") or self.spec["id"])
        values = {"port": port, "model_id": model_id, "model_path": self.spec["model_path"],
                  "context": self.settings.context_window}
        command = [self.spec["executable"], *expand_arguments(self.spec["arguments"], values)]
        self.provider = LlamaCppProvider(host, model_id)
        status.emit(f"Starting {self.spec['name']}…")
        self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, start_new_session=(os.name != "nt"))
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if cancelled():
                raise InterruptedError("Model loading cancelled.")
            if self.process.poll() is not None:
                raise RuntimeError(f"{self.spec['name']} stopped before its API became ready.")
            try:
                with urllib.request.urlopen(f"{host}/v1/models", timeout=1) as response:
                    ids = {str(item.get("id") or "") for item in json.load(response).get("data", [])}
                if model_id in ids:
                    return
            except (OSError, ValueError, TimeoutError):
                pass
            time.sleep(0.25)
        raise RuntimeError(f"{self.spec['name']} did not advertise the configured model before timeout.")

    def stop(self):
        LlamaCppRuntime.stop(self)


class RuntimeManager:
    """Own local engines and route requests to the exact model they serve.

    A lease keeps a server alive until its request (including streams) ends.
    Only processes launched by Tara are ever stopped.
    """

    def __init__(self, settings):
        self.settings = settings
        self.process: subprocess.Popen | None = None
        self.ollama = ollama_for(settings)
        self.lock = threading.RLock()
        self.changed = threading.Condition(self.lock)
        self.state_lock = threading.Lock()
        self.states = {}
        self.servers = {}  # model -> [runtime, lease count, last use]
        self.selected = None
        self.closed = False

    def _ensure_ollama(self, status):
        try:
            return self.ollama.discover()
        except (OSError, TimeoutError, ValueError, RuntimeError):
            pass
        if not self.ollama.executable:
            raise RuntimeError("Ollama is unavailable. Install Ollama or select another local model.")
        if self.process is None or self.process.poll() is not None:
            status.emit("Starting Ollama…")
            self.process = subprocess.Popen(
                [self.ollama.executable, "serve"], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env={**os.environ, "OLLAMA_HOST": self.ollama.host},
                start_new_session=(os.name != "nt"))
        deadline = time.monotonic() + 35
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("Ollama stopped while starting. Check its installation and endpoint.")
            try:
                return self.ollama.discover()
            except (OSError, TimeoutError, ValueError, RuntimeError):
                time.sleep(0.25)
        raise RuntimeError("Ollama did not become ready before the startup timeout.")

    def _trim(self, incoming=None, switching=False):
        # Retain at most two idle model servers for review workloads. On a
        # selection change release old idle servers before loading the new one.
        for key, entry in sorted(list(self.servers.items()), key=lambda item: item[1][2]):
            if key == incoming or entry[1]:
                continue
            if switching or len(self.servers) >= 2:
                entry[0].stop()
                del self.servers[key]

    @contextmanager
    def lease(self, model, status=None, cancelled=lambda: False, switching=False):
        status = status or _QuietStatus()
        ref = str(model or "")
        with self.lock:
            if self.closed:
                raise RuntimeError("Tara's model runtime is shutting down.")
            if ref.startswith(("llama.cpp:", "runtime:")):
                entry = self.servers.get(ref)
                if ref.startswith("runtime:") and entry:
                    from tara.runtime_catalog import local_runtimes
                    while entry and entry[0].spec != local_runtimes().get(ref):
                        if cancelled():
                            raise InterruptedError("Model switch cancelled.")
                        if entry[1]:
                            self.changed.wait(timeout=0.25)
                            entry = self.servers.get(ref)
                        else:
                            entry[0].stop()
                            del self.servers[ref]
                            entry = None
                if entry and (entry[0].process is None or entry[0].process.poll() is not None):
                    if entry[1]:
                        raise RuntimeError("The active llama.cpp server stopped.")
                    del self.servers[ref]
                    entry = None
                if not entry:
                    self._trim(incoming=ref, switching=switching)
                    runtime = (ConfiguredServer(self.settings, ref) if ref.startswith("runtime:")
                               else LlamaCppRuntime(self.settings, ref))
                    try:
                        runtime.start(status, isolated=True, cancelled=cancelled)
                    except BaseException:
                        runtime.stop()
                        raise
                    entry = self.servers[ref] = [runtime, 0, time.monotonic()]
                elif switching:
                    self._trim(incoming=ref, switching=True)
                entry[1] += 1
                provider = entry[0].provider
            else:
                name = ref.removeprefix("ollama:")
                tags = self._ensure_ollama(status)
                if not any(name == str(t.get("name") or t.get("model") or "") for t in tags):
                    raise RuntimeError(f"Ollama model {name} is not installed. Choose an installed model in AI models.")
                if switching:
                    self._trim(switching=True)
                entry = None
                provider = self.ollama
        try:
            yield provider
        finally:
            if entry:
                with self.lock:
                    entry[1] -= 1
                    entry[2] = time.monotonic()
                    self.changed.notify_all()

    def start(self, status, model=None):
        ref = str(model or self.settings.model)
        with self.state_lock:
            self.states[ref] = {"status": "loading"}
        try:
            with self.lease(ref, status, switching=True) as provider:
                if self.settings.model != ref:
                    return
                if not ref.startswith(("llama.cpp:", "runtime:")):
                    status.emit(f"Loading {ref} into memory…")
                    provider.generate({"model": ref.removeprefix("ollama:"), "prompt": " ",
                                       "stream": False, "think": False, "keep_alive": "10m",
                                       "options": {"num_predict": 1, "num_ctx": self.settings.context_window}}, timeout=180)
                self.selected = ref
                status.emit(f"Ready · {provider.provider_id} · {ref}")
            with self.state_lock:
                self.states[ref] = {"status": "ready"}
        except Exception as exc:
            with self.state_lock:
                self.states[ref] = {"status": "error", "message": str(exc)}
            raise

    def model_state(self, model):
        with self.state_lock:
            return dict(self.states.get(model, {}))

    def running_models(self):
        return {key.removeprefix("llama.cpp:") for key, entry in self.servers.copy().items()
                if entry[0].process and entry[0].process.poll() is None}

    def stop(self):
        with self.lock:
            self.closed = True
            for runtime, _, _ in self.servers.values():
                runtime.stop()
            self.servers.clear()
            if self.process and self.process.poll() is None:
                self.process.terminate()
                try:
                    self.process.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    self.process.kill()
                    self.process.wait(timeout=2)
            self.process = None


_manager_lock = threading.Lock()
_managers = {}


def runtime_for(settings):
    """Share engine ownership across chat, planning, review and startup."""
    with _manager_lock:
        key = id(settings)
        if key not in _managers:
            _managers[key] = RuntimeManager(settings)
        return _managers[key]


def activate_selected_model(settings):
    """Warm the new selection in the background without interrupting other jobs."""
    model = settings.model

    def activate():
        from tara.diagnostics import log_exception
        if settings.model != model:
            return
        try:
            runtime_for(settings).start(_QuietStatus(), model)
        except Exception:
            log_exception("runtime", "activate_selected_model")

    threading.Thread(target=activate, name="tara-model-activation", daemon=True).start()
    return {"status": "starting", "model": model}


def runtime_settings():
    """Settings shared by review code that receives a model and endpoint."""
    with _manager_lock:
        if _managers:
            return next(iter(_managers.values())).settings
    from tara.config import load
    settings = load()
    runtime_for(settings)
    return settings


def _stop_managers():
    for manager in list(_managers.values()):
        manager.stop()


atexit.register(_stop_managers)
