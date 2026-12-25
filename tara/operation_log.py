"""Persistent, privacy-conscious activity log shared by Tara pipelines."""
from __future__ import annotations

import json
import re
import threading
import uuid
from pathlib import Path


class OperationLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.RLock()

    @staticmethod
    def _safe(value):
        if isinstance(value, dict):
            return {str(k): OperationLog._safe(v) for k, v in value.items()
                    if not any(word in str(k).casefold() for word in ("prompt", "token", "secret", "password", "credential", "path", "stdout", "stderr", "command"))}
        if isinstance(value, (list, tuple)):
            return [OperationLog._safe(v) for v in value[:100]]
        if isinstance(value, str):
            text = " ".join(value.split())
            text = re.sub(r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|password|secret|authorization)\b\s*[:=]\s*[^\s,;]+", r"\1=<redacted>", text)
            text = re.sub(r"/Users/[^/\s]+", "<local-user>", text)
            return text[:12000]
        if value is None or isinstance(value, (bool, int, float)):
            return value
        return str(value)[:300]

    def _read(self):
        rows = []
        try:
            for line in self.path.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                    if isinstance(row, dict) and row.get("id"): rows.append(row)
                except (ValueError, TypeError):
                    continue
        except OSError:
            pass
        return rows

    def record(self, activity, item_id, item_name, event, **fields):
        import datetime
        row = {"id": uuid.uuid4().hex, "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds"),
               "activity": str(activity), "item_id": str(item_id or ""), "item_name": str(item_name or activity)[:120],
               "event": str(event), **self._safe(fields)}
        # Repeated progress samples update one stable record per run and event type.
        coalesce = event in {"render_progress", "review_progress", "unit_progress", "progress"}
        with self.lock:
            rows = self._read()
            if coalesce:
                prior = next((i for i in range(len(rows)-1, -1, -1) if rows[i].get("item_id") == row["item_id"]
                              and rows[i].get("job_id") == row.get("job_id") and rows[i].get("event") == event), None)
                if prior is not None:
                    row["id"] = rows[prior]["id"]
                    rows[prior] = row
                else: rows.append(row)
            else: rows.append(row)
            self._write(rows[-10000:])
        return row

    def list(self):
        with self.lock:
            rows = self._read()
            return {"events": rows, "bytes": self.path.stat().st_size if self.path.exists() else 0}

    def delete(self, event_id=None, item_id=None, activity=None, all_events=False):
        with self.lock:
            rows = self._read()
            kept = [row for row in rows if not (all_events or (event_id and row.get("id") == event_id) or
                    (item_id and row.get("item_id") == item_id) or (activity and row.get("activity") == activity))]
            removed = len(rows) - len(kept)
            if removed: self._write(kept)
            return {"deleted": removed, "bytes": self.path.stat().st_size if self.path.exists() else 0}

    def _write(self, rows):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        temp.write_text("".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in rows), encoding="utf-8")
        temp.replace(self.path)
