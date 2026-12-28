"""Choose a reusable local speech voice for a character.

Age drives the base voice, not just pitch: macOS ships exactly two true
child voices, Junior (male) and Princess/Superstar (female, renamed in
Ventura), both en_US. An 11-year-old boy must get Junior when installed --
pitch-shifting an adult Premium voice (Alex/Rishi) still sounds like an
adult. There is no Hindi child voice on macOS (Lekha is an adult female),
so Hindi children fall back to an Indian adult base at +2 semitones and
need a reference recording/clone for a true child voice; that limitation
is surfaced in decide_voice()'s rationale, never silently hidden.
Kathy/Fred/Ralph are adult MacinTalk voices, not child voices.
"""
import json
import subprocess
import re

from tara.diagnostics import log_exception
from tara.voice import installed_macos_voices


def voice_profile(character):
    """Use explicit character traits; leave unspecified traits unknown."""
    saved = character.get("voice_profile") or {}
    description = str(character.get("description") or "").lower()
    age = saved.get("age_years")
    if age is None:
        match = re.search(r"\b(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\s*[- ]?\s*(?:years?\s*[- ]?\s*old|year.old|yr.old)\b", description)
        if match:
            words = dict(zip("one two three four five six seven eight nine ten".split(), range(1, 11)))
            age = words.get(match.group(1), int(match.group(1)) if match.group(1).isdigit() else None)
    try:
        age = max(0, min(120, float(age))) if age not in (None, "") else None
    except (ValueError, TypeError):
        age = None
    gender = saved.get("gender") or ("male" if re.search(r"\b(boy|male|man|father)\b", description) else
                                    "female" if re.search(r"\b(girl|female|woman|mother)\b", description) else "unspecified")
    species = saved.get("species") or ("human" if re.search(r"\b(boy|girl|human|man|woman|toddler)\b", description) else "unspecified")
    language = str(saved.get("language") or character.get("voice_language") or "").strip().lower().replace("_", "-")[:12]
    return {"age_years": age, "gender": gender if gender in {"male", "female", "nonbinary", "unspecified"} else "unspecified",
            "species": str(species)[:60], "direction": str(character.get("voice_description") or "")[:500],
            "language": language}


CHILD_VOICE_NAMES = {"male": ("Junior",), "female": ("Princess", "Superstar")}
# Known adult base voices: never the automatic choice for a child when a
# child voice is installed, and a stale saved one is overridden (below).
ADULT_VOICE_NAMES = {"Alex", "Daniel", "Rishi", "Aman", "Samantha", "Karen",
                     "Moira", "Tessa", "Lekha", "Kathy", "Fred", "Ralph", "Veena"}


def _base_name(name):
    return str(name or "").split(" (")[0].strip()


def is_child_voice(name):
    return _base_name(name) in {n for names in CHILD_VOICE_NAMES.values() for n in names}


def is_child_profile(profile):
    age = (profile or {}).get("age_years")
    return age is not None and age <= 12


def candidate_pool(voices, language):
    """Voices eligible for a language.

    Hindi has no male/child macOS voice, so Indian-English voices join the
    Hindi pool (Rishi/Aman can speak Hindi text far better than an en_US
    child voice mispronouncing it). English pools include en_US so Junior
    is reachable for en-IN characters: age match outranks accent.
    """
    lang = str(language or "en").lower().replace("_", "-")
    code = lang.split("-")[0]
    pool = [v for v in voices
            if v["locale"].lower().replace("-", "_").split("_")[0] == code]
    if code == "hi":
        pool += [v for v in voices if v["locale"].lower().replace("-", "_") == "en_in"]
    elif code == "en":
        pool += [v for v in voices if v["locale"].lower().replace("-", "_") == "en_us"
                 and v not in pool]
    return pool or list(voices)


