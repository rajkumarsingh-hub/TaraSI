"""Reuse a resident distilled pipeline only when the machine can hold it and decoding."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

from tara.ltx_speed import render_environment
from tara.video_review import _review_memory_snapshot

GiB = 1024 ** 3


def resident_budget(command, snapshot):
    if (not snapshot or not command or Path(command[0]).name != "ltx-2-mlx"
            or len(command) < 2 or command[1] not in ("generate", "a2v")
            or "--distilled" not in command or "--model" not in command):
        return False
    try:
        model = Path(command[command.index("--model") + 1])
        weights = (model / "transformer-distilled.safetensors").stat().st_size
    except (OSError, IndexError):
        return False
    total, available = snapshot
    # Decoder peaks can exceed the transformer size. Leave room for text encoding,
    # VAE decoding, activations and the operating system before retaining DiT.
    required = weights * 1.25 + 16 * GiB
    return required < available and required < total * 0.8


def stop_group(process):
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait()
    except ProcessLookupError:
        pass


class LTXSession:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.process = self.temp = self.log = None
        self.disabled = False
        self.key = None

    def close(self):
        stop_group(self.process)
        self.process = None
        if self.log:
            self.log.close()
            self.log = None
        if self.temp:
            self.temp.cleanup()
            self.temp = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def try_render(self, command, check_cancel):
        if self.disabled:
            return False
        if not self.process:
            root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
            runner = root / "scripts" / "ltx_resident_worker.py"
            python = Path(command[0]).parent / "python" if command else None
            if not runner.is_file() or not python or not python.is_file() or not resident_budget(command, _review_memory_snapshot()):
                self.disabled = True
                return False
            self.temp = tempfile.TemporaryDirectory(prefix="tara-ltx-session-")
            self.log = open(Path(self.temp.name) / "worker.log", "w")
            self.key = (command[0], command[1], command[command.index("--model") + 1])
            try:
                self.process = subprocess.Popen([str(python), str(runner)], stdin=subprocess.PIPE,
                    stdout=self.log, stderr=subprocess.STDOUT, text=True, start_new_session=True,
                    env=render_environment(command, self.data_dir))
            except OSError:
                self.close()
                self.disabled = True
                return False
        key = (command[0], command[1], command[command.index("--model") + 1]) if "--model" in command else None
        if key != self.key or "--distilled" not in command:
            self.close()
            self.disabled = True
            return False
        response = Path(self.temp.name) / f"response-{time.monotonic_ns()}.json"
        try:
            self.process.stdin.write(json.dumps({"args": command[1:], "response": str(response)}) + "\n")
            self.process.stdin.flush()
            last_memory = time.monotonic()
            while not response.exists():
                check_cancel()
                if self.process.poll() is not None:
                    raise RuntimeError("Resident LTX exited.")
                if time.monotonic() - last_memory >= 2:
                    snapshot = _review_memory_snapshot()
                    if not snapshot or snapshot[1] < max(2 * GiB, snapshot[0] // 12):
                        raise RuntimeError("Resident LTX memory pressure.")
                    last_memory = time.monotonic()
                time.sleep(0.25)
            if not json.loads(response.read_text()).get("ok"):
                raise RuntimeError("Resident LTX failed.")
            return True
        except (OSError, ValueError, RuntimeError):
            self.close()
            self.disabled = True
            check_cancel()
            if "--output" in command:
                Path(command[command.index("--output") + 1]).unlink(missing_ok=True)
            return False
        except BaseException:
            self.close()
            raise
