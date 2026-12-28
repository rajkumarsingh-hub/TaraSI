"""Small durable index of local video jobs; media stays in the project library."""

from contextlib import closing
from datetime import datetime, timezone
import sqlite3
import os
import time
from pathlib import Path


class VideoJobStore:
    @staticmethod
    def _connect(path):
        db = sqlite3.connect(path, timeout=10)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def __init__(self, path: Path):
        self.path = path
        self.rust = os.environ.get("TARA_TAURI_WORKER") == "1"
        if self.rust:
            self._request("job_recover", {})
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect(path)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL, kind TEXT NOT NULL,
                status TEXT NOT NULL, updated_at TEXT NOT NULL)""")
            db.execute("""UPDATE jobs SET status='failed'
                WHERE status IN ('queued','running','cancelling','finalizing')""")
        path.chmod(0o600)

    @staticmethod
    def _request(operation, payload):
        from tara.broker_client import request_storage_operation
        result = request_storage_operation("video", operation, payload)
        if result.get("ok") is not True:
            raise RuntimeError("The video job history store is unavailable.")
        return result

    def save(self, job: dict):
        if self.rust:
            self._request("job_put", {
                "job_id": job["job_id"], "project_id": job["project_id"],
                "kind": job.get("kind", "generation"), "status": job["status"],
                "updated_at": time.time(),
            })
            return
        stamp = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        with closing(self._connect(self.path)) as db, db:
            db.execute("""INSERT INTO jobs VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at""",
                (job["job_id"], job["project_id"], job.get("kind", "generation"), job["status"], stamp))
            db.execute("""DELETE FROM jobs WHERE id IN (
                SELECT id FROM jobs WHERE status IN ('complete','failed','cancelled')
                ORDER BY updated_at DESC LIMIT -1 OFFSET 200)""")

    def get(self, job_id: str):
        if self.rust:
            return self._request("job_get", {"job_id": job_id}).get("job")
        with closing(self._connect(self.path)) as db:
            row = db.execute("SELECT id, project_id, kind, status FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return None
        return dict(zip(("job_id", "project_id", "kind", "status"), row))
