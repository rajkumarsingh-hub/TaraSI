"""Private JSONL worker entry point launched by the Tauri host."""

from __future__ import annotations

import multiprocessing
import re
import sys

# Dispatch frozen multiprocessing helpers before initializing the Tara worker.
if __name__ == "__main__":
    # Some embedded Python builds report different interpreter flags than those
    # passed to the resource tracker, so PyInstaller's flag check can miss it.
    if "-c" in sys.argv:
        command_index = sys.argv.index("-c") + 1
        command = sys.argv[command_index] if command_index < len(sys.argv) else ""
        tracker = re.fullmatch(r"from multiprocessing\.resource_tracker import main;main\((\d+)\)", command)
        if tracker:
            from multiprocessing.resource_tracker import main as tracker_main
            tracker_main(int(tracker.group(1)))
            raise SystemExit(0)
    multiprocessing.freeze_support()

from tara.diagnostics import log_event, log_exception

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
MAX_ACTIVE_LOCAL_REQUESTS = 16
MAX_PENDING_API_REQUESTS = 128
WORKER_VERSION = "0.1.0"
OPERATIONS = ["worker.ping", "conversation.list", "conversation.history", "legacy.api_request", "runtime.start", "model.discovery.store", "model.gguf.plan", "model.gguf.register", "model.gguf.remove_plan", "model.gguf.unregister", "video.discard_workspaces", "parallel.prepare", "parallel.render", "parallel.review", "parallel.export", "parallel.qualify", "parallel.profile"]
_service: Any = None
_handler_type: Any = None
_settings: Any = None
_runtime: Any = None
_runtime_thread: threading.Thread | None = None
_handler_lock = threading.Lock()
_send_lock = threading.Lock()
_active_lock = threading.Lock()
_active_requests: dict[str, threading.Event] = {}
_api_slots = threading.BoundedSemaphore(MAX_ACTIVE_LOCAL_REQUESTS)
_pending_api_requests: set[str] = set()
_parallel_threads: dict[str, threading.Thread] = {}
_broker_condition = threading.Condition()
_broker_responses: dict[str, dict] = {}
_broker_pending: set[str] = set()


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

    def settimeout(self, _timeout: float | None) -> None:
        # BaseHTTPRequestHandler's socketserver setup applies the handler's
        # timeout to real sockets. This in-memory transport has no socket I/O.
        pass

    def close(self) -> None:
        pass

    def shutdown(self, *_args: Any) -> None:
        pass


def _get_settings():
    global _settings
    if _settings is None:
        from tara.config import DATA_DIR, load

        _settings = load()
    return _settings


def _get_handler():
    global _service, _handler_type
    with _handler_lock:
        if _handler_type is None:
            from tara.config import DATA_DIR
            from tara.media_library import MediaLibrary
            from tara.webapp import ChatService, make_handler

            if _service is None:
                _service = ChatService(_get_settings())
            media = MediaLibrary(DATA_DIR / "media-library")
            _handler_type = make_handler(_service, media, private_transport=True)
            _service.import_recovered_video_exports(media)
    return _handler_type


def _get_service():
    global _service
    with _handler_lock:
        if _service is None:
            from tara.webapp import ChatService

            _service = ChatService(_get_settings())
        return _service


def _list_conversations() -> dict[str, Any]:
    # This typed IPC slice avoids initializing or routing through the
    # compatibility HTTP handler while preserving profile-aware user selection.
    return {"conversations": _get_service().conversations()}


def _conversation_history(conversation_id: str) -> dict[str, Any]:
    return {"messages": _get_service().history(conversation_id)}


class _RuntimeStatus:
    def emit(self, _status: str) -> None:
        return


def _start_runtime() -> dict:
    global _runtime, _runtime_thread
    if _runtime_thread is not None and _runtime_thread.is_alive():
        return {"status": "starting"}
    from tara.runtime import runtime_for

    _runtime = runtime_for(_get_settings())

    def start() -> None:
        try:
            _runtime.start(_RuntimeStatus())
        except Exception as exc:
            log_exception("tara-worker", "_start_runtime.start:except:130")
            print(f"Tara runtime startup failed: {type(exc).__name__}", file=sys.stderr, flush=True)
            return

    _runtime_thread = threading.Thread(target=start, name="tara-runtime-startup", daemon=True)
    _runtime_thread.start()
    return {"status": "starting"}


