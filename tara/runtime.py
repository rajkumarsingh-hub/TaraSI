"""Manage the local Ollama process and its configured model."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from PySide6.QtCore import QThread, Signal

def _ollama_executable() -> str | None:
    candidates = [shutil.which("ollama"), "/opt/homebrew/bin/ollama", "/usr/local/bin/ollama",
                  "/Applications/Ollama.app/Contents/Resources/ollama"]
    return next((item for item in candidates if item and Path(item).is_file()), None)


class RuntimeManager:
    """Starts Ollama only when it isn't already serving and stops only its own process."""

    def __init__(self, settings):
        self.settings = settings
        self.process: subprocess.Popen | None = None
        self.executable = _ollama_executable()

    def _tags(self) -> set[str] | None:
        try:
            request = urllib.request.Request(f"{self.settings.ollama_host}/api/tags")
            with urllib.request.urlopen(request, timeout=1.5) as response:
                data = json.loads(response.read().decode())
            return {item.get("name", "") for item in data.get("models", [])}
        except (OSError, urllib.error.URLError, json.JSONDecodeError):
            return None

    def start(self, status: Signal) -> None:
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
        warm_request = urllib.request.Request(
            f"{self.settings.ollama_host}/api/generate",
            data=json.dumps({
                "model": model, "prompt": " ", "stream": False, "think": False,
                "keep_alive": "10m", "options": {"num_predict": 1, "num_ctx": self.settings.context_window},
            }).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(warm_request, timeout=180):
            pass
        status.emit(f"Ready · Ollama · {model}")

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=4)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2)
            self.process = None


class StartupWorker(QThread):
    status = Signal(str)
    failed = Signal(str)
    ready = Signal()

    def __init__(self, runtime: RuntimeManager):
        super().__init__()
        self.runtime = runtime

    def run(self) -> None:
        try:
            self.runtime.start(self.status)
            self.ready.emit()
        except Exception as exc:
            self.failed.emit(str(exc))

