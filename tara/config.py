"""Load and save Tara's local settings."""

from __future__ import annotations

import copy
import json
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / "config.example.json"
DATA_DIR = Path(os.environ.get("TARA_DATA_DIR", Path.home() / ".tara")).expanduser()
OUTPUT_DIRECTORY_NAMES = {
    "images": "Tara Images",
    "videos": "Tara Videos",
    "audio": "Tara Audio",
    "text": "Tara Text",
    "word": "Tara Word",
    "excel": "Tara Excel",
}


class Settings:
    def __init__(self, path: Path, data: dict):
        self.path = path
        self.data = data
        self._saved = copy.deepcopy(data)
        self._save_lock = threading.RLock()

    @property
    def name(self) -> str:
        return self.data.get("name") or "Tara"

    @property
    def model(self) -> str:
        return self.data.get("model") or "qwen3.5:9b"

    @property
    def context_window(self) -> int:
        return int(self.data.get("context_window") or 32768)

    @property
    def ollama_host(self) -> str:
        return (self.data.get("ollama_host") or "http://127.0.0.1:11434").rstrip("/")

    @property
    def image_generation_url(self) -> str:
        return str(self.data.get("image_generation_url") or "http://127.0.0.1:7860").rstrip("/")

    @property
    def voice_name(self) -> str:
        return (self.data.get("voice") or {}).get("voice") or "Tara"

    @property
    def voice_rate(self) -> int:
        return int((self.data.get("voice") or {}).get("rate") or 178)

    @property
    def confirm_destructive(self) -> bool:
        return bool(self.data.get("confirm_destructive", True))

    @property
    def folders(self) -> list[dict]:
        return list(self.data.get("folders") or [])

    @property
    def output_directories(self) -> dict[str, str]:
        configured = self.data.get("output_directories") or {}
        return {
            key: str(Path(configured[key]).expanduser()) if configured.get(key) else ""
            for key in OUTPUT_DIRECTORY_NAMES
        }

    def output_path(self, file_type: str, filename: str) -> Path | None:
        directory = self.output_directories.get(file_type, "")
        return Path(directory) / filename if directory else None

    def save(self) -> None:
        if os.environ.get("TARA_TAURI_WORKER") != "1":
            self.path.write_text(json.dumps(self.data, indent=2) + "\n")
            return
        from tara.broker_client import request_authorization
        with self._save_lock:
            changes = {key: value for key, value in self.data.items()
                       if key not in self._saved or self._saved[key] != value}
            if not changes:
                return
            expected = {key: self._saved.get(key) for key in changes}
            result = request_authorization("settings.update", {"changes": changes, "expected": expected})
            if result.get("ok") is not True:
                self.data.clear()
                self.data.update(copy.deepcopy(self._saved))
                raise RuntimeError("The host could not save these settings.")
            self._saved.update(copy.deepcopy(changes))

    def authorize_voice_mode(self, mode: str, password: str) -> None:
        from tara.broker_client import request_authorization
        result = request_authorization("settings.voice_mode", {"mode": mode, "password": password})
        if result.get("ok") is not True:
            raise ValueError("The admin password is incorrect or settings are unavailable.")
        with self._save_lock:
            self.data["voice_input_mode"] = mode
            self._saved["voice_input_mode"] = mode

    def set_folder(self, path: str, access: str) -> str:
        if access not in {"read-only", "read-write"}:
            raise ValueError("access must be read-only or read-write")
        resolved = str(Path(path).expanduser().resolve())
        folders = self.data.setdefault("folders", [])
        for entry in folders:
            if str(Path(entry["path"]).expanduser().resolve()) == resolved:
                entry["path"] = resolved
                entry["access"] = access
                break
        else:
            folders.append({"path": resolved, "access": access})
        self.save()
        return resolved


def load() -> Settings:
    if os.environ.get("TARA_TAURI_WORKER") == "1":
        from tara.broker_client import request_authorization
        result = request_authorization("settings.load", {})
        if result.get("ok") is not True or not isinstance(result.get("settings"), dict):
            raise RuntimeError("The host settings service is unavailable.")
        return Settings(DATA_DIR / "config.json", result["settings"])
    override = os.environ.get("TARA_CONFIG")
    if override:
        path = Path(override).expanduser()
    elif getattr(sys, "frozen", False):
        path = DATA_DIR / "config.json"
        DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            DATA_DIR.chmod(0o700)
        except OSError:
            pass
    else:
        path = ROOT / "config.json"
    if not path.exists():
        example = EXAMPLE
        if getattr(sys, "frozen", False):
            example = Path(getattr(sys, "_MEIPASS", ROOT)).parent / "Resources" / "config.example.json"
        data = json.loads(example.read_text())
        for folder in data.get("folders") or []:
            folder["path"] = str(Path(folder["path"]).expanduser())
        path.write_text(json.dumps(data, indent=2) + "\n")
    if getattr(sys, "frozen", False):
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return Settings(path, json.loads(path.read_text()))