def _shutdown() -> None:
    with _active_lock:
        for cancelled in _active_requests.values():
            cancelled.set()
        parallel_threads = list(_parallel_threads.values())
    deadline = time.monotonic() + 6
    for thread in parallel_threads:
        thread.join(max(0, deadline - time.monotonic()))
    if _service is not None:
        try:
            _service.stop()
        except Exception:
            log_exception("tara-worker", "_shutdown:except:184")
            pass
    if _runtime is not None:
        try:
            _runtime.stop()
        except Exception:
            log_exception("tara-worker", "_shutdown:except:189")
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
        # The response body is itself a JSON string in the protocol frame.
        # Account for escaping before deciding to send it inline.
        if len(body_bytes) <= 700_000 and len(json.dumps(response_text, ensure_ascii=False).encode("utf-8")) <= 800_000:
            body_handle = None
        else:
            response_text = ""
            body_handle = _stage_response(body_bytes)
    except UnicodeDecodeError:
        log_exception("tara-worker", "_dispatch_api:except:254")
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
        log_exception("tara-worker", "_stage_response:except:267")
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
            log_exception("tara-worker", "_cleanup_old_staging:except:290")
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
    with _broker_condition:
        _broker_pending.add(request_id)
    try:
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "broker_request",
              "operation": operation, "payload": payload})
        deadline = time.monotonic() + (8 if operation in {"storage.parallel.heartbeat", "storage.parallel.progress"} else 305)
        with _broker_condition:
            while request_id not in _broker_responses:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return {"ok": False, "message": "The broker request expired."}
                _broker_condition.wait(remaining)
            result = _broker_responses.pop(request_id)
    finally:
        with _broker_condition:
            _broker_pending.discard(request_id)
            _broker_responses.pop(request_id, None)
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
    log_event("tara-worker", "api_request", "started", request_id=request_id, method=method, route=route)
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
                    log_exception("tara-worker", "_run_api_request:except:350")
                    detail = " rows=invalid-response"
            status = result.get("status", 0)
            print(f"Tara worker API: method=GET route={route} status={status} elapsed_ms={elapsed_ms}{detail}", file=sys.stderr, flush=True)
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "result", "payload": result})
    except OverflowError as exc:
        log_exception("tara-worker", "_run_api_request:except:355")
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "resource_limit", "message": str(exc), "retryable": False})
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError) as exc:
        log_exception("tara-worker", "_run_api_request:except:357")
        print(f"Tara worker API rejected: method={method} route={route} error={type(exc).__name__}", file=sys.stderr, flush=True)
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "invalid_request", "message": "The worker request is invalid.", "retryable": False})
    except Exception as exc:
        log_exception("tara-worker", "_run_api_request:except:360")
        print(f"Tara worker API failed: method={method} route={route} error={type(exc).__name__}", file=sys.stderr, flush=True)
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "internal", "message": "Tara could not complete that local request.", "retryable": False})
    finally:
        log_event("tara-worker", "api_request", "finished", request_id=request_id,
                  method=method, route=route, elapsed_ms=int((time.monotonic() - started) * 1000))
        with _active_lock:
            _active_requests.pop(request_id, None)


def _run_queued_api_request(request_id: str, payload: dict, cancelled: threading.Event) -> None:
    """Wait for API capacity without blocking the protocol reader."""
    acquired = False
    try:
        while not cancelled.is_set():
            if _api_slots.acquire(timeout=0.2):
                acquired = True
                break
        if not acquired:
            send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error",
                  "code": "cancelled", "message": "The request was cancelled before it started.", "retryable": False})
            return
        _run_api_request(request_id, payload, cancelled)
    finally:
        if acquired:
            _api_slots.release()
        with _active_lock:
            _active_requests.pop(request_id, None)
            _pending_api_requests.discard(request_id)


def _run_parallel_task(request_id: str, operation: str, payload: dict, cancelled: threading.Event) -> None:
    log_event("tara-worker", operation, "started", request_id=request_id)
    try:
        from tara.parallel_video import execute_export, execute_render, execute_review, prepare_parallel
        settings = _get_settings()
        if operation == "video.discard_workspaces":
            from tara.video_workspace import discard_video_workspaces
            discard_video_workspaces(payload.get("project_id"))
            result = {"status": "discarded"}
        elif operation == "parallel.profile":
            from tara.scene_profiles import scene_profile
            result = scene_profile(settings, payload.get("project"), bool(payload.get("force_hardware_refresh")))
        elif operation == "parallel.prepare":
            project = payload.get("project")
            if not isinstance(project, dict):
                raise ValueError("A saved project is required.")
            result = prepare_parallel(project, settings, cancelled=cancelled.is_set)
        elif operation == "parallel.render":
            result = execute_render(payload, settings.data, cancelled)
        elif operation == "parallel.review":
            result = execute_review(payload, settings, cancelled)
        elif operation == "parallel.qualify":
            from tara.scene_qualification import qualify_scene_generation
            sequence = [0]
            def qualification_progress(update):
                sequence[0] += 1
                send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "progress",
                      "sequence": sequence[0], "stage": "scene_qualification", **update})
            result = qualify_scene_generation(payload["project"], settings, cancelled, qualification_progress, payload.get("benchmark"))
        else:
            result = execute_export(payload, cancelled)
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "result", "payload": result})
    except Exception as exc:
        log_exception("tara-worker", operation, exc, request_id=request_id)
        print(f"Tara {operation} failed: error={type(exc).__name__}", file=sys.stderr, flush=True)
        message = str(exc)[:500] if operation in {"parallel.prepare", "parallel.qualify"} and isinstance(exc, ValueError) else "The parallel task could not complete."
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error",
              "code": "parallel_task_failed", "message": message, "retryable": False})
    finally:
        log_event("tara-worker", operation, "finished", request_id=request_id)
        with _active_lock:
            _active_requests.pop(request_id, None)
            _parallel_threads.pop(request_id, None)


