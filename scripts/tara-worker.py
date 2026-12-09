"""Private JSONL worker entry point launched by the Tauri host."""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
import uuid
from typing import Any

PROTOCOL_VERSION = 1
MAX_FRAME_BYTES = 1_048_576
MAX_HTTP_BODY_BYTES = 540_000_000
WORKER_VERSION = "0.1.0"
OPERATIONS = ["worker.ping", "legacy.api_request", "runtime.start", "model.discovery.store", "model.gguf.plan", "model.gguf.register", "model.gguf.remove_plan", "model.gguf.unregister"]
_service: Any = None
_handler_type: Any = None
_settings: Any = None
_runtime: Any = None
_runtime_thread: threading.Thread | None = None
_handler_lock = threading.Lock()
_send_lock = threading.Lock()
_active_lock = threading.Lock()
_active_requests: dict[str, threading.Event] = {}
_broker_condition = threading.Condition()
_broker_responses: dict[str, dict] = {}


class _KeepBytesIO(io.BytesIO):
    def close(self) -> None:
        # BaseHTTPRequestHandler closes its stream before the dispatcher reads it.
        self.flush()


class _MemorySocket:
    def __init__(self, request: bytes):
        self.input = _KeepBytesIO(request)
        self.output = _KeepBytesIO()

    def makefile(self, mode: str, *_args: Any):
        return self.input if "r" in mode else self.output

    def sendall(self, payload: bytes) -> None:
        self.output.write(payload)

    def close(self) -> None:
        pass

    def shutdown(self, *_args: Any) -> None:
        pass


def _get_settings():
    global _settings
    if _settings is None:
        from tara.config import DATA_DIR, load

        if getattr(sys, "frozen", False) and not (DATA_DIR / "config.json").exists():
            bundled_example = Path(sys._MEIPASS) / "config.example.json"
            if bundled_example.is_file():
                DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
                config_path = DATA_DIR / "config.json"
                config_path.write_bytes(bundled_example.read_bytes())
                try:
                    config_path.chmod(0o600)
                except OSError:
                    pass
        _settings = load()
    return _settings


def _get_handler():
    global _service, _handler_type
    with _handler_lock:
        if _handler_type is None:
            from tara.config import DATA_DIR
            from tara.media_library import MediaLibrary
            from tara.webapp import ChatService, make_handler

            _service = ChatService(_get_settings())
            _handler_type = make_handler(_service, MediaLibrary(DATA_DIR / "media-library"))
    return _handler_type


class _RuntimeStatus:
    def emit(self, _status: str) -> None:
        return


def _start_runtime() -> dict:
    global _runtime, _runtime_thread
    if _runtime_thread is not None and _runtime_thread.is_alive():
        return {"status": "starting"}
    from tara.runtime import RuntimeManager

    _runtime = RuntimeManager(_get_settings())

    def start() -> None:
        try:
            _runtime.start(_RuntimeStatus())
        except Exception as exc:
            print(f"Tara runtime startup failed: {type(exc).__name__}", file=sys.stderr, flush=True)
            return

    _runtime_thread = threading.Thread(target=start, name="tara-runtime-startup", daemon=True)
    _runtime_thread.start()
    return {"status": "starting"}


def _restart_runtime_for_selected_model() -> dict:
    """Recreate the supervisor after installation changes the selected provider."""
    global _runtime, _runtime_thread
    previous_runtime = _runtime
    previous_thread = _runtime_thread

    def restart() -> None:
        global _runtime, _runtime_thread
        try:
            from tara.runtime import RuntimeManager

            if previous_thread is not None and previous_thread.is_alive():
                previous_thread.join()
            if previous_runtime is not None:
                previous_runtime.stop()
            runtime = RuntimeManager(_get_settings())
            _runtime = runtime

            def start() -> None:
                try:
                    runtime.start(_RuntimeStatus())
                except Exception as exc:
                    print(f"Tara runtime startup failed: {type(exc).__name__}", file=sys.stderr, flush=True)

            thread = threading.Thread(target=start, name="tara-runtime-restart", daemon=True)
            _runtime_thread = thread
            thread.start()
        except Exception as exc:
            print(f"Tara runtime restart failed: {type(exc).__name__}", file=sys.stderr, flush=True)

    threading.Thread(target=restart, name="tara-runtime-handoff", daemon=True).start()
    return {"status": "starting"}


