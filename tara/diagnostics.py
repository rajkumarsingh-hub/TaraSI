"""Local, detailed diagnostics for Tara operations. Never log request bodies."""

from __future__ import annotations

from datetime import datetime, timezone
from contextvars import ContextVar
from functools import wraps
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import traceback

from tara.config import DATA_DIR

_lock = threading.Lock()
# Rotate at 10 MiB, keeping one backup (diagnostics.jsonl.1): bounded disk
# use (~20 MiB worst case) while retaining recent history for debugging.
_MAX_DIAGNOSTICS_BYTES = 10 * 1024 * 1024
_context = ContextVar("tara_diagnostic_context", default={})


def _redact(text: str) -> str:
    # Preserve traceback lines and ordinary error details.
    text = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+", "Bearer [redacted]", text)
    text = re.sub(r"(?is)-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----",
                  "[private key redacted]", text)
    text = re.sub(r"""(?i)(\b(?:api[_-]?key|access[_-]?token|refresh[_-]?token|token|password|passwd|secret|authorization|cookie|credential|client[_-]?secret)\b["']?\s*[:=]\s*["']?)[^\s,"';&}]+""",
                  r"\1[redacted]", text)
    text = re.sub(r"(?i)(https?://)[^/\s:@]+:[^/\s@]+@", r"\1[redacted]@", text)
    text = re.sub(r"(?i)data:[^\s,;]+;base64,[A-Za-z0-9+/=]+", "[encoded data redacted]", text)
    return text


def log_event(component: str, operation: str, event: str, **context) -> None:
    """Append one local JSON record. Logging must never interrupt an operation."""
    try:
        row = {"timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
               "component": component, "operation": operation, "event": event,
               "thread": threading.current_thread().name, "pid": os.getpid(), **_context.get(), **context}
        def clean(value):
            if isinstance(value, str):
                return _redact(value)
            if isinstance(value, dict):
                return {str(k): clean(v) for k, v in value.items()}
            if isinstance(value, (list, tuple)):
                return [clean(v) for v in value]
            return value
        data = (json.dumps(clean(row), ensure_ascii=False, default=str) + "\n").encode("utf-8")
        with _lock:
            DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
            path = DATA_DIR / "diagnostics.jsonl"
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            # Rotate before appending so the live file stays near the cap.
            # A single oversized record is still written to a fresh file
            # rather than rotating forever. os.replace keeps one backup.
            if size and size + len(data) > _MAX_DIAGNOSTICS_BYTES:
                backup = DATA_DIR / "diagnostics.jsonl.1"
                os.replace(path, backup)
                try:
                    backup.chmod(0o600)
                except OSError:
                    pass
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                try:
                    os.fchmod(fd, 0o600)
                except OSError:
                    pass
                os.write(fd, data)
            finally:
                os.close(fd)
    except (OSError, ValueError, TypeError):
        pass


def log_exception(component: str, operation: str, exc: BaseException | None = None, **context) -> None:
    if exc is None:
        exc = sys.exc_info()[1]
    if exc is None:
        return
    if isinstance(exc, (subprocess.CalledProcessError, subprocess.TimeoutExpired)):
        for name in ("returncode", "stdout", "stderr"):
            value = getattr(exc, name, None)
            if isinstance(value, bytes):
                value = value.decode("utf-8", errors="replace")
            if value is not None:
                context[f"process_{name}"] = value
    log_event(component, operation, "exception", exception_type=type(exc).__name__,
              exception_message=str(exc),
              traceback="".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
              **context)


def trace_operation(function):
    """Record task boundaries without serializing arguments or model inputs."""
    @wraps(function)
    def traced(*args, **kwargs):
        import time
        payload = args[0] if args and isinstance(args[0], dict) else {}
        task = payload.get("task") if isinstance(payload.get("task"), dict) else {}
        context = {key: task[key] for key in ("run_id", "task_id", "kind") if key in task}
        operation = function.__name__
        started = time.monotonic()
        token = _context.set({**_context.get(), **context})
        log_event("parallel_video", operation, "started", **context)
        try:
            result = function(*args, **kwargs)
        except BaseException as exc:
            log_exception("parallel_video", operation, exc, **context)
            raise
        else:
            log_event("parallel_video", operation, "finished",
                      elapsed_seconds=round(time.monotonic() - started, 3), **context)
            return result
        finally:
            _context.reset(token)
    return traced


class LoggedProcess:
    """Capture local tool output even when a caller does not consume pipes."""
    def __init__(self, command, operation, on_phase=None):
        self.operation = operation
        self.on_phase = on_phase
        self.output = tempfile.TemporaryFile()
        try:
            self.process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=self.output,
                                            stderr=subprocess.STDOUT, start_new_session=True)
        except BaseException:
            self.output.close()
            raise

    def __getattr__(self, name):
        return getattr(self.process, name)

    def _drain(self, code):
        if code is None or self.output.closed:
            return code
        self.output.seek(0)
        for line in self.output:
            text = line.decode("utf-8", errors="replace").rstrip()
            if text:
                if self.on_phase:
                    from tara.render_profile import render_phase_sample
                    sample = render_phase_sample(text)
                    if sample:
                        self.on_phase(*sample)
                log_event("local_tool", self.operation, "output", text=text)
        self.output.close()
        log_event("local_tool", self.operation, "finished", returncode=code)
        return code

    def poll(self):
        return self._drain(self.process.poll())

    def wait(self, *args, **kwargs):
        return self._drain(self.process.wait(*args, **kwargs))
