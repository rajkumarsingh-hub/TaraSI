"""Wait until the requested deployment time and a safe video checkpoint."""
import json
from pathlib import Path
import sqlite3
import sys
import time


def video_work_active():
    data = Path.home() / ".tara"
    for state_file in (data / "video-production").glob("*/state.json"):
        try:
            if json.loads(state_file.read_text()).get("status") in {"working", "cancelling"}:
                return True
        except (OSError, ValueError):
            return True
    database = data / "video-projects.sqlite"
    if database.is_file():
        try:
            with sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True, timeout=2) as db:
                return bool(db.execute("SELECT 1 FROM video_projects WHERE status='generating' LIMIT 1").fetchone())
        except sqlite3.Error:
            return True
    return False


deadline = float(sys.argv[1])
print("Waiting for scheduled deployment time and an idle video checkpoint.", flush=True)
while time.time() < deadline or video_work_active():
    time.sleep(min(15, max(1, deadline - time.time())) if time.time() < deadline else 15)
print("Scheduled deployment checkpoint reached.", flush=True)
