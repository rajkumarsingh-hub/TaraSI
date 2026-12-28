"""Fail-closed broker/host-job behaviour and diagnostics redaction.

These modules are stdlib-only (diagnostics also imports tara.config, which
is stdlib-only), so the tests run on any platform without a Mac, a model,
or the Rust broker. They pin the safety property that, with no broker
requester configured, authorization/storage/job operations refuse rather
than silently succeeding.
"""

import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tara import broker_client, diagnostics, host_jobs


class BrokerClientFailClosedTests(unittest.TestCase):
    def setUp(self):
        self._saved_requester = broker_client._requester
        broker_client.configure_requester(None)

    def tearDown(self):
        broker_client.configure_requester(self._saved_requester)

    def test_authorization_refused_without_requester(self):
        result = broker_client.request_authorization("job.create", {"kind": "x"})
        self.assertIs(result["ok"], False)

    def test_storage_refused_without_requester(self):
        result = broker_client.request_storage_operation("media", "get", {})
        self.assertIs(result["ok"], False)

    def test_unsupported_storage_domain_refused_without_calling_requester(self):
        calls = []
        broker_client.configure_requester(lambda op, payload: calls.append(op) or {"ok": True})
        result = broker_client.request_storage_operation("secrets", "get", {})
        self.assertIs(result["ok"], False)
        self.assertEqual(calls, [])

    def test_parallel_asset_rejects_blank_reference_fields(self):
        for args in [
            ("", "task", "asset", "sha256:x", "lease", "token"),
            ("run", "task", "asset", "sha256:x", "lease", "  "),
            ("run", "task", "asset", None, "lease", "token"),
        ]:
            with self.subTest(args=args):
                self.assertIs(broker_client.request_parallel_task_asset(*args)["ok"], False)

    def test_parallel_asset_refused_without_requester(self):
        result = broker_client.request_parallel_task_asset(
            "run", "task", "asset", "sha256:x", "lease", "token")
        self.assertIs(result["ok"], False)

    def test_unsupported_lease_action_refused(self):
        self.assertIs(broker_client.parallel_lease_action("delete", "lease", "token")["ok"], False)

    def test_open_parallel_task_media_unavailable_without_requester(self):
        with self.assertRaises(ValueError):
            broker_client.open_parallel_task_media(
                "run", "task", "asset", "sha256:x", "lease", "token")

    def test_open_parallel_task_media_verifies_content_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "asset.bin"
            path.write_bytes(b"hello")
            broker_client.configure_requester(
                lambda op, payload: {"ok": True, "file_path": str(path)})
            good = "sha256:" + hashlib.sha256(b"hello").hexdigest()
            with broker_client.open_parallel_task_media(
                    "run", "task", "asset", good, "lease", "token") as stream:
                self.assertEqual(stream.read(), b"hello")
            with self.assertRaises(ValueError):
                broker_client.open_parallel_task_media(
                    "run", "task", "asset", "sha256:" + "0" * 64, "lease", "token")


class HostJobsFailClosedTests(unittest.TestCase):
    def setUp(self):
        self._saved_requester = broker_client._requester
        broker_client.configure_requester(None)

    def tearDown(self):
        broker_client.configure_requester(self._saved_requester)

    def test_non_worker_create_is_local_and_transition_cancel_are_noops(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TARA_TAURI_WORKER", None)
            job_id = host_jobs.create("chat")
            self.assertEqual(len(job_id), 32)
            int(job_id, 16)  # hex uuid
            self.assertIsNone(host_jobs.transition(job_id, "done"))
            self.assertIsNone(host_jobs.cancel(job_id))

    def test_worker_operations_raise_without_broker(self):
        with mock.patch.dict(os.environ, {"TARA_TAURI_WORKER": "1"}):
            with self.assertRaises(RuntimeError):
                host_jobs.create("chat")
            with self.assertRaises(RuntimeError):
                host_jobs.transition("job", "done")
            with self.assertRaises(RuntimeError):
                host_jobs.cancel("job")

    def test_model_jobs_raise_without_broker(self):
        with self.assertRaises(RuntimeError):
            host_jobs.model_jobs()


class DiagnosticsRedactionTests(unittest.TestCase):
    def test_redact_masks_common_secret_shapes(self):
        cases = [
            ("Authorization: Bearer abc123.def-456", "abc123"),
            ("api_key=sk-live-123456", "sk-live-123456"),
            ("password: hunter2", "hunter2"),
            ("https://user:s3cr3t@example.com/path", "s3cr3t"),
            ("data:image/png;base64,iVBORw0KGgo=", "iVBORw0KGgo"),
        ]
        for text, secret in cases:
            with self.subTest(text=text):
                redacted = diagnostics._redact(text)
                self.assertNotIn(secret, redacted)
                self.assertIn("redacted", redacted)

    def test_log_event_and_exception_write_redacted_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(diagnostics, "DATA_DIR", Path(tmp)):
                diagnostics.log_event("test", "op", "event", note="token=abc123secret")
                diagnostics.log_exception(
                    "test", "op", ValueError("failed with api_key=xyz789secret"))
            lines = (Path(tmp) / "diagnostics.jsonl").read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 2)
            for line in lines:
                row = json.loads(line)
                self.assertEqual(row["component"], "test")
                self.assertNotIn("abc123secret", line)
                self.assertNotIn("xyz789secret", line)
            self.assertIn("[redacted]", lines[0])
            self.assertIn("[redacted]", lines[1])


if __name__ == "__main__":
    unittest.main()