def _shutdown() -> None:
    if _service is not None:
        try:
            _service.stop()
        except Exception:
            pass
    if _runtime is not None:
        try:
            _runtime.stop()
        except Exception:
            pass


def _dispatch_api(payload: dict) -> dict:
    method = payload.get("method")
    path = payload.get("path")
    headers = payload.get("headers", {})
    body = payload.get("body", "")
    if method not in {"GET", "POST", "DELETE"} or not isinstance(path, str) or not path.startswith("/api/") or len(path) > 4096:
        raise ValueError("Unsupported local API request.")
    if any(char in path for char in "\r\n") or "#" in path:
        raise ValueError("Invalid local API path.")
    body_handle = payload.get("body_handle")
    if not isinstance(headers, dict) or (not isinstance(body, str) and body_handle is None):
        raise ValueError("Invalid local API request.")
    if body_handle is not None:
        if not isinstance(body_handle, str) or not re.fullmatch(r"[0-9a-f]{32}", body_handle):
            raise ValueError("Invalid temporary upload handle.")
        from tara.config import DATA_DIR

        handle_path = DATA_DIR / "temp" / "ipc" / f"{body_handle}.upload"
        if not handle_path.is_file() or handle_path.stat().st_size > MAX_HTTP_BODY_BYTES:
            raise OverflowError("The request body is too large for this operation.")
        encoded_body = handle_path.read_bytes()
    else:
        encoded_body = body.encode("utf-8")
    if len(encoded_body) > MAX_HTTP_BODY_BYTES:
        raise OverflowError("The request body is too large for this transport.")
    allowed_headers = {"content-type", "x-tara-admin-password", "x-tara-hands-free"}
    normalized_headers = {}
    for key, value in headers.items():
        if not isinstance(key, str) or not isinstance(value, str) or key.lower() not in allowed_headers:
            continue
        if "\r" in key or "\n" in key or "\r" in value or "\n" in value or len(value) > 4096:
            raise ValueError("Invalid local API header.")
        normalized_headers[key] = value
    lines = [f"{method} {path} HTTP/1.1", "Host: tara.local"]
    lines.extend(f"{key}: {value}" for key, value in normalized_headers.items())
    lines.extend([f"Content-Length: {len(encoded_body)}", "Connection: close", "", ""])
    request_bytes = "\r\n".join(lines).encode("utf-8") + encoded_body
    socket = _MemorySocket(request_bytes)
    handler = _get_handler()(socket, ("127.0.0.1", 0), None)
    response = socket.output.getvalue()
    boundary = response.find(b"\r\n\r\n")
    if boundary < 0:
        raise RuntimeError("The local API response could not be read.")
    response_head, response_body = response[:boundary].split(b"\r\n", 1)
    status_parts = response_head.decode("iso-8859-1").split(" ", 2)
    status = int(status_parts[1])
    response_headers = {}
    for row in response_body.split(b"\r\n"):
        if not row:
            break
        if b":" in row:
            key, value = row.split(b":", 1)
            response_headers[key.decode("iso-8859-1").lower()] = value.strip().decode("iso-8859-1")
    body_bytes = response[boundary + 4:]
    try:
        response_text = body_bytes.decode("utf-8")
        if len(body_bytes) <= 700_000:
            body_handle = None
        else:
            response_text = ""
            body_handle = _stage_response(body_bytes)
    except UnicodeDecodeError:
        response_text = ""
        body_handle = _stage_response(body_bytes)
    return {"status": status, "headers": response_headers, "body": response_text, "body_handle": body_handle}


