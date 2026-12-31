"""Narration/ambience volume controls for video projects.

Volumes are linear gains persisted in the project manifest as
``narration_volume`` / ``ambience_volume``. 1.0 preserves the historical
mix levels exactly, 0.0 mutes that stem, and values up to 1.5 boost it.
Manifests saved before these controls existed have no keys and read as 1.0.
"""
from __future__ import annotations

import math

DEFAULT_VOLUME = 1.0
MAX_VOLUME = 1.5
# Historical ambience bed gain in mix_soundscape, before user volume.
AMBIENCE_BASE_GAIN = 0.70


def normalize_volume(value, label="Volume"):
    """Validate a user-supplied volume gain; raise ValueError if invalid."""
    if value is None:
        return DEFAULT_VOLUME
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number from 0 to {MAX_VOLUME:g}.")
    gain = float(value)
    if not math.isfinite(gain) or not 0.0 <= gain <= MAX_VOLUME:
        raise ValueError(f"{label} must be from 0 to {MAX_VOLUME:g}.")
    return round(gain, 3)


def manifest_volume(manifest, key):
    """Read a persisted gain tolerantly so older projects keep old levels."""
    if not isinstance(manifest, dict):
        return DEFAULT_VOLUME
    try:
        return normalize_volume(manifest.get(key))
    except ValueError:
        return DEFAULT_VOLUME


def narration_volume(manifest):
    return manifest_volume(manifest, "narration_volume")


def ambience_volume(manifest):
    return manifest_volume(manifest, "ambience_volume")


def volume_filter(gain):
    """FFmpeg volume filter fragment for a validated gain."""
    return f"volume={float(gain):.3f}"


def clarity_filter(style="neutral"):
    """Narration intelligibility chain (no pitch shift, no loudnorm).

    Measured channel voices carry most energy at 100-1000 Hz; the deep
    narrator has only ~6% of energy in the 1-3 kHz presence band, so a
    pitch-down (asetrate moves formants down too) makes it muffled.
    This chain instead: removes rumble, cuts 250 Hz mud, lifts 3.2 kHz
    presence and 8 kHz air, de-esses the lift, then gently compresses
    so quiet syllables stay audible. Final loudness is the export
    two-pass loudnorm (-14 LUFS / -1.5 dBTP) below, not this chain.
    """
    mud, presence = {"deep_narrator": (-2.5, 4.0),
                     "energetic_hindi": (-1.5, 3.0)}.get(style, (-2.0, 3.5))
    return (
        "highpass=f=70,"
        f"equalizer=f=250:width_type=o:width=1.0:g={mud:g},"
        f"equalizer=f=3200:width_type=o:width=1.2:g={presence:g},"
        "highshelf=f=8000:g=1.5,"
        "deesser=i=0.25:m=0.5:f=0.5,"
        "acompressor=threshold=-18dB:ratio=3:attack=5:release=120:makeup=2"
    )


# Export loudness target: -14 LUFS integrated, true peak <= -1.5 dB.
# Hindi narration measured -0.9 dB peak on Mac (near clipping) because
# single-pass loudnorm at -18 LUFS neither hit its target nor capped
# peaks on the fast path, which skipped normalization entirely.
TARGET_LUFS = -14.0
TARGET_TRUE_PEAK_DB = -1.5


def loudnorm_measure_filter():
    # Measure in the exact layout that ships (stereo 48k) so the
    # two-pass gain is not skewed by mono->stereo duplication.
    return ("aformat=channel_layouts=stereo,aresample=48000,"
            f"loudnorm=I={TARGET_LUFS:g}:TP={TARGET_TRUE_PEAK_DB:g}:"
            "LRA=11:print_format=json")


def loudnorm_filter(measured=None):
    """Two-pass loudnorm when measured values are known, else one-pass.

    A limiter after loudnorm guarantees the peak ceiling even when
    loudnorm's dynamic mode overshoots on short narration.
    """
    base = ("aformat=channel_layouts=stereo,aresample=48000,"
            f"loudnorm=I={TARGET_LUFS:g}:TP={TARGET_TRUE_PEAK_DB:g}:LRA=11")
    if isinstance(measured, dict):
        try:
            base += (
                f":measured_I={float(measured['input_i']):.2f}"
                f":measured_TP={float(measured['input_tp']):.2f}"
                f":measured_LRA={float(measured['input_lra']):.2f}"
                f":measured_thresh={float(measured['input_thresh']):.2f}"
                f":offset={float(measured.get('target_offset') or 0):.2f}"
                ":linear=true")
        except (KeyError, TypeError, ValueError):
            pass
    # -1.5 dBFS ceiling as a linear limiter value.
    return base + ",alimiter=limit=0.841:level=false:latency=1,aresample=48000"


def parse_loudnorm_measurement(stderr_text):
    """Extract the loudnorm JSON block from ffmpeg stderr, or None."""
    import json as _json
    import re as _re
    match = _re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", str(stderr_text or ""),
                       _re.S)
    if not match:
        return None
    try:
        data = _json.loads(match.group(0))
    except ValueError:
        return None
    return data if isinstance(data, dict) and "input_i" in data else None
