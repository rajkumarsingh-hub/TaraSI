#!/usr/bin/env python3
"""Fetch the pinned llama.cpp CPU server archive for the current desktop bundle."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import zipfile
import tarfile
import urllib.request

VERSION = "b13098"
RELEASE = f"https://github.com/ggml-org/llama.cpp/releases/download/{VERSION}"
UPSTREAM_LICENSE_URL = f"https://raw.githubusercontent.com/ggml-org/llama.cpp/{VERSION}/LICENSE"
UPSTREAM_LICENSE_SHA256 = "94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d"
ASSETS = {
    ("Darwin", "arm64"): ("llama-b13098-bin-macos-arm64.tar.gz", "2a67bba7a36e5be7a5ce371c7b78e6825ea11fc65e5c6d660bc57e7b8e4a087c", "tar.gz"),
    ("Darwin", "x86_64"): ("llama-b13098-bin-macos-x64.tar.gz", "4c7a54face5d5a35f72b16c0b99ecd2acc711cd92da7057f0969540b98c9cb04", "tar.gz"),
    ("Windows", "AMD64"): ("llama-b13098-bin-win-cpu-x64.zip", "edb9bea2c1365f09508dbe6e1090e31c20ba4c3af64540494da4bef56b120283", "zip"),
    ("Windows", "ARM64"): ("llama-b13098-bin-win-cpu-arm64.zip", "8e8131c5b144923c0365bd4df0ce2eb5d4b7a274904196e2a6108f2940180b69", "zip"),
}


def fetch_runtime(repo: Path) -> Path:
    key = (platform.system(), platform.machine())
    if key not in ASSETS:
        raise RuntimeError(f"No bundled llama.cpp CPU runtime is defined for {key[0]} {key[1]}.")
    filename, expected, archive_type = ASSETS[key]
    resource_root = repo / "src-tauri" / "resources" / "llama"
    executable_name = "llama-server.exe" if key[0] == "Windows" else "llama-server"
    executable = resource_root / executable_name
    cache = repo / "src-tauri" / "target" / "llama-runtime"
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / filename
    stamp = resource_root / ".tara-runtime-sha256"
    if executable.is_file() and stamp.is_file() and stamp.read_text(encoding="ascii").strip() == expected:
        return executable
    if not archive.is_file() or hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        try:
            subprocess.run(
                ["curl", "--fail", "--location", "--retry", "2", "--user-agent", "Tara-llama-runtime-build",
                 "--output", str(archive), f"{RELEASE}/{filename}"],
                check=True, timeout=180,
            )
        except Exception:
            archive.unlink(missing_ok=True)
            raise
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != expected:
        archive.unlink(missing_ok=True)
        raise RuntimeError(f"The pinned llama.cpp runtime archive failed SHA-256 verification: {digest}")

    with tempfile.TemporaryDirectory(prefix="tara-llama-runtime-") as temporary:
        stage = Path(temporary)
        if archive_type == "zip":
            with zipfile.ZipFile(archive) as bundle:
                for item in bundle.infolist():
                    destination = (stage / item.filename).resolve()
                    if stage.resolve() not in destination.parents and destination != stage.resolve():
                        raise RuntimeError("The llama.cpp archive contains a path outside its staging directory.")
                bundle.extractall(stage)
        else:
            with tarfile.open(archive, "r:gz") as bundle:
                bundle.extractall(stage, filter="data")
        candidates = list(stage.rglob(executable_name))
        if len(candidates) != 1:
            raise RuntimeError("The verified llama.cpp archive did not contain exactly one server executable.")
        source = candidates[0].parent
        license_path = source / "LICENSE"
        if license_path.is_file():
            if hashlib.sha256(license_path.read_bytes()).hexdigest() != UPSTREAM_LICENSE_SHA256:
                raise RuntimeError("The packaged llama.cpp MIT license failed SHA-256 verification.")
        else:
            with urllib.request.urlopen(UPSTREAM_LICENSE_URL, timeout=30) as response:
                license_bytes = response.read()
            if hashlib.sha256(license_bytes).hexdigest() != UPSTREAM_LICENSE_SHA256:
                raise RuntimeError("The pinned llama.cpp MIT license failed SHA-256 verification.")
            license_path = stage / "LICENSE"
            license_path.write_bytes(license_bytes)
        if resource_root.exists():
            for existing in resource_root.iterdir():
                if existing.name == "README.txt":
                    continue
                if existing.is_dir() and not existing.is_symlink():
                    shutil.rmtree(existing)
                else:
                    existing.unlink()
        resource_root.mkdir(parents=True, exist_ok=True)
        for item in source.iterdir():
            if item.name == "README.txt":
                continue
            destination = resource_root / item.name
            if item.is_dir():
                shutil.copytree(item, destination, dirs_exist_ok=True)
            elif item.is_symlink():
                destination.symlink_to(os.readlink(item))
            else:
                shutil.copy2(item, destination)
        if not (resource_root / "LICENSE").is_file():
            shutil.copy2(license_path, resource_root / "LICENSE")
    if not executable.is_file():
        raise RuntimeError("Tara failed to stage the llama.cpp server executable.")
    if key[0] != "Windows":
        executable.chmod(executable.stat().st_mode | 0o111)
    stamp.write_text(expected + "\n", encoding="ascii")
    return executable


if __name__ == "__main__":
    path = fetch_runtime(Path(__file__).resolve().parents[1])
    print(f"Bundled llama.cpp {VERSION} server at {path}")