def _stage_response(body: bytes) -> str:
    from tara.config import DATA_DIR

    root = DATA_DIR / "temp" / "ipc"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        root.chmod(0o700)
    except OSError:
        pass
    handle = uuid.uuid4().hex
    path = root / f"{handle}.response"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(body)
    return handle


def _cleanup_old_staging() -> None:
    from tara.config import DATA_DIR

    root = DATA_DIR / "temp" / "ipc"
    if not root.is_dir():
        return
    cutoff = time.time() - 24 * 60 * 60
    for path in root.iterdir():
        if path.suffix not in {".upload", ".response"}:
            continue
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink()
        except OSError:
            pass


def send(frame: dict) -> None:
    payload = json.dumps(frame, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(payload) > MAX_FRAME_BYTES:
        raise RuntimeError("response frame exceeds the protocol limit")
    with _send_lock:
        sys.stdout.buffer.write(payload + b"\n")
        sys.stdout.buffer.flush()


def _request_rust_broker(operation: str, payload: dict) -> dict:
    request_id = uuid.uuid4().hex
    send({
        "version": PROTOCOL_VERSION,
        "request_id": request_id,
        "type": "broker_request",
        "operation": operation,
        "payload": payload,
    })
    deadline = time.monotonic() + 305
    with _broker_condition:
        while request_id not in _broker_responses:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return {"ok": False, "message": "Permission request expired. No action was taken."}
            _broker_condition.wait(remaining)
        result = _broker_responses.pop(request_id)
    return result


if os.environ.get("TARA_TAURI_WORKER") == "1":
    from tara.broker_client import configure_requester

    configure_requester(_request_rust_broker)


def _run_api_request(request_id: str, payload: dict, cancelled: threading.Event) -> None:
    started = time.monotonic()
    method = payload.get("method")
    method = method if method in {"GET", "POST", "DELETE"} else "UNKNOWN"
    candidate_route = str(payload.get("path", "unknown")).split("?", 1)[0]
    route = candidate_route if candidate_route in {"/api/health", "/api/conversations"} else "/api/<other>"
    try:
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "progress", "sequence": 1, "stage": "dispatch", "message": "Handling a local request"})
        if cancelled.is_set():
            send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "cancelled", "message": "The request was cancelled before it started.", "retryable": False})
            return
        result = _dispatch_api(payload)
        if method == "GET" and route in {"/api/health", "/api/conversations"}:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            detail = ""
            if route == "/api/conversations":
                try:
                    conversations = json.loads(result.get("body", "{}")).get("conversations", [])
                    detail = f" rows={len(conversations)}"
                except (AttributeError, TypeError, json.JSONDecodeError):
                    detail = " rows=invalid-response"
            status = result.get("status", 0)
            print(f"Tara worker API: method=GET route={route} status={status} elapsed_ms={elapsed_ms}{detail}", file=sys.stderr, flush=True)
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "result", "payload": result})
    except OverflowError as exc:
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "resource_limit", "message": str(exc), "retryable": False})
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError) as exc:
        print(f"Tara worker API rejected: method={method} route={route} error={type(exc).__name__}", file=sys.stderr, flush=True)
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "invalid_request", "message": "The worker request is invalid.", "retryable": False})
    except Exception as exc:
        print(f"Tara worker API failed: method={method} route={route} error={type(exc).__name__}", file=sys.stderr, flush=True)
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "internal", "message": "Tara could not complete that local request.", "retryable": False})
    finally:
        with _active_lock:
            _active_requests.pop(request_id, None)


