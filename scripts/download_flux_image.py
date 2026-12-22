#!/usr/bin/env python3
"""Download the pinned FLUX snapshot with resumable, verified HTTP ranges."""
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.parse

REVISION = "9beac1a3ad296d9e5e3f8845674e6577fa8654ec"
BASE = f"https://huggingface.co/mlx-community/flux2-klein-4b-8bit/resolve/{REVISION}/"
CHUNK = 32 * 1024 * 1024


def digest(path, git=False):
    h = hashlib.sha1() if git else hashlib.sha256()
    if git:
        h.update(f"blob {path.stat().st_size}\0".encode())
    with path.open("rb") as stream:
        for data in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(data)
    return h.hexdigest()


def valid(path, item):
    return (path.is_file() and path.stat().st_size == item["size"]
            and digest(path, not item["sha256"]) == (item["sha256"] or item["git_blob"]))


def fetch_part(item, number, parts, old):
    start = number * CHUNK
    size = min(CHUNK, item["size"] - start)
    part = parts / f"{number:05d}"
    if part.exists() and part.stat().st_size == size:
        return part
    parts.mkdir(parents=True, exist_ok=True)
    temp = part.with_suffix(".tmp")
    if old and old.stat().st_size >= start + size:
        with old.open("rb") as source, temp.open("wb") as dest:
            source.seek(start)
            remaining = size
            while remaining:
                data = source.read(min(remaining, 1024 * 1024))
                if not data:
                    break
                dest.write(data)
                remaining -= len(data)
        if not remaining:
            temp.replace(part)
            return part
    url = BASE + urllib.parse.quote(item["path"], safe="/")
    for attempt in range(8):
        try:
            import shutil
            tail = part.with_suffix(".tail")
            if tail.exists():
                used = temp.stat().st_size if temp.exists() else 0
                if 0 < tail.stat().st_size <= size - used:
                    with temp.open("ab") as out, tail.open("rb") as source:
                        shutil.copyfileobj(source, out, 1024 * 1024)
                tail.unlink(missing_ok=True)
            offset = temp.stat().st_size if temp.exists() else 0
            if offset == size:
                temp.replace(part)
                return part
            if offset > size:
                temp.unlink()
                offset = 0
            result = subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location",
                "--connect-timeout", "20", "--max-time", "600", "--range", f"{start+offset}-{start+size-1}",
                "--output", str(tail), "--write-out", "%{http_code}", url],
                capture_output=True, text=True, timeout=610)
            if result.stdout == "206" and tail.exists() and 0 < tail.stat().st_size <= size - offset:
                with temp.open("ab") as out, tail.open("rb") as source:
                    shutil.copyfileobj(source, out, 1024 * 1024)
                tail.unlink(missing_ok=True)
                if temp.stat().st_size == size:
                    temp.replace(part)
                    return part
                continue
        except (OSError, subprocess.TimeoutExpired):
            pass
        part.with_suffix(".tail").unlink(missing_ok=True)
        time.sleep(min(30, 2 ** attempt))
    raise RuntimeError(f"Could not download {item['path']} range {number}. Rerun to resume.")


def download_item(root, item):
    import shutil
    target = root / item["path"]
    if valid(target, item):
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    parts = root / ".range-parts" / item["path"]
    cache = root / ".cache" / "huggingface" / "download" / Path(item["path"]).parent
    old = next(iter(cache.glob(f"*.{item['sha256']}.incomplete")), None) if item["sha256"] else None
    count = (item["size"] + CHUNK - 1) // CHUNK
    print(f"Downloading {item['path']} ({count} ranges)", flush=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as pool:
        chunks = list(pool.map(lambda n: fetch_part(item, n, parts, old), range(count)))
    assembled = target.with_suffix(target.suffix + ".assembling")
    with assembled.open("wb") as out:
        for chunk in chunks:
            with chunk.open("rb") as source:
                shutil.copyfileobj(source, out, 1024 * 1024)
    if not valid(assembled, item):
        assembled.unlink(missing_ok=True)
        shutil.rmtree(parts, ignore_errors=True)
        raise RuntimeError(f"Checksum failed for {item['path']}; rerun to download again.")
    assembled.replace(target)
    shutil.rmtree(parts, ignore_errors=True)
    print(f"Verified {item['path']}", flush=True)


def download(root):
    manifest = json.loads(Path(__file__).with_name("flux_image_manifest.json").read_text())
    # Download independent shards concurrently; each is verified before publication.
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda item: download_item(root, item), manifest))
    print("FLUX snapshot verified.", flush=True)


if __name__ == "__main__":
    download(Path(sys.argv[1]).expanduser())
