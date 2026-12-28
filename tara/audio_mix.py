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
