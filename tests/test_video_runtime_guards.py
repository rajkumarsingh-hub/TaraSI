import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest import mock

from tara.video_job_store import VideoJobStore
from tara.video_review import VideoReviewError, _scheduled_reviews
from tara.video_slot import try_acquire_video_slot


class VideoRuntimeGuardTests(unittest.TestCase):
    def test_slot_excludes_other_holders_and_releases(self):
        with tempfile.TemporaryDirectory() as root, mock.patch("tara.video_slot.DATA_DIR", Path(root)):
            first = try_acquire_video_slot()
            self.assertIsNotNone(first)
            try:
                self.assertIsNone(try_acquire_video_slot())
            finally:
                first.close()
            second = try_acquire_video_slot()
            self.assertIsNotNone(second)
            second.close()

    def test_job_store_recovers_interrupted_jobs_and_keeps_terminal_state(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.dict(os.environ, {"TARA_TAURI_WORKER": "0"}):
            path = Path(root) / "jobs.db"
            store = VideoJobStore(path)
            job = {"job_id": "a", "project_id": "p", "status": "running"}
            store.save(job)
            self.assertEqual(store.get("a")["status"], "running")
            store.save({"job_id": "b", "project_id": "p", "status": "complete"})
            recovered = VideoJobStore(path)
            self.assertEqual(recovered.get("a")["status"], "failed")
            self.assertEqual(recovered.get("b")["status"], "complete")
            self.assertIsNone(recovered.get("missing"))

    def test_broker_store_fails_closed(self):
        with mock.patch.dict(os.environ, {"TARA_TAURI_WORKER": "1"}), mock.patch(
            "tara.broker_client.request_storage_operation", return_value={"ok": False}
        ):
            with self.assertRaisesRegex(RuntimeError, "unavailable"):
                VideoJobStore(Path("unused"))

    def test_review_scheduler_qualifies_without_rescoring(self):
        calls, modes = [], []
        def request(batch):
            calls.append(batch)
            time.sleep(0.025)
            return batch
        with mock.patch("tara.video_review._review_parallel_headroom", return_value=True):
            results = list(_scheduled_reviews(list(range(9)), request, parallel=True,
                                              on_schedule=lambda mode, data: modes.append(mode)))
        self.assertEqual(results, list(range(9)))
        self.assertEqual(sorted(calls), list(range(9)))
        self.assertIn("review_probe", modes)
        self.assertIn("review_parallel", modes)

    def test_review_scheduler_requires_headroom_and_stops_on_cancel(self):
        modes = []
        with mock.patch("tara.video_review._review_parallel_headroom", return_value=False):
            self.assertEqual(list(_scheduled_reviews(list(range(9)), lambda x: x, parallel=True,
                on_schedule=lambda mode, data: modes.append(mode))), list(range(9)))
        self.assertNotIn("review_probe", modes)
        def cancel():
            raise RuntimeError("cancelled")
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            list(_scheduled_reviews([1], lambda _: self.fail("review started"), check_cancel=cancel))

    def test_parallel_review_failure_never_rescores_successful_batch(self):
        calls = []
        def request(batch):
            calls.append(batch)
            if batch == 3:
                raise VideoReviewError("unavailable")
            return batch
        with mock.patch("tara.video_review._review_parallel_headroom", return_value=True):
            with self.assertRaisesRegex(VideoReviewError, "will not be scored again"):
                list(_scheduled_reviews(list(range(8)), request, parallel=True))
        self.assertEqual(sorted(calls), [0, 1, 2, 3, 4])
