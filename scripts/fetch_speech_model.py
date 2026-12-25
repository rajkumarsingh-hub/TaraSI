"""Install the pinned local English speech verifier used by Tara."""
from pathlib import Path
import os

MODEL = "Systran/faster-whisper-small.en"
REVISION = "d1d751a5f8271d482d14ca55d9e2deeebbae577f"
FILES = {"model.bin": 483545366, "config.json": 2657, "tokenizer.json": 2128466, "vocabulary.txt": 422309}


def main():
    root = Path(os.environ.get("TARA_DATA_DIR", Path.home() / ".tara")) / "models" / "whisper-small-en"
    if not all((root / name).is_file() and (root / name).stat().st_size == size for name, size in FILES.items()):
        from huggingface_hub import snapshot_download
        snapshot_download(MODEL, revision=REVISION, local_dir=str(root),
                          allow_patterns=list(FILES))
    if not all((root / name).is_file() and (root / name).stat().st_size == size for name, size in FILES.items()):
        raise RuntimeError("The speech review model is incomplete.")


if __name__ == "__main__":
    main()
