"""Run the local image renderer and report its actual progress when available."""
import os
import re
import select
import subprocess
import time


def run_image_renderer(command, cancel, progress, env=None):
    import pty
    master, slave = pty.openpty()
    process = None
    tail = []
    pending = ""
    deadline = time.monotonic() + 1800
    try:
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=slave, stderr=slave, env=env,
                                   start_new_session=True, bufsize=0)
        os.close(slave)
        slave = None
        while True:
            if (cancel and cancel.is_set()) or time.monotonic() > deadline:
                process.kill()
                process.wait()
                return subprocess.CompletedProcess(command, 1, "", "Image generation cancelled or timed out.")
            ready, _, _ = select.select([master], [], [], 0.25)
            if not ready:
                if process.poll() is not None:
                    break
                continue
            try:
                chunk = os.read(master, 8192)
            except OSError:
                break
            if not chunk:
                break
            pending += chunk.decode("utf-8", errors="replace")
            lines = re.split(r"[\r\n]", pending)
            pending = lines.pop()
            for raw in lines:
                line = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw).strip()
                if not line:
                    continue
                tail = (tail + [line])[-12:]
                step = re.search(r"\b(\d+)\s*/\s*(\d+)\s*\[", line)
                percent = re.search(r"(\d{1,3}(?:\.\d+)?)%\|", line)
                if step and int(step.group(2)) > 0:
                    progress("render", min(1, int(step.group(1)) / int(step.group(2))),
                             {"completed": int(step.group(1)), "total": int(step.group(2))})
                elif percent:
                    progress("render", min(1, float(percent.group(1)) / 100), None)
        return subprocess.CompletedProcess(command, process.wait(), "", "\n".join(tail + [pending]))
    finally:
        if process and process.poll() is None:
            process.kill()
            process.wait()
        os.close(master)
        if slave is not None:
            os.close(slave)
