"""Advisory inspection of rendered pixels, independent of subtitle streams."""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path


def inspect_video_text(path: Path, check_cancel=lambda: None) -> dict:
    """Report OCR evidence without preventing export of a rendered video."""
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    binary = root / "tara_tools" / "tara-text-check"
    if not binary.is_file():
        binary = root / "src-tauri" / "binaries" / "tara-text-check"
    if not binary.is_file():
        return {"status": "unavailable", "reason": "Text checker is unavailable."}
    try:
        process = subprocess.Popen([str(binary), str(path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        return {"status": "unavailable", "reason": str(exc)[:300]}
    deadline = time.monotonic() + 120
    try:
        while process.poll() is None:
            check_cancel()
            if time.monotonic() >= deadline:
                return {"status": "unavailable", "reason": "Text inspection timed out."}
            time.sleep(0.1)
        stdout, _ = process.communicate()
        if process.returncode:
            return {"status": "unavailable", "reason": "Text inspection failed."}
        try:
            result = json.loads(stdout)
        except (ValueError, TypeError):
            return {"status": "unavailable", "reason": "Text inspection returned an invalid result."}
        if not isinstance(result, dict) or result.get("status") not in {"clear", "text_detected"}:
            return {"status": "unavailable", "reason": "Text inspection was incomplete."}
        return result
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
