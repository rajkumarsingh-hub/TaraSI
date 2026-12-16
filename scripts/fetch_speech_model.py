"""Install the pinned English speech review model for offline use by Tara."""
from pathlib import Path
import os

REVISION = "3d3d5dee26484f91867d81cb899cfcf72b96be6c"
FILES = {"model.bin": 145216508, "config.json": 2227, "tokenizer.json": 2128466, "vocabulary.txt": 422309}


def main():
    root = Path(os.environ.get("TARA_DATA_DIR", Path.home() / ".tara")) / "models" / "whisper-base-en"
    if not all((root / name).is_file() and (root / name).stat().st_size == size for name, size in FILES.items()):
        from huggingface_hub import snapshot_download
        snapshot_download("Systran/faster-whisper-base.en", revision=REVISION, local_dir=str(root),
                          allow_patterns=list(FILES))
    if not all((root / name).is_file() and (root / name).stat().st_size == size for name, size in FILES.items()):
        raise RuntimeError("The speech review model is incomplete.")


if __name__ == "__main__":
    main()
