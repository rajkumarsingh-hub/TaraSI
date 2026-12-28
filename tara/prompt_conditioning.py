"""Deterministic voice decisions and structured generation prompts.

Tara uses this module so every character -- not just hand-tuned ones -- gets
an age/gender-appropriate human-like voice and properly structured prompts
for audio, image, and video models.

Voice decision table (pitch = semitone nudge on top of the selected base
voice; bounds keep formant shifting inaudible/robotic-free):

    age band    pitch   rate wpm   energy
    0-3         +3      150        gentle
    4-12        +2      160        bright
    13-17       +1      165        natural
    18-59        0      160        natural
    60+         -1      145        measured
    unknown      0      160        natural

Gender and age select the base voice family, never a pitch shift for
adults. Children (<=12) get a true child base voice (Junior male,
Princess/Superstar female) at pitch 0 when installed -- an adult voice
shifted +2 still sounds adult. Hindi has no macOS child voice, so a Hindi
child uses an Indian adult base at +2 max and the decision records that a
reference recording/clone is needed for a true child voice.
Direction words (calm/energetic/deep/bright) adjust within [-2, +3]
semitones and [140, 175] wpm. A reference recording (Qwen clone) always
outranks system TTS; system TTS prefers Premium/Enhanced variants.
"""
from __future__ import annotations

import re

PITCH_BOUNDS = (-2, 3)
RATE_BOUNDS = (140, 175)

_AGE_BANDS = (
    (3, 3, 150, "gentle", "toddler"),
    (12, 2, 160, "bright", "child"),
    (17, 1, 165, "natural", "teenager"),
    (59, 0, 160, "natural", "adult"),
    (120, -1, 145, "measured", "senior"),
)


def age_band(age_years):
    if age_years is None:
        return "unknown", 0, 160, "natural"
    for limit, pitch, rate, energy, label in _AGE_BANDS:
        if age_years <= limit:
            return label, pitch, rate, energy
    return "senior", -1, 145, "measured"


def decide_voice(character, language=None, available_voices=None):
    """Return provider/voice/modulation decision with rationale.

    Deterministic: same character + same installed voices -> same decision.
    """
    from tara.character_voice import (
        best_named_voice, candidate_pool, is_child_profile,
        is_child_voice, preferred_voice_names, voice_profile)

    profile = voice_profile(character)
    band, pitch, rate, energy = age_band(profile["age_years"])
    direction = profile["direction"].lower()
    if any(w in direction for w in ("bright", "playful", "energetic")):
        pitch += 1
        rate = max(rate, 168)
        energy = "energetic"
    if any(w in direction for w in ("low", "deep", "steady")):
        pitch -= 1
    if any(w in direction for w in ("calm", "gentle", "measured", "soft")):
        rate = min(rate, 148)
        energy = "calm"
    pitch = max(PITCH_BOUNDS[0], min(PITCH_BOUNDS[1], pitch))
    rate = max(RATE_BOUNDS[0], min(RATE_BOUNDS[1], rate))

    limitation = ""
    if character.get("voice_reference_video_id"):
        provider, voice_name = "reference_clone", ""
        rationale = "reference recording present: cloned voice outranks system TTS"
    else:
        provider = "system_tts"
        candidates = available_voices
        if candidates is None:
            from tara.voice import installed_macos_voices
            candidates = installed_macos_voices()
        # Explicit language wins; otherwise the character's saved language
        # (voice_language / voice_profile.language), never a silent "en".
        lang = str(language or profile.get("language")
                   or character.get("voice_language") or "en").lower().replace("_", "-")
        local = candidate_pool(candidates, lang)
        voice_name = best_named_voice(local, preferred_voice_names(profile, lang))
        if is_child_voice(voice_name):
            pitch = 0  # already a child timbre; shifting sounds robotic
        elif is_child_profile(profile):
            pitch = min(pitch, 2)
            limitation = (f"no child {profile['gender']} voice installed for {lang} on macOS; "
                          f"adult base {voice_name or 'none'} at {pitch:+d} st is an interim "
                          "fallback -- add a reference recording/clone of a young voice "
                          "for a true child voice")
        rationale = (f"{band} {profile['gender']} character, language {lang}: "
                     f"base voice {voice_name or 'none installed'}, pitch {pitch:+d} st, {rate} wpm"
                     + (f"; limitation: {limitation}" if limitation else ""))
    return {
        "provider": provider, "voice_name": voice_name,
        "age_band": band, "gender": profile["gender"],
        "pitch_semitones": pitch, "rate_wpm": rate, "energy": energy,
        "voice_direction": voice_direction_text(profile, band, energy),
        "rationale": rationale, "limitation": limitation,
    }


