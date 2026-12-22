"""Isolated Stable Audio 3 download and sound generation entry point."""
import argparse
import json
import os
from pathlib import Path

REPO = "stabilityai/stable-audio-3-small-sfx"
REVISION = "05ca3857881c94a2b84026b1111c537d78f5f9f0"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("prepare", "generate"))
    parser.add_argument("root", type=Path)
    parser.add_argument("--jobs", type=Path)
    args = parser.parse_args()
    cache = args.root / "hub"
    os.environ["HF_HUB_CACHE"] = str(cache)
    if args.operation == "prepare":
        from huggingface_hub import snapshot_download
        snapshot = Path(snapshot_download(REPO, revision=REVISION, cache_dir=str(cache),
            allow_patterns=["model_config.json", "model.safetensors", "t5gemma-b-b-ul2/*"]))
        # The upstream loader resolves the default branch from the Hub cache.
        refs = snapshot.parent.parent / "refs"
        refs.mkdir(parents=True, exist_ok=True)
        (refs / "main").write_text(REVISION)
    else:
        os.environ["HF_HUB_OFFLINE"] = "1"
    from stable_audio_3 import StableAudioModel
    model = StableAudioModel.from_pretrained("small-sfx", device="cpu")
    if args.operation == "prepare":
        (args.root / ".ready").write_text(REVISION)
        return
    import soundfile as sf
    jobs = json.loads(args.jobs.read_text())
    for job in jobs:
        audio = model.generate(prompt=job["prompt"], duration=job["duration"], seed=job["seed"])
        data = audio[0].detach().float().cpu().numpy().T
        sf.write(job["path"], data, model.model.sample_rate, subtype="PCM_16")


if __name__ == "__main__":
    main()
