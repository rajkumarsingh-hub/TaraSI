"""Load and save Tara's local settings."""

from __future__ import annotations

import copy
import ipaddress
import json
import os
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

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


def _atomic_write_json(path: Path, data: dict) -> None:
    """Write JSON so a crash mid-save can never corrupt the existing file.

    The payload goes to a temp file in the same directory, is flushed and
    fsynced, then atomically renamed over the target. Readers therefore see
    either the old complete file or the new complete file, never a partial
    one. The directory is fsynced afterwards so the rename itself is durable.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            tmp.chmod(0o600)
        except OSError:
            pass
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    try:
        dir_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    except OSError:
        pass



def _loopback_url(value: object, default: str, label: str) -> str:
    """Return a local-only HTTP endpoint, mirroring LlamaCppProvider's checks.

    Tara is local-first: a non-loopback Ollama/image endpoint would send
    prompts and images off-device, so fail closed with a clear error rather
    than silently falling back (which would hide a misconfiguration) or
    connecting remotely. Callers that surface settings already translate
    ValueError into a client-facing 400; the default config is loopback.
    """
    url = str(value or default).rstrip("/")
    parsed = urlsplit(url)
    hostname = (parsed.hostname or "").lower()
    try:
        is_loopback = hostname == "localhost" or ipaddress.ip_address(hostname).is_loopback
        _ = parsed.port  # raises ValueError for a malformed/out-of-range port
    except ValueError:
        is_loopback = False
    if parsed.scheme != "http" or not is_loopback or parsed.username or parsed.password or parsed.path not in {"", "/"}:
        raise ValueError(f"{label} must use a local loopback HTTP endpoint (for example {default}).")
    return url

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
        return _loopback_url(self.data.get("ollama_host"), "http://127.0.0.1:11434", "ollama_host")

    @property
    def image_generation_url(self) -> str:
        return _loopback_url(self.data.get("image_generation_url"), "http://127.0.0.1:7860", "image_generation_url")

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
            with self._save_lock:
                _atomic_write_json(self.path, self.data)
                self._saved = copy.deepcopy(self.data)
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
        _atomic_write_json(path, data)
    if getattr(sys, "frozen", False):
        try:
            path.chmod(0o600)
        except OSError:
            pass
    return Settings(path, json.loads(path.read_text()))
