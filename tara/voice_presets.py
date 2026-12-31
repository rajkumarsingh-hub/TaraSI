"""Narration voice presets: Raj-approved YouTube styles for Tara.

- ``deep_narrator`` -- Kahaniyon Ka Bank deep narrator style.
- ``energetic_hindi`` -- ApneKaamKaAI energetic Hindi presenter style.

Wiring (scene_speech): a preset shapes narration pace (``rate_wpm`` for
the local system voice and for timing) and pitch (``pitch_semitones``
modulation in the speech mix, including Qwen3-TTS reference narration),
and supplies the voice-design direction used when Tara falls back to a
profile-based local voice. The Qwen3-TTS base clone itself is
reference-conditioned and takes no design/instruct input, so a preset
never claims to change the cloned identity -- it shapes delivery only.
No preset is the default: Raj must hear/approve A/B samples on the Mac
before any default swap, so an unset/unknown preset means "no preset".
"""
from __future__ import annotations

PRESETS = {
    "deep_narrator": {
        "label": "Deep narrator (Kahaniyon style)",
        "language": "hi",
        "design": ("Deep, warm, slow Hindi male narrator, suspense "
                   "storytelling, clear Devanagari pronunciation, "
                   "measured pauses, cinematic gravity, no reading tone."),
        "rate_wpm": 125,
        "pitch_semitones": -2,
    },
    "energetic_hindi": {
        "label": "Energetic Hindi (ApneKaamKaAI style)",
        "language": "hi",
        "design": ("Energetic, friendly Hindi male presenter, "
                   "conversational, upbeat emphasis, clear pronunciation, "
                   "natural pauses, no reading tone."),
        "rate_wpm": 155,
        "pitch_semitones": 0,
    },
}

PRESET_IDS = tuple(PRESETS)


def preset_id(value):
    """Normalise a manifest/UI value; unknown/unset means no preset."""
    return value if isinstance(value, str) and value in PRESETS else ""


def preset(value):
    """Preset dict for a valid id, else None (never a silent default)."""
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
