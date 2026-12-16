"""Process local MLX telemetry for Tara's LTX subprocesses."""

import json
import sys
import tempfile
import time
import uuid
from pathlib import Path


class MlxTelemetry:
    def __init__(self):
        self.directory = tempfile.TemporaryDirectory(prefix="tara-mlx-memory-")
        root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
        self.runner = root / "scripts" / "ltx_gpu_runner.py"

    def wrap(self, command):
        cli = Path(command[0])
        python = cli.parent / "python"
        if cli.name != "ltx-2-mlx" or not python.is_file() or not self.runner.is_file():
            return command, None
        path = Path(self.directory.name) / (uuid.uuid4().hex + ".json")
        return [str(python), str(self.runner), str(cli), str(path), *command[1:]], path

    @staticmethod
    def sample(paths, *, fresh=True):
        paths = list(paths)
        if not paths or any(path is None for path in paths):
            return None
        rows = []
        for path in paths:
            try:
                row = json.loads(path.read_text())
                if fresh and not 0 <= time.time() - float(row["timestamp"]) <= 8:
                    return None
                if any(type(row[key]) is not int or row[key] < 0 for key in
                       ("active_bytes", "cache_bytes", "peak_bytes", "recommended_bytes")):
                    return None
                if not row["recommended_bytes"]:
                    return None
                rows.append(row)
            except (OSError, ValueError, KeyError, TypeError):
                return None
        return {"active_bytes": sum(row["active_bytes"] for row in rows),
                "cache_bytes": sum(row["cache_bytes"] for row in rows),
                "peak_bytes": sum(row["peak_bytes"] for row in rows),
                "recommended_bytes": min(row["recommended_bytes"] for row in rows),
                "process_count": len(rows)}

    def close(self):
        self.directory.cleanup()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def gpu_has_headroom(sample, additional_peak=0):
    if not sample:
        return False
    used = sample["active_bytes"] + sample["cache_bytes"]
    return used + additional_peak <= sample["recommended_bytes"] * 0.85
