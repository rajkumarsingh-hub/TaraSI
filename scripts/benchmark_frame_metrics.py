"""Measure adjacent thumbnail differences without changing review decisions.

Usage: python scripts/benchmark_frame_metrics.py /path/to/video.mp4
Run from the repository root.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tara.frame_metrics import compare_luma


def benchmark(path: Path) -> dict:
    size = 32 * 32
    started = time.monotonic()
    previous = None
    pairs = 0
    total = 0.0
    minimum = 1.0
    lowest_pair = None
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(
            ["ffmpeg", "-v", "error", "-i", str(path), "-vf", "scale=32:32,format=gray",
             "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
            stdout=subprocess.PIPE, stderr=errors,
        )
        try:
            assert process.stdout is not None
            with process.stdout:
                while frame := process.stdout.read(size):
                    if len(frame) != size:
                        raise RuntimeError("Incomplete decoded frame.")
                    if previous is not None:
                        score = compare_luma(previous, frame)["ssim"]
                        if score < minimum:
                            minimum, lowest_pair = score, pairs
                        total += score
                        pairs += 1
                    previous = frame
            code = process.wait()
            if code:
                errors.seek(0)
                raise RuntimeError(errors.read(1000).decode(errors="replace"))
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    return {"pairs": pairs, "mean_global_ssim": round(total / pairs, 5) if pairs else None,
            "minimum_global_ssim": round(minimum, 5) if pairs else None,
            "lowest_pair_start_frame": lowest_pair, "elapsed_seconds": round(time.monotonic() - started, 3)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("video", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(benchmark(args.video), indent=2))
    except (OSError, RuntimeError) as error:
        parser.exit(1, f"{error}\n")