def _run_conversation_list(request_id: str, cancelled: threading.Event) -> None:
    try:
        if cancelled.is_set():
            send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "cancelled", "message": "The request was cancelled before it started.", "retryable": False})
            return
        result = _list_conversations()
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "result", "payload": result})
    except Exception as exc:
        log_exception("tara-worker", "_run_conversation_list:except:413")
        print(f"Tara conversation list worker failed: error={type(exc).__name__}", file=sys.stderr, flush=True)
        detail = " ".join(str(exc).split())[:180] or type(exc).__name__
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "operation": "conversation.list", "code": "internal", "message": f"Tara could not load saved conversations: {detail}", "retryable": True})
    finally:
        with _active_lock:
            _active_requests.pop(request_id, None)


def _start_conversation_list(request_id: str) -> threading.Thread | None:
    with _active_lock:
        if request_id in _active_requests or len(_active_requests) - len(_pending_api_requests) >= MAX_ACTIVE_LOCAL_REQUESTS:
            send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "resource_limit", "message": "Too many local requests are active.", "retryable": True})
            return None
        cancelled = threading.Event()
        _active_requests[request_id] = cancelled
    thread = threading.Thread(target=_run_conversation_list, args=(request_id, cancelled), daemon=True)
    thread.start()
    return thread


def _run_conversation_history(request_id: str, conversation_id: str, cancelled: threading.Event) -> None:
    try:
        if cancelled.is_set():
            send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "cancelled", "message": "The request was cancelled before it started.", "retryable": False})
            return
        result = _conversation_history(conversation_id)
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "result", "payload": result})
    except Exception as exc:
        log_exception("tara-worker", "_run_conversation_history:except:441")
        print(f"Tara conversation history worker failed: error={type(exc).__name__}", file=sys.stderr, flush=True)
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "internal", "message": "Tara could not load this conversation.", "retryable": True})
    finally:
        with _active_lock:
            _active_requests.pop(request_id, None)


def _start_conversation_history(request_id: str, conversation_id: str) -> threading.Thread | None:
    with _active_lock:
        if request_id in _active_requests or len(_active_requests) - len(_pending_api_requests) >= MAX_ACTIVE_LOCAL_REQUESTS:
            send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "resource_limit", "message": "Too many local requests are active.", "retryable": True})
            return None
        cancelled = threading.Event()
        _active_requests[request_id] = cancelled
    thread = threading.Thread(target=_run_conversation_history, args=(request_id, conversation_id, cancelled), daemon=True)
    thread.start()
    return thread


def _run_control_request(request_id: str, operation: str, request: dict) -> None:
    try:
        if operation == "runtime.start":
            payload = _start_runtime()
        elif operation == "model.discovery.store":
            report = request.get("payload", {}).get("report")
            if not isinstance(report, dict):
                raise ValueError("Invalid model catalog response.")
            _get_handler()
            payload = _service.store_model_discovery_report(report)
        else:
            _get_handler()
            data = request.get("payload", {})
            if operation == "model.gguf.plan":
                payload = _service.model_gguf_install_plan(data)
            elif operation == "model.gguf.register":
                payload = _service.register_llama_gguf_model(data)
            elif operation == "model.gguf.remove_plan":
                payload = _service.llama_gguf_removal_plan(data)
            else:
                payload = _service.unregister_llama_gguf_model(data)
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "result", "payload": payload})
    except Exception:
        log_exception("tara-worker", "control_request")
        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "internal",
              "message": "The local control request could not be completed.", "retryable": False})


