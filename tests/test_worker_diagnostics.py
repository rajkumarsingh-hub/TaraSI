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
