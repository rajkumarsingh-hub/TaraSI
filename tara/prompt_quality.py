"""Generic, story-first prompt quality helpers.

Driven only by the user brief, selected character data and UI settings:
no story-, character- or prop-specific instructions live here. Keep the
prompt short, give every sung line its own shot and enough time, never
truncate mid-sentence, never repeat a character description, lock the
environment and held-prop state, and verify spoken lines before export.
"""
from __future__ import annotations

import math
import re

from tara.scene_design import PLACES as _PLACE_SPECS
from tara.scene_design import detect_place as _detect_place
from tara.scene_design import place_design_direction as _place_design

# A sung line needs roughly three seconds, plus a short intro/outro.
SECONDS_PER_SUNG_LINE = 3.25
INTRO_SECONDS = 1.5
OUTRO_SECONDS = 1.5
MIN_CUE_GAP_SECONDS = 2.6
MAX_PROMPT_CHARS = 12_000

CONCISE_RULES = (
    "RULES: Preserve the brief's events, order and ending; add or omit no major event. "
    "Keep each character's face, clothing, accessories, proportions and voice consistent; "
    "show only the listed cast. Keep props identifiable and in place: no unexplained "
    "appearance, disappearance, duplication or teleportation; a held prop is in hand from "
    "the first frame or is picked up visibly. Keep room layout, lighting, weather and screen "
    "direction coherent until a planned change. Plausible movement, contact and gravity; no "
    "floating, clipping, morphing or distorted anatomy. One clear subject per shot; motivated "
    "camera movement only. Every spoken or sung line is audible in order, with the speaker's "
    "mouth visibly opening and closing in lip-sync; never sing or speak with a closed mouth. "
    "No subtitles, captions, lettering, watermarks or text overlays in the picture."
)

STILL_RULES = (
    "RULES: Preserve the brief's events, order and ending; add or omit no major event. "
    "Keep each character's face, clothing, accessories, proportions and voice consistent; "
    "show only the listed cast. Keep props identifiable and in place: no unexplained "
    "appearance, disappearance, duplication or teleportation. Keep layout, lighting, "
    "weather and screen direction coherent until a planned change; weather stays outdoors. "
    "Plausible contact and gravity; no floating, clipping, morphing or distorted anatomy. "
    "One clear subject per scene. Narration is off-screen audio only: no visible narrator, "
    "no character dialogue, no lip-sync, natural closed or gently expressive mouths. "
    "No panels, speech bubbles, subtitles, captions, lettering, watermarks or text overlays. "
    "Proportionate world (character height = 1 unit): door 1.16 tall, house wall 1.52, "
    "roof peak 2.28, mature tree 2.62 with layered canopy, umbrella canopy 0.92 wide with "
    "ribs and scalloped edge gripped by its curved handle; never draw the character taller "
    "than a door or shrink houses/trees to toy size. Layered scenery: background sky/hills, "
    "mid-ground detailed buildings and trees, foreground path/grass/flowers; subject on a "
    "rule-of-thirds focal point. Story arc hook, problem, effort, turn, resolution; emotion "
    "and action match each beat."
)


def sung_lines(text: str) -> list[str]:
    """Quoted multi-line verse (rhyme/song) from a brief, if present."""
    text = str(text or "")
    if not re.search(r"\b(?:nursery rhyme|rhyme|rhymes|song|sing|sings|singing|chorus|poem)\b", text, re.I):
        return []
    blocks = re.findall(r'[“"]([^“”"]+)[”"]', text, re.S)
    candidates = [
        [line.strip(" ,.!?") for line in block.splitlines() if line.strip(" ,.!?")]
        for block in blocks
    ]
    lines = max(candidates, key=len, default=[])
    return lines if len(lines) >= 2 else []


def minimum_sung_duration(lines: list[str]) -> int:
    if not lines:
        return 0
    return math.ceil(INTRO_SECONDS + len(lines) * SECONDS_PER_SUNG_LINE + OUTRO_SECONDS)