def main() -> int:
    # Pillow's FreeType/HarfBuzz must load before PyAV's older HarfBuzz,
    # or caption rendering fails in the packaged worker (dyld binds by
    # install name; see tara.stick_cinematic.preload_caption_dylibs).
    try:
        from tara.stick_cinematic import preload_caption_dylibs

        preload_caption_dylibs()
    except Exception:
        pass
    if "--check-imports" in sys.argv:
        # Exercise the imports used by the desktop API in the packaged worker.
        # The protocol hello alone does not initialize the service.
        import tara.video
        import tara.story_planner
        import tara.storyboard
        import tara.webapp
        # Reproduce the packaged caption path in the order that broke it:
        # PyAV (via faster-whisper) loads its HarfBuzz first, then a
        # Devanagari caption font must still load and draw.
        try:
            import av  # noqa: F401
        except Exception:
            pass
        from PIL import Image

        from tara.stick_cinematic import _caption_pill

        probe = _caption_pill(Image.new("RGB", (576, 1024), (20, 20, 20)),
                              "दीपक जलाया", 0.5)
        if probe.size != (576, 1024):
            raise RuntimeError("Caption shaping cannot draw Devanagari text")
        print("tara-worker-imports-ready", flush=True)
        return 0
    def thread_exception(args):
        log_exception("tara-worker", "uncaught_thread", args.exc_value,
                      thread_name=args.thread.name if args.thread else "unknown")
        threading.__excepthook__(args)
    threading.excepthook = thread_exception
    sys.excepthook = lambda kind, exc, tb: log_exception("tara-worker", "uncaught_main", exc.with_traceback(tb))
    log_event("tara-worker", "worker", "started")
    if sys.platform == "darwin":
        # Finder and the Tauri host may start the worker with a minimal PATH,
        # which hides Homebrew-installed FFmpeg and FFprobe from readiness
        # checks and media operations.
        path_parts = os.environ.get("PATH", "").split(os.pathsep)
        for directory in reversed(("/opt/homebrew/bin", "/usr/local/bin", "/opt/local/bin")):
            if Path(directory).is_dir() and directory not in path_parts:
                path_parts.insert(0, directory)
        os.environ["PATH"] = os.pathsep.join(filter(None, path_parts))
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
                        if request_id in _broker_pending:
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
            elif operation in {"video.discard_workspaces", "parallel.prepare", "parallel.render", "parallel.review", "parallel.export", "parallel.qualify", "parallel.profile"}:
                payload = request.get("payload")
                if not isinstance(payload, dict):
                    raise ValueError("Invalid parallel render request.")
                with _active_lock:
                    if request_id in _active_requests or len(_active_requests) - len(_pending_api_requests) >= MAX_ACTIVE_LOCAL_REQUESTS:
                        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error",
                              "code": "resource_limit", "message": "Too many local requests are active.", "retryable": True})
                        continue
                    cancelled = threading.Event()
                    _active_requests[request_id] = cancelled
                    thread = threading.Thread(target=_run_parallel_task, args=(request_id, operation, payload, cancelled), daemon=True)
                    _parallel_threads[request_id] = thread
                thread.start()
            elif operation == "conversation.list":
                # ChatService reads use the Rust storage broker. Run this away
                # from the protocol reader so it can receive broker_result.
                _start_conversation_list(request_id)
            elif operation == "conversation.history":
                payload = request.get("payload")
                conversation_id = payload.get("conversation_id") if isinstance(payload, dict) else None
                if not isinstance(conversation_id, str) or len(conversation_id) > 128:
                    send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "invalid_request", "message": "Invalid conversation history request.", "retryable": False})
                    continue
                # History reads also access encrypted storage through Rust.
                _start_conversation_history(request_id, conversation_id)
            elif operation in {"runtime.start", "model.discovery.store", "model.gguf.plan", "model.gguf.register", "model.gguf.remove_plan", "model.gguf.unregister"}:
                threading.Thread(target=_run_control_request, args=(request_id, operation, request), daemon=True).start()
            elif operation == "legacy.api_request":
                payload = request.get("payload")
                if not isinstance(payload, dict):
                    raise ValueError("Invalid local API request.")
                with _active_lock:
                    if request_id in _active_requests or len(_pending_api_requests) >= MAX_PENDING_API_REQUESTS:
                        send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "resource_limit", "message": "The local request queue is full. Try again shortly.", "retryable": True})
                        continue
                    cancelled = threading.Event()
                    _active_requests[request_id] = cancelled
                    _pending_api_requests.add(request_id)
                threading.Thread(target=_run_queued_api_request, args=(request_id, payload, cancelled), daemon=True).start()
            else:
                send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "unsupported", "message": "The worker operation is not supported.", "retryable": False})
                continue
        except OverflowError as exc:
            log_exception("tara-worker", "main:except:580")
            send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "resource_limit", "message": str(exc), "retryable": False})
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError):
            log_exception("tara-worker", "main:except:582")
            send({"version": PROTOCOL_VERSION, "request_id": request_id or str(uuid.uuid4()), "type": "error", "code": "invalid_request", "message": "The worker request is invalid.", "retryable": False})
        except Exception:
            log_exception("tara-worker", "main:except:584")
            send({"version": PROTOCOL_VERSION, "request_id": request_id, "type": "error", "code": "internal", "message": "Tara could not complete that local request.", "retryable": False})


if __name__ == "__main__":
    raise SystemExit(main())