def voice_modulation(character, voice_name=None):
    profile = voice_profile(character)
    age = profile["age_years"]
    # Keep shifts small: asetrate moves formants with pitch, so large shifts
    # sound metallic/chipmunk-like. Age-appropriate base-voice choice (below)
    # does most of the work; modulation only nudges. Adults get no gender
    # shift at all -- the selected voice already carries the gender.
    pitch = 0 if age is None else 3 if age <= 3 else 2 if age <= 12 else 1 if age < 18 else -1 if age >= 60 else 0
    if is_child_voice(voice_name or character.get("voice_name")):
        # Base voice is already a child: shifting it up is chipmunk/robotic.
        pitch = 0
    direction = profile["direction"].lower()
    child_base = is_child_voice(voice_name or character.get("voice_name"))
    if any(word in direction for word in ("bright", "playful", "energetic")) and not child_base:
        pitch += 1
    if any(word in direction for word in ("low", "deep", "steady")) and not child_base:
        pitch -= 1
    if profile["species"].lower() not in {"human", "unspecified", ""} and not child_base:
        pitch += 1
    if age is not None and 3 < age <= 12 and not child_base:
        pitch = min(pitch, 2)  # adult base for a child: +2 max, +3 turns robotic
    rate = 145 if any(word in direction for word in ("calm", "gentle", "measured", "soft")) else (
        172 if any(word in direction for word in ("energetic", "playful", "bright")) else 160)
    return max(-2, min(3, pitch)), rate


def modulation_filter(character, voice_name=None):
    semitones, _ = voice_modulation(character, voice_name)
    if not semitones:
        return "aresample=48000"
    ratio = 2 ** (semitones / 12)
    return f"aresample=48000,asetrate={round(48000 * ratio)},aresample=48000,atempo={1 / ratio:.6f}"


def _quality_rank(voice):
    """Prefer downloaded Premium/Enhanced variants over the compact base voice.

    The compact voices are the robotic-sounding ones; alphabetical ordering
    otherwise puts plain "Samantha" before "Samantha (Premium)".
    """
    name = voice["name"].lower()
    return 0 if "(premium)" in name else 1 if "(enhanced)" in name else 2


def preferred_voice_names(profile, language="en"):
    """Age/gender/language-appropriate macOS voices, best first.

    Children (<=12) get a true child base voice first (Junior for a boy,
    Princess/Superstar for a girl) in English contexts; adult Indian/
    Premium voices are only the fallback when no child voice is installed.
    Hindi has no child voice, so Hindi children list the Indian adult
    fallback directly and decide_voice() records that limitation.
    Teenagers/adults keep the everyday Premium/Enhanced ordering.
    """
    gender, age = profile.get("gender"), profile.get("age_years")
    lang = str(language or profile.get("language") or "en").lower().replace("_", "-")
    indian = lang in {"hi", "hi-in", "en-in"}
    if gender == "male":
        adult = ["Rishi", "Aman", "Alex", "Daniel"] if indian else ["Alex", "Daniel", "Rishi", "Aman"]
    elif gender == "female":
        adult = ["Lekha", "Samantha", "Karen", "Tessa", "Moira"] if indian else \
            ["Samantha", "Karen", "Moira", "Tessa", "Lekha"]
    else:
        adult = ["Samantha", "Alex", "Daniel", "Karen", "Moira", "Tessa", "Rishi", "Lekha"]
    if is_child_profile(profile) and gender in CHILD_VOICE_NAMES and not lang.startswith("hi"):
        return [*CHILD_VOICE_NAMES[gender], *adult]
    return adult


def best_named_voice(candidates, preferred):
    """First preferred name present, choosing its highest-quality variant."""
    for name in preferred:
        matches = [v for v in candidates if v["name"].split(" (")[0] == name]
        if matches:
            return min(matches, key=lambda v: (_quality_rank(v), v["name"]))["name"]
    return min(candidates, key=lambda v: (_quality_rank(v), v["name"]))["name"] if candidates else ""


