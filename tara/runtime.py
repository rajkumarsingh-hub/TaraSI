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
import configparser
import tempfile
import socket
import threading
import atexit
from contextlib import contextmanager
from pathlib import Path

from tara.model_providers import LlamaCppProvider, ollama_for

TARA_MODEL_ROOT = Path(os.environ.get("TARA_DATA_DIR", Path.home() / ".tara")).expanduser() / "models" / "llama_cpp"
SERVER_LOG_DIR = Path(os.environ.get("TARA_DATA_DIR", Path.home() / ".tara")).expanduser() / "logs"
_MAX_SERVER_LOG_BYTES = 10 * 1024 * 1024


def _total_memory_bytes():
    try:
        return int(os.sysconf("SC_PHYS_PAGES")) * int(os.sysconf("SC_PAGE_SIZE"))
    except (AttributeError, OSError, ValueError):
        return None


def _models_max(settings, total_memory_bytes=None):
    """Cap resident llama.cpp models at 1 on <=24GB machines.

    Two resident GGUF models plus Ollama/video work exhausts unified
    memory and llama-server then fails requests with HTTP 500 compute
    errors, so a configured higher value is not honoured there.
    """
    try:
        configured = max(1, min(16, int(settings.data.get("llama_cpp_models_max", 2))))
    except (TypeError, ValueError):
        configured = 2
    total = _total_memory_bytes() if total_memory_bytes is None else total_memory_bytes
    if total and total <= 24 * 1024 ** 3:
        return 1
    return configured


def _open_server_log(name):
    """Append-mode log handle for a supervised server, or DEVNULL fallback.

    Server stderr was previously discarded, making compute/memory
    failures undiagnosable. Logging must never block startup.
    """
    try:
        SERVER_LOG_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = SERVER_LOG_DIR / f"{name}.log"
        try:
            if path.stat().st_size > _MAX_SERVER_LOG_BYTES:
                os.replace(path, SERVER_LOG_DIR / f"{name}.log.1")
        except OSError:
            pass
        handle = path.open("ab")
        try:
            path.chmod(0o600)
        except OSError:
            pass
        return handle, path
    except OSError:
        return subprocess.DEVNULL, None


def _server_log_tail(path, limit=1200):
    if not path:
        return ""
    try:
        with Path(path).open("rb") as stream:
            stream.seek(0, os.SEEK_END)
            stream.seek(max(0, stream.tell() - limit))
            return stream.read().decode("utf-8", errors="replace").strip()
    except OSError:
        return ""


class StatusSink(Protocol):
    def emit(self, status: str) -> None: ...


