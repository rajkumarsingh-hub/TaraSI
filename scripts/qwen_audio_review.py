"""Batch sound review in the isolated MLX Audio environment."""
import argparse
import json
import os
from pathlib import Path
import re

os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint", required=True)
    parser.add_argument("--jobs", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    import mlx.core as mx
    # Keep allocator caches bounded on Macs sharing memory with LTX and Tara.
    mx.set_cache_limit(512 * 1024**2)
    from mlx_audio.stt.utils import load_model
    model = load_model(args.checkpoint)
    results = []
    for job in json.loads(Path(args.jobs).read_text()):
        try:
            result = model.generate(audio=job["audio"], max_tokens=64, temperature=0.0,
                prompt="Listen to this scene audio. Are these requested sounds clearly audible: "
                + job["sound"] + "? Answer YES or NO first, then briefly describe what you actually hear. "
                "If uncertain, answer UNCERTAIN.")
            text = result.text.strip()
            verdict = re.match(r"^[\s*]*(YES|NO|UNCERTAIN)\b", text, re.I)
            if not verdict or verdict.group(1).upper() == "UNCERTAIN":
                raise ValueError("Unclear audio assessment")
            results.append({"index": job["index"], "present": verdict.group(1).upper() == "YES", "evidence": text[:500]})
        except Exception as exc:
            results.append({"index": job["index"], "unavailable": True, "evidence": str(exc)[:200]})
        finally:
            mx.clear_cache()
    Path(args.output).write_text(json.dumps(results))


if __name__ == "__main__":
    main()
