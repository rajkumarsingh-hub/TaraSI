"""Ordered scheduler for local, accelerator-backed generation pipelines."""
from __future__ import annotations

import threading
import time
from collections import deque


class PipelineScheduler:
    """Run one local generation pipeline at a time, across video and image jobs."""

    def __init__(self):
        self._lock = threading.RLock()
        self._queue = deque()
        self._active = None

    def submit(self, job_id, kind, name, run):
        with self._lock:
            self._queue.append({"job_id": job_id, "kind": kind, "name": name,
                                "submitted_at": time.time(), "run": run})
            self._pump_locked()

    def snapshot(self):
        with self._lock:
            entries = []
            if self._active:
                entries.append({key: self._active[key] for key in ("job_id", "kind", "name", "status", "started_at")})
            entries.extend({key: item[key] for key in ("job_id", "kind", "name", "submitted_at")}
                           | {"status": "queued"} for item in self._queue)
            return {"pipelines": entries}

    def cancel(self, job_id):
        with self._lock:
            for item in tuple(self._queue):
                if item["job_id"] == job_id:
                    self._queue.remove(item)
                    return True
        return False

    def _pump_locked(self):
        if self._active or not self._queue:
            return
        item = self._queue.popleft()
        active = {key: item[key] for key in ("job_id", "kind", "name")}
        active.update(status="running", started_at=time.time())
        self._active = active

        def run():
            from tara.video_slot import try_acquire_video_slot
            slot = None
            try:
                while slot is None:
                    slot = try_acquire_video_slot()
                    if slot is None:
                        time.sleep(0.25)
                item["run"](slot)
            finally:
                if slot is not None:
                    slot.close()
                with self._lock:
                    self._active = None
                    self._pump_locked()

        threading.Thread(target=run, daemon=True, name=f"tara-pipeline-{item['job_id'][:8]}").start()


_default_scheduler = None


def queue_for(service):
    global _default_scheduler
    if service is None:
        if _default_scheduler is None:
            _default_scheduler = PipelineScheduler()
        return _default_scheduler
    scheduler = getattr(service, "pipeline_scheduler", None)
    if scheduler is None:
        scheduler = PipelineScheduler()
        service.pipeline_scheduler = scheduler
    return scheduler
