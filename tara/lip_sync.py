"""Advisory local mouth/audio timing diagnostic. It cannot certify lip sync."""

from __future__ import annotations

from tara.diagnostics import log_exception

import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

from tara.config import DATA_DIR


SAMPLES_PER_SECOND = 8  # mouth_landmarks.swift samples at 8 fps


def best_mouth_lag(mouth: list[float | None],
                   energy: list[float]) -> tuple[float, int] | None:
    """(correlation, lag_samples) aligning mouth aperture to audio energy.

    ``lag > 0`` pairs mouth[i] with energy[i + lag]: the mouth pattern
    precedes the matching sound, i.e. the mouth moves *early* (for
    example it starts at t=0 instead of waiting out the silent lead-in).
    ``lag < 0`` means the mouth is late. Callers reporting an offset in
    milliseconds must use ``-lag`` so positive means "mouth late"; the
    previous ``+lag * 125`` reporting inverted this and made an early
    mouth look late. The lead-in is already present in both the final
    audio track and the conditioning slices, so it must not be added
    again here.
    """
    def correlation(pairs: list[tuple[float, float]]) -> float | None:
        if len(pairs) < 12:
            return None
        a, b = zip(*pairs)
        ma, mb = sum(a) / len(a), sum(b) / len(b)
        denom = math.sqrt(sum((x - ma) ** 2 for x in a)
                          * sum((y - mb) ** 2 for y in b))
        return (sum((x - ma) * (y - mb) for x, y in pairs) / denom
                if denom > 1e-9 else None)

    scores = []
    for lag in range(-4, 5):
        pairs = [(value, energy[i + lag]) for i, value in enumerate(mouth)
                 if value is not None and 0 <= i + lag < len(energy)]
        score = correlation(pairs)
        if score is not None:
            scores.append((score, lag))
    return max(scores) if scores else None


def mouth_offset_ms(lag_samples: int) -> int:
    """Signed mouth offset: positive = mouth late, negative = mouth early."""
    return -lag_samples * (1000 // SAMPLES_PER_SECOND)


def diagnose_lip_sync(video, check_cancel=lambda: None):
    """Measure single-face mouth aperture against audio energy at several offsets."""
    unavailable = {"status": "unavailable", "verified": False}
    source = (Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
              / "scripts" / "mouth_landmarks.swift")
    swift, ffmpeg = shutil.which("swiftc"), shutil.which("ffmpeg") or next(
        (p for p in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg") if Path(p).is_file()), None)
    if sys.platform != "darwin" or not source.is_file() or not swift or not ffmpeg:
        return unavailable
    def run(command, stdout=subprocess.DEVNULL, timeout=120):
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=stdout,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        from tara.parallel_video import _stop_process
        try:
            start = time.monotonic()
            while process.poll() is None:
                check_cancel()
                if time.monotonic() - start > timeout:
                    raise TimeoutError
                time.sleep(0.2)
            if process.returncode:
                raise ValueError("Diagnostic operation failed.")
        finally:
            _stop_process(process)
    try:
        digest = hashlib.sha256(source.read_bytes()).hexdigest()[:16]
        binary = DATA_DIR / "bin" / f"mouth-landmarks-{digest}"
        binary.parent.mkdir(parents=True, exist_ok=True)
        if not binary.is_file():
            with tempfile.TemporaryDirectory(prefix="tara-mouth-build-", dir=binary.parent) as tmp:
                staged = Path(tmp) / "mouth-landmarks"
                run([swift, "-O", str(source), "-o", str(staged)])
                staged.replace(binary)
        with tempfile.TemporaryDirectory(prefix="tara-lip-review-") as tmp:
            root = Path(tmp)
            landmarks, wav = root / "landmarks.json", root / "audio.wav"
            with landmarks.open("wb") as out:
                run([str(binary), str(video)], stdout=out)
            run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(video), "-map", "0:a:0",
                 "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)])
            samples = json.loads(landmarks.read_text())
            import array
            with wave.open(str(wav), "rb") as audio:
                rate = audio.getframerate()
                pcm = array.array("h", audio.readframes(audio.getnframes()))
            if sys.byteorder != "little":
                pcm.byteswap()
            energy = []
            for index in range(len(samples)):
                start, end = index * rate // 8, (index + 1) * rate // 8
                chunk = pcm[start:end]
                energy.append(math.sqrt(sum(x * x for x in chunk) / len(chunk)) if chunk else 0)
            mouth = [row.get("mouth") if row.get("faces") == 1 else None for row in samples]
            coverage = sum(x is not None for x in mouth) / max(1, len(mouth))
            if coverage < 0.6:
                return {**unavailable, "status": "insufficient_face_coverage", "face_coverage": round(coverage, 3)}
            best = best_mouth_lag(mouth, energy)
            if best is None:
                return {**unavailable, "status": "insufficient_motion"}
            score, lag = best
            return {"status": "diagnostic_only", "verified": False, "face_coverage": round(coverage, 3),
                    "correlation": round(score, 3),
                    # Positive = mouth late, negative = mouth early.
                    "offset_ms": mouth_offset_ms(lag),
                    "mouth_lead_ms": -mouth_offset_ms(lag)}
    except InterruptedError:
        log_exception("lip_sync", "diagnose_lip_sync:except:94")
        raise
    except (OSError, ValueError, subprocess.SubprocessError, TimeoutError):
        log_exception("lip_sync", "diagnose_lip_sync:except:96")
        return unavailable
