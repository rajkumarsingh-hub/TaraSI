"""Create a portrait PNG cutout using the local macOS foreground mask."""
from pathlib import Path
import subprocess
import sys
import tempfile


def make_cutout(source: Path, destination: Path) -> None:
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    binary = root / "tara_tools" / "tara-cutout"
    if not binary.is_file():
        binary = root / "src-tauri" / "binaries" / "tara-cutout"
    if not binary.is_file():
        raise ValueError("The local foreground extraction tool is unavailable.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="tara-cutout-", dir=destination.parent) as directory:
        staged = Path(directory) / "cutout.png"
        try:
            result = subprocess.run([str(binary), str(source), str(staged)], capture_output=True,
                                    text=True, timeout=120, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ValueError("Foreground extraction could not finish.") from exc
        if result.returncode or not staged.is_file():
            raise ValueError(result.stderr.strip()[-300:] or "No foreground subject was detected.")
        staged.replace(destination)
