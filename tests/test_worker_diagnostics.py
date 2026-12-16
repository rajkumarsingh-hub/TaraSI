import io
import json
import os
from pathlib import Path
import runpy
import threading
import time
import types
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch


WORKER_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "tara-worker.py"


class WorkerDiagnosticsTests(unittest.TestCase):
    def load_worker(self):
        with patch.dict(os.environ, {"TARA_TAURI_WORKER": ""}):
            return runpy.run_path(str(WORKER_SCRIPT))

    def test_typed_conversation_list_returns_chat_service_titles(self):
        worker = self.load_worker()
        namespace = worker["_list_conversations"].__globals__
        rows = [{"id": "saved-id", "title": "Saved title", "kind": "chat"}]
        service = types.SimpleNamespace(conversations=lambda: rows)
        with patch.dict(namespace, {
            "_get_service": lambda: service,
            "_get_handler": lambda: (_ for _ in ()).throw(AssertionError("HTTP handler must stay uninitialized")),
        }):
            self.assertEqual(worker["_list_conversations"](), {"conversations": rows})

    def test_typed_conversation_history_returns_profile_scoped_messages(self):
        worker = self.load_worker()
        namespace = worker["_conversation_history"].__globals__
        rows = [{"id": "episode-id", "user": "Hi", "assistant": "Hello"}]
        requested = []
        service = types.SimpleNamespace(history=lambda conversation_id: requested.append(conversation_id) or rows)
        with patch.dict(namespace, {
            "_get_service": lambda: service,
            "_get_handler": lambda: (_ for _ in ()).throw(AssertionError("HTTP handler must stay uninitialized")),
        }):
            self.assertEqual(worker["_conversation_history"]("0123456789abcdef"), {"messages": rows})
        self.assertEqual(requested, ["0123456789abcdef"])

    def test_conversation_history_runs_off_protocol_reader_for_storage_broker(self):
        worker = self.load_worker()
        namespace = worker["_start_conversation_history"].__globals__
        broker_request_sent = threading.Event()
        broker_result_received = threading.Event()
        frames = []

        def history(conversation_id):
            broker_request_sent.set()
            if not broker_result_received.wait(timeout=2):
                raise TimeoutError("protocol reader did not deliver broker result")
            return [{"id": "episode-id", "user": conversation_id, "assistant": "Hello"}]

        service = types.SimpleNamespace(history=history)
        history_namespace = worker["_conversation_history"].__globals__
        with patch.dict(history_namespace, {"_get_service": lambda: service}), \
             patch.dict(namespace, {
                 "_active_lock": threading.Lock(),
                 "_active_requests": {},
                 "send": frames.append,
             }):
            thread = worker["_start_conversation_history"]("request-id", "0123456789abcdef")
            self.assertIsNotNone(thread)
            self.assertTrue(broker_request_sent.wait(timeout=1))
            broker_result_received.set()
            thread.join(timeout=2)

        self.assertFalse(thread.is_alive())
        self.assertEqual(frames[-1]["type"], "result")
        self.assertEqual(frames[-1]["payload"]["messages"][0]["user"], "0123456789abcdef")

    def test_conversation_list_runs_off_protocol_reader_for_broker_round_trip(self):
        worker = self.load_worker()
        namespace = worker["_start_conversation_list"].__globals__
        broker_request_sent = threading.Event()
        broker_result_received = threading.Event()
        frames = []

        def conversations():
            # ChatService can synchronously wait for a Rust broker response.
            # The protocol reader must remain free to receive that response.
            broker_request_sent.set()
            if not broker_result_received.wait(timeout=2):
                raise TimeoutError("protocol reader did not deliver broker result")
            return [{"id": "saved-id", "title": "Saved title", "kind": "chat"}]

        service = types.SimpleNamespace(conversations=conversations)
        list_namespace = worker["_list_conversations"].__globals__
        with patch.dict(list_namespace, {"_get_service": lambda: service}), \
             patch.dict(namespace, {
                 "_active_lock": threading.Lock(),
                 "_active_requests": {},
                 "send": frames.append,
             }):
            thread = worker["_start_conversation_list"]("request-id")
            self.assertIsNotNone(thread)
            self.assertTrue(broker_request_sent.wait(timeout=1))

            # Simulate the main protocol loop receiving broker_result while
            # the ChatService call is blocked in its background thread.
            broker_result_received.set()
            thread.join(timeout=2)
            self.assertFalse(thread.is_alive())
            self.assertEqual(frames[-1]["type"], "result")
            self.assertEqual(frames[-1]["payload"]["conversations"][0]["title"], "Saved title")
            self.assertNotIn("request-id", namespace["_active_requests"])

    def test_health_and_conversation_logs_include_counts_without_titles(self):
        worker = self.load_worker()
        namespace = worker["_run_api_request"].__globals__
        frames = []
        namespace["send"] = frames.append
        namespace["_dispatch_api"] = lambda _payload: {
            "status": 200,
            "body": json.dumps({"conversations": [{"id": "id", "title": "private title"}]}),
        }
        stderr = io.StringIO()
        with patch.dict(namespace, {"_active_lock": threading.Lock(), "_active_requests": {}}):
            with redirect_stderr(stderr):
                worker["_run_api_request"](
                    "request-id",
                    {"method": "GET", "path": "/api/conversations?private=query"},
                    threading.Event(),
                )

        self.assertIn("route=/api/conversations", stderr.getvalue())
        self.assertIn("rows=1", stderr.getvalue())
        self.assertNotIn("private title", stderr.getvalue())
        self.assertNotIn("private=query", stderr.getvalue())
        self.assertEqual(frames[-1]["type"], "result")

    def test_invalid_api_logs_route_category_without_request_data(self):
        worker = self.load_worker()
        namespace = worker["_run_api_request"].__globals__
        frames = []
        namespace["send"] = frames.append

        def reject(_payload):
            raise ValueError("sensitive query text")

        namespace["_dispatch_api"] = reject
        stderr = io.StringIO()
        with patch.dict(namespace, {"_active_lock": threading.Lock(), "_active_requests": {}}):
            with redirect_stderr(stderr):
                worker["_run_api_request"](
                    "request-id",
                    {"method": "GET", "path": "/api/conversations?private=query"},
                    threading.Event(),
                )

        self.assertIn("route=/api/conversations", stderr.getvalue())
        self.assertIn("error=ValueError", stderr.getvalue())
        self.assertNotIn("sensitive query text", stderr.getvalue())
        self.assertNotIn("private=query", stderr.getvalue())
        self.assertEqual(frames[-1]["code"], "invalid_request")

    def test_registering_a_model_restarts_runtime_for_the_new_selection(self):
        worker = self.load_worker()
        namespace = worker["_restart_runtime_for_selected_model"].__globals__
        events = []

        class PreviousRuntime:
            def stop(self): events.append("old-stop")

        class ReplacementRuntime:
            def __init__(self, _settings): events.append("new-runtime")
            def start(self, _status): events.append("new-start")
            def stop(self): events.append("new-stop")

        runtime_module = types.ModuleType("tara.runtime")
        runtime_module.RuntimeManager = ReplacementRuntime
        with patch.dict("sys.modules", {"tara.runtime": runtime_module}), \
             patch.dict(namespace, {"_runtime": PreviousRuntime(), "_runtime_thread": None, "_get_settings": lambda: object()}):
            result = worker["_restart_runtime_for_selected_model"]()
            self.assertEqual(result["status"], "starting")
            thread = namespace["_runtime_thread"]
            deadline = time.monotonic() + 2
            while thread.ident is None and time.monotonic() < deadline:
                time.sleep(0.001)
            thread.join(timeout=2)

        self.assertEqual(events, ["old-stop", "new-runtime", "new-start"])


if __name__ == "__main__":
    unittest.main()
