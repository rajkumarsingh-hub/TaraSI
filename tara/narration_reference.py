"""Local narration-reference voices for the channel-style presets.

A preset (deep narrator / energetic Hindi) is cloned by Qwen3-TTS from
a short clip of Raj's own published channel audio plus that clip's
exact transcript. The clip lives only in Tara's data directory on
Raj's Mac: it is never committed to the repo or shipped in the app.
Cloning a cloud-TTS channel voice is a personal/local use; a preset
distributed with Tara would need a voice with its own licence/consent
basis. Without an imported reference the preset fails with a clear
instruction instead of silently using a muffled system voice.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from tara.config import DATA_DIR
from tara.voice import ffmpeg_executable
from tara.voice_presets import preset_id

MAX_REFERENCE_SECONDS = 12.0


def reference_dir(preset):
    chosen = preset_id(preset)
    if not chosen:
        raise ValueError(f"Unknown narration voice preset: {preset!r}")
    return DATA_DIR / "narration-references" / chosen


def installed_reference(preset):
    """(voice.wav, transcript) for an imported preset, else None."""
    root = reference_dir(preset)
    voice, transcript = root / "voice.wav", root / "transcript.txt"
    if voice.is_file() and voice.stat().st_size > 100 and transcript.is_file():
        text = transcript.read_text(encoding="utf-8").strip()
        if text:
            return voice, text
    return None


def import_reference(preset, source, transcript, start=0.0,
                     duration=MAX_REFERENCE_SECONDS, run=None):
    """Store a clean 24 kHz mono reference clip for a preset.

    Light cleanup only (rumble cut, gentle presence, peak ceiling):
    Qwen conditions on this clip, so heavy compression/EQ here would
    be baked into every generated line. Clarity processing belongs
    on the generated narration, not the reference.
    """
    chosen = preset_id(preset)
    if not chosen:
        raise ValueError(f"Unknown narration voice preset: {preset!r}")
    source, transcript = Path(source), str(transcript or "").strip()
    if not source.is_file():
        raise ValueError(f"Reference audio not found: {source}")
    if len(transcript.split()) < 5:
        raise ValueError("Give the exact transcript of the reference clip "
                         "(at least 5 words); Qwen conditions on it.")
    duration = min(float(duration), MAX_REFERENCE_SECONDS)
    if duration < 3.0 or float(start) < 0:
        raise ValueError("Reference clip must be 3-12 seconds from a non-negative start.")
    ffmpeg = ffmpeg_executable()
    if not ffmpeg:
        raise ValueError("Importing a narration reference requires FFmpeg.")
    root = reference_dir(chosen)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    run = run or (lambda command: subprocess.run(
        command, capture_output=True, check=True, timeout=120))
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        out = Path(tmp) / "voice.wav"
        run([ffmpeg, "-nostdin", "-v", "error", "-y",
             "-ss", f"{float(start):.3f}", "-t", f"{duration:.3f}",
             "-i", str(source), "-vn", "-ac", "1", "-ar", "24000",
             "-af", ("highpass=f=70,"
                     "equalizer=f=3200:width_type=o:width=1.2:g=1.5,"
                     "alimiter=limit=0.708:level=false"),
             str(out)])
        if not out.is_file() or out.stat().st_size < 100:
            raise ValueError("Could not extract usable audio from the reference clip.")
        os.replace(out, root / "voice.wav")
    (root / "transcript.txt").write_text(transcript + "\n", encoding="utf-8")
    meta = {
        "preset": chosen,
        "source_name": source.name,
        "start_seconds": float(start),
        "duration_seconds": duration,
        "sha256": hashlib.sha256((root / "voice.wav").read_bytes()).hexdigest(),
        "licence": ("Personal/local use only: cloned from the owner's own "
                    "channel audio; do not ship this reference or preset "
                    "voice in a distributed build without a licence/"
                    "consent basis for the underlying voice."),
    }
    (root / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return root / "voice.wav"


def synthesize_preset_narration(preset, text, output, run, language=None,
                                progress=None):
    """Generate one narration line in a preset voice, or fail clearly."""
    chosen = preset_id(preset)
    found = installed_reference(chosen) if chosen else None
    if not found:
        raise ValueError(
            f"The '{chosen or preset}' narration voice is not imported on "
            "this Mac yet. Import your channel reference clip first: "
            f"python3 scripts/import_narration_reference.py --preset {chosen or preset} "
            "--source <channel-audio> --transcript-file <exact-transcript.txt>. "
            "Tara will not substitute a system voice for a channel preset.")
    voice, transcript = found
    from tara.character_references import synthesize_reference_audio
    return synthesize_reference_audio(
        text, voice, transcript, output, run, language=language,
        cache_dir=voice.parent / "speech", progress=progress)
