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
from contextlib import contextmanager
from pathlib import Path

from tara.model_providers import LlamaCppProvider, ollama_for

TARA_MODEL_ROOT = Path.home() / ".tara" / "models" / "llama_cpp"


class StatusSink(Protocol):
    def emit(self, status: str) -> None: ...


class LlamaCppRuntime:
    """Supervise one registered GGUF with llama-server bound to loopback only."""

    def __init__(self, settings):
        self.settings = settings
        self.process: subprocess.Popen | None = None
        self.provider = LlamaCppProvider(
            settings.data.get("llama_cpp_host", "http://127.0.0.1:11435"),
            settings.model,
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

    def start(self, status) -> None:
        port = int(self.settings.data.get("llama_cpp_port", 11435))
        if not 1 <= port <= 65535:
            raise RuntimeError("Tara's llama.cpp port must be between 1 and 65535.")
        configured_port = urllib.parse.urlsplit(self.provider.host).port or 80
        if configured_port != port:
            raise RuntimeError("Tara's llama.cpp endpoint and supervised server port do not match.")
        model_id = self.settings.model.removeprefix("llama.cpp:")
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
        command = [self.executable, "--model", str(model_path), "--host", "127.0.0.1",
                   "--port", str(port), "--ctx-size", str(context)]
        if record.get("mmproj_path"):
            command.extend(["--mmproj", str(self._verified_model_path(record, "mmproj_path", "mmproj_sha256"))])
        status.emit(f"Loading {model_id} into llama.cpp…")
        self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, start_new_session=(os.name != "nt"))
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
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
    """Use the active server if it serves this model, otherwise own a temporary one.

    Never replace the chat server: the reviewer can be a different GGUF.
    """
    model_id = model.removeprefix("llama.cpp:")
    runtime = LlamaCppRuntime(settings)
    host = runtime.provider.host
    records = settings.data.get("llama_cpp_models", [])
    record = (records.get(model_id) if isinstance(records, dict) else
              next((r for r in records if isinstance(r, dict) and r.get("id") == model_id), None))
    if not isinstance(record, dict):
        raise ValueError("The selected vision model is not registered.")
    ids = set()
    try:
        with urllib.request.urlopen(f"{host}/v1/models", timeout=2) as response:
            ids = {str(item.get("id") or "") for item in json.load(response).get("data", [])}
    except (OSError, ValueError, TimeoutError):
        pass
    if model_id in ids or str(record.get("path") or "") in ids:
        yield LlamaCppProvider(host, model_id)
        return
    if not runtime.executable:
        raise RuntimeError("The llama.cpp runtime is unavailable for scene review.")
    path = runtime._verified_model_path(record)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    host = f"http://127.0.0.1:{port}"
    command = [runtime.executable, "--model", str(path), "--alias", model_id,
               "--host", "127.0.0.1", "--port", str(port), "--ctx-size", "16384"]
    if record.get("mmproj_path"):
        command.extend(["--mmproj", str(runtime._verified_model_path(record, "mmproj_path", "mmproj_sha256"))])
    runtime.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, start_new_session=(os.name != "nt"))
    try:
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if cancelled():
                raise RuntimeError("Vision review cancelled.")
            if runtime.process.poll() is not None:
                raise RuntimeError("The scene review model stopped while loading.")
            try:
                with urllib.request.urlopen(f"{host}/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except (OSError, TimeoutError):
                pass
            time.sleep(0.25)
        else:
            raise RuntimeError("The scene review model did not become ready.")
        yield LlamaCppProvider(host, model_id)
    finally:
        runtime.stop()


class RuntimeManager:
    """Starts Ollama only when it isn't already serving and stops only its own process."""

    def __init__(self, settings):
        self.settings = settings
        self.process: subprocess.Popen | None = None
        self.provider = ollama_for(settings)
        self.executable = self.provider.executable
        self.llama_runtime: LlamaCppRuntime | None = None

    def _tags(self) -> set[str] | None:
        try:
            return {str(item.get("name") or item.get("model") or "") for item in self.provider.discover()}
        except (OSError, TimeoutError, ValueError, RuntimeError):
            return None

    def start(self, status: StatusSink) -> None:
        if self.settings.model.startswith("llama.cpp:"):
            self.llama_runtime = LlamaCppRuntime(self.settings)
            self.llama_runtime.start(status)
            return
        tags = self._tags()
        if tags is None:
            if not self.executable:
                status.emit("Tara is ready. Add a text model in Settings → AI models to start chatting.")
                return
            status.emit("Starting Ollama…")
            self.process = subprocess.Popen(
                [self.executable, "serve"], stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            deadline = time.monotonic() + 35
            while time.monotonic() < deadline:
                if self.process.poll() is not None:
                    raise RuntimeError("Ollama stopped while starting. Open Ollama once and try Tara again.")
                tags = self._tags()
                if tags is not None:
                    break
                time.sleep(0.25)
            if tags is None:
                status.emit("Tara is ready, but its optional text model runner did not start. Check Settings → AI models.")
                return
        model = self.settings.model
        if not any(item.split(":")[0] == model.split(":")[0] and item == model for item in tags):
            status.emit("Tara is ready. Choose a text model in Settings → AI models to start chatting.")
            return
        status.emit(f"Loading {model} into memory…")
        warm_request = {
                "model": model, "prompt": " ", "stream": False, "think": False,
                "keep_alive": "10m", "options": {"num_predict": 1, "num_ctx": self.settings.context_window},
            }
        self.provider.generate(warm_request, timeout=180)
        status.emit(f"Ready · Ollama · {model}")

    def stop(self) -> None:
        if self.llama_runtime:
            self.llama_runtime.stop()
            self.llama_runtime = None
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2)
            self.process = None