def truncate_sentence(text: str, limit: int) -> str:
    """Cap text at a sentence/line boundary; never cut mid-word."""
    text = str(text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[:limit]
    boundary = max(cut.rfind(". "), cut.rfind(".\n"), cut.rfind("\n"), cut.rfind("; "))
    if boundary >= limit // 3:
        return cut[:boundary + 1].strip()
    space = cut.rfind(" ")
    return (cut[:space] if space > 0 else cut).strip()


def dialogue_timing_issues(dialogues: list[dict], *, sung: bool = False) -> list[str]:
    """Cues too close together cannot be sung/spoken intelligibly."""
    issues = []
    cues = sorted(
        (float(c["time_seconds"]), str(c.get("text") or ""))
        for c in dialogues or []
        if isinstance(c, dict) and c.get("text") and c.get("time_seconds") is not None
    )
    minimum = MIN_CUE_GAP_SECONDS if sung else 1.2
    for (at, text), (next_at, _next) in zip(cues, cues[1:]):
        if next_at - at < minimum:
            issues.append(
                f"dialogue timing: {text!r} at {at:.2f}s has only "
                f"{next_at - at:.2f}s before the next line; sung lines need "
                f"at least {minimum:g}s each, in their own shot."
            )
    return issues


def missing_spoken_lines(expected: list[str], observed_text: str) -> list[str]:
    """Expected lines whose words do not appear, in order, in a transcript."""
    words = lambda s: re.findall(r"\w+", str(s).casefold())
    observed = words(observed_text)
    missing, cursor = [], 0
    for line in expected:
        wanted = words(line)
        if not wanted:
            continue
        found = None
        for start in range(cursor, len(observed) - len(wanted) + 1):
            if observed[start:start + len(wanted)] == wanted:
                found = start
                break
        if found is None:
            missing.append(line)
        else:
            cursor = found + len(wanted)
    return missing


def dedupe_sentences(text: str) -> str:
    """Drop exact repeated sentences (configured descriptions often repeat)."""
    parts = re.split(r"(?<=[.!?])\s+", str(text or "").strip())
    seen, kept = set(), []
    for part in parts:
        key = part.strip().casefold()
        if key and key not in seen:
            seen.add(key)
            kept.append(part.strip())
    return " ".join(kept)


# --- Generic continuity helpers (brief/character/UI driven only) ---

_AGE_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
              "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}


def character_age(text: str) -> int | None:
    text = str(text or "").casefold()
    match = re.search(r"\b(\d{1,2})\s*(?:years?\s*old|year-old|yo)\b", text)
    if match:
        return int(match.group(1))
    match = re.search(r"\b(" + "|".join(_AGE_WORDS) + r")\s+years?\s+old\b", text)
    return _AGE_WORDS[match.group(1)] if match else None


def full_character_identity(text: str, limit: int = 2400) -> str:
    """Full identity once; appearance/clothing/accessory sentences survive caps."""
    text = dedupe_sentences(text)
    if len(text) <= limit:
        return text
    sentences = re.split(r"(?<=[.!?])\s+", text)
    keep = [s for s in sentences if re.search(
        r"cloth|wear|shirt|dress|trouser|shorts|skirt|jacket|uniform|accessor|"
        r"jewel|hat|glasses|shoe|footwear|hair|face|skin|eyes|proportions|build|graphic|lettering",
        s, re.I)]
    head = truncate_sentence(text, max(200, limit - sum(len(s) + 1 for s in keep)))
    return dedupe_sentences(head + " " + " ".join(keep))[:limit]


# Fixed set features whose position/colour must be established once and
# reused. This is a generic set-dressing vocabulary, not story content:
# a feature is only locked when the brief/plan itself mentions it.
_FIXED_FEATURES = (
    "door", "window", "bed", "table", "desk", "chair", "sofa", "shelf",
    "bookshelf", "rug", "counter", "stove", "sink", "wardrobe", "lamp",
    "tree", "path", "gate", "fence", "bridge", "vehicle", "boat",
)
_COLOURS = (r"(pale[- ]blue|light blue|dark blue|blue|white|cream|ivory|green|red|"
            r"brown|oak|wooden|black|grey|gray|yellow|orange|pink|purple|silver|gold)")


def _feature_colour(texts, feature):
    for text in texts:
        m = re.search(_COLOURS + r"[^.]{0,30}\b" + feature + r"\b", text, re.I)
        if m:
            return m.group(1).casefold()
    return None


def locked_environment(environment: str, shots: list[dict]) -> str:
    """Establish every fixed feature the plan uses, from the first frame.

    Features mentioned only in later shots are added to the environment
    lock (without inventing colour/position); colours are unified to the
    first mention so a feature never changes colour between shots.
    """
    env = dedupe_sentences(environment)
    texts = [env] + [" ".join(str(s.get(k) or "") for k in ("action", "staging", "environment"))
                     for s in shots or [] if isinstance(s, dict)]
    additions = []
    for feature in _FIXED_FEATURES:
        if not any(re.search(r"\b" + feature + r"\b", t, re.I) for t in texts):
            continue
        if not re.search(r"\b" + feature + r"\b", env, re.I):
            colour = _feature_colour(texts, feature)
            label = f"the {colour} {feature}" if colour else f"the {feature}"
            additions.append(
                f"{label.capitalize()} is present from the first frame in the same "
                f"position and appearance as in every later shot.")
    if additions:
        env = (env + " " + " ".join(additions)).strip()
    return env


def unify_feature_colours(text: str, shots: list[dict]) -> str:
    """One colour per fixed feature across all shots (first mention wins)."""
    texts = [" ".join(str(s.get(k) or "") for k in ("action", "staging", "environment"))
             for s in shots or [] if isinstance(s, dict)]
    out = str(text or "")
    for feature in _FIXED_FEATURES:
        colour = _feature_colour(texts, feature)
        if colour:
            out = re.sub(_COLOURS + r"(\s+" + feature + r"\b)", colour + r"\2", out, flags=re.I)
    return out


_HAND_STATES = (
    (r"\bboth hands\b", "both hands"),
    (r"\bright hand\b", "right hand"),
    (r"\bleft hand\b", "left hand"),
    (r"\bunder (?:his|her|their) (right|left) arm\b", "under the arm"),
    (r"\bto (?:his|her|their) side\b|\bat (?:his|her|their) side\b", "one hand at the side"),
    (r"\bon (?:his|her|their) (?:back|shoulder)\b", "on the back/shoulder"),
)
_PROP_STOP = {"a", "an", "the", "his", "her", "their", "it", "them", "to", "and", "with",
              "while", "as", "in", "on", "at", "toward", "towards", "into", "from",
              "by", "off", "onto", "upon", "past", "across", "along", "around",
              "through", "over", "under", "beside", "behind", "near", "per", "via"}


def _held_props(text: str) -> list[tuple[int, str, str]]:
    """(position, prop, hand-state) mentions parsed generically from action text."""
    found = []
    for pattern, label in _HAND_STATES:
        for m in re.finditer(pattern, text, re.I):
            before = text[max(0, m.start() - 90):m.start()]
            noun = re.findall(r"[A-Za-z][\w-]*", before)
            noun = [w for w in noun if w.casefold() not in _PROP_STOP
                    and w.casefold() not in {"holds", "holding", "carries", "carrying",
                                             "clutching", "gripping", "hugging", "then", "now"}]
            clause = before.rsplit(",", 1)[-1]
            prop = "it" if re.search(r"\bit\b", clause, re.I) else \
                (noun[-1].casefold() if noun else "held object")
            found.append((m.start(), prop, label))
    for m in re.finditer(r"\b(?:holding|holds|carrying|carries|clutching|gripping|hugging|hugs|shifts|shifted|moves|moved|takes|took|picks|picked)\s+"
                         r"(?:a|an|the|his|her|their)?\s*([A-Za-z][\w-]*(?:\s+[A-Za-z][\w-]*){0,2})",
                         text, re.I):
        words = []
        for w in m.group(1).split():
            if w.casefold() in _PROP_STOP or w.casefold() in {"under", "over", "beside", "behind"}:
                break
            words.append(w)
        if words:
            found.append((m.start(), words[-1].casefold(), "held"))
    found = sorted(found)
    explicit = [prop for _at, prop, state in found
                if state == "held" and prop not in {"held object", "it", "them"}]
    if explicit:
        found = [(at, explicit[-1] if prop in {"held object", "it", "them"} else prop, state)
                 for at, prop, state in found]
    return found


_PROP_EVENT_RE = re.compile(
    r"\b(?P<verb>holding|holds|hold|carrying|carries|carry|clutching|"
    r"gripping|hugging|hugs|drops?|dropped|puts?\s+down|places?|placed|"
    r"sets?\s+down|picks?\s+up|picked\s+up|grabs?|grabbed|takes?|took|"
    r"throws?|threw|kicks?|kicked)\s+"
    r"(?:a|an|the|his|her|their|one)?\s*"
    r"(?P<prop>[A-Za-z][\w-]*(?:\s+[A-Za-z][\w-]*){0,2})", re.I)
_HELD_VERBS = {"holding", "holds", "hold", "carrying", "carries", "carry",
               "clutching", "gripping", "hugging", "hugs"}
_PICKUP_VERBS = {"pick up", "picks up", "picked up", "grab", "grabs",
                 "grabbed", "take", "takes", "took"}
_RELEASE_VERBS = {"drop", "drops", "dropped", "put down", "puts down",
                  "place", "places", "placed", "set down", "sets down",
                  "throw", "throws", "threw", "kick", "kicks", "kicked"}
_OPENABLES = ("door", "gate", "window", "lid", "box", "book", "umbrella")


def _prop_events(text: str) -> list[tuple[int, str, str]]:
    """(position, prop head, held|picked|released) in action order."""
    events = []
    for match in _PROP_EVENT_RE.finditer(str(text or "")):
        verb = re.sub(r"\s+", " ", match.group("verb").casefold())
        prop = _physical_prop(match.group("prop").split())
        if not prop or prop.split()[-1] in _SETTING_CATEGORIES["place"]:
            continue
        kind = ("held" if verb in _HELD_VERBS else
                "picked" if verb in _PICKUP_VERBS else "released")
        events.append((match.start(), prop.split()[-1], kind))
    return events


def _openable_events(text: str) -> list[tuple[int, str, str]]:
    """(position, openable, open|closed|opens|closes) in action order."""
    events = []
    lowered = str(text or "").casefold()
    for item in _OPENABLES:
        for match in re.finditer(
                r"\b(?:opens?|opening|opened)\s+(?:the\s+|a\s+)?" +
                item + r"\b|\b" + item + r"\s+(?:opens|swings open)\b",
                lowered):
            events.append((match.start(), item, "opens"))
        for match in re.finditer(
                r"\b(?:closes?|closing|closed)\s+(?:the\s+|a\s+)?" +
                item + r"\b|\b" + item + r"\s+(?:closes|swings shut)\b",
                lowered):
            events.append((match.start(), item, "closes"))
        for match in re.finditer(
                r"\bopen\s+" + item + r"\b|\b" + item +
                r"\s+(?:is|stands|stays|remains)\s+open\b", lowered):
            events.append((match.start(), item, "open"))
        for match in re.finditer(
                r"\bclosed\s+" + item + r"\b|\b" + item +
                r"\s+(?:is|stands|stays|remains)\s+closed\b", lowered):
            events.append((match.start(), item, "closed"))
    return sorted(events)


def continuity_corrections(shots: list[dict], brief: str = "") -> dict[int, str]:
    """Visible-change corrections for prop/openable state continuity.

    Generic state machine over the plan's own action text: a prop
    that was dropped/put down cannot be held again without a visible
    pick-up, a held prop cannot rest somewhere without a visible
    put-down, and a door/gate/window cannot change between open and
    closed without the visible opening/closing action. Each
    correction is one explicit sentence for that shot.
    """
    notes: dict[int, list[str]] = {}
    prop_state: dict[str, str] = {}
    # An openable the brief itself starts open needs no opening action.
    openable_state: dict[str, str] = {
        item: "open" for item in _OPENABLES if re.search(
            r"\bopen\s+" + item + r"\b|\b" + item +
            r"\s+(?:is|stands)\s+open\b", str(brief or ""), re.I)}
    for index, shot in enumerate(shots or []):
        if not isinstance(shot, dict):
            continue
        text = " ".join(str(shot.get(k) or "") for k in ("action", "staging"))
        who = next((str(n) for n in shot.get("characters") or [] if n),
                   "The character")
        for _at, prop, kind in _prop_events(text):
            previous = prop_state.get(prop)
            if kind == "held" and previous == "released":
                notes.setdefault(index, []).append(
                    f"Prop continuity: {who} visibly picks up the {prop} "
                    f"again before holding it; the {prop} is never both "
                    f"dropped and held at the same time.")
            elif kind == "released" and previous == "held":
                pass  # a visible release of a held prop is coherent
            prop_state[prop] = "released" if kind == "released" else "held"
        # A prop resting somewhere after being held needs a put-down.
        for match in re.finditer(
                r"\bthe\s+([a-z][\w-]*)\s+(?:rests|sits|lies)\s+"
                r"(?:on|in|beside|near|at)\b", text.casefold()):
            prop = match.group(1)
            if prop_state.get(prop) == "held" and not any(
                    head == prop and kind == "released"
                    for _a, head, kind in _prop_events(text)):
                notes.setdefault(index, []).append(
                    f"Prop continuity: {who} visibly puts the {prop} "
                    f"down before it rests there; it does not leave the "
                    f"hand by itself.")
            if prop in prop_state:
                prop_state[prop] = "released"
        for _at, item, kind in _openable_events(text):
            previous = openable_state.get(item)
            if kind == "open" and previous != "open":
                notes.setdefault(index, []).append(
                    f"State continuity: the {item} was closed until "
                    f"this shot; {who} visibly opens the {item} on "
                    f"camera and it stays open for the rest of the "
                    f"shot.")
            elif kind == "closed" and previous == "open":
                notes.setdefault(index, []).append(
                    f"State continuity: the {item} was open until this "
                    f"shot; {who} visibly closes the {item} on camera "
                    f"and it stays closed for the rest of the shot.")
            openable_state[item] = ("open" if kind in {"open", "opens"}
                                    else "closed")
    return {index: " ".join(dict.fromkeys(sentences))
            for index, sentences in notes.items()}


def prop_transfer_notes(shots: list[dict], brief: str = "") -> dict[int, str]:
    """One consistent held-prop state per shot; visible transfer on change.

    Generic: works for any held object named in the plan. When a shot
    states several hand states for one prop, the last is the end state
    and a single continuous transfer is required (no contradictory
    simultaneous states). Prop drop/pick-up and door/gate/window
    open/closed continuity corrections are included, so every render
    path carries the same state locks.
    """
    notes, previous = {}, {}
    for index, shot in enumerate(shots or []):
        text = " ".join(str(shot.get(k) or "") for k in ("action", "staging"))
        by_prop: dict[str, list[str]] = {}
        for _at, prop, state in _held_props(text):
            if state != "held":
                by_prop.setdefault(prop, []).append(state)
        for prop, states in by_prop.items():
            states = [s for i, s in enumerate(states) if i == 0 or s != states[i - 1]]
            end_state = states[-1]
            start_state = previous.get(prop, states[0])
            if len(states) > 1 or (prop in previous and end_state != previous[prop]):
                note = (f"Prop state lock: the {prop} moves in one continuous visible "
                        f"transfer from {start_state} to {end_state} and stays in "
                        f"{end_state} for the rest of this shot; it never jumps "
                        f"between hands or appears in two places.")
                notes[index] = (notes[index] + " " + note) if index in notes else note
            previous[prop] = end_state
    for index, correction in continuity_corrections(shots, brief).items():
        existing = " ".join(str(shots[index].get(k) or "")
                            for k in ("action", "staging"))
        if "continuity:" in existing.casefold():
            continue
        notes[index] = (notes[index] + " " + correction) \
            if index in notes else correction
    return notes


_BEDS = {"rain", "wind", "water", "fire", "room", "traffic", "birds", "insects", "leaves"}
_WEATHER_SUPPRESSED = {"birds", "insects"}  # not audible over rain/thunder


def clean_sound_mix(cues: list[dict], shots: list[dict],
                    dialogue_windows: list[tuple[float, float]] | None = None,
                    brief: str = "") -> list[dict]:
    """At most two simultaneous ambient beds; speech/lyrics stay on top.

    Generic rules: weather beds suppress fair-weather beds unless the
    brief explicitly requests them; beds overlapping dialogue drop to
    soft; movement sounds start when the movement starts.
    """
    cleaned = [dict(c) for c in cues or [] if isinstance(c, dict)
               and c.get("start_seconds") is not None and c.get("end_seconds") is not None]
    brief_l = str(brief or "").casefold()
    weather = any(c.get("sound") in {"rain", "thunder"} for c in cleaned)
    if weather:
        cleaned = [c for c in cleaned if c.get("sound") not in _WEATHER_SUPPRESSED
                   or re.search(r"\b" + c["sound"] + r"\b", brief_l)]
    # Cap simultaneous beds at two.  Weather beds win over generic
    # room/water beds (a stated rain bed must never be crowded out by
    # a longer room tone), then earliest/longest.
    _bed_priority = {"rain": 0, "thunder": 0, "wind": 1, "room": 2}
    beds = sorted((c for c in cleaned if c.get("sound") in _BEDS),
                  key=lambda c: (_bed_priority.get(c.get("sound"), 3),
                                 float(c["start_seconds"]),
                                 -(float(c["end_seconds"]) - float(c["start_seconds"]))))
    kept_beds = []
    for cue in beds:
        start, end = float(cue["start_seconds"]), float(cue["end_seconds"])
        overlapping = [k for k in kept_beds
                       if float(k["start_seconds"]) < end and float(k["end_seconds"]) > start]
        if len(overlapping) >= 2:
            continue
        if overlapping and cue.get("level") in {"medium", "strong"}:
            cue["level"] = "soft"
        kept_beds.append(cue)
    cleaned = [c for c in cleaned if c.get("sound") not in _BEDS] + kept_beds
    for cue in cleaned:
        if cue.get("sound") in _BEDS and dialogue_windows and cue.get("level") in {"medium", "strong"}:
            if any(float(cue["start_seconds"]) < d_end and float(cue["end_seconds"]) > d_start
                   for d_start, d_end in dialogue_windows):
                cue["level"] = "soft"
    # Footsteps cover the full movement: from when the walk/run starts
    # until it ends, across contiguous movement shots. A cue that
    # stops mid-walk is extended, never left as a silent tail.
    movement = [s for s in shots or [] if isinstance(s, dict)
                and s.get("start_seconds") is not None
                and re.search(r"\b(walk|walks|walking|run|runs|running|"
                              r"jog|jogs|jogging|steps|stepping)\b",
                              str(s.get("action") or ""), re.I)]
    for cue in cleaned:
        if cue.get("sound") != "footsteps" or not movement:
            continue
        overlapping = [s for s in movement
                       if float(s["start_seconds"]) < float(cue["end_seconds"])
                       and float(s["end_seconds"]) > float(cue["start_seconds"])]
        if not overlapping:
            overlapping = movement[:1]
        first = overlapping[0]
        action = str(first.get("action") or "")
        lead = 1.0 if re.search(
            r"\b(turn|turns|bounce|bounces|stand|stands|rise|rises|"
            r"shift|shifts|pick|picks|put|puts)\b[^.]*\b(walk|run|step)",
            action, re.I) else 0.3
        move_start = float(first["start_seconds"]) + lead
        if float(cue["start_seconds"]) > move_start:
            cue["start_seconds"] = round(move_start, 2)
        move_end = max(float(s["end_seconds"]) for s in overlapping)
        if float(cue["end_seconds"]) < move_end:
            cue["end_seconds"] = round(move_end, 2)
    # Ambient beds are contiguous: the same bed resuming after a gap
    # with no planned stop/change in between is one continuous bed,
    # not a disappearance and return. Adjacent cues merge too.
    stop_re = re.compile(
        r"\b(rain stops|stops raining|sun comes out|clouds? clear|"
        r"wind drops|storm passes|goes indoors|comes indoors|"
        r"goes outside|steps outside)\b", re.I)
    merged = []
    for cue in sorted(cleaned, key=lambda c: (str(c.get("sound")),
                                               float(c["start_seconds"]))):
        if merged and merged[-1].get("sound") == cue.get("sound") and \
                cue.get("sound") in _BEDS | {"footsteps"}:
            previous = merged[-1]
            gap_start = float(previous["end_seconds"])
            gap_end = float(cue["start_seconds"])
            gap_text = " ".join(
                str(s.get(k) or "") for s in shots or []
                if isinstance(s, dict)
                and s.get("start_seconds") is not None
                and float(s["start_seconds"]) < gap_end
                and float(s["end_seconds"]) > gap_start
                for k in ("action", "staging", "lighting"))
            if gap_end <= gap_start + 0.05 or not stop_re.search(gap_text):
                previous["end_seconds"] = max(
                    gap_start, float(cue["end_seconds"]))
                if "soft" in {previous.get("level"), cue.get("level")}:
                    previous["level"] = "soft"
                continue
        merged.append(dict(cue))
    return sorted(merged, key=lambda c: float(c["start_seconds"]))


def adjust_dialogue_cues(shots: list[dict], duration: float, *, sung: bool = False) -> list[dict]:
    """Cues offset from cuts with a breath; outro tail at most ~1.5s.

    Returns copies; cue order/speakers/text are preserved. A cue placed
    exactly on a shot boundary moves inside its shot; if the final line
    would leave a long silent tail, cues shift later within their shots.
    """
    shots = [dict(s, dialogue=[dict(d) for d in s.get("dialogue") or []]) for s in shots or []]
    cues = [(shot, cue) for shot in shots for cue in shot["dialogue"]]
    if not cues:
        return shots
    for shot, cue in cues:
        start, end = float(shot["start_seconds"]), float(shot["end_seconds"])
        at = float(cue["time_seconds"])
        if at <= start + 0.05 and end - start > 1.0:
            at = start + min(0.5, (end - start) * 0.15)
        cue["time_seconds"] = round(min(at, max(start, end - 0.3)), 2)
    last_shot, last_cue = cues[-1]
    words = max(1, len(str(last_cue.get("text") or "").split()))
    line_seconds = max(2.6, words / 1.6) if sung else max(1.0, words / 2.4)
    tail = float(duration) - (float(last_cue["time_seconds"]) + line_seconds)
    if tail > 1.5:
        shift = tail - 1.5
        for shot, cue in cues:
            if shot is not last_shot:
                continue
            room = float(shot["end_seconds"]) - 0.3 - float(cue["time_seconds"])
            cue["time_seconds"] = round(float(cue["time_seconds"]) + max(0.0, min(shift, room)), 2)
    return shots


def resolve_voice_line(name: str, identity: str, voice_name: str, voice_description: str) -> str:
    """Voice from character data/UI settings; age in identity wins conflicts."""
    age = character_age(identity)
    if age is not None and age < 12:
        return (f"Voice: clear natural {age}-year-old child voice matching {name}; "
                f"do not use an adult voice profile.")
    if voice_name or voice_description:
        return f"Voice: {voice_name or 'unspecified'}; {voice_description}".rstrip("; ")
    return ""


# --- Generic brief extraction, fallback planning and quality gate ---
#
# Everything below is driven only by the brief text, the selected
# character data and UI settings passed in by the caller. No character,
# story, prop or lyric is hardcoded: setting, props, emotions and
# actions are parsed from whatever brief the user wrote, so the same
# code path serves a rhyme, a cooking demo, a boat scene or a classroom.

_PLACEHOLDER_PHRASES = (
    "setting described in the brief",
    "described in the brief",
    "as described in the brief",
    "the brief's setting",
    "matching the brief's setting",
    "location from the brief",
)

# Generic emotion vocabulary: a word is only used when the brief or the
# spoken line itself contains it (or a close synonym below).
_EMOTIONS = (
    ("pleading", r"\b(go away|please stop|no more|leave me|stop it)\b"),
    ("sad", r"\b(sad|sadly|unhappy|cry|crying|tears?|lonely|miss(?:es|ing)?|sorry)\b"),
    ("hopeful", r"\b(again|tomorrow|hope|hopes|wish|wishes|soon|come back|return)\b"),
    ("eager", r"\b(want|wants|wanted|play|playing|let'?s|hurry|excited|eager)\b"),
    ("happy", r"\b(happy|happily|joy|joyful|smile|smiling|laugh|laughing|delighted|cheerful)\b"),
    ("anxious", r"\b(afraid|scared|frightened|worried|nervous|anxious|fear)\b"),
    ("angry", r"\b(angry|furious|cross|annoyed|shouts?|shouting)\b"),
    ("surprised", r"\b(surprised|surprise|astonished|amazed|wow|gasp)\b"),
    ("curious", r"\b(why|wonder|wonders|wondering|curious|curiously)\b"),
    ("determined", r"\b(will|must|never give up|try again|keep going|brave|bravely)\b"),
    ("calm", r"\b(calm|calmly|quiet|quietly|gentle|gently|peaceful|softly)\b"),
)
_EMOTION_PHASES = ("attentive", "engaged", "expressive", "resolved")

_META_SENTENCE = re.compile(
    r"\b(prompt|video|brief|nursery rhyme|rhyme|song|poem|lyrics?)\b", re.I)
_META_VERB = re.compile(
    r"^\s*(i want|i need|please|create|make|give me|generate|write|show me|"
    r"produce|prepare|design)\b", re.I)
_LOCATIVE = re.compile(
    r"\b(in|at|inside|outside|near|beside|under|behind|by|on)\s+"
    r"((?:a|an|the|his|her|their|one)\s+)?"
    r"([A-Za-z][\w-]*(?:\s+[A-Za-z][\w-]*){0,4})", re.I)
_LOCATIVE_STOP = {
    "is", "are", "was", "were", "stands", "stand", "sits", "sit", "looks",
    "look", "sees", "see", "wants", "want", "becomes", "become", "holding",
    "holds", "with", "and", "then", "while", "as", "to", "who", "that",
    "morning", "evening", "night", "day", "afternoon", "first", "last",
    "once", "twice", "home", "school", "work",
    # Meta-instruction words are never a place: "in Muse AI", "in the
    # poem", "in this video" must not become the environment.
    "muse", "ai", "prompt", "video", "poem", "rhyme", "song", "lyrics",
    "lines", "line", "these", "those", "this", "that", "it", "them",
    "of", "for", "from", "about",
}
_META_PHRASES = (
    "muse ai", "give me a prompt", "give me a detailed prompt",
    "detailed prompt", "these lines", "lines in the poem",
    "in the poem", "create a video", "make a video",
    "nursery rhyme video", "video prompt",
)
_TIME_WORDS = {"morning", "evening", "night", "afternoon", "dawn", "dusk",
               "sunrise", "sunset", "midday", "noon"}
_PROP_PATTERN = re.compile(
    r"\b(?:with|holding|holds|carrying|carries|using|uses|picks?\s+up|"
    r"picked\s+up|grabs?|grabbed|takes?|took|clutching|gripping|hugging|"
    r"drops?|dropped|puts?\s+down|places?|placed|sets?\s+down|throws?|kicks?)\s+"
    r"(?:a|an|the|his|her|their|one)?\s*"
    r"([A-Za-z][\w-]*(?:\s+[A-Za-z][\w-]*){0,2})", re.I)
_PROP_STOP = {
    "and", "then", "while", "as", "in", "on", "at", "to", "from", "into",
    "toward", "towards", "beside", "behind", "under", "over", "near",
    "becomes", "looks", "smiles", "walks", "runs", "stands", "sits",
    "sings", "says", "carefully", "gently", "slowly", "quickly",
    # "with a ball, of these" -> the prop is the ball, not "ball of these".
    "of", "these", "those", "this", "that", "it", "them", "for", "about",
    "who", "which", "where", "when", "because", "so", "but", "or",
    # Trailing prepositions are never part of the prop: "holding a red
    # ball by the window" is the ball, not a "ball by".
    "by", "off", "onto", "upon", "past", "across", "along", "around",
    "through", "per", "via",
}



# --- Cast grounding, species staging and audio-intent rules --------------
# Generic vocabularies only: a label is used solely when the brief,
# selected character data or UI settings themselves ground it.
_ANIMALS = {
    "cat", "dog", "bird", "horse", "cow", "goat", "sheep", "pig", "rabbit",
    "mouse", "rat", "fox", "wolf", "bear", "lion", "tiger", "elephant",
    "monkey", "deer", "duck", "chicken", "hen", "rooster", "fish", "frog",
    "turtle", "snake", "butterfly", "bee", "owl", "penguin", "donkey",
    "camel", "buffalo", "squirrel", "pigeon", "crow", "parrot", "kitten",
    "puppy", "lamb", "calf", "cub",
}
_HUMAN_ROLES = {
    "man", "woman", "boy", "girl", "child", "baby", "person", "chef",
    "teacher", "student", "doctor", "nurse", "farmer", "baker", "driver",
    "singer", "dancer", "artist", "mother", "father", "grandmother",
    "grandfather", "grandma", "grandpa", "sister", "brother", "friend",
    "shopkeeper", "vendor", "worker", "officer", "guard", "priest",
    "fisherman", "gardener", "librarian", "scientist", "athlete",
}
_NARRATOR_RE = re.compile(r"\b(narrator|narration|voice[ -]?over)\b", re.I)
_NO_DIALOGUE_RE = re.compile(
    r"\b(no|without|never)\s+(?:any\s+)?(dialogue|dialog|speech|speaking|"
    r"narration|narrator|voice[ -]?over|spoken (?:words|lines))\b|"
    r"\bsilent (?:scene|video|clip)\b", re.I)
_WEATHER_TERMS = ("rain", "cloud", "storm", "snow", "fog", "thunder",
                  "lightning", "hail")


def is_narrator_name(name: str) -> bool:
    return bool(_NARRATOR_RE.search(str(name or "")))


def brief_forbids_dialogue(topic: str) -> bool:
    return bool(_NO_DIALOGUE_RE.search(str(topic or "")))


def cast_kind(name: str = "", identity: str = "") -> str:
    """voice-only / animal / human, from name + character data only."""
    text = f"{name} {identity}".casefold()
    if is_narrator_name(name) or re.search(
            r"\b(off[- ]screen voice|voice only|voice-over only)\b", text):
        return "voice-only"
    words = set(re.findall(r"[a-z]+", text))
    if words & _ANIMALS:
        return "animal"
    return "human"


def _thin_identity(name: str, identity: str) -> bool:
    text = re.sub(r"\W+", " ", str(identity or "").casefold()).strip()
    if not text or len(text.split()) <= 3:
        return True
    return text in {re.sub(r"\W+", " ", str(name or "").casefold()).strip(),
                    "voice", "narrator voice"} or text.split()[-1:] == ["voice"] \
        and len(text.split()) <= 4


def meaningful_identity(name: str, identity: str, topic: str = "") -> str:
    """Bible entry from data/brief, or a consistency identity; never a
    bare species/voice label and never invented traits."""
    identity = clean_meta_text(identity or "")
    kind = cast_kind(name, identity)
    label = str(name or "").strip()
    if kind == "voice-only":
        return "Off-screen voice only; never depicted."
    if not _thin_identity(label, identity):
        return identity
    species = next((w for w in re.findall(r"[a-z]+", f"{label} {identity}".casefold())
                    if w in _ANIMALS), "")
    role = next((w for w in re.findall(r"[a-z]+", f"{label} {identity}".casefold())
                 if w in _HUMAN_ROLES), "")
    prefix = (identity.rstrip(".") + ". ") if identity and \
        identity.casefold() not in {label.casefold(), species, role} else ""
    if kind == "animal":
        subject = f"The unnamed {species}" if label.casefold().startswith("the ") \
            else label
        return (f"{prefix}{subject} from the brief; keep the same size, coat "
                f"colour and markings, proportions and species anatomy in "
                f"every shot. It moves and reacts with its paws, body, head, "
                f"ears and tail as appropriate for its species, never with "
                f"hands, fingers or a human posture.")
    if label.casefold().startswith("the ") and role:
        return (f"{prefix}The unnamed {role} from the brief; keep the same "
                f"face, hair, clothing, proportions and accessories in "
                f"every shot, with natural human expression, posture and "
                f"hand movement.")
    return (f"{prefix}{label}, as named in the brief or selected cast; keep "
            f"the same face, hair, clothing, proportions and accessories in "
            f"every shot, with natural human expression, posture and hand "
            f"movement.")


def _brief_subjects(topic: str) -> list[dict]:
    """Unnamed animals/roles and confirmed proper names in the brief."""
    text = str(topic or "")
    found = []  # (position, member)
    for match in re.finditer(r"\b(?:a|an|the|one|two|three)\s+"
                             r"(?:[a-z]+[- ])?(" + "|".join(
                                 sorted(_ANIMALS | _HUMAN_ROLES)) + r")s?\b",
                             text, re.I):
        word = match.group(1).casefold()
        if word in _ANIMALS or word in _HUMAN_ROLES:
            kind = "animal" if word in _ANIMALS else "human"
            found.append((match.start(), {
                "name": f"the {word}", "kind": kind,
                "visual_identity": meaningful_identity(f"the {word}", word, text),
                "dialogue_style": ""}))
    # Proper names: capitalised mid-sentence (verse lines included).
    stop = {"i", "rain", "sun", "morning", "evening", "night", "monday",
            "tuesday", "wednesday", "thursday", "friday", "saturday",
            "sunday", "january", "february", "march", "april", "may",
            "june", "july", "august", "september", "october", "november",
            "december", "muse", "ai"}
    for match in re.finditer(r"(?<![.!?\n]\s)(?<!^)\b([A-Z][a-z]{1,30})\b", text):
        name = match.group(1)
        if name.casefold() in stop or name.casefold() in _ANIMALS | _HUMAN_ROLES:
            continue
        # A capital right after an opening quote may be a sentence start.
        if match.start() > 0 and text[match.start() - 1] in "\"“":
            continue
        found.append((match.start(), {
            "name": name, "kind": "human",
            "visual_identity": meaningful_identity(name, "", text),
            "dialogue_style": ""}))
    cast, seen = [], set()
    for _at, member in sorted(found, key=lambda item: item[0]):
        key = member["name"].casefold()
        if key not in seen:
            seen.add(key)
            cast.append(member)
    return cast


def derive_cast(topic: str, selected=None, model_cast=None):
    """Closed cast from selected characters, else the brief itself.

    Returns (visible_cast, name_map). Model-proposed names that the
    brief/selected cast do not ground are mapped to the unnamed brief
    subject they describe (by species/role) or dropped; a narrator is
    never a visible cast member.
    """
    name_map: dict[str, str | None] = {}
    cast = []
    for item in selected or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name or is_narrator_name(name):
            if name:
                name_map[name.casefold()] = None
            continue
        identity = str(item.get("visual_identity") or
                       item.get("description") or item.get("identity") or "")
        cast.append({"name": name, "kind": cast_kind(name, identity),
                     "visual_identity": meaningful_identity(name, identity, topic),
                     "dialogue_style": str(item.get("dialogue_style") or "")})
    selected_cast = bool(cast)
    if not cast:
        cast = _brief_subjects(topic)
    by_key = {c["name"].casefold(): c for c in cast}
    if selected_cast:
        # The gallery selection is authoritative. A different proper
        # name in the brief is the story role the user is recasting,
        # not a hard-coded character: map it to the sole selected
        # character so plan text, shots and dialogue follow the switch.
        # With several selected characters, only an exact selected name
        # is grounded; other brief names are dropped for user mapping.
        for subject in _brief_subjects(topic):
            key = subject["name"].casefold()
            if key in by_key or subject["name"].casefold().startswith("the "):
                continue
            name_map[key] = cast[0]["name"] if len(cast) == 1 else None
    for item in model_cast or []:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        identity = str(item.get("identity") or item.get("visual_identity") or "")
        if is_narrator_name(name):
            name_map[name.casefold()] = None
            continue
        if name.casefold() in by_key:
            member = by_key[name.casefold()]
            # A selected gallery identity is authoritative: planner
            # prose must never overwrite its age/build/face/clothing.
            # Only a brief-derived cast member may be enriched.
            if not selected_cast and (
                    _thin_identity(member["name"], member["visual_identity"]) or
                    not _thin_identity(name, identity)):
                member["visual_identity"] = meaningful_identity(
                    member["name"], identity or member["visual_identity"], topic)
            name_map[name.casefold()] = member["name"]
            continue
        words = set(re.findall(r"[a-z]+", f"{name} {identity}".casefold()))
        subject = next((c for c in cast
                        if c["name"].casefold().startswith("the ")
                        and c["name"].split()[-1] in words), None)
        if subject is not None:
            name_map[name.casefold()] = subject["name"]
            continue
        if selected_cast and len(cast) == 1 and re.search(
                r"\b" + re.escape(name) + r"\b", str(topic or ""), re.I):
            # Brief role recast to the sole selected gallery character.
            name_map[name.casefold()] = cast[0]["name"]
        elif re.search(r"\b" + re.escape(name) + r"\b", str(topic or ""), re.I) \
                and not selected:
            member = {"name": name, "kind": cast_kind(name, identity),
                      "visual_identity": meaningful_identity(name, identity, topic),
                      "dialogue_style": str(item.get("dialogue_style") or "")}
            cast.append(member)
            by_key[name.casefold()] = member
            name_map[name.casefold()] = name
        else:
            # Invented name: not in brief, not selected -> dropped.
            name_map[name.casefold()] = None
    return cast, name_map


def _members_for_text(text: str, cast: list[dict]) -> list[dict]:
    lowered = str(text or "").casefold()
    members = []
    for member in cast:
        name = member["name"].casefold()
        species_or_role = name.split()[-1] if name.startswith("the ") else name
        if re.search(r"\b" + re.escape(species_or_role) + r"s?\b", lowered):
            members.append(member)
    return members


def staging_for(members: list[dict], emotion: str, setting: str = "",
                props=None, speaking: bool = False, elements=None) -> str:
    """Staging from cast + emotion + physical props + named elements.

    Only validated physical props are staged ("the line/surprised/care
    is visible" can never be produced), and named setting elements
    passed in are visibly placed in frame so brief elements are
    staged, not merely mentioned in the environment lock.
    """
    place = f" {setting}" if setting else " within the setting"
    physical = []
    for prop in props or []:
        validated = _physical_prop(str(prop).split())
        if validated and validated not in physical:
            physical.append(validated)
    # A handled prop is not "in its locked place": it is held or
    # resting exactly as the action states. Saying both invites the
    # model to render a second copy at the locked place.
    prop = (f" Exactly one {physical[0]} exists, visible from the "
            f"first frame, held or resting exactly as the action "
            f"states; it never duplicates or moves by itself."
            if physical else "")
    visible = ""
    named = [str(e) for e in elements or []
             if _physical_prop(str(e).split()) or
             str(e).casefold() in _SETTING_WORDS]
    if named:
        visible = (" Visible in frame in their locked positions: " +
                   ", ".join("the " + e for e in named[:14]) + ".")
    if not members:
        return (f"No character is staged in this shot; the objects and "
                f"setting carry the action, foreground and "
                f"background keeping their locked positions."
                f"{prop}{visible}")
    parts = []
    for member in members:
        if member.get("kind") == "animal" or \
                cast_kind(member["name"], member.get("visual_identity", "")) == "animal":
            parts.append(
                f"{member['name'].capitalize()} is placed consistently{place}, "
                f"body, head, ears, tail and paws visible in a natural "
                f"species-appropriate posture, reacting through body "
                f"language; no hands, fingers or human posture")
        else:
            face = "speaking face" if speaking else "face"
            parts.append(
                f"{member['name']} is placed consistently{place}, facing "
                f"the action so the {emotion} expression, {face} and hands "
                f"stay visible")
    return ("; ".join(parts) + "; foreground and background objects keep "
            "their locked positions." + prop + visible)


def camera_for(index: int, total: int, members: list[dict],
               speaking: bool = False) -> str:
    """Per-shot camera: an actual movement verb with start/end framing.

    Framing labels alone ("medium shot") render as a static camera, so
    every shot names its move (push-in, pan, track, arc, pull-back) and
    the framing it starts and ends at.  A speaking/singing face stays
    large and readable; static is never generated here -- it is used
    only when the brief/settings explicitly request it.
    """
    kinds = {m.get("kind") or cast_kind(m["name"], m.get("visual_identity", ""))
             for m in members}
    if index == 0:
        text = _CAMERA_PROGRESSION[0]
    elif index == total - 1 and total > 2:
        text = _CAMERA_PROGRESSION[-1]
    else:
        slot = 1 + (index - 1) % 3
        if slot == 2 and speaking and "human" in kinds:
            text = _CAMERA_PROGRESSION[2]
        elif slot == 3 and "human" in kinds:
            text = _CAMERA_PROGRESSION[3]
        elif slot == 3 and "animal" in kinds:
            text = ("Close reaction shot at the animal's height; the "
                    "camera pushes in slowly from a medium view to a "
                    "close view of its head, ears, body and paws and "
                    "any prop it is near.")
        elif slot == 3:
            text = ("Close shot on the subject and objects carrying the "
                    "action; the camera pushes in slowly from a medium "
                    "view to a close view, setting recognisable behind "
                    "them.")
        else:
            text = _CAMERA_PROGRESSION[1]
    if speaking and "face" not in text.casefold():
        text += (" The speaking face stays large, unobstructed and "
                 "readable, mouth visible throughout.")
    return text

def phase_for(index: int, total: int, members: list[dict]) -> str:
    kinds = {m.get("kind") or cast_kind(m["name"], m.get("visual_identity", ""))
             for m in members}
    slot = 0 if index == 0 else -1 if index == total - 1 and total > 2 \
        else 1 + (index - 1) % 2
    if "human" in kinds:
        return _PHASE_ACTIONS[slot]
    if "animal" in kinds:
        return (
            "The beat opens on the established position; the animal "
            "settles naturally and turns its head toward its focus.",
            "The animal reacts and shifts its weight naturally, paws, "
            "ears and tail moving with the action.",
            "The animal moves toward the focus of the beat, head, ears "
            "and body language changing with the meaning.",
            "The animal settles into the closing mood and holds the "
            "final position for the outro.",
        )[slot]
    return (
        "The beat opens on the established arrangement of objects.",
        "The objects and light change only as the described action "
        "requires, with plausible contact and gravity.",
        "Attention moves to the focus of the beat; nothing appears or "
        "moves without a visible cause.",
        "The scene settles into its closing arrangement and holds it "
        "for the outro.",
    )[slot]


_PLACEMENT_VERBS = r"(?:placed|put|set|served|laid|positioned)"


def sanitize_visual_text(text: str, members: list[dict], cast=None,
                         name_map=None) -> str:
    """Rewrite invented-name, narrator, disembodied-hand, actor-less
    placement and animal-anatomy defects deterministically."""
    out = clean_meta_text(text or "")
    for invented, label in (name_map or {}).items():
        if label:
            out = re.sub(r"\b" + re.escape(invented) + r"\b",
                         label, out, flags=re.I)
            out = re.sub(r"\b" + re.escape(label) + r"'s\b",
                         label + "'s", out, flags=re.I)
    # A narrator is never a visible subject of a shot.
    sentences = re.split(r"(?<=[.!?])\s+", out)
    kept = []
    for sentence in sentences:
        if _NARRATOR_RE.search(sentence) and not re.search(
                r"\b(no|never|not|off[- ]screen)\b[^.]*\b(narrator|narration)\b",
                sentence, re.I):
            continue
        kept.append(sentence)
    out = " ".join(kept).strip()
    kinds = {m.get("kind") or cast_kind(m["name"], m.get("visual_identity", ""))
             for m in members or []}
    humans = [m for m in members or [] if (m.get("kind") or
              cast_kind(m["name"], m.get("visual_identity", ""))) == "human"]
    # Disembodied hand/paw, or an animal doing a hand-only placement:
    # give it its visible human actor, or make the prop already in place.
    if not humans:
        out = re.sub(
            r"\b(?:a|an|the|one)?\s*(?:disembodied\s+)?(?:hand|paw)\s+"
            r"(?:places|puts|sets|serves|lays|positions)\s+"
            r"((?:(?:a|an|the)\s+)?[\w-]+(?:\s+[\w-]+){0,3}?)(?:\s+with\s+"
            r"[\w-]+(?:\s+[\w-]+){0,2}?)?\s+"
            r"(on|in|onto|into|beside|near)\b",
            r"\1 rests \2", out, flags=re.I)
        for member in members or []:
            if (member.get("kind") or cast_kind(
                    member["name"], member.get("visual_identity", ""))) == "animal":
                label = re.escape(member["name"])
                species = re.escape(member["name"].split()[-1])
                out = re.sub(
                    r"\b(?:" + label + r"|the\s+" + species + r")\s+"
                    r"(?:places|puts|sets|serves|lays|positions|pours)\s+"
                    r"((?:(?:a|an|the)\s+)?[\w-]+(?:\s+[\w-]+){0,3}?)\s+"
                    r"(on|in|onto|into|beside|near)\b",
                    r"\1 rests \2", out, flags=re.I)
    if re.search(r"\b(?:a|an|the|one)?\s*(?:disembodied\s+)?hand\s+"
                 r"(?:places|puts|sets|serves|lays|positions|moves|"
                 r"picks up|holds)\b", out, re.I):
        if humans:
            out = re.sub(r"\b(?:a|an|the|one)?\s*(?:disembodied\s+)?hand\s+"
                         r"(places|puts|sets|serves|lays|positions|moves|"
                         r"picks up|holds)\b",
                         humans[0]["name"] + r" \1 with one hand", out, flags=re.I)
        else:
            out = re.sub(
                r"\b(?:a|an|the|one)?\s*(?:disembodied\s+)?hand\s+"
                r"(?:places|puts|sets|serves|lays|positions)\s+"
                r"((?:(?:a|an|the)\s+)?[\w-]+(?:\s+[\w-]+){0,2}?)\s+"
                r"(on|in|onto|into|beside|near)\b",
                r"\1 rests \2", out, flags=re.I)
            out = re.sub(r"[^.]*\bdisembodied hand\b[^.]*\.?\s*", "", out,
                         flags=re.I)
    if not humans:
        # Actor-less placement becomes an already-in-place state.
        out = re.sub(
            r"\b((?:a|an|the)\s+[\w-]+(?:\s+[\w-]+){0,2}?)\s+"
            r"(?:is|are|was|were|gets?|being)\s+" + _PLACEMENT_VERBS +
            r"\s+(on|in|onto|into|beside|near|at)\b",
            r"\1 rests \2", out, flags=re.I)
        out = re.sub(
            r"\b(?:someone|somebody|a person|an unseen \w+)\s+"
            r"(?:places|puts|sets|serves|lays|positions)\s+"
            r"((?:(?:a|an|the)\s+)?[\w-]+(?:\s+[\w-]+){0,2}?)\s+"
            r"(on|in|onto|into|beside|near)\b",
            r"\1 rests \2", out, flags=re.I)
    if "animal" in kinds and "human" not in kinds:
        out = re.sub(r"\bhands\b", "paws", out, flags=re.I)
        out = re.sub(r"\bhand\b", "paw", out, flags=re.I)
        out = re.sub(r"\bfingers\b", "paws", out, flags=re.I)
        out = re.sub(r"\b(?:the )?speaker'?s? face\b", "the animal's head",
                     out, flags=re.I)
        out = re.sub(r"\bgestures? with (?:its|her|his|their) paws\b",
                     "moves its paws naturally", out, flags=re.I)
    out = re.sub(r"\brests onto\b", "rests on", out, flags=re.I)
    out = re.sub(r"\brests into\b", "rests in", out, flags=re.I)
    out = re.sub(r"\s{2,}", " ", out).strip()
    return out[:1].upper() + out[1:] if out else out


def harmonize_openable_actor(text: str, members: list[dict]) -> str:
    """An openable state change needs a visible human actor.

    With only an animal (or no character) in the shot, an "open door"
    the brief never opened becomes the closed door from the layout,
    instead of the animal visibly opening it.
    """
    kinds = {m.get("kind") or cast_kind(m["name"],
             m.get("visual_identity", "")) for m in members or []}
    if "human" in kinds:
        return str(text or "")
    out = re.sub(r"\bopen\s+(door|gate|window)\b", r"closed \1",
                 str(text or ""), flags=re.I)
    out = re.sub(r"\b(?:opens|opening|opened)\s+(?:the\s+)?"
                 r"(door|gate|window)\b",
                 r"stays beside the closed \1", out, flags=re.I)
    return out

def vocal_for(*, has_dialogue: bool, narration_cues, lip_synced: bool,
              narration: bool, model_style: str = "", direction: str = "",
              verse: bool = False) -> dict:
    """Voice performance only when speech actually exists."""
    if not has_dialogue and not narration_cues:
        return {"style": "none",
                "direction": "No dialogue or voice performance."}
    if narration_cues and not has_dialogue:
        style = "narration"
    elif verse:
        style = "song"
    else:
        style = str(model_style or "").strip().casefold()
        if style not in {"song", "dialogue", "story", "poetry", "rhyme",
                         "chant", "rap", "speech"}:
            style = "dialogue"
    detail = clean_meta_text(direction or "")[:500]
    if not narration_cues:
        detail = re.sub(r"[^.]*\b(narrator|voice[ -]?over)\b[^.]*\.?\s*",
                        "", detail, flags=re.I).strip()
    if not detail:
        detail = ("Off-screen narration only; the narrator is never "
                  "depicted." if style == "narration" else
                  "Each line delivered in order with its own emotion; "
                  "mouth visibly opening and closing in lip-sync.")
    return {"style": style, "direction": detail}


def emotion_for(text: str, context: str = "", index: int = 0) -> str:
    """Emotion named or implied by the line/context words themselves."""
    for source in (str(text or ""), str(context or "")):
        for label, pattern in _EMOTIONS:
            if re.search(pattern, source, re.I):
                return label
    if "?" in str(text or ""):
        return "curious"
    if "!" in str(text or ""):
        return "expressive"
    return _EMOTION_PHASES[min(index, len(_EMOTION_PHASES) - 1)]


def _clean_sentence(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip(" \t\r\n,;:")
    text = re.sub(r"^(and then|then|next|later|meanwhile|after that),?\s+", "",
                  text, flags=re.I)
    return text[:1].upper() + text[1:] if text else ""


def clean_meta_text(text: str) -> str:
    """Strip meta-instructions ("in Muse AI", "give me a prompt") from
    text that will be shown as scene description. Generic phrases only."""
    out = str(text or "")
    out = re.sub(r"(?i)\b(?:in|on|using|with|for)\s+Muse\s+AI\b", "", out)
    out = re.sub(r"(?i)\b(?:please\s+)?(?:give me|create|make|generate|write)"
                 r"\s+(?:a\s+|an\s+|the\s+)?(?:detailed\s+)?"
                 r"(?:video\s+)?prompt\b[^.\n:]*[:.]?", "", out)
    out = re.sub(r"(?i)\bthese lines\b", "the lines", out)
    out = re.sub(r"(?i),?\s*\bof (?:these|those)\b", "", out)
    out = re.sub(r"\s{2,}", " ", out).strip(" ,;:")
    return out


def _context_sentences(topic: str, character_names=()) -> list[str]:
    """Descriptive (non-quoted, non-instruction) sentences from a brief."""
    without_quotes = re.sub(r'[“"][^“”"]*[”"]', " . ", str(topic or ""), flags=re.S)
    sentences = []
    for part in re.split(r"(?<=[.!?])\s+|\n+", without_quotes):
        sentence = _clean_sentence(part)
        if len(sentence.split()) < 3:
            continue
        if re.fullmatch(r"(?i)(she|he|they|it|\w+)\s+(asks?|says?|said|replies|replied|"
                        r"whispers?|shouts?|sings?|continues?)\s*\.?", sentence):
            continue
        named = any(re.search(r"\b" + re.escape(name) + r"\b", sentence, re.I)
                    for name in character_names if name)
        lowered = sentence.casefold()
        # Meta-instructions are never scene description, even when they
        # name a character or contain a locative ("in Muse AI").
        if any(phrase in lowered for phrase in _META_PHRASES):
            continue
        if _META_VERB.match(sentence) and not (named and _setting_phrase(sentence)):
            continue
        if _META_SENTENCE.search(sentence) and not named and not _setting_phrase(sentence):
            continue
        sentences.append(sentence)
    return sentences


# Words that can never be a physical prop: abstractions, manners,
# emotions, speech/meta nouns and position adverbs. "with care",
# "with a surprised expression" and "holding the line" name no object
# a camera can stage, so they must never reach a prop list or staging.
_NONPHYSICAL = {
    "care", "love", "joy", "happiness", "sadness", "hope", "fear",
    "anger", "surprise", "expression", "expressions", "mood", "feeling",
    "feelings", "emotion", "emotions", "smile", "smiles", "grin",
    "line", "lines", "word", "words", "voice", "sound", "music",
    "song", "rhyme", "poem", "story", "moment", "time", "way", "look",
    "gaze", "attention", "breath", "sigh", "sighs", "tear", "tears",
    "hand", "hands", "finger", "fingers", "paw", "paws", "face",
    "head", "body", "arm", "arms", "shoulder", "shoulders", "side",
    "high", "low", "up", "down", "out", "open", "closed", "tight",
    "tightly", "gently", "carefully", "slowly", "quickly", "proudly",
    "happily", "sadly", "hopefully", "eagerly", "calmly", "warmly",
    "surprised", "happy", "sad", "hopeful", "eager", "calm", "angry",
    "afraid", "curious", "determined", "pleading", "anxious",
    "excited", "delighted", "cheerful", "joyful", "wistful", "proud",
    "little", "small", "big", "large", "great", "good", "same",
    "are", "is", "was", "were", "be", "been", "there", "here",
    "inside", "outside", "indoors", "outdoors", "upstairs", "downstairs",
    "already", "still", "now", "then", "just", "sunlight",
    "sunshine", "daylight", "light", "shadow", "shadows", "steam",
    "smoke", "brightly", "softly", "warm", "fresh", "steaming",
    "other", "another", "first", "last", "next", "own", "whole",
}
_PROP_VERBS = {
    "becomes", "become", "looks", "look", "smiles", "smile", "walks",
    "walk", "runs", "run", "stands", "stand", "sits", "sit", "sings",
    "sing", "says", "say", "turns", "turn", "goes", "go", "comes",
    "come", "waits", "wait", "watches", "watch", "sees", "see",
    "holds", "holding", "carries", "carrying", "drops", "drop",
    "falls", "fall", "rests", "rest", "stays", "stay", "moves",
    "move", "opens", "open", "closes", "close", "plays", "play",
    "wants", "want", "takes", "take", "gives", "give", "puts", "put",
    "places", "place", "sets", "set", "lifts", "lift", "raises",
    "raise", "waves", "wave", "points", "point", "reaches", "reach",
    "dropped", "held", "taken", "given", "seen", "made", "opened",
    "closed", "picked", "put", "left", "kept",
}


# Food/drink mass nouns: contents, not countable props.  "A cup of tea"
# stages the cup; tea itself never gets an exactly-one lock.
_MASS_NOUNS = {
    "tea", "coffee", "milk", "water", "juice", "oil", "rice", "flour",
    "sugar", "salt", "soup", "food", "bread", "butter", "cheese",
    "honey", "jam", "sauce", "porridge", "cereal",
}


def _physical_prop(words) -> str:
    """A validated physical prop phrase, or '' for nonsense.

    Trailing manner/position words are trimmed ("ball high" -> "ball");
    a phrase whose head is abstract, emotional or a verb is rejected
    outright ("care", "surprised expression", "line").
    """
    cleaned = []
    for word in words:
        word = str(word).strip(",;:()").casefold()
        if not word or word in _PROP_STOP or word in {
                "with", "a", "an", "the", "his", "her", "their", "one"}:
            break
        if word in _NONPHYSICAL or word in _PROP_VERBS:
            if cleaned:
                break
            return ""
        if word in _MASS_NOUNS and cleaned:
            # "cup tea" / "plate bread": the container is the prop.
            break
        if word.endswith(("ly", "ing")) and len(word) > 4:
            if cleaned:
                break
            return ""
        cleaned.append(word)
    if not cleaned:
        return ""
    head = cleaned[-1]
    if head in _NONPHYSICAL or head in _PROP_VERBS or head in _TIME_WORDS \
            or head in _MASS_NOUNS:
        return ""
    return " ".join(cleaned[-2:])


def _props_in(text: str) -> list[str]:
    props = []
    for match in _PROP_PATTERN.finditer(str(text or "")):
        prop = _physical_prop(match.group(1).split())
        if not prop:
            continue
        # One entry per physical object: "red ball" and "ball" are the
        # same prop; keep the most specific (longest) label.
        head = prop.split()[-1]
        existing = next((p for p in props if p.split()[-1] == head), None)
        if existing is None:
            props.append(prop)
        elif len(prop) > len(existing):
            props[props.index(existing)] = prop
    return props[:4]


# One emotion per beat: cue words grouped by the emotion they stage.
# A sigh stages sadness and a smile stages happiness, so a shot that
# contains both is contradictory unless a transition is planned.
_EMOTION_CUES = {
    "sad": r"sad|sadly|sigh|sighs|sighing|cries|crying|tears?|frowns?|"
           r"downcast|unhappy|wistful|wistfully|lonely|pouts?|pouting|longing",
    "happy": r"happy|happily|smiles?|smiling|laughs?|laughing|joy|"
             r"joyful|joyfully|delighted|cheerful|cheerfully|grins?|grinning",
    "hopeful": r"hopeful|hopefully|hopes|hoping",
    "eager": r"eager|eagerly|excited|excitedly",
    "anxious": r"anxious|anxiously|afraid|scared|frightened|worried|"
               r"nervous|trembles?|trembling",
    "angry": r"angry|angrily|furious|crossly|glares?|glaring|shouts?|shouting",
    "surprised": r"surprised|surprise|astonished|amazed|gasps?|gasping",
    "calm": r"calm|calmly|peaceful|peacefully|relaxed|serene",
    "curious": r"curious|curiously|wonders|wondering",
    "determined": r"determined|bravely|resolute",
    "pleading": r"pleading|pleads|begs|begging",
}
_EMOTION_FORMS = {  # label -> (adjective, adverb, verb cue)
    "sad": ("sad", "sadly", "sighs"),
    "happy": ("happy", "happily", "smiles"),
    "hopeful": ("hopeful", "hopefully", "looks up hopefully"),
    "eager": ("eager", "eagerly", "leans forward eagerly"),
    "anxious": ("anxious", "anxiously", "trembles"),
    "angry": ("angry", "angrily", "glares"),
    "surprised": ("surprised", "in surprise", "gasps"),
    "calm": ("calm", "calmly", "breathes calmly"),
    "curious": ("curious", "curiously", "tilts the head curiously"),
    "determined": ("determined", "with determination", "sets the jaw"),
    "pleading": ("pleading", "pleadingly", "pleads"),
    "attentive": ("attentive", "attentively", "watches attentively"),
    "engaged": ("engaged", "with engagement", "leans in"),
    "expressive": ("expressive", "expressively", "reacts expressively"),
    "resolved": ("resolved", "with resolve", "settles"),
}
_TRANSITION_RE = re.compile(
    r"\b(?:from\s+\w+\s+to\s+\w+|becomes?|turns?\s+(?:from|to)|"
    r"changes?\s+(?:from|to)|gradually|slowly\s+\w+|"
    r"expression\s+(?:changes|shifts|softens|brightens)|"
    r"planned transition|one continuous (?:visible )?transition)\b", re.I)


def emotions_in(text: str) -> set:
    """Emotion families a piece of action/staging/delivery stages."""
    lowered = str(text or "").casefold()
    return {label for label, pattern in _EMOTION_CUES.items()
            if re.search(r"\b(?:" + pattern + r")\b", lowered)}


def harmonize_emotion(text: str, emotion: str) -> str:
    """Rewrite conflicting emotion cues to the beat's one emotion.

    The beat emotion (from the brief's arc) is authoritative across
    action, staging and delivery. A planned transition ("becomes
    happy", "from sad to happy") is left intact; unplanned mixed cues
    (sighs in a happy beat, a smile in a sad beat) are rewritten to
    the beat emotion instead of contradicting it.
    """
    out = str(text or "")
    if emotion not in _EMOTION_FORMS or _TRANSITION_RE.search(out):
        return out
    adjective, adverb, verb = _EMOTION_FORMS[emotion]
    for label, pattern in _EMOTION_CUES.items():
        if label == emotion:
            continue
        other_adj, other_adv, other_verb = _EMOTION_FORMS[label]
        out = re.sub(r"\b" + re.escape(other_verb) + r"\b", verb, out,
                     flags=re.I)
        out = re.sub(r"\b" + re.escape(other_adv) + r"\b", adverb, out,
                     flags=re.I)
        out = re.sub(r"\b" + re.escape(other_adj) + r"\b", adjective,
                     out, flags=re.I)
        # Remaining cue words of that family (tears, grin, trembling…)
        # become the beat adjective so no second emotion survives.
        out = re.sub(r"\b(?:" + pattern + r")\b", adjective, out,
                     flags=re.I)
    out = re.sub(r"\b(a|an)\s+([aeiou])", r"an \2", out, flags=re.I)
    out = re.sub(r"\ban\s+([^aeiou\s])", r"a \1", out, flags=re.I)
    return re.sub(r"\s{2,}", " ", out).strip()


def _setting_phrase(text: str) -> str:
    """First concrete locative phrase in the text, or '' if none.

    Surfaces ("on a board", "on a plate") are staging, not a new
    scene, so only place prepositions count here.
    """
    for match in _LOCATIVE.finditer(str(text or "")):
        if match.group(1).casefold() in {"on", "by"}:
            continue
        words = []
        for word in match.group(3).split():
            if word.casefold() in _LOCATIVE_STOP:
                break
            words.append(word)
        if not words or words[0].casefold() in _TIME_WORDS:
            continue
        article = (match.group(2) or "").strip()
        phrase = " ".join(part for part in (match.group(1).casefold(),
                                            article.casefold(),
                                            " ".join(words)) if part)
        if len(phrase.split()) >= 2:
            return phrase
    return ""


# Generic setting vocabulary: a named place/object is only staged when
# the brief (or the planner's place/action for that scene) names it.
# Categories decide where in the layout it sits, so the environment is
# a concrete spatial arrangement, never a copy of a brief sentence.
_SETTING_CATEGORIES = {
    "place": {"bedroom", "kitchen", "bathroom", "living room", "hall",
              "hallway", "classroom", "library", "office", "shop",
              "market", "market square", "square", "street", "garden",
              "park", "field", "forest", "beach", "shore", "river",
              "lake", "pond", "bridge", "house", "home", "village",
              "city", "station", "platform", "mountain", "cave", "boat",
              "ship", "train", "school", "hospital", "restaurant",
              "cafe", "workshop", "room", "lighthouse", "tower", "bank",
              "harbour", "harbor", "farm", "playground", "courtyard",
              # Designed places from tara.scene_design.
              "dining room", "study", "playroom", "nursery", "balcony",
              "veranda", "clinic", "temple", "mosque", "church",
              "gurudwara", "gurdwara", "place of worship", "prayer hall",
              "city street", "neighbourhood", "neighborhood",
              "urban neighbourhood", "urban neighborhood",
              "semi-urban neighbourhood", "semi-urban neighborhood",
              "mountains", "hills", "railway station"},
    "opening": {"window", "door", "gate", "doorway", "archway"},
    "large": {"bed", "sofa", "table", "desk", "counter", "stove",
              "sink", "wardrobe", "stall", "bench", "cot", "crib",
              "sideboard", "low shelf", "toy storage", "small table"},
    "small": {"chair", "shelf", "bookshelf", "toy shelf", "bedside table",
              "lamp", "stool", "cabinet", "dresser", "blackboard",
              "board", "crates", "crate", "fence", "tree", "trees",
              "railing", "awning", "pillar", "pillars", "lamps",
              "towel rail", "mooring posts"},
    "floor": {"rug", "carpet", "path", "floor", "steps", "stairs"},
    "exterior": {"garden", "grass", "plants", "plant", "flowers",
                 "flower", "puddles", "puddle", "trees", "tree",
                 "bushes", "hedge", "lawn", "reeds", "rocks", "waves",
                 "water", "stream", "river", "lake", "pond", "sea",
                 "sky", "clouds", "hills", "mountains"},
    # Countable objects only: food/drink mass nouns (tea, oil, bread)
    # and bare plurals (oranges, toys) never get an exactly-one lock.
    "object": {"cup", "plate", "pan", "board", "book", "atlas",
               "bag", "lantern", "ball", "kite", "umbrella", "basket",
               "box", "bottle", "pot", "bowl", "glass", "toy",
               "dish", "key", "map",
               "letter", "clock", "mirror", "picture", "curtain",
               "curtains", "blanket", "pillow", "towel", "bucket",
               "rope", "wheel", "sail", "oar", "anchor"},
}
_SETTING_WORDS = set().union(*_SETTING_CATEGORIES.values())
# Multi-word elements first so "bedside table" wins over "table".
_SETTING_PHRASES = sorted((w for w in _SETTING_WORDS if " " in w),
                          key=len, reverse=True)


def _singular(word: str) -> str:
    word = word.casefold()
    if word.endswith("ies") and len(word) > 3:
        return word[:-3] + "y"
    if word.endswith("ses"):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def brief_setting_elements(text: str, character_names=()) -> list[str]:
    """Named setting elements in a brief/place/action text, in order.

    Descriptive text only (quoted lines and meta-instructions are not
    setting). Known setting nouns are recognised generically, and
    comma lists ("bed, bedside table, toy shelf, rug, door" / "garden
    with grass, plants, a path and puddles") contribute their items
    after the same physical-object filtering as props, so abstract
    list items never become staged elements.
    """
    sentences = _context_sentences(text, character_names)
    descriptive = " ".join(sentences) if sentences else clean_meta_text(text)
    descriptive = re.sub(r'[\u201c"][^\u201c\u201d"]*[\u201d"]', " ",
                         descriptive, flags=re.S)
    found = []  # (position, element)
    lowered = descriptive.casefold()
    claimed = []
    for phrase in _SETTING_PHRASES:
        for match in re.finditer(r"\b" + re.escape(phrase) + r"\b", lowered):
            found.append((match.start(), phrase))
            claimed.append((match.start(), match.end()))
    for match in re.finditer(r"[a-z][a-z-]*", lowered):
        word = match.group(0)
        if any(start <= match.start() < end for start, end in claimed):
            continue
        if word in _SETTING_WORDS or word in {
                "puddles", "plants", "trees", "waves", "rocks", "reeds",
                "flowers", "clouds", "curtains", "oranges", "onions",
                "toys", "crates", "steps", "hills", "mountains",
                "bushes", "doors", "windows", "chairs", "tables"}:
            element = word if word in _SETTING_WORDS else _singular(word)
            # Keep the brief's own plural for exterior masses.
            if word in {"grass", "plants", "flowers", "puddles", "trees",
                        "reeds", "rocks", "waves", "clouds", "curtains",
                        "oranges", "onions", "toys", "crates", "steps"}:
                element = word
            found.append((match.start(), element))
    # Comma-list items the vocabulary does not know (a named object in
    # a list is a setting element even if it is not in the vocabulary).
    for match in re.finditer(
            r"(?:with|:|;)\s*([^.;:]{3,120}?)(?=\.|;|$)", descriptive, re.I):
        chunk = match.group(1)
        if chunk.count(",") < 2:
            continue
        for item in re.split(r",|\band\b", chunk):
            raw_words = re.findall(r"[A-Za-z][\w-]*", item)
            # Only short noun-phrase items are list elements; a long
            # clause between commas is action, not a setting list.
            if len(raw_words) > 4 or any(
                    w.casefold() in _PROP_VERBS or w.casefold() in {
                        "on", "through", "near", "beside", "under",
                        "behind", "into", "from", "rises", "stretches",
                        "placed", "sits", "stands", "lies", "hangs"}
                    for w in raw_words):
                continue
            words = [w for w in raw_words
                     if w.casefold() not in
                     {"a", "an", "the", "his", "her", "their", "in",
                      "on", "at", "of", "with", "fixed", "consistent",
                      "positions", "position", "same", "place"}]
            prop = _physical_prop(words[-3:]) if words else ""
            if prop and prop not in _TIME_WORDS:
                at = lowered.find(prop.split()[-1], match.start())
                found.append((at if at >= 0 else match.start(), prop))
    elements, seen = [], set()
    for _at, element in sorted(found):
        key = _singular(element.split()[-1])
        if element not in seen and key not in {
                _singular(e.split()[-1]) for e in elements
                if " " not in e} or " " in element:
            if element not in seen:
                seen.add(element)
                elements.append(element)
    # A multi-word element replaces its bare head ("bedside table"
    # makes a separate "table" entry redundant only if table came
    # from that same phrase; keep both when both are truly named).
    return elements[:14]


def _element_category(element: str) -> str:
    for category in ("opening", "floor", "large", "small", "place",
                     "exterior", "object"):
        if element in _SETTING_CATEGORIES[category]:
            return category
    return "object"


# Standard designs inferred from the situation: a brief that names a
# place but few furnishings still gets a complete, recognisable room.
# Inferred items are ordinary for that place; brief-named items win.
_STANDARD_LAYOUTS = {spec.name: spec.objects
                     for spec in _PLACE_SPECS.values()}
# Legacy generic interiors with no specific designed place.
_STANDARD_LAYOUTS.update({
    "hall": ("table", "chair", "rug", "lamp", "window"),
    "room": ("table", "chair", "rug", "shelf", "lamp", "window",
             "curtains"),
    "cafe": _STANDARD_LAYOUTS["restaurant"],
})
# Standard objects safe to complete a sparse layout with: singular
# furnishings the layout sentences can place.  Architectural features
# (pillars, courtyard, waterline) arrive via the design direction.
_LAYOUT_COMPLETION = {
    "bed", "bedside table", "lamp", "rug", "wardrobe", "shelf",
    "window", "curtains", "counter", "stove", "sink", "table",
    "chair", "sofa", "desk", "board", "bookshelf", "bench", "cabinet",
    "stool", "mirror", "sideboard", "stall", "low shelf",
    "toy storage", "small table", "railing", "awning",
}
_OUTDOOR_PLACES = ({spec.name for spec in _PLACE_SPECS.values()
                    if spec.kind == "outdoor"}
                   | {"square", "market square", "city", "mountain",
                      "shore", "street"})
_SEMI_OPEN_PLACES = {spec.name for spec in _PLACE_SPECS.values()
                     if spec.kind == "semi_open"}


def concrete_layout(elements: list[str], place: str = "",
                    brief: str = "") -> str:
    """Synthesise a concrete spatial layout from named elements.

    Every element gets a fixed zone (foreground/midground/background,
    left/centre/right, through the window, on the floor), so shots
    share one room/garden geometry instead of re-inventing it. Only
    elements the brief/place/action named are placed; nothing is
    copied from a brief sentence.
    """
    places = [e for e in elements if _element_category(e) == "place"]
    openings = [e for e in elements if _element_category(e) == "opening"]
    large = [e for e in elements if _element_category(e) == "large"]
    small = [e for e in elements if _element_category(e) == "small"]
    floor = [e for e in elements if _element_category(e) == "floor"]
    if "window" in openings:
        # A path/steps named with exterior elements belong outside
        # the window, not on the room floor.
        outside_floor = [e for e in floor if e in {"path", "steps"}]
        if outside_floor and any(
                _element_category(e) == "exterior" for e in elements):
            floor = [e for e in floor if e not in outside_floor]
        else:
            outside_floor = []
    else:
        outside_floor = []
    exterior = [e for e in elements
                if _element_category(e) == "exterior"
                and e not in places and e not in openings
                and not (places and e == places[0])]
    objects = [e for e in elements if _element_category(e) == "object"]
    # The designed place for this scene: the first named place, except
    # that a named worship place wins over its generic sub-areas
    # ("mosque courtyard" designs as a mosque).
    spec = None
    for candidate in places:
        found = _detect_place(candidate)
        if found is not None and (spec is None or found.worship):
            spec = found
        if spec is not None and spec.worship:
            break
    if spec is None and place.strip():
        spec = _detect_place(place)
    indoor = bool((spec is not None and spec.kind == "indoor") or
                  (places and places[0] in {"hall", "room"}))
    semi_open = bool(spec is not None and spec.kind == "semi_open")
    # Generous standard design: complete a sparse named place from
    # what that kind of place ordinarily contains (shared library in
    # tara.scene_design; brief-named items already present win).
    standard = (spec.objects if spec is not None else
                _STANDARD_LAYOUTS.get(places[0], ()) if places else ())
    if (indoor or semi_open) and standard:
        for item in standard:
            if item in _LAYOUT_COMPLETION and item not in elements:
                elements.append(item)
        openings = [e for e in elements
                    if _element_category(e) == "opening"]
        large = [e for e in elements if _element_category(e) == "large"]
        small = [e for e in elements if _element_category(e) == "small"]
        floor = [e for e in elements if _element_category(e) == "floor"]
        objects = [e for e in elements
                   if _element_category(e) == "object"]
    if places:
        where = f"the {places[0]}"
    elif place.strip():
        where = re.sub(r"^(in|at|inside|outside|near|beside|under|"
                       r"behind|by|on)\s+(a|an|the|his|her|their)?\s*",
                       "the ", place.strip().casefold())
    else:
        where = "one consistent location"
    parts = [f"Environment of {where}, designed as one coherent "
             f"place:"]
    for extra_place in places[1:]:
        if indoor and extra_place in _OUTDOOR_PLACES:
            parts.append(f"the {extra_place} is outside, beyond the "
                         f"window glass, never inside the room")
        elif semi_open and extra_place in _OUTDOOR_PLACES:
            parts.append(f"the {extra_place} lies beyond the covered "
                         f"edge, outside the dry zone")
        else:
            parts.append(f"the {extra_place} lies in the background")
    sides = ["left", "right", "left", "right"]
    if openings:
        for index, opening in enumerate(openings):
            if opening == "window":
                view = ""
                if exterior or outside_floor:
                    view = ("; through it, " + ", ".join(
                        "the " + e if not e.endswith("s") else e
                        for e in (exterior + outside_floor)[:7]) +
                        " are visible outside")
                parts.append(f"the window is centred on the back wall"
                             f"{view}")
            elif opening in {"door", "gate", "doorway"}:
                state = "open" if re.search(
                    r"\bopen\s+" + opening + r"\b|\b" + opening +
                    r"\s+(?:is\s+)?open\b", str(brief or ""), re.I) \
                    else "closed"
                parts.append(
                    f"the {opening} is on the right-hand "
                    f"{'wall' if indoor else 'side'}, {state} at the "
                    f"start, and changes only when visibly "
                    f"{'closed' if state == 'open' else 'opened'}")
            else:
                parts.append(f"the {opening} is on the back wall")
    for index, item in enumerate(large):
        zone = "centre foreground" if index == 0 and item in {
            "table", "desk", "counter", "stall"} else \
            f"{sides[index % 2]} midground"
        parts.append(f"the {item} stands in the {zone}")
    for index, item in enumerate(small):
        parts.append(f"the {item} is against the "
                     f"{sides[(index + 1) % 2]}-hand "
                     f"{'wall' if indoor else 'side'} in the background")
    for item in floor:
        if item in {"rug", "carpet"}:
            parts.append(f"the {item} lies flat in the centre of the floor")
        elif item == "path":
            parts.append("the path runs from the foreground centre "
                         "into the background")
        elif item in {"steps", "stairs"}:
            parts.append(f"the {item} rise at the back of the scene")
        else:
            parts.append(f"the {item} spans the foreground")
    if exterior and "window" not in openings:
        parts.append("in the background, " + ", ".join(
            "the " + e if not e.endswith("s") else e
            for e in exterior[:6]) + " stay in fixed positions")
    if objects:
        # One exactly-one lock per physical object: "ball" and "red
        # ball" are the same prop, and mass nouns never lock.
        seen_heads, locked = set(), []
        for item in objects:
            head = item.split()[-1]
            if (item in {"curtains", "curtain", "blanket", "pillow",
                         "towel", "picture", "mirror", "clock"}
                    or head in _MASS_NOUNS or head in _PROP_STOP
                    or head in seen_heads):
                continue
            seen_heads.add(head)
            locked.append(item)
        for item in locked[:6]:
            parts.append(
                f"exactly one {item} exists in the whole scene; if it "
                f"is held it is only in the character's hand and not "
                f"also resting anywhere, and if it rests it is only "
                f"in that one resting place")
    if len(parts) == 1:
        parts.append("a clear foreground, midground and background "
                     "with every object in a fixed position")
    layout = parts[0] + " " + "; ".join(parts[1:]) + "."
    layout += (" The layout itself is stable across shots - fixed "
               "features, furniture and objects keep their places, "
               "colours and light direction - while the camera moves "
               "through the space, so framing, parallax and subject "
               "size change from shot to shot. Nothing appears, "
               "disappears or changes colour without a visible cause.")
    weather = bool(re.search(
        r"\b(rain|raining|rainy|snow|snowing|storm|thunder|drizzle|"
        r"shower|hail|sleet|downpour)\b", str(brief or ""), re.I))
    if spec is not None:
        # Standard design for the named place: anchors, count-stable
        # objects, lighting/face clarity, weather boundary (indoor
        # dry, semi-open covered zone dry, outdoor source/gravity),
        # camera staging, closed cast and plain surfaces where public.
        layout += " " + _place_design(spec, compact=True, weather=weather)
    elif indoor and weather:
        layout += (" Weather stays outside the glass: rain and wet "
                   "ground are visible only beyond the window, and "
                   "the room interior, floor and furniture stay "
                   "completely dry, with no water, splash or puddle "
                   "inside.")
    return layout


def extract_environment(topic: str, character_names=(), context: str = "") -> str:
    """Concrete environment lock synthesised from brief elements.

    The brief's named setting elements (plus any the scene context
    names) are placed in a fixed spatial layout. Brief sentences are
    never copied into the environment, and no abstract word is listed
    as a prop.
    """
    elements = brief_setting_elements(
        " ".join(part for part in (str(context or ""), str(topic or ""))
                 if part), character_names)
    props = [prop for prop in _props_in(str(topic or ""))
             if prop.split()[-1] not in _SETTING_WORDS]
    for prop in props:
        if prop not in elements and \
                _singular(prop.split()[-1]) not in \
                {_singular(e.split()[-1]) for e in elements}:
            elements.append(prop)
    place = _setting_phrase(context) or _setting_phrase(topic)
    return concrete_layout(elements, place, topic)


def scene_environment(topic: str, character_names, scene_text: str) -> str:
    """Layout for one scene: its own named elements, plus brief
    elements from sentences that name this scene's place."""
    elements = brief_setting_elements(scene_text, character_names)
    place_heads = {e for e in elements
                   if _element_category(e) == "place"}
    for sentence in _context_sentences(topic, character_names):
        sentence_elements = brief_setting_elements(sentence, character_names)
        if set(elements) & set(sentence_elements) or not place_heads:
            for element in sentence_elements:
                if element not in elements:
                    elements.append(element)
    props = [prop for prop in _props_in(scene_text + " " + str(topic or ""))
             if prop.split()[-1] not in _SETTING_WORDS]
    for prop in props:
        if _singular(prop.split()[-1]) not in \
                {_singular(e.split()[-1]) for e in elements}:
            elements.append(prop)
    place = _setting_phrase(scene_text) or _setting_phrase(topic)
    return concrete_layout(elements[:14], place, topic)


def extract_brief_beats(topic: str, verse_lines=None, character_names=()) -> list[dict]:
    """Split a brief into ordered beats: one per spoken/sung line when
    lines are quoted, otherwise one per descriptive sentence/clause.

    Each beat carries the dialogue line (if any), its speaker, the
    descriptive context that belongs to it, the emotion its own words
    imply, and any props it names.
    """
    names = [str(name).strip() for name in character_names if str(name).strip()]
    contexts = _context_sentences(topic, names)
    topic_text = str(topic or "")
    def position_of(sentence: str) -> int:
        found = topic_text.casefold().find(sentence[:35].casefold())
        return found if found >= 0 else len(topic_text)
    context_positions = [position_of(sentence) for sentence in contexts]
    lines: list[tuple[str, str, int]] = []  # (speaker, text, position)
    if verse_lines:
        block = re.search(r'[“"][^“”"]*[”"]', topic_text, re.S)
        at = block.start() if block else 0
        lines = [(names[0] if names else "", str(line).strip(), at + index)
                 for index, line in enumerate(verse_lines) if str(line).strip()]
    else:
        for match in re.finditer(r'[“"]([^“”"]+)[”"]', topic_text, re.S):
            block = match.group(1).strip()
            if len(block.split()) < 2:
                continue
            before = topic_text[max(0, match.start() - 70):match.start()]
            after = topic_text[match.end():match.end() + 50]
            prior = [(m.start(), name) for name in names
                     for m in re.finditer(r"\b" + re.escape(name) + r"\b", before, re.I)]
            speaker = (max(prior)[1] if prior else
                       next((name for name in names
                             if re.search(r"\b" + re.escape(name) + r"\b", after, re.I)),
                            names[0] if names else ""))
            for piece in block.splitlines():
                piece = piece.strip(" ,")
                if piece:
                    lines.append((speaker, piece, match.start()))
    beats = []
    if lines:
        for index, (speaker, text, at) in enumerate(lines):
            if not contexts:
                context = ""
            elif verse_lines:
                # The descriptive sentence after a verse block usually
                # stages the whole song; use it for every line.
                after = [sentence for sentence, pos in zip(contexts, context_positions)
                         if pos > at]
                named_after = [sentence for sentence in after if speaker and
                               re.search(r"\b" + re.escape(speaker) + r"\b", sentence, re.I)]
                context = (named_after[0] if named_after else
                           after[0] if after else contexts[-1])
            else:
                before = [sentence for sentence, pos in zip(contexts, context_positions)
                          if pos < at]
                named_before = [sentence for sentence in before if speaker and
                                re.search(r"\b" + re.escape(speaker) + r"\b", sentence, re.I)]
                context = (named_before[-1] if named_before else
                           before[-1] if before else contexts[0])
            beats.append({
                "dialogue": text, "speaker": speaker, "context": context,
                "emotion": emotion_for(text, context, index),
                "props": _props_in(context + " " + text),
                "setting": _setting_phrase(context), "_pos": at,
            })
        if verse_lines:
            # One shot per sung line, exactly. Descriptive sentences
            # (setting, weather change, ending emotion) stage those
            # shots; they never add silent extra shots after the song.
            used = {beat["context"] for beat in beats}
            extra = [sentence for sentence in contexts if sentence not in used]
            if extra and beats:
                beats[-1] = {**beats[-1],
                             "context": (beats[-1]["context"] + " "
                                         + " ".join(extra)).strip()}
                beats[-1]["emotion"] = emotion_for(
                    "", " ".join(extra), len(beats) - 1)
            for beat in beats:
                beat.pop("_pos", None)
            return beats
        # Descriptive sentences about someone/something outside the
        # speaking cast, or in a different place, are their own beats.
        used = {beat["context"] for beat in beats}
        for sentence, at in zip(contexts, context_positions):
            if sentence in used:
                continue
            named = any(re.search(r"\b" + re.escape(name) + r"\b", sentence, re.I)
                        for name in names)
            different_place = bool(_setting_phrase(sentence)) and all(
                _setting_phrase(sentence) != _setting_phrase(u) for u in used)
            if named and not different_place:
                continue
            beats.append({"dialogue": "", "speaker": names[0] if names else "",
                          "context": sentence,
                          "emotion": emotion_for("", sentence, len(beats)),
                          "props": _props_in(sentence),
                          "setting": _setting_phrase(sentence), "_pos": at})
        beats.sort(key=lambda beat: beat["_pos"])
        for beat in beats:
            beat.pop("_pos", None)
        return beats
    clauses = []
    for sentence in contexts:
        parts = [part for part in re.split(
            r"\s*;\s*|\s+and then\s+|\s+then\s+", sentence) if len(part.split()) >= 3]
        clauses.extend(parts or [sentence])
    if not clauses:
        clauses = [_clean_sentence(topic) or "The action described by the user"]
    for index, clause in enumerate(clauses):
        speaker = next((name for name in names
                        if re.search(r"\b" + re.escape(name) + r"\b", clause, re.I)),
                       names[0] if names else "")
        beats.append({
            "dialogue": "", "speaker": speaker, "context": _clean_sentence(clause),
            "emotion": emotion_for("", clause, index),
            "props": _props_in(clause),
            "setting": _setting_phrase(clause),
        })
    return beats


_PHASE_ACTIONS = (
    "The beat opens on the established position; the subject settles "
    "into the moment and looks toward its focus.",
    "The subject reacts and shifts weight naturally, hands moving in "
    "time with the words or action.",
    "The subject gestures toward the focus of the beat, expression "
    "and posture changing with the meaning.",
    "The subject's expression softens into the closing mood and holds "
    "the final position for the outro.",
)
_CAMERA_PROGRESSION = (
    "Wide establishing shot at subject height showing the full setting "
    "and where everyone and everything is placed; the camera pushes in "
    "slowly, starting wide and ending at a medium-wide framing.",
    "Medium shot at subject height; the camera tracks slowly alongside "
    "the subject, starting at a medium framing and ending at a medium "
    "close framing, subject and handled objects clearly in frame.",
    "Medium close-up at eye level on the speaker's face and upper body; "
    "the camera pushes in slowly, starting medium close and ending "
    "close, face large and readable with the mouth unobstructed and "
    "the setting recognisable behind them.",
    "Close reaction shot at eye level; the camera arcs gently and "
    "pushes in, starting close and ending tighter on the facial "
    "expression and the hands handling any prop.",
    "Wider medium shot; the camera pulls back slowly, starting at a "
    "medium framing and ending wide enough to show the result of the "
    "action in the full setting.",
)


def emotion_arc(topic: str, count: int) -> list[str]:
    """Emotions in the order the brief states them, mapped over shots.

    "sad ... then happy as the sun comes out" yields sad early shots and
    a happy final shot; the ending never resets to the opening emotion.
    """
    # Descriptive order wins: quoted lyrics/titles repeat words like
    # "go away"/"play" that are not the stated emotion progression.
    descriptive = " ".join(_context_sentences(topic))
    text = descriptive or str(topic or "")
    mentions = []
    for label, pattern in _EMOTIONS:
        for match in re.finditer(pattern, text, re.I):
            mentions.append((match.start(), label))
    mentions.sort()
    # Keep order, drop consecutive duplicates.
    ordered = []
    for _at, label in mentions:
        if not ordered or ordered[-1] != label:
            ordered.append(label)
    if not ordered or count <= 0:
        return [_EMOTION_PHASES[min(i, len(_EMOTION_PHASES) - 1)]
                for i in range(max(0, count))]
    if count == 1:
        return [ordered[-1]]
    arc = []
    for index in range(count):
        pick = round(index * (len(ordered) - 1) / (count - 1))
        arc.append(ordered[pick])
    return arc


_CHANGE_EVENT = re.compile(
    r"\b(clouds? (?:clear|part|lift)|sun (?:comes out|shines|appears|"
    r"breaks through)|rain stops|stops raining|storm passes|"
    r"sunlight (?:streams|spreads|fills|breaks)|bright sunlight|"
    r"dawn breaks|light returns)\b", re.I)


def emotion_arc_for_actions(topic: str, actions: list[str]) -> list[str]:
    """Arc aligned to where the planned change actually happens.

    When the brief's emotion change is tied to a visible event
    (clouds clear, sun comes out, rain stops), shots before that
    event keep the opening emotion and shots from the event onward
    take the closing emotion, instead of switching at an arbitrary
    midpoint while the character is still longing/pouting.
    """
    arc = emotion_arc(topic, len(actions))
    if len(actions) < 2 or len(set(arc)) < 2:
        return arc
    for index, action in enumerate(actions):
        if index and _CHANGE_EVENT.search(str(action or "")):
            return [arc[0]] * index + [arc[-1]] * (len(actions) - index)
    return arc


def _lighting_for(topic: str, context: str, index: int, total: int = 0) -> str:
    brief = str(topic or "").casefold()
    text = (brief + " " + str(context or "")).casefold()
    # Only a stated change progresses. Plain sunlight/sunshine in the
    # brief is the light from the first shot; it never implies an
    # opening cloud cover that the brief did not state.
    change = bool(re.search(
        r"\b(sun comes out|clouds? clear|rain stops|stops raining|"
        r"dawn breaks|brightens?|brightening|light returns|sun rises|"
        r"after the rain)\b", brief))
    if change and total > 1:
        if index == total - 1:
            return ("Warm sunlight now spreads through the same windows and "
                    "across the same surfaces; the scene is clearly brighter "
                    "than the opening shot, with no flicker.")
        if index == total - 2:
            return ("The light begins to brighten from the same direction; "
                    "colours warm gradually.")
        if re.search(r"\b(rain|cloud|cloudy|overcast|storm)\b", brief):
            return ("Soft diffused daylight through the cloud cover, "
                    "establishing the whole space; no flicker or colour change.")
        if re.search(r"\b(night|dark|dawn|before sunrise)\b", brief):
            return ("Dim early light from the practical sources in the "
                    "setting, establishing the whole space; no flicker.")
        return ("Consistent natural light matching the setting, "
                "establishing the whole space; no flicker.")
    sunny = bool(re.search(r"\b(sunlight|sunshine|sunny|sun)\b", text))
    if sunny and re.search(r"\b(morning|sunrise|dawn)\b", text):
        base = ("Warm morning sunlight" +
                (" through the window" if "window" in text else "") +
                " from one consistent direction")
    elif sunny:
        base = ("Bright sunlight" +
                (" through the window" if "window" in text else "") +
                " from one consistent direction")
    elif re.search(r"\b(morning|sunrise|dawn)\b", text):
        base = "Soft morning light from one consistent direction"
    elif re.search(r"\b(evening|sunset|dusk|golden hour)\b", text):
        base = "Warm low evening light from one consistent direction"
    elif re.search(r"\b(night|midnight)\b", text):
        base = "Dim night lighting from the practical light sources in the setting"
    elif re.search(r"\b(rain|rainy|cloud|cloudy|overcast|storm)\b", text):
        base = "Soft diffused daylight through the cloud cover"
    elif re.search(r"\b(bright)\b", text):
        base = "Bright daylight from one consistent direction"
    elif re.search(r"\b(room|kitchen|bedroom|classroom|hall|indoors?|interior)\b", text):
        base = "Consistent interior light from the windows and practical sources in the room"
    else:
        base = "Consistent natural light matching the setting"
    focus = ("establishing the whole space" if index == 0 else
             "keeping the same source, direction and colour as the previous shot")
    return f"{base}, {focus}; no flicker or colour change."


# Generic sound vocabulary: a cue is only planned when the brief or the
# shot text itself grounds that sound.
_SOUND_PATTERNS = (
    ("rain", r"\b(rain|rainfall|raining|raindrops|rainy)\b", True),
    ("thunder", r"\b(thunder|thunderclap|thunderstorm)\b", False),
    ("wind", r"\b(wind|windy|breeze|breezy|gusts?)\b", True),
    ("birds", r"\b(birds?|chirping|birdsong)\b", True),
    ("water", r"\b(stream|river|waterfall|ocean|waves|surf|fountain|splash\w*|lake|pond|sea|shore|boat|rowing|sailing)\b", True),
    ("fire", r"\b(fireplace|campfire|crackling fire)\b", True),
    ("traffic", r"\b(traffic|busy street|cars pass|roadside)\b", True),
    ("insects", r"\b(crickets?|cicadas?|buzzing bees|insects?)\b", True),
    ("leaves", r"\b(rustling leaves|leaves rustle|foliage rustles?)\b", True),
    ("room", r"\b(indoors|indoor|room|bedroom|kitchen|classroom|hallway|interior)\b", True),
    ("footsteps", r"\b(walk\w*|run\w*|jog\w*|footsteps|steps|stomp\w*)\b", False),
    ("door", r"\b(door opens|door closes|door slams|opening the door|closing the door)\b", False),
    ("chopping", r"\b(chop(?:s|ping|ped)?|slicing|dicing|mincing)\b", False),
    ("sizzle", r"\b(sizzl\w*|frying|searing)\b", False),
    ("utensils", r"\b(stir\w*|whisk\w*|clink\w*|utensils?)\b", False),
    ("appliance", r"\b(blend\w*|grind\w*|mixer runs|blender runs)\b", False),
    ("pouring", r"\bpour\w*\b[^.]{0,40}\b(water|tea|oil|milk|juice|into|jug|bottle|pot|cup|glass)\b", False),
    ("impact", r"\b(collid\w*|crash\w*|knock\w*|slam\w*|thud\w*|bounce\w*|drops?\s+(?:the|a|an)|falls?\s+down|fell)\b", False),
)


def generic_sound_mix(brief: str, shots: list[dict], duration: float) -> list[dict]:
    """Scene sound mix grounded in the brief/shot text, speech on top.

    Ambient beds are contiguous across their scene: a bed grounded by
    the brief or any shot of the scene plays without gaps until a
    planned change in the brief (rain stops / sun comes out ends a
    weather bed at the final bright shot), never disappearing for a
    shot that merely does not mention it. Footsteps cover the full
    movement shot; short action sounds start with their shot. At most
    two beds overlap, via clean_sound_mix.
    """
    cues = []
    brief_text = str(brief or "")
    valid = []
    for shot in shots or []:
        if not isinstance(shot, dict):
            continue
        try:
            float(shot["start_seconds"]); float(shot["end_seconds"])
        except (KeyError, TypeError, ValueError):
            continue
        valid.append(shot)
    # Sequential scene groups.
    scenes = []
    for shot in valid:
        if scenes and scenes[-1][0].get("scene_id") == shot.get("scene_id"):
            scenes[-1].append(shot)
        else:
            scenes.append([shot])
    weather_change = bool(re.search(
        r"\b(sun comes out|clouds? clear|rain stops|stops raining|"
        r"storm passes|wind drops|dawn breaks|brightens?)\b",
        brief_text, re.I))
    for scene_index, scene in enumerate(scenes):
        scene_start = float(scene[0]["start_seconds"])
        scene_end = float(scene[-1]["end_seconds"])
        scene_text = " ".join(
            str(shot.get(key) or "") for shot in scene
            for key in ("scene_title", "action", "staging", "environment"))
        # Negated mentions ground nothing: "no splash or puddle inside"
        # in a weather-boundary sentence must not create a water bed
        # that then crowds out the actual rain bed.
        scene_text = re.sub(
            r"\b(?:no|never|without|not)\b(?:\s+\w+){0,5}",
            " ", scene_text, flags=re.I)
        speaking = any(shot.get("dialogue") for shot in scene)
        for sound, pattern, is_bed in _SOUND_PATTERNS:
            if not is_bed:
                continue
            if re.search(r"\b(no|without|silent|omit|exclude)\s+"
                         r"(?:any\s+)?" + re.escape(sound) + r"\b",
                         brief_text, re.I):
                continue
            grounded = bool(re.search(pattern, scene_text, re.I)) or (
                scene_index == 0 and bool(re.search(pattern, brief_text, re.I)))
            if not grounded:
                continue
            bed_end = scene_end
            if weather_change and sound in {"rain", "wind"} and len(scene) > 1:
                # The weather bed eases through the transition shot
                # and stops for the final changed shot; it never
                # vanishes mid-scene and returns.
                bed_end = float(scene[-1]["start_seconds"])
                if bed_end <= scene_start:
                    bed_end = scene_end
            cues.append({
                "sound": sound,
                "start_seconds": round(scene_start, 2),
                "end_seconds": round(bed_end, 2),
                "level": "soft" if speaking or sound in
                         {"room", "insects", "leaves"} else "medium",
            })
    for shot in valid:
        start, end = float(shot["start_seconds"]), float(shot["end_seconds"])
        action_text = " ".join(str(shot.get(key) or "") for key in
                               ("action", "staging"))
        speaking = bool(shot.get("dialogue"))
        for sound, pattern, is_bed in _SOUND_PATTERNS:
            if is_bed or not re.search(pattern, action_text, re.I):
                continue
            if re.search(r"\b(no|without|silent|omit|exclude)\s+"
                         r"(?:any\s+)?" + re.escape(sound) + r"\b",
                         brief_text, re.I):
                continue
            cues.append({
                "sound": sound,
                "start_seconds": round(start, 2),
                "end_seconds": round(end if sound == "footsteps"
                                     else min(end, start + 2.0), 2),
                "level": "soft" if speaking else "medium",
            })
    merged = []
    for cue in sorted(cues, key=lambda c: (c["sound"], c["start_seconds"])):
        if (merged and merged[-1]["sound"] == cue["sound"]
                and cue["start_seconds"] <= merged[-1]["end_seconds"] + 0.05):
            merged[-1]["end_seconds"] = max(merged[-1]["end_seconds"],
                                            cue["end_seconds"])
            if "soft" in {merged[-1]["level"], cue["level"]}:
                merged[-1]["level"] = "soft"
        else:
            merged.append(dict(cue))
    windows = [(float(d["time_seconds"]), float(d["time_seconds"]) + 3.0)
               for shot in valid
               for d in shot.get("dialogue") or [] if isinstance(d, dict)
               and d.get("time_seconds") is not None]
    return clean_sound_mix(merged, valid, windows, brief_text)


def build_beat_raw_plan(topic: str, characters: list[dict], duration: float,
                            verse_lines=None, *, lip_synced: bool = False,
                            narration: bool = False, ambience: bool = False) -> dict:
    """Beat storyboard built only from brief + cast + settings.

    Internal expansion helper only: Tara never delivers this as a
    fallback prompt when the planner model fails (that fails clearly).

    One shot per spoken/sung line (or per descriptive beat), each with
    its own action, staging, camera and lighting parsed from that beat,
    a concrete environment lock per scene, and a grounded sound mix.
    Returns the raw shape _normalize_video_story_plan validates.
    """
    cast, _name_map = derive_cast(topic, characters)
    names = [c["name"] for c in cast]
    beats = extract_brief_beats(topic, verse_lines, names)
    # Keep shots watchable: at most one per ~2.5s, merging extra beats.
    max_beats = max(1, int(float(duration) // 2.5))
    while len(beats) > max_beats and len(beats) > 1:
        last = beats.pop()
        beats[-1] = {**beats[-1],
                     "context": (beats[-1]["context"] + " " + last["context"]).strip(),
                     "dialogue": (beats[-1]["dialogue"] + " " + last["dialogue"]).strip()}
    count = len(beats)
    arc = emotion_arc(topic, count)
    span = float(duration) / count
    shots, environments, narration_cues = [], [], []
    scene_number, current_setting = 0, None
    # Scene groups first, so each scene's layout is synthesised from
    # all elements that scene names (a door/garden named in a later
    # beat of the scene is in the layout from the first frame).
    _place_heads = {"room", "kitchen", "bedroom", "bathroom", "hall",
                    "library", "classroom", "office", "shop", "market",
                    "square", "street", "garden", "park", "field",
                    "forest", "beach", "river", "bridge", "house",
                    "home", "village", "city", "station", "platform",
                    "mountain", "cave", "boat", "ship", "train",
                    "school", "hospital", "restaurant", "cafe", "workshop"}
    _scene_of, _scene_texts, _current = [], [], None
    for _index, _beat in enumerate(beats):
        _setting = _beat["setting"] or _current or ""
        _new = bool(_setting and _setting != _current and
                    _setting.split()[-1].casefold() in _place_heads)
        if _index == 0 or _new:
            _scene_texts.append([])
            _current = _setting
        _scene_of.append(len(_scene_texts) - 1)
        _scene_texts[-1].append(_beat["context"])
    _scene_envs = [scene_environment(topic, names, " ".join(texts))
                   for texts in _scene_texts]
    _scene_elements = []
    for _env, _texts in zip(_scene_envs, _scene_texts):
        _candidates = brief_setting_elements(
            " ".join(_texts) + " " + str(topic or ""), names)
        _scene_elements.append(
            [e for e in _candidates if e in _env.casefold()])
    for index, beat in enumerate(beats):
        start = round(index * span, 2)
        end = round(float(duration) if index == count - 1 else (index + 1) * span, 2)
        setting = beat["setting"] or current_setting or ""
        place_heads = {"room", "kitchen", "bedroom", "bathroom", "hall", "library",
                       "classroom", "office", "shop", "market", "square", "street",
                       "garden", "park", "field", "forest", "beach", "river",
                       "bridge", "house", "home", "village", "city", "station",
                       "platform", "mountain", "cave", "boat", "ship", "train",
                       "school", "hospital", "restaurant", "cafe", "workshop"}
        new_place = bool(setting and setting != current_setting
                         and setting.split()[-1].casefold() in place_heads)
        if index == 0 or new_place:
            scene_number += 1
            current_setting = setting
            environments.append({
                "scene_id": f"scene-{scene_number}",
                "description": _scene_envs[_scene_of[index]],
            })
        scene_id = f"scene-{scene_number}"
        speaker = beat["speaker"] if beat["speaker"] in names else \
            (names[0] if beat["dialogue"] and names else "")
        members = _members_for_text(beat["context"], cast)
        if beat["dialogue"] and speaker:
            speaker_member = next((c for c in cast if c["name"] == speaker), None)
            if speaker_member is not None and speaker_member not in members:
                members = [speaker_member] + members
        elif not members and len(cast) == 1 and re.search(
                r"\b(he|she|they|it)\b", beat["context"], re.I):
            members = list(cast)
        context = harmonize_openable_actor(harmonize_emotion(
            sanitize_visual_text(beat["context"], members, cast,
                                 _name_map), arc[index]), members) or \
            extract_environment(topic, names)
        props = beat["props"]
        prop_text = (" The " + props[0] + " stays in the same place "
                     "unless visibly moved by a visible actor." if props else "")
        phase = phase_for(index, count, members)
        beat = {**beat, "emotion": arc[index]}
        article = "an" if beat["emotion"][:1] in "aeiou" else "a"
        if beat["dialogue"] and lip_synced and speaker and not brief_forbids_dialogue(topic):
            action = (f"{context.rstrip('.')}. {speaker} delivers this line with {article} "
                      f"{beat['emotion']} expression, mouth visibly opening and "
                      f"closing in lip-sync, gaze directed at the subject of the "
                      f"line. {phase}" + prop_text)
            cue_at = start + min(0.5, span * 0.15)
            if index == count - 1:
                words = max(1, len(beat["dialogue"].split()))
                line_seconds = max(2.6, words / 1.6) if verse_lines else max(1.0, words / 2.4)
                cue_at = max(cue_at, float(duration) - line_seconds - 1.2)
            dialogue = [{
                "time_seconds": round(min(cue_at, max(start, end - 0.4)), 2),
                "speaker": speaker, "text": beat["dialogue"],
                "delivery": ("sung" if verse_lines else "spoken")
                            + f", {beat['emotion']}, mouth visibly opening and closing",
            }]
        elif beat["dialogue"] and narration and not brief_forbids_dialogue(topic):
            action = (f"{context.rstrip('.')}. The action plays out with {article} "
                      f"{beat['emotion']} mood while the narration is heard "
                      f"off-screen; no character mouths the narration. {phase}" + prop_text)
            dialogue = []
            narration_cues.append({
                "time_seconds": round(start + min(0.5, span * 0.15), 2),
                "text": beat["dialogue"]})
        else:
            action = (f"{context.rstrip('.')}. The beat plays out in full with {article} "
                      f"{beat['emotion']} mood, each movement completed before "
                      f"the cut. {phase}" + prop_text)
            dialogue = []
        first_in_scene = index == 0 or _scene_of[index] != _scene_of[index - 1]
        staging = staging_for(
            members, beat["emotion"], setting, props,
            speaking=bool(dialogue),
            elements=_scene_elements[_scene_of[index]]
            if first_in_scene else None)
        camera = camera_for(index, count, members, speaking=bool(dialogue))
        shots.append({
            "id": f"shot-{index + 1}", "scene_id": scene_id,
            "scene_title": (_clean_sentence(setting).title() if setting
                            else f"Part {index + 1}" if count > 1 else "Scene"),
            "start_seconds": start, "end_seconds": end,
            "characters": [m["name"] for m in members], "action": action[:600],
            "staging": staging[:650], "camera": camera,
            "lighting": _lighting_for(topic, beat["context"], index, count),
            "environment": environments[-1]["description"],
            "dialogue": dialogue,
        })
    for _index, _correction in continuity_corrections(shots, topic).items():
        shots[_index]["action"] = (
            shots[_index]["action"].rstrip(".") + ". " + _correction)[:700]
    soundscape = generic_sound_mix(topic, shots, float(duration)) if ambience else []
    return {
        "characters": cast, "environments": environments, "shots": shots,
        "narration": narration_cues, "soundscape": soundscape,
        "vocal_performance": vocal_for(
            has_dialogue=any(s["dialogue"] for s in shots),
            narration_cues=narration_cues, lip_synced=lip_synced,
            narration=narration, verse=bool(verse_lines)),
        "generation_prompt": ("Follow the timeline, character bible and "
                              "environment lock above exactly, in order."),
    }


def _normalised(text: str) -> str:
    return re.sub(r"\W+", " ", str(text or "").casefold()).strip()


_STATIC_CAMERA_RE = re.compile(
    r"\b(static camera|locked[ -]off|locked camera|fixed camera|"
    r"tripod( shot)?|camera (stays|remains|is) (still|fixed|static|locked)|"
    r"no camera movement|without camera movement)\b", re.I)
_INDOOR_PLACE_WORDS = (
    "room|bedroom|kitchen|bathroom|living room|dining room|study|"
    "playroom|nursery|hallway|classroom|library|office|workshop|shop|"
    "restaurant|cafe|hospital|clinic|church|school")
_INDOOR_WEATHER_RE = re.compile(
    r"\b(rain|raining|snow|snowing|hail|drizzle|downpour|storm|"
    r"splash\w*|puddles?|pooling water|water)\b[^.;]{0,50}"
    r"\b(inside|indoors|in the (?:"
    + _INDOOR_PLACE_WORDS + r")|on the (?:room )?floor)\b"
    r"|\b(inside|indoors|in the (?:"
    + _INDOOR_PLACE_WORDS + r"))\b[^.;]{0,50}"
    r"\b(rain|raining|snow|snowing|hail|drizzle|downpour|"
    r"splash\w*|puddles?)\b", re.I)
_INDOOR_LIQUID_BRIEF_RE = re.compile(
    r"\b(flood|flooding|leak|leaking|burst pipe|spill|spilled|"
    r"mop|bucket|sink|bathtub|bath|aquarium|fish tank)\b", re.I)
_DUPLICATE_PROP_RE = re.compile(
    r"\b(another|second|duplicate|identical|two|three)\s+"
    r"(?:identical\s+)?([a-z][\w-]*(?:\s+[a-z][\w-]*)?)\b", re.I)


def plan_quality_issues(plan: dict, brief: str = "", *,
                        ambience: bool = False,
                        narration: bool | None = None,
                        lip_synced: bool | None = None,
                        selected_names=(),
                        stick_cast_mode: str | None = None,
                        stick_captions: bool = False) -> list[str]:
    """Reject degraded plans: placeholder environment, identical shots,
    generic camera/lighting everywhere, or a missing sound mix.

    Used as a gate on both planner output (retry with more time) and
    the deterministic fallback (which is built to pass it).
    """
    issues = []
    shots = [s for s in (plan or {}).get("shots") or [] if isinstance(s, dict)]
    if not shots:
        return ["the plan has no shots"]
    environments = {}
    for shot in shots:
        env = str(shot.get("environment") or "").strip()
        if env:
            environments.setdefault(str(shot.get("scene_id") or ""), env)
    if not environments:
        issues.append("every scene needs a concrete environment description")
    for scene_id, env in environments.items():
        lowered = env.casefold()
        if any(phrase in lowered for phrase in _PLACEHOLDER_PHRASES):
            issues.append(f"scene {scene_id or '?'} environment is a placeholder "
                          f"({env[:80]!r}); describe the actual place, layout and objects")
        elif len(env) < 40:
            issues.append(f"scene {scene_id or '?'} environment is too thin "
                          f"({env[:80]!r}); describe the actual place, layout and objects")
    actions = [_normalised(s.get("action")) for s in shots]
    if len(shots) > 1:
        seen = {}
        for index, action in enumerate(actions):
            if action in seen:
                issues.append(f"shots {seen[action] + 1} and {index + 1} have identical "
                              "action text; give each shot its own action from its beat")
                break
            seen[action] = index
        # Near-identical actions (e.g. the truncated brief repeated).
        word_sets = [set(a.split()) for a in actions]
        for i in range(len(shots)):
            for j in range(i + 1, len(shots)):
                union = word_sets[i] | word_sets[j]
                if union and len(word_sets[i] & word_sets[j]) / len(union) > 0.88:
                    issues.append(f"shots {i + 1} and {j + 1} actions are near-identical; "
                                  "stage each beat differently")
                    i = len(shots)
                    break
            else:
                continue
            break
    if len(shots) > 2:
        cameras = {_normalised(s.get("camera")) for s in shots}
        lightings = {_normalised(s.get("lighting")) for s in shots}
        if len(cameras) == 1 and len(lightings) == 1:
            issues.append("camera and lighting are identical in every shot; "
                          "vary framing and light focus per beat")
    # Meta-instructions must never leak into scene description.
    for index, shot in enumerate(shots):
        blob = " ".join(str(shot.get(k) or "") for k in
                        ("environment", "action", "staging")).casefold()
        leaked = [phrase for phrase in _META_PHRASES if phrase in blob]
        if leaked:
            issues.append(f"shot {index + 1} contains meta-instruction text "
                          f"({leaked[0]!r}); describe only the scene itself")
            break
    # Camera movement, weather boundary and prop-count gates.  A
    # static camera is allowed only when the brief explicitly asks
    # for one (layout phrases like "fixed in every shot" are
    # continuity, not a static request); weather/water indoors and
    # duplicate-prop phrasing are rejected unless the brief itself
    # states them (a stated flood, two stated chairs, ...).
    brief_l_early = str(brief or "").casefold()
    static_allowed = bool(_STATIC_CAMERA_RE.search(brief_l_early))
    for index, shot in enumerate(shots):
        camera_text = " ".join(str(shot.get(k) or "") for k in
                               ("camera", "action", "staging"))
        if not static_allowed and _STATIC_CAMERA_RE.search(camera_text):
            issues.append(
                f"shot {index + 1} asks for a static/locked camera "
                "that the brief does not request; give the shot a "
                "motivated camera move (push-in, pan, track or "
                "pull-back) instead")
        action_text = " ".join(str(shot.get(k) or "") for k in
                               ("action", "staging"))
        for sentence in re.split(r"(?<=[.;])\s+", action_text):
            lowered = sentence.casefold()
            if re.search(r"\b(outside|beyond|through the window|"
                         r"no rain|never|stays dry|kept dry)\b", lowered):
                continue
            if _INDOOR_WEATHER_RE.search(sentence) and not (
                    _INDOOR_LIQUID_BRIEF_RE.search(brief_l_early)
                    and not re.search(r"\b(rain|snow|hail|drizzle|"
                                      r"downpour|storm)\b", lowered)):
                issues.append(
                    f"shot {index + 1} puts weather or water indoors "
                    f"({sentence.strip()[:80]!r}); weather stays "
                    "outside the building and the interior stays dry")
                break
        for match in _DUPLICATE_PROP_RE.finditer(action_text):
            phrase = match.group(0).casefold()
            noun = match.group(2).casefold()
            if phrase in brief_l_early:
                continue
            if not _physical_prop(noun.split()):
                continue
            if match.group(1).casefold() in {"two", "three"} \
                    and re.search(r"\b" + re.escape(noun) + r"\b",
                                  brief_l_early):
                continue
            issues.append(
                f"shot {index + 1} describes a duplicate prop "
                f"({phrase!r}) that the brief does not state; each "
                "named prop exists exactly once")
            break
    if re.search(r"\([^)]*\b(?:of these|of those)\b[^)]*\)",
                 " ".join(str(s.get("environment") or "") for s in shots), re.I):
        issues.append("environment prop list contains stopwords "
                      "('of these'); name only the actual props")
    # Sung/dialogue structure: one shot per line, no silent tail shots.
    lines = sung_lines(brief)
    dialogues = [d for shot in shots for d in shot.get("dialogue") or []
                 if isinstance(d, dict) and d.get("text")]
    if lines:
        if len(shots) != len(lines):
            issues.append(f"{len(lines)} sung lines need exactly {len(lines)} "
                          f"shots, not {len(shots)}; extra shots leave silent "
                          "time after the song")
        silent = [i + 1 for i, shot in enumerate(shots)
                  if not (shot.get("dialogue") or [])]
        if silent:
            issues.append(f"shots {silent} have no dialogue while sung lines "
                          "are requested; put one line in every shot")
        missing = missing_spoken_lines(
            lines, " ".join(str(d.get("text") or "") for d in dialogues))
        if missing:
            issues.append("sung lines missing from the plan: "
                          + "; ".join(missing))
    if dialogues:
        try:
            duration = float(plan.get("duration_seconds") or
                             shots[-1].get("end_seconds") or 0)
            last = max(dialogues, key=lambda d: float(d.get("time_seconds") or 0))
            words = max(1, len(str(last.get("text") or "").split()))
            line_seconds = max(2.6, words / 1.6) if lines else max(1.0, words / 2.4)
            tail = duration - (float(last.get("time_seconds") or 0) + line_seconds)
            if tail > 2.5:
                issues.append(f"the final line ends about {tail:.1f}s before "
                              "the video ends; align dialogue timing so at "
                              "most ~1.5s of outro remains")
        except (TypeError, ValueError):
            pass
    # A stated light/emotion change must actually happen by the end.
    brief_l = str(brief or "").casefold()
    if re.search(r"\b(sun comes out|brightens?|clouds? clear|"
                 r"rain stops|stops raining|dawn breaks|light returns)\b",
                 brief_l):
        last_light = str(shots[-1].get("lighting") or "").casefold()
        if not re.search(r"\b(sun|sunlight|bright|warm)\b", last_light):
            issues.append("the brief says the light brightens/sun comes out, "
                          "but the final shot lighting shows no change")
    arc = emotion_arc(brief, len(shots))
    if arc and arc[-1] in {"happy", "eager", "hopeful", "calm"}:
        last_action = str(shots[-1].get("action") or "").casefold()
        if re.search(r"\b(sad|sadly|crying|tears)\b", last_action) and not \
                re.search(r"\b(happy|smile|smiling|joy|eager|hopeful)\b", last_action):
            issues.append("the brief ends in a brighter emotion but the final "
                          "shot resets to sad; keep the emotion arc in order")

    # --- Cast grounding / narrator / species / prop / weather gates ---
    options = (plan or {}).get("audio_options") or {}
    if narration is None:
        narration = bool(options.get("narration_requested"))
    if lip_synced is None:
        lip_synced = bool(options.get("lip_synced_requested"))
    characters = [c for c in (plan or {}).get("characters") or []
                  if isinstance(c, dict) and c.get("name")]
    selected = {str(n).casefold() for n in selected_names or ()}
    narration_cues = (plan or {}).get("narration") or []
    for character in characters:
        name = str(character["name"]).strip()
        identity = str(character.get("visual_identity") or "")
        if is_narrator_name(name):
            issues.append(
                "a narrator must never be a cast/bible entry or staged "
                "visible; narration is off-screen voice only")
        elif stick_cast_mode and name.casefold() in {
                "the stick figure", "stick figure", "the figure"}:
            pass  # generic label for the settings stick cast
        elif not name.casefold().startswith("the ") and \
                name.casefold() not in selected and brief and \
                not re.search(r"\b" + re.escape(name) + r"\b", brief, re.I):
            issues.append(
                f"cast member {name!r} is invented: names may come only "
                "from the brief, selected characters or UI settings; "
                "unnamed subjects keep a generic label")
        if _thin_identity(name, identity):
            issues.append(
                f"character bible entry for {name!r} is empty "
                f"({identity[:40]!r}); give a meaningful identity from "
                "the brief/character data or omit the entry")
    if brief_forbids_dialogue(brief) and (dialogues or narration_cues):
        issues.append("the brief says no dialogue, but the plan contains "
                      "spoken/narrated lines; remove all speech")
    if not narration and not lip_synced and options and \
            (dialogues or narration_cues):
        issues.append("audio is off (no narration, no lip-sync) but the "
                      "plan contains dialogue/narration")
    if narration_cues and not narration and options:
        issues.append("narration cues present but narration was not "
                      "requested; remove the narrator")
    if narration and not lip_synced and not narration_cues and \
            not brief_forbids_dialogue(brief):
        issues.append("narration was requested but the plan has no "
                      "narration cues; write one narration line per "
                      "scene, off-screen, with no visible narrator")
    vocal = (plan or {}).get("vocal_performance") or {}
    if not dialogues and not narration_cues:
        style = str(vocal.get("style") or "").casefold()
        direction = str(vocal.get("direction") or "")
        if style not in {"", "none", "auto"}:
            issues.append(
                f"voice performance style {style!r} with no dialogue or "
                "narration; there must be no narrator/voice performance")
        elif _NARRATOR_RE.search(direction) and not re.search(
                r"\bno\b[^.]*\b(narrator|narration)\b", direction, re.I):
            issues.append("voice direction mentions a narrator although "
                          "there is no dialogue or narration")
    by_name = {str(c["name"]): c for c in characters}
    for index, shot in enumerate(shots):
        who = [str(n) for n in shot.get("characters") or []]
        members = [by_name[n] for n in who if n in by_name]
        kinds = {cast_kind(m["name"], m.get("visual_identity", ""))
                 for m in members}
        blob = " ".join(str(shot.get(k) or "") for k in
                        ("action", "staging"))
        if any(is_narrator_name(n) for n in who):
            issues.append(f"shot {index + 1} stages the narrator as a "
                          "visible character; a narrator is voice only")
        elif _NARRATOR_RE.search(blob) and re.search(
                r"narrator[^.]*\b(expression|hands?|face|placed|facing|"
                r"stands|sits|visible|body)\b", blob, re.I):
            issues.append(f"shot {index + 1} stages the narrator visibly "
                          "(expression/hands/body); voice only, never shown")
        anatomy_blob = re.sub(
            r"\b(no|never|not|without)\b[^.;]*\b(hands?|fingers|"
            r"human posture)\b", "", blob, flags=re.I)
        if "animal" in kinds and "human" not in kinds and re.search(
                r"\b(hands?|fingers|speaker'?s? face|human posture)\b",
                anatomy_blob, re.I):
            issues.append(
                f"shot {index + 1} gives an animal hands/a speaker face; "
                "use species-appropriate paws, body, head, ears and tail")
        if re.search(r"\b(?:a|an|the|one)?\s*disembodied hand\b|"
                     r"\ba (?:hand|paw)\s+(?:places|puts|sets|serves|moves|"
                     r"picks up)\b", blob, re.I) or (
                "animal" in kinds and "human" not in kinds and re.search(
                    r"\b(?:places|puts|sets|serves|pours)\s+"
                    r"(?:a|an|the)\b", blob, re.I)):
            issues.append(
                f"shot {index + 1} has a disembodied hand; a prop action "
                "needs a visible actor in the cast or the prop is "
                "already in place")
        if "human" not in kinds and re.search(
                r"\b(?:is|are|was|were|gets?|being)\s+"
                r"(?:placed|put|set|served|laid|positioned)\s+"
                r"(?:on|in|onto|into|beside|near|at)\b", blob, re.I):
            issues.append(
                f"shot {index + 1} places a prop with no visible actor; "
                "rewrite it as already in place or add the actor from "
                "the brief/cast")
        # Lighting/weather only from the brief.
        light_env = " ".join(str(shot.get(k) or "") for k in
                             ("lighting", "environment"))
        grounded_by = {"cloud": r"cloud|rain|storm|overcast",
                       "thunder": r"thunder|storm",
                       "lightning": r"lightning|storm"}
        for term in _WEATHER_TERMS:
            if re.search(r"\b" + term, light_env, re.I) and \
                    not re.search(r"\b(?:" + grounded_by.get(term, term) +
                                  r")", brief_l):
                issues.append(
                    f"shot {index + 1} invents weather ({term}) that the "
                    "brief does not state; lighting/weather come only "
                    "from the brief")
                break
        if re.search(r"\b(sunlight|sunshine|sunny)\b", brief_l) and \
                not re.search(r"\b(cloud|rain|overcast|storm)\b", brief_l) and \
                re.search(r"\b(cloud cover|overcast|diffused daylight "
                          r"through the cloud)\b", light_env, re.I):
            issues.append(
                f"shot {index + 1} lighting shows cloud cover although "
                "the brief states sunlight with no cloud/rain")
    # --- Layout / emotion / continuity / coverage / sound gates ---
    # Environment must be a concrete layout, not a copied brief
    # sentence, and must not list abstract words as props.
    brief_sentences = [re.sub(r"\W+", " ", sentence.casefold()).strip()
                       for sentence in _context_sentences(brief)
                       if len(sentence.split()) >= 6]
    for scene_id, env in environments.items():
        lowered = env.casefold()
        if not re.search(r"\b(foreground|background|midground|left|"
                         r"right|centre|center|back wall|visible through|"
                         r"locked positions?)\b", lowered):
            issues.append(
                f"scene {scene_id or '?'} environment has no concrete "
                "layout (foreground/background/left/right/back wall); "
                "place every named element in a fixed position")
        env_words = re.sub(r"\W+", " ", lowered).strip()
        for sentence in brief_sentences:
            if sentence and sentence in env_words:
                issues.append(
                    f"scene {scene_id or '?'} environment copies a "
                    "brief sentence instead of synthesising a concrete "
                    "layout from its named elements")
                break
        for listed in re.findall(r"\(([^)]*)\)", env):
            for item in listed.split(","):
                item = item.strip()
                if item and not _physical_prop(item.split()):
                    issues.append(
                        f"environment prop list contains a non-physical "
                        f"item ({item!r}); name only actual props")
                    break
    # One emotion per beat across action, staging and delivery; a
    # transition is allowed only when the action plans it.
    arc_by_shot = emotion_arc_for_actions(
        brief, [str(s.get('action') or '') for s in shots])
    for index, shot in enumerate(shots):
        blob = " ".join(str(shot.get(k) or "") for k in
                        ("action", "staging"))
        delivery = " ".join(str(d.get("delivery") or "")
                            for d in shot.get("dialogue") or []
                            if isinstance(d, dict))
        found = emotions_in(blob) | emotions_in(delivery)
        if len(found) > 1 and not _TRANSITION_RE.search(blob):
            issues.append(
                f"shot {index + 1} mixes emotions "
                f"({', '.join(sorted(found))}) across action/staging/"
                "delivery; keep one emotion per beat, with any change "
                "as a single planned transition")
        elif len(found) == 1 and arc_by_shot and \
                arc_by_shot[index] in _EMOTION_CUES and \
                found != {arc_by_shot[index]} and \
                not _TRANSITION_RE.search(blob):
            issues.append(
                f"shot {index + 1} emotion {sorted(found)[0]!r} "
                f"conflicts with the brief's emotion arc "
                f"({arc_by_shot[index]!r} for this beat)")
        # Staging template may only stage physical props.
        for staged in re.findall(
                r"\b(?:The ([a-z][\w-]*(?: [a-z][\w-]*)?) is "
                r"(?:visible from the first frame|in its locked place)"
                r"|Exactly one ([a-z][\w-]*(?: [a-z][\w-]*)?) exists)",
                str(shot.get("staging") or ""), re.I):
            staged = staged[0] or staged[1]
            if not _physical_prop(staged.split()):
                issues.append(
                    f"shot {index + 1} staging stages a non-physical "
                    f"prop ({staged!r}); stage only actual objects")
    # Prop/openable state changes need the visible change on camera.
    for index, correction in continuity_corrections(shots, brief).items():
        blob = " ".join(str(shots[index].get(k) or "") for k in
                        ("action", "staging"))
        if "continuity:" not in blob.casefold():
            issues.append(
                f"shot {index + 1} has a prop/door state contradiction "
                f"with no visible change: {correction}")
    # Every named setting element must be staged somewhere (action or
    # staging), not merely mentioned in the brief/environment.
    if brief:
        staged_text = " ".join(
            str(shot.get(k) or "") for shot in shots
            for k in ("action", "staging")).casefold()
        synonyms = {"home": ("home", "house"), "house": ("house", "home"),
                    "shop": ("shop", "store"), "store": ("store", "shop"),
                    "path": ("path", "trail"), "trail": ("trail", "path")}
        for element in brief_setting_elements(brief):
            head = element.split()[-1]
            names = synonyms.get(head, (element, head))
            if not any(re.search(r"\b" + re.escape(name) + r"s?\b",
                                 staged_text) for name in names):
                issues.append(
                    f"brief setting element {element!r} is never "
                    "staged in any shot; place it visibly in the "
                    "layout and in at least one shot")
    # Sound beds contiguous; footsteps cover the full movement.
    soundscape = [c for c in (plan or {}).get("soundscape") or []
                  if isinstance(c, dict)
                  and c.get("start_seconds") is not None
                  and c.get("end_seconds") is not None]
    by_sound = {}
    for cue in soundscape:
        by_sound.setdefault(str(cue.get("sound")), []).append(cue)
    for sound, cues in by_sound.items():
        if sound not in _BEDS:
            continue
        ordered = sorted(cues, key=lambda c: float(c["start_seconds"]))
        for earlier, later in zip(ordered, ordered[1:]):
            gap = float(later["start_seconds"]) - float(earlier["end_seconds"])
            if gap > 0.05:
                gap_text = " ".join(
                    str(shot.get(k) or "") for shot in shots
                    if shot.get("start_seconds") is not None
                    and float(shot["start_seconds"]) < float(later["start_seconds"])
                    and float(shot["end_seconds"]) > float(earlier["end_seconds"])
                    for k in ("action", "staging", "lighting"))
                if not re.search(
                        r"\b(rain stops|stops raining|sun comes out|"
                        r"clouds? clear|wind drops|storm passes)\b",
                        gap_text, re.I):
                    issues.append(
                        f"sound bed {sound!r} disappears for {gap:.1f}s "
                        "and returns with no planned stop; ambient beds "
                        "run contiguously until a planned change")
    for cue in by_sound.get("footsteps", []):
        movement = [shot for shot in shots
                    if shot.get("start_seconds") is not None
                    and re.search(r"\b(walk|walks|walking|run|runs|"
                                  r"running|jog|jogs|jogging|steps)\b",
                                  str(shot.get("action") or ""), re.I)
                    and float(shot["start_seconds"]) < float(cue["end_seconds"])
                    and float(shot["end_seconds"]) > float(cue["start_seconds"])]
        if movement:
            move_end = max(float(shot["end_seconds"]) for shot in movement)
            if float(cue["end_seconds"]) < move_end - 0.3:
                issues.append(
                    "footsteps stop before the movement ends; footsteps "
                    "cover the full walk/run until it finishes")
    # --- Settings contradictions (stick cast / captions) ---
    # UI settings are authoritative: a stick plan must stage its stick
    # figure(s), and captions-on must not be contradicted by a
    # no-subtitles instruction anywhere in the plan text.
    if stick_cast_mode:
        visible = [c for c in characters
                   if not is_narrator_name(str(c.get("name") or ""))]
        staged = [n for shot in shots for n in (shot.get("characters") or [])
                  if not is_narrator_name(str(n))]
        if not visible and not staged:
            issues.append(
                "stick figure plan has no visible stick character; the "
                f"{stick_cast_mode} stick cast from settings must be "
                "staged visibly in every shot (generic label 'the stick "
                "figure' when unnamed)")
        blob_all = " ".join(
            str(shot.get(k) or "") for shot in shots
            for k in ("action", "staging", "environment"))
        blob_all += " " + str((plan or {}).get("generation_prompt") or "")
        if re.search(r"\bno (visible )?characters?\b|\bno one (is )?visible\b",
                     blob_all, re.I):
            issues.append(
                "stick figure plan says no visible characters although "
                "the stick cast is on screen; stage the stick figure(s)")
        if stick_captions and re.search(
                r"\bno (subtitles|captions|on[- ]screen text)\b",
                blob_all, re.I):
            issues.append(
                "captions are on in settings but the plan says no "
                "subtitles/captions; captions show the narration line "
                "and no other text is drawn")
    if ambience:
        grounded = any(re.search(pattern, str(brief or "") + " " + " ".join(
            str(s.get(k) or "") for s in shots
            for k in ("action", "staging", "environment")), re.I)
            for _sound, pattern, _bed in _SOUND_PATTERNS)
        if grounded and not (plan or {}).get("soundscape"):
            issues.append("ambient sound was requested and the brief grounds "
                          "sounds, but the plan has no scene sound mix")
    return issues


def repair_stick_plan(plan, stick_cast_mode, stick_captions=False):
    """Deterministically stage the settings stick cast in a plan.

    The planner often returns an empty cast for stick figure (no
    gallery character) or contradicts settings with "no visible
    characters / no subtitles". Settings are authoritative, so repair
    instead of rejecting every plan: inject the generic stick cast,
    stage it in every shot, and strip contradiction phrases.
    """
    if not stick_cast_mode or not isinstance(plan, dict):
        return plan
    label = "the stick figure" if stick_cast_mode != "multiple" else "the stick figures"
    characters = [c for c in plan.get("characters") or []
                  if isinstance(c, dict) and not is_narrator_name(str(c.get("name") or ""))]
    if not characters:
        plan["characters"] = [{
            "name": label,
            "visual_identity": "deterministic stick figure cast from settings; no gallery character",
            "dialogue_style": ""}]
    for shot in plan.get("shots") or []:
        if not isinstance(shot, dict):
            continue
        names = [n for n in shot.get("characters") or []
                 if not is_narrator_name(str(n))]
        shot["characters"] = names or [label]
        for key in ("action", "staging", "environment"):
            text = str(shot.get(key) or "")
            text = re.sub(r"\bno (visible )?characters?\b", label + " visible", text, flags=re.I)
            text = re.sub(r"\bno one (is )?visible\b", label + " is visible", text, flags=re.I)
            if stick_captions:
                text = re.sub(r"\bno (subtitles|captions|on[- ]screen text)\b",
                              "narration captions shown", text, flags=re.I)
            shot[key] = text
    prompt = str(plan.get("generation_prompt") or "")
    if prompt:
        prompt = re.sub(r"\bno (visible )?characters?\b", label + " visible", prompt, flags=re.I)
        if stick_captions:
            prompt = re.sub(r"\bno (subtitles|captions|on[- ]screen text)\b",
                            "narration captions shown", prompt, flags=re.I)
        plan["generation_prompt"] = prompt
    return plan


def dedupe_character_locks(text: str) -> str:
    """Keep at most one CHARACTER LOCKS block, with unique lines.

    Several paths (backend render, cast mapping, saved prompts) can
    each append a locks appendix; the generator should see it once.
    """
    text = str(text or "")
    markers = list(re.finditer(
        r"(?im)^[^\n]*(?:CHARACTER LOCKS|AUTHORITATIVE CONFIGURED CHARACTER LOCKS)[^\n]*\n",
        text))
    if len(markers) <= 1:
        if markers:
            head, block = text[:markers[0].start()], text[markers[0].start():]
            lines, seen = [], set()
            for line in block.splitlines():
                key = line.strip().casefold()
                if key and key in seen:
                    continue
                seen.add(key)
                lines.append(line)
            return head + "\n".join(lines)
        return text
    head = text[:markers[0].start()].rstrip()
    kept_lines, seen = [], set()
    for marker in markers:
        end = text.find("\n\n", marker.end())
        block = text[marker.start():end if end != -1 else len(text)]
        for line in block.splitlines()[1:]:
            key = line.strip().casefold()
            if key and key not in seen:
                seen.add(key)
                kept_lines.append(line)
    if not kept_lines:
        return head
    return head + "\n\nCHARACTER LOCKS:\n" + "\n".join(kept_lines)


def planner_output_budget(duration: float, max_shots: int,
                          dialogue_lines: int = 0) -> int:
    """Output tokens sized to the storyboard, not the video length.

    A 16s four-line plan needs roughly four compact shots (~1100
    tokens); reserving thousands of extra tokens only slows a local
    model down.
    """
    # Compact schema: the model writes scene/action/dialogue only;
    # staging, camera, lighting and timing are derived in code.
    estimate = 350 + max(1, max_shots) * 170 + max(0, dialogue_lines) * 40
    return int(min(4096, max(900, estimate)))


def expand_compact_plan(compact: dict, topic: str, characters: list[dict],
                        duration: float, verse_lines=None, *,
                        lip_synced: bool = False, narration: bool = False,
                        ambience: bool = False, max_shots: int = 24) -> dict:
    """Expand the planner model's compact JSON into a full raw plan.

    The model writes only what needs judgement: scene, action and
    dialogue per shot (plus cast identities only when no configured
    cast is supplied). Timing, staging, camera, lighting progression,
    environment lock and sound mix are derived deterministically from
    the brief, cast and UI settings, so a small/fast model can finish
    inside the budget and timing validation cannot fail on arithmetic.
    Raises ValueError with a correction-ready reason on bad shape.
    """
    if not isinstance(compact, dict):
        raise ValueError("return one JSON object with a shots array")
    raw_shots = compact.get("shots")
    if not isinstance(raw_shots, list) or not raw_shots:
        raise ValueError("shots must be a non-empty array")
    if len(raw_shots) > max(1, max_shots):
        raise ValueError(f"use at most {max_shots} shots")
    # Closed cast: selected characters, else subjects the brief itself
    # names/describes. Model-invented names are mapped to the unnamed
    # brief subject they describe or dropped; a narrator is never cast.
    # An object-only brief legitimately has an empty visible cast.
    cast, name_map = derive_cast(
        topic, characters,
        compact.get("cast") or compact.get("characters") or [])
    names = [c["name"] for c in cast]
    by_name = {c["name"]: c for c in cast}
    no_dialogue = brief_forbids_dialogue(topic) or \
        (not lip_synced and not narration)
    lines = [str(line).strip() for line in verse_lines or [] if str(line).strip()]
    if lines and len(raw_shots) != len(lines):
        # Deterministic repair, preserving the planner's own content:
        # extra shots (often a silent outro) merge into the final
        # line's shot; missing shots split a multi-sentence action.
        # The quality gate still requires exactly one shot per line.
        raw_shots = [dict(shot) if isinstance(shot, dict) else shot
                     for shot in raw_shots]
        while len(raw_shots) > len(lines):
            extra = raw_shots.pop()
            if isinstance(extra, dict) and isinstance(raw_shots[-1], dict):
                merged_action = " ".join(part for part in (
                    str(raw_shots[-1].get("action") or "").strip(),
                    str(extra.get("action") or "").strip()) if part)
                raw_shots[-1] = {**raw_shots[-1],
                                 "action": merged_action[:600]}
        while len(raw_shots) < len(lines):
            split_at = next(
                (i for i, shot in enumerate(raw_shots)
                 if isinstance(shot, dict) and len(re.split(
                     r"(?<=[.!?])\s+|;\s+",
                     str(shot.get("action") or ""))) >= 2), None)
            if split_at is None:
                break
            shot = raw_shots[split_at]
            pieces = [piece.strip() for piece in re.split(
                r"(?<=[.!?])\s+|;\s+", str(shot.get("action") or ""))
                if piece.strip()]
            raw_shots[split_at] = {**shot, "action": pieces[0]}
            raw_shots.insert(split_at + 1,
                             {**shot, "action": " ".join(pieces[1:])})
        if len(raw_shots) != len(lines):
            raise ValueError(f"{len(lines)} sung lines need exactly "
                             f"{len(lines)} shots, one line per shot")
    beats = extract_brief_beats(topic, lines or None, names)
    arc = emotion_arc_for_actions(
        topic, [str(i.get('action') or i.get('what') or '')
                if isinstance(i, dict) else '' for i in raw_shots])
    parsed = []
    for index, item in enumerate(raw_shots):
        if not isinstance(item, dict):
            raise ValueError(f"shot {index + 1} must be an object")
        action = clean_meta_text(item.get("action") or item.get("what") or "")
        if len(action.split()) < 4:
            raise ValueError(f"shot {index + 1} needs a concrete action")
        raw_who = item.get("who") or item.get("characters") or []
        who = []
        for entry in raw_who if isinstance(raw_who, list) else [raw_who]:
            label = name_map.get(str(entry).strip().casefold(),
                                 str(entry).strip() if str(entry).strip() in names
                                 else None)
            if label and label not in who:
                who.append(label)
        if not who:
            who = [m["name"] for m in _members_for_text(action, cast)]
        say = []
        for entry in item.get("say") or item.get("dialogue") or []:
            if isinstance(entry, (list, tuple)) and len(entry) >= 2:
                speaker, text = str(entry[0]), str(entry[1])
                delivery = str(entry[2]) if len(entry) > 2 else ""
            elif isinstance(entry, dict):
                speaker = str(entry.get("speaker") or "")
                text = str(entry.get("text") or "")
                delivery = str(entry.get("delivery") or "")
            else:
                continue
            if text.strip():
                label = name_map.get(speaker.strip().casefold(),
                                     speaker.strip() if speaker.strip() in names
                                     else None)
                say.append({"speaker": label or "",
                            "text": text.strip()[:1000],
                            "delivery": delivery.strip()[:200]})
        if no_dialogue and not lines:
            say = []
        if lines:
            # Sung lines come from the brief word for word; never trust
            # the model to retype them.
            singer = who[0] if who else (names[0] if names else "")
            if not singer:
                raise ValueError("sung lines need a visible singer from "
                                 "the brief or selected cast")
            if singer not in who:
                who = [singer] + who
            say = [{"speaker": singer, "text": lines[index],
                    "delivery": (say[0]["delivery"] if say else "sung")
                    or "sung"}]
        elif lip_synced and beats and index < len(beats) and beats[index]["dialogue"] \
                and not say and not no_dialogue:
            speaker = beats[index]["speaker"]
            if speaker not in names:
                speaker = who[0] if who else (names[0] if names else "")
            if speaker:
                if speaker not in who:
                    who = [speaker] + who
                say = [{"speaker": speaker,
                        "text": beats[index]["dialogue"],
                        "delivery": "spoken"}]
        # Resolve unknown/narrator speakers to a visible cast member for
        # lip-sync; narration-only lines keep no visible speaker.
        resolved = []
        for line in say:
            if line["speaker"] in names:
                if line["speaker"] not in who and lip_synced:
                    who = [line["speaker"]] + who
                resolved.append(line)
            elif narration and not lip_synced:
                resolved.append({**line, "speaker": ""})
            elif lip_synced and (who or names):
                resolved.append({**line,
                                 "speaker": who[0] if who else names[0]})
                if resolved[-1]["speaker"] not in who:
                    who = [resolved[-1]["speaker"]] + who
            # else: no visible speaker and no narration -> line dropped
        say = resolved
        mentioned = {m["name"] for m in _members_for_text(action, cast)}
        mentioned |= {label for invented, label in name_map.items()
                      if label and re.search(
                          r"\b" + re.escape(invented) + r"\b", action, re.I)}
        speakers = {line["speaker"] for line in say if line["speaker"]}
        if not re.search(r"\b(he|she|they|it|both|together)\b",
                         action, re.I):
            who = [name for name in who
                   if name in mentioned or name in speakers]
        parsed.append({
            "scene": clean_meta_text(item.get("scene") or item.get("title")
                                     or f"Part {index + 1}")[:120],
            "place": clean_meta_text(item.get("place") or item.get("env")
                                     or item.get("environment") or ""),
            "action": action, "who": who, "say": say})
    # Deterministic timing: speech gets real time, total is exact.
    weights = []
    for shot in parsed:
        words = sum(len(d["text"].split()) for d in shot["say"])
        if lines:
            weights.append(max(3.25, words / 1.6 + 0.9))
        elif words:
            weights.append(max(2.2, words / 2.2 + 1.0))
        else:
            weights.append(2.5)
    total_weight = sum(weights) or 1.0
    shots, environments, narration_cues = [], [], []
    cursor = 0.0
    current_place = None
    scene_number = 0
    base_env = clean_meta_text(compact.get("env") or compact.get("environment") or "")
    # Scene groups first: layout synthesised from every element the
    # scene (brief + planner place/actions) names, never copied from
    # a brief sentence or the planner's env text.
    _place_heads = {"room", "kitchen", "bedroom", "bathroom", "hall",
                    "library", "classroom", "office", "shop", "market",
                    "square", "street", "garden", "park", "field",
                    "forest", "beach", "river", "bridge", "house",
                    "home", "village", "city", "station", "platform",
                    "mountain", "cave", "boat", "ship", "train",
                    "school", "hospital", "restaurant", "cafe",
                    "workshop", "doorway", "shore", "bank"}
    _scene_of, _scene_texts, _current = [], [], None
    for _index, _shot in enumerate(parsed):
        _place = _shot["place"] or _current or ""
        _heads = _place_heads & set(re.findall(r"[a-z]+", _place.casefold()))
        _current_heads = _place_heads & set(
            re.findall(r"[a-z]+", str(_current or "").casefold()))
        _new = bool(_place and _place != _current and _heads
                    and not (_heads & _current_heads))
        if _index == 0 or _new:
            _scene_texts.append([])
            _current = _place
        _scene_of.append(len(_scene_texts) - 1)
        _scene_texts[-1].append(
            " ".join(part for part in (_shot["place"], base_env,
                                       _shot["action"]) if part))
    _scene_envs = [scene_environment(topic, names, " ".join(texts))
                   for texts in _scene_texts]
    _scene_elements = []
    for _env, _texts in zip(_scene_envs, _scene_texts):
        _candidates = brief_setting_elements(
            " ".join(_texts) + " " + str(topic or ""), names)
        _scene_elements.append(
            [e for e in _candidates if e in _env.casefold()])
    for index, shot in enumerate(parsed):
        span = float(duration) * weights[index] / total_weight
        start = round(cursor, 2)
        end = round(float(duration) if index == len(parsed) - 1
                    else cursor + span, 2)
        cursor = end
        place = shot["place"] or current_place or ""
        place_heads = {"room", "kitchen", "bedroom", "bathroom", "hall",
                       "library", "classroom", "office", "shop", "market",
                       "square", "street", "garden", "park", "field",
                       "forest", "beach", "river", "bridge", "house",
                       "home", "village", "city", "station", "platform",
                       "mountain", "cave", "boat", "ship", "train",
                       "school", "hospital", "restaurant", "cafe",
                       "workshop", "doorway", "shore", "bank"}
        new_place = bool(place and place != current_place and
                         place_heads & set(re.findall(r"[a-z]+", place.casefold()))
                         and not (place_heads & set(re.findall(
                             r"[a-z]+", str(current_place or "").casefold()))
                             & place_heads & set(re.findall(
                                 r"[a-z]+", place.casefold()))))
        if index == 0 or new_place:
            scene_number += 1
            current_place = place
            environments.append({"scene_id": f"scene-{scene_number}",
                                 "description": _scene_envs[_scene_of[index]][:900]})
        emotion = arc[index]
        members = [by_name[name] for name in shot["who"] if name in by_name]
        # One emotion per beat across action, staging and delivery:
        # conflicting cues (sighs in a happy beat, a smile in a sad
        # beat) are rewritten to the beat emotion; a planned
        # transition in the action is preserved.
        action = harmonize_openable_actor(harmonize_emotion(
            sanitize_visual_text(shot["action"], members, cast,
                                 name_map), emotion), members).rstrip(".") + "."
        if not emotions_in(action):
            kinds = {m.get("kind") for m in members}
            if "human" in kinds:
                action += f" Expression and posture read as {emotion}."
            elif "animal" in kinds:
                action += (f" Head, ears, tail and body language read as "
                           f"{emotion}.")
            else:
                action += f" The scene mood reads as {emotion}."
        if shot["say"] and lip_synced:
            action += (" The speaker's mouth visibly opens and closes in "
                       "lip-sync with the line.")
        # Only props this shot actually handles are staged in it;
        # brief props belong to the environment layout, not to every
        # shot's staging template.
        props = _props_in(action)
        dialogue = []
        at = start + (min(1.5, (end - start) * 0.2) if index == 0 and lines
                      else min(0.5, (end - start) * 0.15))
        if index == len(parsed) - 1 and shot["say"] and not lines:
            words = sum(len(d["text"].split()) for d in shot["say"])
            at = max(at, end - max(1.0, words / 2.4) - 1.2)
        for line in shot["say"]:
            if lip_synced:
                # Canonical delivery: the beat's one emotion, never the
                # planner's conflicting delivery emotion appended to it.
                manner = "whispered, " if "whisper" in \
                    line["delivery"].casefold() else ""
                dialogue.append({
                    "time_seconds": round(min(at, max(start, end - 0.4)), 2),
                    "speaker": line["speaker"], "text": line["text"],
                    "delivery": (("sung" if lines else "spoken") +
                                 f", {manner}{emotion}, mouth visibly "
                                 "opening and closing")})
            elif narration:
                narration_cues.append({"time_seconds": round(at, 2),
                                       "text": line["text"]})
            at += max(2.6, len(line["text"].split()) / 1.6) if lines \
                else max(1.2, len(line["text"].split()) / 2.4)
        first_in_scene = index == 0 or _scene_of[index] != _scene_of[index - 1]
        staging = staging_for(
            members, emotion, "", props,
            speaking=bool(shot["say"] and lip_synced),
            elements=_scene_elements[_scene_of[index]]
            if first_in_scene else None)
        shots.append({
            "id": f"shot-{index + 1}", "scene_id": f"scene-{scene_number}",
            "scene_title": shot["scene"] or f"Part {index + 1}",
            "start_seconds": start, "end_seconds": end,
            "characters": shot["who"], "action": action[:600],
            "staging": staging[:650],
            "camera": camera_for(index, len(parsed), members,
                                 speaking=bool(shot["say"] and lip_synced)),
            "lighting": _lighting_for(topic, shot["action"], index, len(parsed)),
            "environment": environments[-1]["description"],
            "dialogue": dialogue})
    if narration and not no_dialogue and not narration_cues:
        texts = [str(t).strip() for t in compact.get("narration") or []
                 if str(t).strip()]
        for index, text in enumerate(texts):
            narration_cues.append({
                "time_seconds": round(float(duration) * index
                                      / max(1, len(texts)) + 0.4, 2),
                "text": text[:1000]})
    for _index, _correction in continuity_corrections(shots, topic).items():
        shots[_index]["action"] = (
            shots[_index]["action"].rstrip(".") + ". " + _correction)[:700]
    soundscape = generic_sound_mix(topic, shots, float(duration)) if ambience else []
    return {
        "characters": cast, "environments": environments, "shots": shots,
        "narration": narration_cues, "soundscape": soundscape,
        "vocal_performance": vocal_for(
            has_dialogue=any(s["dialogue"] for s in shots),
            narration_cues=narration_cues, lip_synced=lip_synced,
            narration=narration,
            model_style=str(compact.get("vocal") or
                            compact.get("vocal_style") or ""),
            direction=str(compact.get("direction") or ""),
            verse=bool(lines)),
        "generation_prompt": "Follow the timeline, character bible and "
                             "environment lock above exactly, in order.",
    }


def correct_raw_plan(raw: dict, topic: str, characters: list[dict],
                     duration: float, verse_lines=None, *,
                     lip_synced: bool = False,
                     ambience: bool = False) -> dict:
    """Apply the same generic corrections to an old-shape full plan.

    A planner that returns timed shots directly must not bypass the
    layout synthesis, single-emotion harmonisation, canonical
    delivery, staged-element, continuity and contiguous-sound rules
    that compact plans get in expand_compact_plan. The planner's
    shots, cast, timing and dialogue text are preserved; only the
    defective derived fields are corrected deterministically.
    """
    if not isinstance(raw, dict) or not isinstance(raw.get("shots"), list):
        return raw
    plan = {**raw, "shots": [dict(s) if isinstance(s, dict) else s
                             for s in raw["shots"]]}
    cast, name_map = derive_cast(
        topic, characters, plan.get("characters") or plan.get("cast") or [])
    names = [c["name"] for c in cast]
    by_name = {c["name"]: c for c in cast}
    plan["characters"] = cast
    shots = [s for s in plan["shots"] if isinstance(s, dict)]
    arc = emotion_arc_for_actions(
        topic, [str(s.get('action') or '') for s in shots])
    # Scene groups in shot order.
    scene_texts, scene_of = [], []
    for shot in shots:
        scene_id = str(shot.get("scene_id") or "scene-1")
        if not scene_texts or scene_texts[-1][0] != scene_id:
            scene_texts.append((scene_id, []))
        scene_of.append(len(scene_texts) - 1)
        scene_texts[-1][1].append(" ".join(str(shot.get(k) or "") for k in
                                           ("environment", "action",
                                            "staging")))
    environments = []
    scene_envs, scene_elements = [], []
    for scene_id, texts in scene_texts:
        env = scene_environment(topic, names, " ".join(texts))
        scene_envs.append(env)
        candidates = brief_setting_elements(
            " ".join(texts) + " " + str(topic or ""), names)
        scene_elements.append([e for e in candidates
                               if e in env.casefold()])
        environments.append({"scene_id": scene_id, "description": env})
    plan["environments"] = environments
    lines = [str(line).strip() for line in verse_lines or []
             if str(line).strip()]
    for index, shot in enumerate(shots):
        emotion = arc[index] if index < len(arc) else "calm"
        who = []
        for entry in shot.get("characters") or []:
            label = name_map.get(str(entry).strip().casefold(),
                                 str(entry).strip()
                                 if str(entry).strip() in names else None)
            if label and label not in who:
                who.append(label)
        if not who:
            who = [m["name"] for m in _members_for_text(
                str(shot.get("action") or ""), cast)]
        shot["characters"] = who
        members = [by_name[n] for n in who if n in by_name]
        action = harmonize_openable_actor(harmonize_emotion(
            sanitize_visual_text(str(shot.get("action") or ""), members,
                                 cast, name_map), emotion), members)
        if action and not emotions_in(action) and members:
            kinds = {m.get("kind") for m in members}
            if "human" in kinds:
                action = action.rstrip(".") + \
                    f". Expression and posture read as {emotion}."
            elif "animal" in kinds:
                action = action.rstrip(".") + \
                    f". Head, ears, tail and body language read as {emotion}."
        if lip_synced and shot.get("dialogue"):
            if "mouth" not in action.casefold():
                action = action.rstrip(".") + \
                    ". The speaker's mouth visibly opens and closes " \
                    "in lip-sync with the line."
        shot["action"] = action[:700]
        first_in_scene = index == 0 or scene_of[index] != scene_of[index - 1]
        shot["staging"] = staging_for(
            members, emotion, "", _props_in(action),
            speaking=bool(lip_synced and shot.get("dialogue")),
            elements=scene_elements[scene_of[index]]
            if first_in_scene else None)[:650]
        shot["environment"] = scene_envs[scene_of[index]]
        shot["camera"] = camera_for(
            index, len(shots), members,
            speaking=bool(lip_synced and shot.get("dialogue")))
        shot["lighting"] = _lighting_for(
            topic, str(shot.get("action") or ""), index, len(shots))
        dialogue = []
        for line in shot.get("dialogue") or []:
            if not isinstance(line, dict) or not line.get("text"):
                continue
            speaker = name_map.get(
                str(line.get("speaker") or "").strip().casefold(),
                str(line.get("speaker") or "").strip()
                if str(line.get("speaker") or "").strip() in names else "")
            if not speaker and who:
                speaker = who[0]
            manner = "whispered, " if "whisper" in str(
                line.get("delivery") or "").casefold() else ""
            dialogue.append({
                **line, "speaker": speaker,
                "delivery": (("sung" if lines else "spoken") +
                             f", {manner}{emotion}, mouth visibly "
                             "opening and closing")})
        shot["dialogue"] = dialogue
    for index, correction in continuity_corrections(shots, topic).items():
        if "continuity:" not in shots[index]["action"].casefold():
            shots[index]["action"] = (
                shots[index]["action"].rstrip(".") + ". " +
                correction)[:750]
    if ambience:
        # Deterministic contiguous mix replaces planner cues that
        # disappear/return or stop footsteps mid-movement.
        plan["soundscape"] = generic_sound_mix(topic, shots,
                                               float(duration))
    return plan
