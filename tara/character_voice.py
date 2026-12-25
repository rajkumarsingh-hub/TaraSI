"""Choose a reusable local speech voice for a character."""
import json
import subprocess
import re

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
    return {"age_years": age, "gender": gender if gender in {"male", "female", "nonbinary", "unspecified"} else "unspecified",
            "species": str(species)[:60], "direction": str(character.get("voice_description") or "")[:500]}


def voice_modulation(character):
    profile = voice_profile(character)
    age = profile["age_years"]
    pitch = 0 if age is None or age >= 18 else 7 if age <= 3 else 5 if age <= 6 else 3 if age <= 12 else 1
    if age is None or age >= 18:
        pitch += 1 if profile["gender"] == "female" else -1 if profile["gender"] == "male" else 0
    direction = profile["direction"].lower()
    if any(word in direction for word in ("bright", "playful", "energetic")):
        pitch += 1
    if any(word in direction for word in ("low", "deep", "steady")):
        pitch -= 1
    if profile["species"].lower() not in {"human", "unspecified", ""}:
        pitch += 1
    rate = 145 if any(word in direction for word in ("calm", "gentle", "measured", "soft")) else (
        172 if any(word in direction for word in ("energetic", "playful", "bright")) else 160)
    return max(-3, min(8, pitch)), rate


def modulation_filter(character):
    semitones, _ = voice_modulation(character)
    ratio = 2 ** (semitones / 12)
    return f"aresample=48000,asetrate={round(48000 * ratio)},aresample=48000,atempo={1 / ratio:.6f}"


def installed_voice_for_character(character):
    """Return the saved or best available local voice for profile-based fallback."""
    try:
        voices = installed_macos_voices()
    except (OSError, subprocess.SubprocessError):
        return ""
    if not voices:
        return ""
    saved = str(character.get("voice_name") or "")
    names = {voice["name"] for voice in voices}
    if saved in names:
        return saved
    profile = voice_profile(character)
    language = str(character.get("voice_language") or "en").lower().replace("_", "-").split("-")[0]
    candidates = [voice for voice in voices
                  if voice["locale"].lower().replace("-", "_").split("_")[0] == language]
    if not candidates:
        candidates = voices
    preferred = ({"male": ["Alex", "Daniel", "Rishi", "Aman"],
                  "female": ["Samantha", "Karen", "Moira", "Tessa", "Lekha"]}
                 .get(profile["gender"], ["Alex", "Samantha", "Daniel", "Karen", "Moira", "Tessa"]))
    return next((voice["name"] for name in preferred for voice in candidates
                 if voice["name"].split(" (")[0] == name), candidates[0]["name"])


def choose_character_voice(settings, description, direction='', language='en', traits=None):
    from tara.model_providers import provider_for_model
    try:
        voices = installed_macos_voices()
    except (OSError, subprocess.SubprocessError):
        return '', direction
    code = str(language or 'en').lower().replace('_', '-').split('-')[0]
    candidates = [v for v in voices if v['locale'].lower().replace('-', '_').split('_')[0] == code]
    if not candidates:
        return '', direction
    # Prefer everyday voices over novelty voices when the model is unavailable.
    preferred = ['Samantha', 'Alex', 'Daniel', 'Karen', 'Moira', 'Tessa', 'Rishi',
                 'Aman', 'Lekha', 'Meijia', 'Tingting', 'Kyoko', 'Thomas', 'Anna']
    def priority(voice):
        name = voice['name'].split(' (')[0]
        return (preferred.index(name) if name in preferred else len(preferred),
                0 if voice['locale'].lower() in ('en_us', 'hi_in') else 1, voice['name'])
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
                 'solely from appearance. Available voices: ' + json.dumps(candidates, ensure_ascii=False)},
                {'role': 'user', 'content': json.dumps({'character': description, 'direction': direction,
                                                       'voice_characteristics': traits or {}}, ensure_ascii=False)}
            ]}, timeout=45)
        result = json.loads(response.get('message', {}).get('content') or '{}')
        if result.get('voice_name') in names:
            return result['voice_name'], direction or str(result.get('voice_description') or 'Clear and natural')[:500]
    except Exception:
        pass
    gender = (traits or {}).get("gender")
    names = (["Alex", "Daniel", "Rishi", "Aman"] if gender == "male" else
             ["Samantha", "Karen", "Moira", "Tessa", "Lekha"] if gender == "female" else preferred)
    selected = next((v for name in names for v in candidates if v["name"].split(" (")[0] == name), candidates[0])
    return selected["name"], direction or 'Clear and natural'