def installed_voice_for_character(character):
    """Return the saved or best available local voice for profile-based fallback."""
    try:
        voices = installed_macos_voices()
    except (OSError, subprocess.SubprocessError) as exc:
        log_exception("character_voice", "installed_voice_for_character", exc)
        return ""
    if not voices:
        return ""
    profile = voice_profile(character)
    language = profile.get("language") or "en"
    candidates = candidate_pool(voices, language)
    preferred = preferred_voice_names(profile, language)
    saved = str(character.get("voice_name") or "")
    names = {voice["name"] for voice in voices}
    if saved in names:
        if is_child_profile(profile) and _base_name(saved) in ADULT_VOICE_NAMES:
            # Stale auto-chosen adult voice (e.g. Aryan saved as Rishi/Alex):
            # a child character must not keep it when a young voice exists.
            young = best_named_voice(candidates, preferred)
            if young and _base_name(young) not in ADULT_VOICE_NAMES:
                return young
            if language.startswith("hi"):
                return best_named_voice(candidates, preferred) or saved
        # Upgrade a saved compact voice to its Premium/Enhanced variant when
        # the user has downloaded one; same speaker, far less robotic.
        variants = [v for v in voices if v["name"].split(" (")[0] == saved.split(" (")[0]]
        return min(variants, key=lambda v: (_quality_rank(v), v["name"]))["name"]
    return best_named_voice(candidates, preferred)


def choose_character_voice(settings, description, direction='', language='en', traits=None):
    from tara.model_providers import provider_for_model
    try:
        voices = installed_macos_voices()
    except (OSError, subprocess.SubprocessError) as exc:
        log_exception("character_voice", "choose_character_voice_list_voices", exc)
        return '', direction
    code = str(language or 'en').lower().replace('_', '-')
    candidates = candidate_pool(voices, code)
    if not candidates:
        return '', direction
    child_profile = {"gender": (traits or {}).get("gender"),
                     "age_years": (traits or {}).get("age_years"), "language": code}
    if is_child_profile(child_profile) and child_profile["gender"] in CHILD_VOICE_NAMES:
        # Deterministic: an LLM asked to pick from adult-sounding names is
        # how an 11-year-old ended up with Rishi/Alex. Child voice first,
        # adult fallback only when no child voice is installed.
        chosen = best_named_voice(candidates, preferred_voice_names(child_profile, code))
        return chosen, direction or 'Young, bright and natural child voice'
    # Prefer everyday voices over novelty voices when the model is unavailable.
    preferred = ['Junior', 'Princess', 'Superstar', 'Samantha', 'Alex', 'Daniel',
                 'Karen', 'Moira', 'Tessa', 'Rishi', 'Aman', 'Lekha', 'Meijia',
                 'Tingting', 'Kyoko', 'Thomas', 'Anna']
    def priority(voice):
        name = voice['name'].split(' (')[0]
        return (preferred.index(name) if name in preferred else len(preferred),
                _quality_rank(voice),
                0 if voice['locale'].lower() in ('en_us', 'hi_in', 'en_in') else 1, voice['name'])
    candidates = sorted(candidates, key=priority)[:30]
    names = {v['name'] for v in candidates}
    try:
        response = provider_for_model(settings).chat({
            'model': settings.model, 'stream': False, 'format': 'json', 'think': False,
            'options': {'temperature': 0.1, 'num_predict': 180},
            'messages': [
                {'role': 'system', 'content': 'Choose one installed speech voice for a fictional character. '
                 'Use the requested vocal direction and character description. Return JSON with voice_name '
                 'exactly as listed and voice_description as a short vocal direction. Do not infer voice '
                 'solely from appearance. ' + __import__('tara.prompt_conditioning', fromlist=['VOICE_DECISION_GUIDANCE']).VOICE_DECISION_GUIDANCE + ' Available voices: ' + json.dumps(candidates, ensure_ascii=False)},
                {'role': 'user', 'content': json.dumps({'character': description, 'direction': direction,
                                                       'voice_characteristics': traits or {}}, ensure_ascii=False)}
            ]}, timeout=45)
        result = json.loads(response.get('message', {}).get('content') or '{}')
        if result.get('voice_name') in names:
            return result['voice_name'], direction or str(result.get('voice_description') or 'Clear and natural')[:500]
    except Exception as exc:
        log_exception("character_voice", "choose_character_voice", exc)
    profile = {"gender": (traits or {}).get("gender"), "age_years": (traits or {}).get("age_years")}
    return best_named_voice(candidates, preferred_voice_names(profile, code)), direction or 'Clear and natural'
