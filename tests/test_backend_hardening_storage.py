"""Backend hardening: atomic state writes and legacy SQLite stores."""

import json
import os
import sqlite3
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tara.atomic_io import atomic_write_json, atomic_write_text
from tara.media_library import MediaLibrary
from tara.memory import Memory
from tara.video_job_store import VideoJobStore


class AtomicWriteTests(unittest.TestCase):
    def test_write_and_overwrite_json_leaves_no_temporary_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            atomic_write_json(path, {"count": 1}, ensure_ascii=False)
            atomic_write_json(path, {"count": 2, "label": "café"}, ensure_ascii=False)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")),
                             {"count": 2, "label": "café"})
            self.assertEqual([entry.name for entry in Path(tmp).iterdir()], ["state.json"])

    def test_existing_permission_bits_are_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text("{}", encoding="utf-8")
            path.chmod(0o640)
            atomic_write_text(path, '{"ok": true}')
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)

    def test_failed_replace_cleans_up_and_keeps_original(self):
        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "state.json"
            destination.mkdir()  # replacing a directory with a file must fail
            with self.assertRaises(OSError):
                atomic_write_text(destination, "{}")
            self.assertTrue(destination.is_dir())
            self.assertEqual([entry.name for entry in Path(tmp).iterdir()], ["state.json"])

    def test_unserializable_value_does_not_touch_existing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state.json"
            path.write_text('{"count": 1}', encoding="utf-8")
            with self.assertRaises(TypeError):
                atomic_write_json(path, {"bad": object()})
            self.assertEqual(path.read_text(encoding="utf-8"), '{"count": 1}')


class LegacyStoreTests(unittest.TestCase):
    def setUp(self):
        # Exercise the legacy SQLite paths even in a packaged-worker shell.
        env = mock.patch.dict(os.environ, {"TARA_TAURI_WORKER": "0"})
        env.start()
        self.addCleanup(env.stop)

    def test_memory_pragmas_and_migration_markers(self):
        with tempfile.TemporaryDirectory() as tmp:
            memory = Memory(Path(tmp) / "memory.sqlite")
            try:
                self.assertEqual(
                    memory._db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
                self.assertEqual(
                    memory._db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
                markers = {row[0] for row in memory._db.execute(
                    "SELECT migration_id FROM tara_storage_migrations")}
                self.assertIn("memory-title-key-v1", markers)
                self.assertIn("memory-fts-backfill-v1", markers)
            finally:
                memory.close()

    def test_memory_is_usable_from_many_threads(self):
        with tempfile.TemporaryDirectory() as tmp:
            memory = Memory(Path(tmp) / "memory.sqlite")
            errors = []

            def work(index):
                try:
                    for step in range(10):
                        memory.remember(f"fact {index}-{step}")
                        memory.add_episode(f"question {index}-{step}", [], "done")
                        memory.teachings()
                except Exception as exc:  # collected and asserted below
                    errors.append(exc)

            threads = [threading.Thread(target=work, args=(index,)) for index in range(8)]
            try:
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join(timeout=60)
                self.assertFalse(any(thread.is_alive() for thread in threads))
                self.assertEqual(errors, [])
                self.assertEqual(len(memory.teachings(limit=200)), 80)
            finally:
                memory.close()

    def test_memory_repairs_empty_title_key_and_missing_fts_row_on_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.sqlite"
            memory = Memory(path)
            memory.create_conversation("chat-1", "Holiday Plans")
            memory.add_episode("Plan the holiday", [], "done", conversation_id="chat-1")
            memory.remember("The passport is in the blue folder.")
            memory.close()

            raw = sqlite3.connect(path)
            raw.execute("UPDATE conversations SET title_key='' WHERE id='chat-1'")
            raw.execute("DELETE FROM memory_search WHERE kind='teaching'")
            raw.commit()
            raw.close()

            reopened = Memory(path)
            try:
                self.assertEqual(
                    reopened._db.execute(
                        "SELECT title_key FROM conversations WHERE id='chat-1'"
                    ).fetchone()[0],
                    "holiday plans",
                )
                if reopened._fts_available:
                    self.assertEqual(
                        reopened._db.execute(
                            "SELECT count(*) FROM memory_search WHERE kind='teaching'"
                        ).fetchone()[0],
                        1,
                    )
            finally:
                reopened.close()

    def test_media_library_pragmas(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = MediaLibrary(Path(tmp) / "media-library")
            try:
                self.assertEqual(
                    library.db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
                self.assertEqual(
                    library.db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            finally:
                library.close()

    def test_video_job_store_round_trip_and_pragmas(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "jobs.sqlite"
            store = VideoJobStore(path)
            store.save({"job_id": "job-1", "project_id": "project-1",
                        "kind": "generation", "status": "complete"})
            self.assertEqual(store.get("job-1")["status"], "complete")
            db = VideoJobStore._connect(path)
            try:
                self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
                self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
