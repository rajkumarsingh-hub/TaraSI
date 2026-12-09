#!/usr/bin/env python3
"""Stage the verified llama.cpp runtime beside a portable Windows Tara build."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil


def stage_runtime(repo: Path, release_dir: Path) -> Path:
    source = repo / "src-tauri" / "resources" / "llama"
    server = source / "llama-server.exe"
    if not server.is_file():
        raise RuntimeError(f"The verified Windows llama.cpp server is missing: {server}")

    destination = release_dir / "llama"
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source, destination)
    staged_server = destination / server.name
    if not staged_server.is_file() or staged_server.stat().st_size != server.stat().st_size:
        raise RuntimeError("The Windows llama.cpp server was not staged beside Tara's executable.")
    return staged_server


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--release-dir", type=Path, required=True)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    server = stage_runtime(repo, args.release_dir.resolve())
    print(f"Staged verified llama.cpp runtime at {server}")


if __name__ == "__main__":
    main()
