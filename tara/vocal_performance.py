"""Voice direction shared by the storyboard and local video renderer."""
import re

VOICE_STYLES = {
    "none": "No dialogue or voice performance.",
    "speech": "Deliver natural spoken speech with conversational stress, breath and pauses.",
    "dialogue": "Use distinct character voices, responsive timing and natural conversational turns.",
    "narration": "Use a clear off screen narrator with expressive phrasing and natural pauses.",
    "story": "Tell the story with warm expressive storytelling, varied pitch and dramatic pauses.",
    "poetry": "Recite with a clear meter, stressed syllables, musical phrasing and pauses at line breaks.",
    "rhyme": "Recite as a rhythmic rhyme: repeat a steady beat, stress rhyming words, and use lilting pitch and short pauses at line breaks.",
    "chant": "Chant in a steady repeating pulse with rhythmic accents and consistent phrasing.",
    "song": "Sing the words to a simple memorable melody with a steady beat, sustained vowels, pitched notes and musical phrasing. Include light accompaniment when appropriate. Do not read the lyrics as prose.",
    "rap": "Perform the words as rhythmic rap with a steady beat, clear syncopated delivery and rhyme accents.",
}
VOICE_CHOICES = {"auto", *VOICE_STYLES}


def voice_choice(value):
    return value if isinstance(value, str) and value in VOICE_CHOICES else "auto"


def performance_direction(manifest):
    """Delivery from UI voice setting, brief and plan dialogue.

    Generic rule: when visible characters have lip-synced dialogue, the
    speaker/singer is that character -- never an off-screen narrator --
    whatever style a planner proposed. Narration style applies only
    when narration was requested and there is no lip-synced dialogue.
    """
    plan = manifest.get("story_plan") or {}
    performance = plan.get("vocal_performance") or {}
    choice = voice_choice(manifest.get("voice_style"))
    brief = str(manifest.get("source_brief") or plan.get("source_brief") or "").lower()
    options = plan.get("audio_options") or {}
    lip_synced = bool(manifest.get("lip_synced_requested") or options.get("lip_synced_requested"))
    narration = bool(manifest.get("narration_requested") or options.get("narration_requested"))
    dialogues = plan.get("dialogues") or [d for shot in plan.get("shots") or []
                                          for d in shot.get("dialogue") or []]
    narration_cues = plan.get("narration") or []
    if not dialogues and not narration_cues:
        # No speech exists: never invent a narrator/voice performance,
        # whatever style a planner or setting proposed.
        return "none", VOICE_STYLES["none"]
    sung = bool(re.search(r"\b(sing(?:s|ing)?|sung|song|lyrics)\b", brief)) or any(
        re.search(r"\bsung\b|\bsing", str(d.get("delivery") or ""), re.I) for d in dialogues)
    if choice == "auto" and sung:
        choice = "song"
    if choice == "auto":
        choice = voice_choice(performance.get("style"))
    if lip_synced and dialogues and choice == "narration":
        choice = "song" if sung else "dialogue"
    if choice == "auto":
        if re.search(r"\b(rhymes?|rhyming)\b", brief):
            choice = "rhyme"
        elif re.search(r"\b(poem|poetry|poetic)\b", brief):
            choice = "poetry"
        else:
            choice = "narration" if narration_cues and not dialogues else "dialogue"
    detail = str(performance.get("direction") or "").strip()[:500]
    detail = re.sub(r"(?i)(?:^|\s)(?:none|n/a|-)(?=\s|$|\.)", " ", detail).strip(" .")
    if detail:
        detail += "." if not detail.endswith((".", "!", "?")) else ""
    if lip_synced and dialogues:
        detail = re.sub(r"[^.]*\b(off[- ]screen narrator|narrator voice|voice[- ]over)\b[^.]*\.?\s*",
                        "", detail, flags=re.I).strip()
        speakers = ", ".join(dict.fromkeys(str(d.get("speaker")) for d in dialogues if d.get("speaker")))
        if speakers:
            detail = (detail + " " if detail else "") + \
                f"{speakers} deliver(s) every line on screen, lip-synced; no off-screen narrator."
    return choice, VOICE_STYLES[choice] + (" " + detail if detail else "")
