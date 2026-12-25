"""Voice direction shared by the storyboard and local video renderer."""
import re

VOICE_STYLES = {
    "speech": "Deliver natural spoken speech with conversational stress, breath and pauses.",
    "dialogue": "Use distinct character voices, responsive timing and natural conversational turns.",
    "narration": "Use a clear off screen narrator with expressive phrasing and natural pauses.",
    "story": "Tell the story with warm expressive storytelling, varied pitch and dramatic pauses.",
    "poetry": "Recite with a clear meter, stressed syllables, musical phrasing and pauses at line breaks.",
    "rhyme": "Recite as a rhythmic nursery rhyme: repeat a steady beat, stress rhyming words, and use lilting pitch and short pauses at line breaks.",
    "chant": "Chant in a steady repeating pulse with rhythmic accents and consistent phrasing.",
    "song": "Sing the words to a simple memorable melody with a steady beat, sustained vowels, pitched notes and musical phrasing. Include light accompaniment when appropriate. Do not read the lyrics as prose.",
    "rap": "Perform the words as rhythmic rap with a steady beat, clear syncopated delivery and rhyme accents.",
}
VOICE_CHOICES = {"auto", *VOICE_STYLES}


def voice_choice(value):
    return value if isinstance(value, str) and value in VOICE_CHOICES else "auto"


def performance_direction(manifest):
    plan = manifest.get("story_plan") or {}
    performance = plan.get("vocal_performance") or {}
    choice = voice_choice(manifest.get("voice_style"))
    brief = str(manifest.get("source_brief") or "").lower()
    if choice == "auto" and re.search(r"\b(sing(?:s|ing)?|sung|sings|singing|song|lyrics)\b", brief):
        choice = "song"
    if choice == "auto":
        choice = voice_choice(performance.get("style"))
    if choice == "auto":
        # Older saved projects have no structured performance direction.
        if re.search(r"\b(song|sing(?:s|ing)?|sung|lyrics)\b", brief):
            choice = "song"
        elif re.search(r"\b(nursery rhyme|rhymes?|rhyming)\b", brief):
            choice = "rhyme"
        elif re.search(r"\b(poem|poetry|poetic)\b", brief):
            choice = "poetry"
        else:
            choice = "narration" if manifest.get("narration_requested") else "dialogue"
    detail = str(performance.get("direction") or "").strip()[:500]
    return choice, VOICE_STYLES[choice] + (" " + detail if detail else "")
