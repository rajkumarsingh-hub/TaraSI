"""Measure local LTX precision on a small, repeatable cooking shot."""
import argparse
import json
import os
import subprocess
import sys
import time
import statistics
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tara.ltx_speed import speed_key


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cli", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--approve-quality", action="store_true",
                        help="Confirm that the produced samples were visually reviewed.")
    parser.add_argument("--install-profile", type=Path,
                        help="Write an approved, faster profile to this file.")
    args = parser.parse_args()
    root = Path(args.output)
    root.mkdir(parents=True, exist_ok=True)
    if args.runs < 1:
        parser.error("--runs must be positive")
    results = {"default": [], "float16": []}
    for index in range(args.runs):
      for dtype in (("default", "float16") if index % 2 == 0 else ("float16", "default")):
        env = os.environ.copy()
        env.pop("LTX2_COMPUTE_DTYPE", None)
        if dtype != "default":
            env["LTX2_COMPUTE_DTYPE"] = dtype
        video = root / f"{dtype}-{index}.mp4"
        video.unlink(missing_ok=True)
        command = [args.cli, "generate", "--model", args.model, "--distilled", "--low-ram",
                   "--no-audio", "--height", "320", "--width", "320", "--frames", "17",
                   "--frame-rate", "24", "--seed", "4100", "--output", str(video),
                   "--prompt", "A chef in a modern Indian kitchen gently stirs golden sugar syrup "
                   "in a steel saucepan on a gas stove. Warm daylight, visible utensils, "
                   "realistic hand movement and clear liquid bubbles. No text."]
        started = time.monotonic()
        with (root / f"{dtype}-{index}.log").open("w") as log:
            subprocess.run(command, env=env, stdin=subprocess.DEVNULL, stdout=log,
                           stderr=subprocess.STDOUT, check=True)
        if not video.is_file() or not video.stat().st_size:
            raise RuntimeError("LTX did not create " + str(video))
        results[dtype].append(round(time.monotonic() - started, 3))
        print(dtype, results[dtype][-1], flush=True)
    medians = {key: statistics.median(values) for key, values in results.items()}
    gain = round(100 * (1 - medians["float16"] / medians["default"]), 2)
    key = speed_key(args.cli, args.model)
    approved = bool(key and args.runs >= 2 and args.approve_quality and gain >= 5)
    report = {"key": key, "seconds": results, "median_seconds": medians,
              "speed_gain_percent": gain, "dtype": "float16", "approved": approved,
              "note": "Requires at least two runs per dtype, a 5% gain and visual quality approval."}
    (root / "report.json").write_text(json.dumps(report, indent=2))
    if args.install_profile:
        if not approved:
            raise SystemExit("Profile not installed: speed or quality approval requirements were not met.")
        args.install_profile.parent.mkdir(parents=True, exist_ok=True)
        temp = args.install_profile.with_suffix(".tmp")
        temp.write_text(json.dumps(report, indent=2))
        temp.replace(args.install_profile)


if __name__ == "__main__":
    main()