def main() -> int:
    _cleanup_old_staging()
    send({"version": PROTOCOL_VERSION, "type": "hello", "worker": "tara-python", "worker_version": WORKER_VERSION, "operations": OPERATIONS})
    while True:
        raw = sys.stdin.buffer.readline(MAX_FRAME_BYTES + 2)
        if not raw:
            _shutdown()
            return 0
        if len(raw) > MAX_FRAME_BYTES or not raw.endswith(b"\n"):
            send({"version": PROTOCOL_VERSION, "request_id": "", "type": "error", "code": "resource_limit", "message": "The request frame is too large.", "retryable": False})
            return 2
        request_id = ""
        try:
            request = json.loads(raw)
            if not isinstance(request, dict) or request.get("version") != PROTOCOL_VERSION:
                raise ValueError("unsupported protocol version")
            request_id = request.get("request_id", "")
            if not isinstance(request_id, str) or not request_id:
                raise ValueError("request ID is required")
            if request.get("type") == "broker_result":
                payload = request.get("payload")
                if isinstance(payload, dict):
                    with _broker_condition:
                        _broker_responses[request_id] = payload
                        _broker_condition.notify_all()
                continue
            operation = request.get("operation")
            if operation == "worker.shutdown":
                _shutdown()
                send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "result", "payload": {"status": "stopped"}})
                return 0
            if request.get("type") == "cancel":
                with _active_lock:
                    active = _active_requests.get(request_id)
                    should_ack = active is not None and not active.is_set()
                    if should_ack:
                        active.set()
                if should_ack:
                    send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "progress", "sequence": 2, "stage": "cancel_requested", "message": "Cancellation is pending until the local action reaches a safe point"})
                continue
            if operation == "worker.ping":
                send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "result", "payload": {"status": "ready", "worker_version": WORKER_VERSION}})
            elif operation == "runtime.start":
                send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "result", "payload": _start_runtime()})
            elif operation == "model.discovery.store":
                report = request.get("payload", {}).get("report")
                if not isinstance(report, dict):
                    send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "invalid_request", "message": "Invalid model catalog response.", "retryable": False})
                    continue
                _get_handler()
                payload = _service.store_model_discovery_report(report)
                send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "result", "payload": payload})
            elif operation == "model.gguf.plan":
                _get_handler()
                payload = _service.model_gguf_install_plan(request.get("payload", {}))
                send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "result", "payload": payload})
            elif operation == "model.gguf.register":
                _get_handler()
                payload = _service.register_llama_gguf_model(request.get("payload", {}))
                payload["runtime"] = _restart_runtime_for_selected_model()
                send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "result", "payload": payload})
            elif operation == "model.gguf.remove_plan":
                _get_handler()
                payload = _service.llama_gguf_removal_plan(request.get("payload", {}))
                send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "result", "payload": payload})
            elif operation == "model.gguf.unregister":
                _get_handler()
                payload = _service.unregister_llama_gguf_model(request.get("payload", {}))
                send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "result", "payload": payload})
            elif operation == "legacy.api_request":
                payload = request.get("payload")
                if not isinstance(payload, dict):
                    raise ValueError("Invalid local API request.")
                with _active_lock:
                    if request_id in _active_requests or len(_active_requests) >= 8:
                        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "resource_limit", "message": "Too many local requests are active.", "retryable": True})
                        continue
                    cancelled = threading.Event()
                    _active_requests[request_id] = cancelled
                threading.Thread(target=_run_api_request, args=(request_id, payload, cancelled), daemon=True).start()
            else:
                send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "unsupported", "message": "The worker operation is not supported.", "retryable": False})
                continue
        except OverflowError as exc:
            send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "resource_limit", "message": str(exc), "retryable": False})
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError):
            send({"version": PROTOCOL_VERSION, "request_id": request_id or str(uuid.uuid4()), "type": "error", "code": "invalid_request", "message": "The worker request is invalid.", "retryable": False})
        except Exception:
            send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "internal", "message": "Tara could not complete that local request.", "retryable": False})


if __name__ == "__main__":
    raise SystemExit(main())