class LlamaCppRuntime:
    """Supervise llama.cpp's multi-model router on loopback only."""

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
        self._providers = {}
        self._preset_path = None
        self._configured_ids = set()
        self._log_handle = None
        self.log_path = None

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

    def _model_records(self):
        values = self.settings.data.get("llama_cpp_models", [])
        if isinstance(values, dict):
            values = [dict(record, id=model_id) for model_id, record in values.items()
                      if isinstance(record, dict)]
        if not isinstance(values, list):
            values = []
        records = {}
        for record in values:
            if not isinstance(record, dict):
                continue
            model_id = str(record.get("id") or "")
            if not model_id or any(char in model_id for char in "[]\r\n"):
                continue
            try:
                model_path = self._verified_model_path(record)
                mmproj = (self._verified_model_path(record, "mmproj_path", "mmproj_sha256")
                          if record.get("mmproj_path") else None)
            except (OSError, RuntimeError, ValueError):
                continue
            records[model_id] = (model_path, mmproj)
        return records

    def provider_for(self, model):
        model_id = str(model).removeprefix("llama.cpp:")
        if model_id not in self._providers:
            self._providers[model_id] = LlamaCppProvider(
                self.provider.host, model_id, self.settings.data.get("llama_cpp_models", []))
        return self._providers[model_id]

    def _write_router_preset(self, selected_id):
        records = self._model_records()
        if selected_id not in records:
            raise RuntimeError("The selected llama.cpp model is not registered with verified local files.")
        preset = configparser.ConfigParser(interpolation=None)
        preset["*"] = {"load-on-startup": "false"}
        for model_id, (model_path, mmproj) in records.items():
            section = preset[model_id] = {"model": str(model_path), "load-on-startup":
                "true" if model_id == selected_id else "false"}
            if mmproj:
                section["mmproj"] = str(mmproj)
            if model_id == selected_id:
                # Use the long option name here so llama-server applies the
                # configured context consistently in model-router presets.
                section["ctx-size"] = str(self.settings.context_window)
        fd, filename = tempfile.mkstemp(prefix="tara-llama-models-", suffix=".ini")
        os.close(fd)
        self._preset_path = Path(filename)
        with self._preset_path.open("w", encoding="utf-8") as stream:
            preset.write(stream)
        self._configured_ids = set(records)
        return self._preset_path

    def ensure_model(self, model):
        model_id = str(model).removeprefix("llama.cpp:")
        if model_id in self._configured_ids:
            return
        if not self.process or self.process.poll() is not None:
            raise RuntimeError("Tara's llama.cpp model router is not running.")
        previous = self._preset_path
        previous_ids = self._configured_ids.copy()
        preset = self._write_router_preset(model_id)
        try:
            with urllib.request.urlopen(f"{self.provider.host}/models?reload=1", timeout=15) as response:
                data = json.load(response).get("data", [])
            if not any(isinstance(item, dict) and str(item.get("id")) == model_id for item in data):
                raise RuntimeError(f"llama.cpp router did not register model {model_id}.")
        except BaseException:
            self._preset_path = previous
            self._configured_ids = previous_ids
            if preset != previous:
                preset.unlink(missing_ok=True)
            raise
        if previous and previous != preset:
            previous.unlink(missing_ok=True)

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
        if not self.executable:
            raise RuntimeError("Install the llama.cpp server runtime, then return to Tara to use this model.")
        context = int(self.settings.context_window)
        if not 1 <= context <= 2_000_000:
            raise RuntimeError("Tara's llama.cpp context size is outside the supported range.")
        preset = self._write_router_preset(model_id)
        margin_mb = max(0, min(1_048_576, int(self.settings.data.get("llama_cpp_memory_margin_mb", 1024))))
        max_models = _models_max(self.settings)
        command = [self.executable, "--models-preset", str(preset), "--host", "127.0.0.1",
                   "--port", str(port), "--models-max", str(max_models),
                   "--models-memory-margin", str(margin_mb),
                   "--ctx-size", str(context)]
        status.emit(f"Starting llama.cpp model router for {model_id}…")
        self._log_handle, self.log_path = _open_server_log("llama-server")
        self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=self._log_handle,
                                        stderr=subprocess.STDOUT, start_new_session=(os.name != "nt"))
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if cancelled():
                self.stop()
                raise InterruptedError("Model loading cancelled.")
            if self.process.poll() is not None:
                tail = _server_log_tail(self.log_path)
                raise RuntimeError("llama.cpp stopped while loading the selected model."
                                   + (f" Server log ({self.log_path}): {tail}" if tail else ""))
            try:
                with urllib.request.urlopen(f"{self.provider.host}/models", timeout=1) as response:
                    data = json.load(response).get("data", [])
                    if response.status == 200 and any(str(item.get("id")) == model_id for item in data):
                        # Router mode starts a model instance on demand. A short warm request
                        # ensures the selected model is actually loaded before Tara reports ready.
                        self.provider_for(model_id).generate(
                            {"prompt": " ", "options": {"num_predict": 1}}, timeout=180)
                        status.emit(f"Ready · llama.cpp · {model_id}")
                        return
            except (OSError, TimeoutError, urllib.error.URLError):
                time.sleep(0.25)
        self.stop()
        raise RuntimeError("llama.cpp did not become ready before the startup timeout.")

    def stop(self) -> None:
        process = self.process
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        self.process = None
        if self._log_handle is not None and self._log_handle is not subprocess.DEVNULL:
            try:
                self._log_handle.close()
            except OSError:
                pass
        self._log_handle = None
        if self._preset_path:
            self._preset_path.unlink(missing_ok=True)
            self._preset_path = None
        self._configured_ids.clear()

    def loaded_models(self):
        if not self.process or self.process.poll() is not None:
            return set()
        try:
            with urllib.request.urlopen(f"{self.provider.host}/models", timeout=2) as response:
                data = json.load(response).get("data", [])
            return {str(item.get("id")) for item in data
                    if isinstance(item, dict) and str((item.get("status") or {}).get("value", "")).lower() == "loaded"}
        except (OSError, ValueError, TimeoutError, urllib.error.URLError):
            return set()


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
        self._log_handle = None
        self.log_path = None
        self._preset_path = None
        self._configured_ids = set()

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
        self._log_handle, self.log_path = _open_server_log("llama-server")
        self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=self._log_handle,
                                        stderr=subprocess.STDOUT, start_new_session=(os.name != "nt"))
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
        self.llama_router = None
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
                if ref.startswith("llama.cpp:"):
                    runtime = self.llama_router
                    if runtime and (runtime.process is None or runtime.process.poll() is not None):
                        runtime.stop()
                        self.llama_router = None
                        self.servers = {key: value for key, value in self.servers.items()
                                        if not key.startswith("llama.cpp:")}
                        runtime = None
                    if runtime is None:
                        runtime = LlamaCppRuntime(self.settings, ref)
                        try:
                            runtime.start(status, isolated=True, cancelled=cancelled)
                        except BaseException:
                            runtime.stop()
                            raise
                        self.llama_router = runtime
                    entry = self.servers.setdefault(ref, [runtime, 0, time.monotonic()])
                    entry[0] = runtime
                    entry[2] = time.monotonic()
                    runtime.ensure_model(ref)
                    provider = runtime.provider_for(ref)
                    entry[1] += 1
                else:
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
                if ref.startswith("runtime:") and entry and (entry[0].process is None or entry[0].process.poll() is not None):
                    if entry[1]:
                        raise RuntimeError("The active llama.cpp server stopped.")
                    del self.servers[ref]
                    entry = None
                if ref.startswith("runtime:") and not entry:
                    self._trim(incoming=ref, switching=switching)
                    runtime = (ConfiguredServer(self.settings, ref) if ref.startswith("runtime:")
                               else LlamaCppRuntime(self.settings, ref))
                    try:
                        runtime.start(status, isolated=True, cancelled=cancelled)
                    except BaseException:
                        runtime.stop()
                        raise
                    entry = self.servers[ref] = [runtime, 0, time.monotonic()]
                elif ref.startswith("runtime:") and switching:
                    self._trim(incoming=ref, switching=True)
                if ref.startswith("runtime:"):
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
        llama = self.llama_router.loaded_models() if self.llama_router else set()
        runtimes = {key.removeprefix("runtime:") for key, entry in self.servers.copy().items()
                    if key.startswith("runtime:") and entry[0].process and entry[0].process.poll() is None}
        return llama | runtimes

    def stop(self):
        with self.lock:
            self.closed = True
            runtimes = {id(runtime): runtime for runtime, _, _ in self.servers.values()}
            if self.llama_router:
                runtimes[id(self.llama_router)] = self.llama_router
            for runtime in runtimes.values():
                runtime.stop()
            self.servers.clear()
            self.llama_router = None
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