def voice_direction_text(profile, band=None, energy="natural"):
    band = band or age_band(profile.get("age_years"))[0]
    gender = profile.get("gender") or "unspecified"
    who = {"male": "male", "female": "female"}.get(gender, "")
    return (f"{band} {who} voice, {energy} energy, clear natural timbre, "
            "conversational pace, warm and human, no robotic or cartoon quality").replace("  ", " ")


# --- Structured generation prompts -------------------------------------------
# Rules shared by all media: state subject identity once and consistently
# (age/gender/appearance), describe action/setting/camera, keep frames clean
# with positive framing, and never put spoken dialogue text into a visual
# prompt (models draw it as burned-in subtitles).

CLEAN_FRAME = ("Clean cinematic frame, edge to edge, plain uncluttered background, "
               "the scene itself fills the whole picture.")


def _strip_dialogue(text):
    text = re.sub(r"\b(?:dialogue|spoken line|says?|speaks?)\s*:\s*\"[^\"]*\"", "", str(text or ""), flags=re.I)
    text = re.sub(r"\"[^\"]{3,}\"", "", text)
    return " ".join(text.split()).strip(" .")


def subject_line(character):
    from tara.character_voice import voice_profile
    profile = voice_profile(character)
    age = profile["age_years"]
    age_text = f"{int(age)}-year-old " if age is not None else ""
    gender = {"male": "male ", "female": "female "}.get(profile["gender"], "")
    name = str(character.get("name") or "The character")
    description = _strip_dialogue(character.get("description") or "")[:600]
    return f"{name}, a {age_text}{gender}character. {description}".strip()


def build_audio_prompt(character, emotion="natural", language="en"):
    """Direction sent alongside TTS/clone synthesis (not spoken text)."""
    decision = decide_voice(character, language, available_voices=[])
    return (f"Voice: {decision['voice_direction']}. Emotion: {emotion}. "
            f"Pace: {decision['rate_wpm']} words per minute. "
            "Speak exactly the provided dialogue, nothing added.")


def build_image_prompt(character, scene="", style=""):
    parts = [style, subject_line(character), _strip_dialogue(scene),
             "Same face, age, gender presentation, outfit and proportions as the reference.",
             CLEAN_FRAME]
    return " ".join(p.strip() for p in parts if p and p.strip())


def build_video_prompt(character, action="", camera="", style=""):
    parts = [style, subject_line(character), _strip_dialogue(action),
             camera or "Locked camera, full subject visible throughout.",
             "Continuous natural motion, consistent face, outfit and proportions in every frame.",
             "The character speaks in sync with the provided audio; speech is heard only.",
             CLEAN_FRAME]
    return " ".join(p.strip() for p in parts if p and p.strip())


VOICE_DECISION_GUIDANCE = (
    "Voice choice rules: match base voice to the character's age band and gender "
    "(child/teen/adult/senior; male/female). A child (<=12) must use a true child "
    "voice (Junior for a boy, Princess/Superstar for a girl) when installed, at "
    "pitch 0; never give a child an adult voice (Alex, Rishi, Samantha, Lekha) "
    "when a child voice exists. Hindi has no macOS child voice: use an Indian "
    "adult base at +2 semitones max and say a reference recording is needed. "
    "Prefer Premium/Enhanced variants over compact voices for teens/adults; "
    "never pick novelty/cartoon voices (Kathy/Fred/Ralph are adult voices). "
    "Modulation stays human: pitch within -2..+3 semitones, rate 140-175 wpm. "
    "A reference recording clone always outranks system TTS."
)

MEDIA_PROMPT_GUIDANCE = (
    "When writing prompts for audio, image, or video generation: state the subject "
    "once with consistent age, gender, appearance and outfit; then action, setting, "
    "camera and style; keep visual frames clean with positive framing (plain "
    "background, scene fills the frame); never put spoken dialogue text inside a "
    "visual prompt -- dialogue goes only to the voice/audio channel, described with "
    "age-appropriate timbre, emotion and pace. " + VOICE_DECISION_GUIDANCE
)
