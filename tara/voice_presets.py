"""Narration voice presets: Raj-approved YouTube styles for Tara.

- ``deep_narrator`` -- Kahaniyon Ka Bank deep narrator style.
- ``energetic_hindi`` -- ApneKaamKaAI energetic Hindi presenter style.

Wiring (scene_speech): a preset is a Qwen3-TTS reference clone of a
locally imported channel-voice clip (tara.narration_reference; the clip
is Raj's own channel output, stored only in Tara's data dir, never
shipped in the app -- cloning a cloud-TTS voice is for personal/local
use, a distributed preset would need its own licence/consent basis).
There is deliberately no system-voice fallback and no pitch shift:
the previous A/B ran both presets through the same macOS Hindi voice
with the deep preset pitch-shifted -2 semitones (asetrate drags
formants down), which Raj heard as muffled/unclear on 2026-12-31.
Delivery is shaped by the reference itself, ``rate_wpm`` timing, and
the audio_mix clarity chain. Measured channel targets (2026-12-31):
deep F0 ~111 Hz, centroid ~400 Hz, 1-3 kHz energy ~6%, pauses
~0.65 s; energetic F0 ~130 Hz, centroid ~673 Hz, 1-3 kHz ~17%,
pauses ~0.45 s; both raw -21.9 LUFS, published at -14 LUFS.
Raj approved deep_narrator as default on 2026-12-31 after hearing
channel-voice clarity samples; unset/unknown means deep_narrator.
"""
from __future__ import annotations

PRESETS = {
    "deep_narrator": {
        "label": "Deep narrator (Kahaniyon style)",
        "language": "hi",
        "design": ("Deep, warm, slow Hindi male narrator, suspense "
                   "storytelling, clear Devanagari pronunciation, "
                   "measured pauses, cinematic gravity, no reading tone."),
        "rate_wpm": 140,
        "pitch_semitones": 0,
        "target_f0_hz": 111,
        "clarity_style": "deep_narrator",
    },
    "energetic_hindi": {
        "label": "Energetic Hindi (ApneKaamKaAI style)",
        "language": "hi",
        "design": ("Energetic, friendly Hindi male presenter, "
                   "conversational, upbeat emphasis, clear pronunciation, "
                   "natural pauses, no reading tone."),
        "rate_wpm": 155,
        "pitch_semitones": 0,
        "target_f0_hz": 130,
        "clarity_style": "energetic_hindi",
    },
}

PRESET_IDS = tuple(PRESETS)
DEFAULT_PRESET_ID = "deep_narrator"


def preset_id(value):
    """Normalise a manifest/UI value; unknown/unset means deep default."""
    return value if isinstance(value, str) and value in PRESETS else DEFAULT_PRESET_ID


def preset(value):
    """Preset dict; unset/unknown resolves to Raj-approved deep default."""
    chosen = preset_id(value)
    return PRESETS[chosen] if chosen else None


def manifest_preset(manifest):
    return preset((manifest or {}).get("voice_preset"))


def narration_profile(manifest, base=None):
    """Profile overlay carrying the preset design for narration fallback.

    Returns ``base`` unchanged when no preset is selected, so existing
    character/narrator voices keep their exact behaviour.
    """
    chosen = manifest_preset(manifest)
    if not chosen:
        return dict(base or {})
    profile = dict(base or {})
    profile["voice_description"] = chosen["design"]
    profile["voice_preset"] = preset_id((manifest or {}).get("voice_preset"))
    return profile
