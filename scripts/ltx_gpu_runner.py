"""Run the installed LTX CLI with optional process local MLX memory sampling."""

import json
import os
import runpy
import sys
import threading
import time


def main():
    cli, sample_path, *args = sys.argv[1:]
    stop = threading.Event()

    def sample():
        try:
            import mlx.core as mx
            limit = int(mx.device_info()["max_recommended_working_set_size"])
            if limit <= 0:
                return
            while not stop.is_set():
                row = {"pid": os.getpid(), "timestamp": time.time(),
                       "active_bytes": int(mx.get_active_memory()),
                       "cache_bytes": int(mx.get_cache_memory()),
                       "peak_bytes": int(mx.get_peak_memory()),
                       "recommended_bytes": limit}
                temporary = sample_path + ".tmp"
                with open(temporary, "w") as stream:
                    json.dump(row, stream)
                os.replace(temporary, sample_path)
                stop.wait(2)
        except (ImportError, AttributeError, KeyError, OSError, TypeError, ValueError, RuntimeError):
            # Unsupported MLX versions must not prevent rendering.
            return

    thread = threading.Thread(target=sample, daemon=True, name="tara-mlx-memory")
    thread.start()
    sys.argv = [cli, *args]
    try:
        runpy.run_path(cli, run_name="__main__")
    finally:
        stop.set()
        thread.join(timeout=3)


if __name__ == "__main__":
    main()
