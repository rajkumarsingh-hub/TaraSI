"""Render independent scenes with measured admission and serial fallback."""
from pathlib import Path
import subprocess
import tempfile
import time

from tara.ltx_session import stop_group, GiB
from tara.ltx_speed import render_environment
from tara.mlx_telemetry import MlxTelemetry, gpu_has_headroom
from tara.video_review import _review_memory_snapshot


def render_independent(commands, data_dir, check_cancel, progress):
    """Return completed indices. A failed or unqualified render is retried by the caller."""
    if len(commands) < 3:
        return set()
    completed, active, pending = set(), {}, list(range(len(commands)))
    peak = 0
    with MlxTelemetry() as telemetry, tempfile.TemporaryDirectory(prefix="tara-parallel-") as tmp:
        def launch(index):
            check_cancel()
            command = commands[index]
            wrapped, sample = telemetry.wrap(command)
            log = open(Path(tmp) / f"{index}.log", "w")
            try:
                process = subprocess.Popen(wrapped, stdin=subprocess.DEVNULL, stdout=log,
                    stderr=subprocess.STDOUT, start_new_session=True,
                    env=render_environment(command, data_dir))
            finally:
                log.close()
            active[index] = (process, sample, time.monotonic())

        def output(index):
            command = commands[index]
            return Path(command[command.index("--output") + 1])

        try:
            launch(pending.pop(0))
            while active or pending:
                check_cancel()
                for index, (process, sample, _) in list(active.items()):
                    code = process.poll()
                    if code is None:
                        continue
                    del active[index]
                    if code == 0 and output(index).is_file() and output(index).stat().st_size:
                        completed.add(index)
                        measurement = telemetry.sample([sample], fresh=False)
                        if measurement:
                            peak = max(peak, measurement["peak_bytes"] + measurement["cache_bytes"])
                    else:
                        output(index).unlink(missing_ok=True)
                if not active and pending:
                    # The first completed scene calibrates memory use. Missing
                    # telemetry leaves the remainder to the serial renderer.
                    if not peak:
                        break
                    launch(pending.pop(0))
                if len(active) == 2:
                    gpu = telemetry.sample([entry[1] for entry in active.values()])
                    memory = _review_memory_snapshot()
                    if ((gpu and not gpu_has_headroom(gpu)) or
                        (not gpu and time.monotonic() - max(e[2] for e in active.values()) > 8) or
                        (memory and memory[1] < max(2 * GiB, memory[0] // 10))):
                        newest = next(reversed(active))
                        stop_group(active.pop(newest)[0])
                        output(newest).unlink(missing_ok=True)
                        # Never re-admit a scene that lost headroom in this run.
                        pending.clear()
                if len(active) == 1 and pending and peak:
                    process, sample, _ = next(iter(active.values()))
                    gpu = telemetry.sample([sample])
                    memory = _review_memory_snapshot()
                    if (memory and memory[1] >= peak * 1.35 + max(4 * GiB, memory[0] // 5)
                            and gpu_has_headroom(gpu, peak)):
                        launch(pending.pop(0))
                progress(len(completed), len(commands), len(active))
                if not active and not pending:
                    break
                time.sleep(0.25)
        except OSError:
            # A worker could not be launched. Keep completed clips; the caller
            # renders the rest through its normal serial path.
            pass
        finally:
            for process, _, _ in active.values():
                stop_group(process)
    return completed
