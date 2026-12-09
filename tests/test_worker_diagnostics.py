import io
import json
import os
from pathlib import Path
import runpy
import threading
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


if __name__ == "__main__":
    unittest.main()
