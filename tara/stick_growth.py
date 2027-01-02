"""Drawn to Growth pipeline, ported generically into Tara stick generation.

The approved channel look (dark cinematic glow-silhouette stage, white
hero + grey cast with one colour token each, bean head, sprint/walk
gait with FK cheek-to-pocket arm action, camera shot list with
close-ups, parallax ground speed, counters/labels HUD, caption pill
with a gold accent word, activeness-matched procedural score) driven
only by the brief-derived scene plan and screen settings.  No story,
character, caption or timing from any channel video is hardcoded:
energy, camera, counters, captions and music all derive from the
scene's action/arc/narration and the manifest settings.

Design space is 1080x1920 (9:16 Shorts); frames render supersampled
and downscale to the requested output size.  English is the default
caption language; narration voice stays the installed deep-narrator
preset (reference clip local to the Mac, never bundled -- see
tara.voice_presets / tara.narration_reference).
"""
from __future__ import annotations

import math
import re

W, H = 1080, 1920
CAPTION_FORMATS = ("narration", "captions_only", "music_only")

INK = (10, 14, 26)
INK2 = (22, 30, 50)
WHITE = (250, 251, 253)
GREY = (198, 206, 220)
# The rival must never read as a second white/grey hero (the hero's far
# limbs are grey): a saturated coral body, dark outline, contrasting
# token/shoes and a name label keep the two cast members unmistakable.
RIVAL = (255, 122, 89)
FIGURE_COLORS = (WHITE, RIVAL, (64, 196, 255), (255, 205, 64),
                 (150, 255, 140), (255, 110, 190))
OUTLINE = (7, 9, 16)
GOLD = (244, 183, 64)
GOLD_TXT = (250, 199, 92)
MUTED = (176, 186, 204)
TEAL = (45, 196, 182)


def caption_format(value, captions=True):
    """Canonical caption format; unknown means narration."""
    value = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {"voice": "narration", "narrated": "narration",
               "captions": "captions_only", "text_only": "captions_only",
               "music": "music_only", "wordless": "music_only",
               "none": "music_only"}
    value = aliases.get(value, value)
    if value in CAPTION_FORMATS:
        return value
    return "narration" if captions else "music_only"


def format_has_voice(fmt):
    return caption_format(fmt) == "narration"


def format_has_captions(fmt):
    return caption_format(fmt) in ("narration", "captions_only")


def canonical_caption_settings(fmt, captions=True):
    """One source of truth: format decides captions, never a stale toggle.

    captions_only/narration always draw captions; music_only never does.
    Planner, manifest, timing and renderer must all use this pair so a
    plan can never say "captions off" while the renderer draws them
    (or vice versa).
    """
    canonical = caption_format(fmt, captions=bool(captions))
    return canonical, format_has_captions(canonical)


def clamp(v, a=0.0, b=1.0):
    return max(a, min(b, v))


def lerp(a, b, t):
    return a + (b - a) * t


def seg(t, a, b):
    x = clamp((t - a) / (b - a)) if b > a else (1.0 if t >= b else 0.0)
    return x * x * (3 - 2 * x)


def mix(c1, c2, t):
    return tuple(int(lerp(c1[i], c2[i], t)) for i in range(3))


# ---------------------------------------------------------------- energy
_ACTION_ENERGY = {"run": 0.95, "jump": 0.8, "walk": 0.55, "carry": 0.55,
                  "hold": 0.45, "wave": 0.45, "point": 0.4, "talk": 0.35,
                  "water": 0.35, "stand": 0.3, "think": 0.22, "sit": 0.15,
                  "sleep": 0.05}
_ARC_ENERGY = {"hook": 0.15, "setup": 0.0, "rising": 0.1, "climax": 0.2,
               "falling": -0.1, "resolution": -0.25, "moral": -0.35}
_HIGH_WORDS = re.compile(r"\b(race|run|fast|win|won|final|chase|hurry|"
                         r"hurried|rush|speed|again|rise|rose|comeback)\b", re.I)
_LOW_WORDS = re.compile(r"\b(sad|lost|tired|slow|fell|fall|stumble|wait|"
                        r"waited|quiet|calm|rest|alone|dark)\b", re.I)


def scene_energy(scene, index=0, count=1):
    """Activeness 0..1 from action + story arc + narration cues."""
    explicit = getattr(scene, "energy", None)
    if explicit is not None:
        return clamp(float(explicit))
    energy = _ACTION_ENERGY.get(getattr(scene, "action", "stand"), 0.3)
    energy += _ARC_ENERGY.get(getattr(scene, "arc_role", ""), 0.0)
    text = getattr(scene, "narration", "") or ""
    energy += 0.08 * len(_HIGH_WORDS.findall(text))
    energy -= 0.08 * len(_LOW_WORDS.findall(text))
    if count > 1 and index == 0:
        energy = max(energy, 0.35)          # hook: anticipation, not flat
    if count > 1 and index == count - 1:
        energy = min(energy, 0.3)           # closing tableau settles
    return clamp(energy, 0.05, 1.0)


def scene_theme(scene, index=0, count=1):
    """Music/visual theme: warm (resolution), tense, or drive."""
    if count > 1 and index == count - 1:
        return "warm"
    if getattr(scene, "arc_role", "") in ("resolution", "moral"):
        return "warm"
    if getattr(scene, "expression", "") in ("sad", "angry") or \
            _LOW_WORDS.search(getattr(scene, "narration", "") or ""):
        return "tense"
    return "drive"


# ---------------------------------------------------------- story outcome
_WIN_RE = re.compile(
    r"\b(win|wins|won|winning|beat|beats|beaten|overtake|overtakes|"
    r"overtaken|ahead|finish(?:es|ed)? first|comes? first|came first|"
    r"victory|triumph|champion|steady.*beat|beats a fast)\b", re.I)
_LOSE_RE = re.compile(
    r"\b(lose|loses|lost|defeat|defeated|left behind|falls? behind|"
    r"fell behind|finish(?:es|ed)? last)\b", re.I)
_DRAW_RE = re.compile(
    r"\b(dead heat|level finish|finish(?:es|ed)? together|"
    r"cross(?:es|ed)? (?:the line )?together|both finish|"
    r"tie[ds]? (?:in )?(?:the )?(?:race|finish)|"
    r"(?:race|finish) (?:is |was |ends? in )?(?:a )?(?:draw|tie)|"
    r"ends? in a (?:draw|tie))\b", re.I)
_TIME_TRIAL_RE = re.compile(
    r"\b(time trial|against the clock|beat(?:s|ing)? the clock|"
    r"personal best|solo (?:run|race))\b", re.I)

#: Every competition outcome that carries a visible goal (start +
#: finish).  A race story without one of these is not a competition
#: and must never grow start/finish markers.
RACE_OUTCOMES = ("hero_wins", "hero_loses", "draw", "time_trial")
_OUTCOME_ALIASES = {"level": "draw", "tie": "draw", "tied": "draw",
                    "timetrial": "time_trial", "solo": "time_trial",
                    "win": "hero_wins", "lose": "hero_loses"}


def story_outcome(text):
    """Planned payoff: hero_wins|hero_loses|draw|time_trial|''.

    The outcome is a story contract: if the plan says the hero wins,
    the final scenes must SHOW the hero ahead (position, step,
    counter, caption), not merely say it while the rival stays in
    front -- the smoke defect Raj caught.  Draw/time-trial are
    checked first: "beat the clock" is a solo goal, not a rival win,
    and a level finish must not be read as either side winning.
    """
    text = str(text or "")
    if _TIME_TRIAL_RE.search(text):
        return "time_trial"
    if _DRAW_RE.search(text):
        return "draw"
    if _WIN_RE.search(text):
        return "hero_wins"
    if _LOSE_RE.search(text):
        return "hero_loses"
    return ""


def scene_outcome(scene):
    raw = str(getattr(scene, "outcome", "") or "").strip().lower()
    raw = _OUTCOME_ALIASES.get(raw.replace("-", "_").replace(" ", "_"), raw)
    if raw in RACE_OUTCOMES:
        return raw
    return story_outcome(getattr(scene, "narration", ""))


def effective_outcome(scene):
    """Outcome as rendered for this scene's cast size.

    A solo scene in a win/lose/draw story still races the goal (the
    hero's own pace vs the finish line); a multi-figure scene cannot
    be a solo time trial, so it carries no goal unless the plan
    names a head-to-head outcome.
    """
    outcome = scene_outcome(scene)
    figures = len(getattr(scene, "figures", None) or [0])
    if outcome == "time_trial" and figures >= 2:
        return ""
    return outcome


def story_progress(index, count, progress=0.0):
    count = max(1, int(count or 1))
    return clamp((int(index or 0) + clamp(progress)) / count)


def scene_story_progress(scene, index, count, progress=0.0):
    """Story progress from the real timeline when known.

    Scenes have unequal durations; index/count progress made HUD
    race distances lag outcome metadata at the finish.
    """
    start = getattr(scene, "timeline_start", None)
    end = getattr(scene, "timeline_end", None)
    if start is not None and end is not None and float(end) > float(start):
        return clamp(float(start) + clamp(progress)
                     * (float(end) - float(start)))
    return story_progress(index, count, progress)


def _smoothstep(v):
    v = clamp(v)
    return v * v * (3 - 2 * v)


# ------------------------------------------------- literal vs metaphor
# Generic semantic rule for every story/style: a place is drawn
# literally only when the words name that physical place/action.
# Metaphorical language ("steady steps", "step by step", "climb to
# success", "race against time") must not literalize into a
# staircase/track set that is irrelevant to the story.
_LITERAL_STAIRS_RE = re.compile(
    r"\b(stairs|staircase|stairway|flight of steps|steps up|"
    r"up the steps|climb(?:s|ed|ing)?\s+(?:up\s+)?(?:the\s+)?"
    r"(?:steps|stairs|staircase|ladder)|"
    r"steps\s+(?:to|leading to)\s+(?:the\s+)?"
    r"(?:door|house|home|temple|roof|terrace|entrance))\b", re.I)
_METAPHOR_RE = re.compile(
    r"\b(steady|small|daily|tiny|baby|first|slow|careful)\s+steps?\b|"
    r"\bstep by step\b|\bsteps?\s+(?:to|toward|towards)\s+"
    r"(?:success|growth|greatness|victory)\b|"
    r"\bclimb(?:s|ed|ing)?\s+(?:to|toward|towards)\s+"
    r"(?:success|the top|greatness)\b|\brace against time\b|"
    r"\bsteps?\s+keep\b|\bsteps?\s+beat\b", re.I)
_LITERAL_TRACK_RE = re.compile(
    r"\b(track|race|racing|sprint|sprinting|finish line|"
    r"starting line)\b", re.I)


def literal_stairs(text):
    """True only for a physical staircase/climb in the words."""
    return bool(_LITERAL_STAIRS_RE.search(str(text or "")))


def metaphorical(text):
    return bool(_METAPHOR_RE.search(str(text or "")))


def literal_place(text):
    """Physical place named by the words: 'stairs'|'track'|''."""
    text = str(text or "")
    if literal_stairs(text):
        return "stairs"
    if _LITERAL_TRACK_RE.search(text) and not metaphorical(text):
        return "track"
    if re.search(r"\brace against time\b", text, re.I) and not re.search(
            r"\b(track|rival|competitor)\b", text, re.I):
        return ""
    if _LITERAL_TRACK_RE.search(text) and re.search(
            r"\b(race|track|sprint)\b[^.]*\b(lose|"
            r"ahead|behind|finish|rival|competitor)\b", text, re.I):
        return "track"
    return ""


# ------------------------------------------- literal brief semantics
# Generic action-sequence contract for every story/style: when the
# brief explicitly sequences physical actions at physical places
# ("walks in, sits on a bench, stands, walks away down the street")
# that sequence -- not a planner paraphrase, not a priority-ordered
# keyword scan of shot metadata -- drives the scene plan.  The Mac
# bench smoke planned correct shots yet rendered only night-street
# walking because "walk/path" outranked "sit" and "bench" was not a
# place at all.  Beats are parsed in textual order, mapped onto the
# timed scenes deterministically, and validated as a subsequence so
# a missing required place/action is flagged, never silently lost.
_SEMANTIC_ACTIONS = [
    ("sit", r"\b(sit|sits|sitting|sat|seated)\b"),
    ("stand", r"\b(stand|stands|standing|stood|gets up|got up|"
              r"rises|rose|rising)\b"),
    ("sleep", r"\b(sleep|sleeps|sleeping|slept|lies down|lay down|"
              r"lying down)\b"),
    ("run", r"\b(run|runs|running|ran|sprint|sprints|sprinting|"
            r"races|racing|chases|chasing)\b"),
    ("walk", r"\b(walk|walks|walking|walked|climb|climbs|climbing|"
             r"climbed)\b"),
    ("point", r"\b(point|points|pointing|pointed)\b"),
    ("wave", r"\b(wave|waves|waving|waved)\b"),
    ("carry", r"\b(carry|carries|carrying|carried)\b"),
]
# Specific object/place nouns win over the generic setting around
# them: a "street bench" is a bench set on a street, not just street.
_SEMANTIC_PLACES = [
    ("bench", r"\bbench\b"),
    ("stairs", r"\b(stairs|staircase|stairway|flight of steps)\b"),
    ("track", r"\b(track|finish line|starting line)\b"),
    ("room", r"\b(room|bedroom|kitchen|living room)\b"),
    ("street", r"\b(street|road|pavement|sidewalk)\b"),
]
_PLACE_EQUIV = {"bench": {"bench"}, "street": {"street", "city"},
                "room": {"room", "house"}, "stairs": {"stairs"},
                "track": {"track"}}
_ACTION_EQUIV = {"carry": {"carry", "hold"}, "walk": {"walk", "hold",
                 "carry", "climb"}, "run": {"run"},
                 "stand": {"stand", "point", "wave", "talk", "think"},
                 "sit": {"sit"}, "sleep": {"sleep"},
                 "point": {"point"}, "wave": {"wave"}}

# ------------------------------------------- world object mobility
# Standing rule (Raj): non-movable objects do not move unless the
# story explicitly moves them.  Every world object is classified:
#   anchored -- fixed world coordinates (bench, tree, street lamp,
#     building, house, mountain, door frame, stairs, track, start/
#     finish, boards, furniture).  Screen motion is camera parallax
#     ONLY (screen = world - camera); the object never translates,
#     recentres per scene, or follows a character.  Immovable kinds
#     (tree/building/mountain/stairs/track/finish) stay anchored
#     even if a verb like "push" is aimed at them.
#   movable -- only on an explicit story action tied to an actor
#     with contact: carries/holds a prop, pushes/pulls/drags a
#     bench/chair/table, opens/closes a door leaf (frame anchored),
#     kicks/throws/rolls a ball, drives/rides a vehicle, holds an
#     umbrella.  Movement starts/stops with that action.
#   ambient -- natural motion only (leaves sway, water flows,
#     clouds drift slowly, rain falls); never translation of an
#     anchored object.
_ANCHORED_ALWAYS = ("tree", "building", "house", "mountain",
                    "stairs", "track", "finish", "start", "board",
                    "street_lamp", "door_frame")
_ANCHORED_DEFAULT = ("bench", "chair", "table", "sofa", "desk",
                     "bed", "furniture", "door")
_OBJECT_LEXICON = [
    ("street_lamp", r"\b(street ?lamp|lamp ?post|lamppost)\b"),
    ("bench", r"\bbench\b"), ("tree", r"\btree\b"),
    ("building", r"\b(building|buildings|tower|block)\b"),
    ("house", r"\b(house|home|cottage)\b"),
    ("mountain", r"\b(mountain|hill|cliff)\b"),
    ("stairs", r"\b(stairs|staircase|stairway|steps)\b"),
    ("track", r"\btrack\b"),
    ("finish", r"\b(finish( line)?|gantry)\b"),
    ("start", r"\b(start(ing)? line)\b"),
    ("board", r"\b(boards?|signposts?|billboard)\b"),
    ("chair", r"\bchair\b"), ("table", r"\btable\b"),
    ("sofa", r"\b(sofa|couch)\b"), ("desk", r"\bdesk\b"),
    ("bed", r"\bbed\b"), ("furniture", r"\bfurniture\b"),
    ("door", r"\bdoor\b"), ("window", r"\bwindow\b"),
    ("ball", r"\bball\b"), ("umbrella", r"\bumbrella\b"),
    ("vehicle", r"\b(car|bus|bicycle|bike|train|boat)\b"),
    ("leaves", r"\b(leaves|leaf)\b"), ("water", r"\b(water|river|stream)\b"),
    ("clouds", r"\bclouds?\b"), ("rain", r"\brain\b"),
]
_PUSH_RE = r"\b(push|pushes|pushed|pull|pulls|pulled|drag|drags|dragged|move|moves|moved|shift|shifts|shifted|slides?|slid)\b"
_CARRY_RE = r"\b(carry|carries|carrying|hold|holds|holding|held|pick|picks|picked|lift|lifts|lifted)\b"
_KICK_RE = r"\b(kick|kicks|kicked|throw|throws|threw|roll|rolls|rolled|rolling|bounce|bounces|bounced)\b"
_DOOR_RE = r"\b(open|opens|opened|opening|close|closes|closed|closing|shut|shuts)\b"
_DRIVE_RE = r"\b(drive|drives|drove|driving|ride|rides|rode|riding)\b"


def _verb_near(text, verb_re, obj_re, window=48):
    """Verb and object in the same clause (either order, close)."""
    for clause in re.split(r"[.!?;:,]|\bthen\b|\band\b", text):
        if re.search(verb_re, clause) and re.search(obj_re, clause):
            return True
    return False


def classify_mobility(text="", prop="", place=""):
    """Mobility map {object: {mobility, reason}} for a brief/scene.

    Anchored is the default for every set object; movable requires
    the explicit actor action above in the text (or a held scene
    prop, which moves only with the hand holding it).  A door leaf
    is movable only when opened/closed in the story -- its frame
    is always anchored.  A ball rolls only when kicked/thrown/
    rolled (or carried); a bench moves only when pushed/pulled/
    dragged; a tree never translates.
    """
    low = str(text or "").lower()
    out = {}

    def put(obj, mobility, reason):
        # Anchored-always can never be upgraded by a verb.
        if obj in _ANCHORED_ALWAYS:
            mobility, reason = "anchored", "immovable set object"
        prev = out.get(obj)
        if prev and prev["mobility"] == "movable" and mobility != "movable":
            return
        out[obj] = {"mobility": mobility, "reason": reason}

    for obj, pattern in _OBJECT_LEXICON:
        if not re.search(pattern, low):
            continue
        if obj in ("leaves", "water", "clouds", "rain"):
            put(obj, "ambient", "natural motion only, no translation "
                "of anchored objects")
        elif obj == "door":
            put("door_frame", "anchored", "door frame is set geometry")
            if _verb_near(low, _DOOR_RE, pattern):
                put("door", "movable",
                    "door leaf opened/closed by actor in story")
            else:
                put("door", "anchored",
                    "door not opened in story: leaf stays shut/fixed")
        elif obj == "ball":
            if _verb_near(low, _KICK_RE, pattern):
                put(obj, "movable", "ball kicked/thrown/rolled in story")
            elif _verb_near(low, _CARRY_RE, pattern):
                put(obj, "movable", "ball carried by actor (contact)")
            else:
                put(obj, "anchored", "ball at rest: no kick/carry")
        elif obj == "vehicle":
            if _verb_near(low, _DRIVE_RE, pattern):
                put(obj, "movable", "vehicle driven/ridden in story")
            else:
                put(obj, "anchored", "parked vehicle: no drive action")
        elif obj == "umbrella":
            if _verb_near(low, _CARRY_RE + r"|\b(open|opens|opened)\b",
                          pattern) or prop == "umbrella":
                put(obj, "movable", "umbrella held by actor (contact)")
            else:
                put(obj, "anchored", "umbrella not held in story")
        elif obj in _ANCHORED_DEFAULT:
            if _verb_near(low, _PUSH_RE, pattern):
                put(obj, "movable",
                    "explicitly pushed/pulled/dragged by actor")
            elif _verb_near(low, _CARRY_RE, pattern) and obj in (
                    "chair", "table"):
                put(obj, "movable", "carried by actor (contact)")
            else:
                put(obj, "anchored",
                    "set furniture: no push/pull in story")
        else:
            put(obj, "anchored", "immovable set object")
    # Place-implied set dressing is anchored even when unnamed.
    implied = {"bench": ("bench", "street_lamp", "tree"),
               "street": ("street_lamp", "tree", "building"),
               "city": ("street_lamp", "building"),
               "village": ("tree", "house"),
               "room": ("door_frame", "door", "furniture"),
               "house": ("door_frame", "door", "furniture"),
               "stairs": ("stairs",), "track": ("track", "finish",
                                                "start", "board")}
    for obj in implied.get(str(place or ""), ()):
        if obj not in out:
            put(obj, "anchored", "place set dressing, world-anchored")
    if prop:
        # A scene prop is in the actor's hand: movable only with
        # that contact, never on its own.
        put(str(prop), "movable", "held prop: moves with actor hand")
    return out


def scene_mobility(scene, text=""):
    """Planner mobility field for one scene (prop/place/narration)."""
    combined = " ".join(str(x or "") for x in (
        text, getattr(scene, "narration", ""), getattr(scene, "title", "")))
    return classify_mobility(combined, prop=getattr(scene, "prop", ""),
                             place=getattr(scene, "place", ""))


def _semantic_place(clause, fallback=""):
    for place, pattern in _SEMANTIC_PLACES:
        if re.search(pattern, clause, re.I):
            return place
    return fallback


def parse_brief_semantics(text):
    """Ordered [{action, place}] beats explicitly sequenced in text.

    Clauses split on sentence/comma/then boundaries; each action
    verb takes the place named in its clause, else the last place
    named before it (a bench stays the place for "stands up from
    it").  Consecutive duplicates collapse.  Metaphorical language
    ("steady steps", "race against time") yields no beats: only
    literal action verbs count, and a bare "race" noun is a place
    cue for a run beat, never a beat by itself.
    """
    text = str(text or "")
    if not text.strip():
        return []
    beats, last_place = [], ""
    # Keep clause offsets so a leading setting ("on a quiet street:
    # the figure walks in") seeds the place for the first action.
    clauses = re.split(
        r"(?<=[.!?;:])\s+|,\s+|\s+\bthen\b\s+|\s+\band then\b\s+|"
        r"\s+\band\b\s+(?=(?:walks?|sits?|stands?|runs?|sprints?|"
        r"points?|waves?|sleeps?|carries|climbs?)\b)", text)
    for clause in clauses:
        low = clause.lower()
        if re.search(r"\bactions?\b", low) or re.fullmatch(
                r"\s*(clear\s+)?(sit|stand|walk|run|point|wave|"
                r"sleep|carry)\s*", low):
            continue          # meta summary ("clear sit/stand actions")
        found = []
        for action, pattern in _SEMANTIC_ACTIONS:
            for m in re.finditer(pattern, low):
                found.append((m.start(), action))
        found.sort()
        clause_place = _semantic_place(low)
        if not found:
            if clause_place:
                last_place = clause_place
            continue
        for _pos, action in found:
            place = clause_place or last_place
            # "climbs the stairs" is locomotion on stairs; a climb
            # with no stairs named is not a literal beat.
            if action == "walk" and re.search(
                    r"\bclimb", low) and place != "stairs" \
                    and not re.search(r"\bwalk", low):
                continue
            if beats and beats[-1]["action"] == action \
                    and beats[-1]["place"] == place:
                continue
            beats.append({"action": action, "place": place})
        if clause_place:
            last_place = clause_place
    # A run beat in a race brief is on the track even when the word
    # "track" itself never appears.
    if beats and _LITERAL_TRACK_RE.search(text) \
            and not re.search(r"\brace against time\b", text, re.I):
        for beat in beats:
            if beat["action"] == "run" and not beat["place"]:
                beat["place"] = "track"
    return beats


def semantics_for_scene(beats, index, count):
    """Beat(s) deterministically assigned to scene ``index`` of count.

    Fewer beats than scenes: each beat holds for its proportional
    share of scenes.  More beats than scenes: consecutive beats
    group into one scene's action sequence (rendered in order
    within the scene) so none is dropped.
    """
    beats = list(beats or [])
    count = max(1, int(count or 1))
    index = min(max(0, int(index or 0)), count - 1)
    if not beats:
        return []
    if len(beats) <= count:
        return [beats[min(len(beats) - 1,
                          int((index + 0.5) * len(beats) / count))]]
    start = index * len(beats) // count
    end = max(start + 1, (index + 1) * len(beats) // count)
    return beats[start:end]


def apply_brief_semantics(scene, beats, index, count):
    """Stamp the assigned beat(s) onto a scene; returns the beats.

    Sets action/place from the first beat, the full ordered
    ``action_sequence`` when grouped, ``prev_action`` for sit/stand
    transitions, and ``show_bench`` once a bench has entered the
    story (it stays in frame behind a walk-away, never vanishes).
    """
    assigned = semantics_for_scene(beats, index, count)
    if not assigned:
        return []
    first = assigned[0]
    scene.action = first["action"]
    if first["place"]:
        scene.place = first["place"]
    scene.action_sequence = [dict(b) for b in assigned]
    # Previous beat in story order (for sit->stand / walk->sit
    # transitions) is the beat before this scene's first beat.
    flat = list(beats)
    pos = flat.index(first) if first in flat else 0
    scene.prev_action = flat[pos - 1]["action"] if pos > 0 else ""
    # Bench enters the set on the approach beat before the first
    # bench beat and stays for the walk-away after it.
    bench_positions = [j for j, b in enumerate(flat)
                       if b["place"] == "bench"]
    bench_seen = bool(bench_positions) and \
        pos >= bench_positions[0] - 1
    scene.show_bench = bool(bench_seen)
    scene.bench_offset = 0.0
    if bench_seen and first["action"] == "walk":
        # Walking in: bench ahead.  Walking away after sitting:
        # bench behind.  Either way it is visible in the set.
        scene.bench_offset = -1.05 if scene.prev_action in (
            "stand", "sit") else 1.05
    # Mobility: anchored default; movable only on explicit action.
    scene.mobility = scene_mobility(scene)
    if scene.show_bench and "bench" not in scene.mobility:
        scene.mobility["bench"] = {
            "mobility": "anchored",
            "reason": "bench in set: world-anchored, no push in story"}
    return assigned


def semantics_issues(text, scene_records):
    """Required beats missing from the rendered scene records.

    scene_records: [{action, place, action_sequence?}] in order.
    Each explicit beat must appear as an ordered subsequence; a
    bench+sitting brief with no bench sit scene is an export-
    blocking defect, not a silent street walk.
    """
    beats = parse_brief_semantics(text)
    if not beats:
        return []
    rendered = []
    for record in scene_records or []:
        seq = (record or {}).get("action_sequence") or [record or {}]
        for entry in seq:
            rendered.append((str(entry.get("action") or ""),
                             str(entry.get("place") or "")))
    issues, cursor = [], 0
    for beat in beats:
        actions = _ACTION_EQUIV.get(beat["action"], {beat["action"]})
        places = _PLACE_EQUIV.get(beat["place"], {beat["place"]}) \
            if beat["place"] else None
        hit = None
        for j in range(cursor, len(rendered)):
            action, place = rendered[j]
            if action in actions and (places is None
                                      or place in places):
                hit = j
                break
        if hit is None:
            where = f" on/in the {beat['place']}" if beat["place"] else ""
            issues.append(
                f"brief requires '{beat['action']}'{where} but no "
                f"scene shows it in sequence")
        else:
            cursor = hit + 1
    return issues


def hud_relevant(scene, figures=1):
    """Counters only for competition / literal counter stories.

    A single non-race figure walking/sitting must never grow a
    DISTANCE race HUD; a step counter appears only for a literal
    staircase climb.  Labels and captions are separate overlays
    and are not gated by this.
    """
    if effective_outcome(scene) in RACE_OUTCOMES:
        return True
    if scene_is_stairs(scene):
        return True
    text = " ".join(str(getattr(scene, k, "") or "")
                    for k in ("narration", "title"))
    if figures >= 2 and re.search(
            r"\b(race|racing|compete|competition|versus|vs\.?|"
            r"finish line|overtake|ahead|behind)\b", text, re.I):
        return True
    return False


# ------------------------------------------------ continuous race motion
# A race is continuous forward motion with a speed differential,
# never a position swap: both always move forward, early leader
# slows but keeps running, overtaker accelerates, tracking camera
# follows. Distances integrate speeds so counters/positions/gait/
# backdrop all agree.
RACE_SECONDS = 10.0
RACE_PX_PER_M = 26.0


def race_speeds(progress, outcome="hero_wins"):
    """(hero, rival) forward speeds m/s; both always > 0.

    Draw: both run the identical blended pace, level throughout, so
    they cross together.  Time trial: the solo hero runs the steady
    pace against the clock (no rival distance is ever displayed).
    """
    p = clamp(progress)
    fast_start = 9.0 - 4.0 * _smoothstep((p - 0.25) / 0.45)
    steady = 6.5 + 3.5 * _smoothstep((p - 0.35) / 0.40)
    if outcome == "hero_loses":
        return (fast_start, steady)
    if outcome == "draw":
        both = (fast_start + steady) / 2.0
        return (both, both)
    if outcome == "time_trial":
        return (steady, steady)
    return (steady, fast_start)


def race_distances(progress, outcome="hero_wins"):
    """(hero_m, rival_m) travelled by story progress (monotonic)."""
    p = clamp(progress); steps = 48; hero = rival = 0.0
    for i in range(steps):
        vh, vr = race_speeds(p * (i + 0.5) / steps, outcome)
        hero += vh * p / steps; rival += vr * p / steps
    return hero * RACE_SECONDS, rival * RACE_SECONDS


#: Story progress at which the winner crosses the finish line.
#: Late enough to be the payoff, early enough that the crossing and
#: the run-out past the line are both seen before the clip ends.
RACE_CROSSING_PROGRESS = 0.94
_goal_cache = {}


def race_goal(outcome="hero_wins"):
    """The visible goal, derived from the race distance model only.

    ``finish_m`` is the winner's travelled distance at the crossing
    progress, so the HUD counter reaches ``finish_m`` on the exact
    frame the winner crosses the world-anchored finish line, the
    loser (hero_wins/hero_loses) is still short of it at clip end,
    and a draw/time-trial crosses with whoever the outcome names.
    ``start_m`` is where both counters read zero.  Returns None for
    a non-competition outcome: no goal, no markers.
    """
    if outcome not in RACE_OUTCOMES:
        return None
    if outcome not in _goal_cache:
        hero_m, rival_m = race_distances(RACE_CROSSING_PROGRESS, outcome)
        finish_m = hero_m if outcome in ("draw", "time_trial") \
            else max(hero_m, rival_m)
        _goal_cache[outcome] = {
            "start_m": 0.0, "finish_m": finish_m,
            "crossing_progress": RACE_CROSSING_PROGRESS,
            "winner": "hero" if outcome != "hero_loses" else "rival"}
    return dict(_goal_cache[outcome])


def race_state(progress, outcome="hero_wins"):
    hero_m, rival_m = race_distances(progress, outcome)
    hero_v, rival_v = race_speeds(progress, outcome)
    cam_m = 0.55 * max(hero_m, rival_m) + 0.45 * min(hero_m, rival_m)
    goal = race_goal(outcome) or {"finish_m": 0.0,
                                   "crossing_progress": 0.0}
    # Continuous tracking framing: screen separation is a smooth
    # (tanh) function of the metre gap, so passing through level
    # moves both figures gradually -- no pinned slots, no flip.
    gap_m = hero_m - rival_m
    half_gap = 235.0 * math.tanh(abs(gap_m) / 9.0)
    centre = 540.0 + 36.0 * math.tanh(gap_m / 10.0)
    hero_x = centre + (half_gap if gap_m >= 0 else -half_gap)
    rival_x = centre - (half_gap if gap_m >= 0 else -half_gap)
    finish_m = goal["finish_m"]
    return {"hero_m": hero_m, "rival_m": rival_m, "hero_v": hero_v,
            "rival_v": rival_v, "cam_m": cam_m,
            "finish_m": finish_m,
            "crossing_progress": goal["crossing_progress"],
            "hero_to_finish_m": finish_m - hero_m,
            "rival_to_finish_m": finish_m - rival_m,
            "hero_crossed": bool(finish_m) and hero_m >= finish_m,
            "rival_crossed": bool(finish_m) and rival_m >= finish_m,
            "hero_x": clamp(hero_x, 205.0, 875.0),
            "rival_x": clamp(rival_x, 205.0, 875.0)}


def race_layout(count, energy=0.5, action="stand", direction=1,
                outcome="", progress=0.0):
    """Tracking shot of a continuous race; no teleport/swap/backwards."""
    positions, height, ground = figure_layout(count, energy, action, direction)
    lanes = [0.0] * len(positions)
    if count != 2 or outcome not in RACE_OUTCOMES:
        return positions, height, ground, lanes
    state = race_state(progress, outcome)
    gap_m = abs(state["hero_m"] - state["rival_m"])
    crossing = math.exp(-((gap_m / 4.0) ** 2))
    lanes = [26.0 + 54.0 * crossing, -26.0 - 54.0 * crossing]
    hero_x, rival_x = state["hero_x"], state["rival_x"]
    if direction < 0:                   # travel left: leader is leftmost
        hero_x, rival_x = W - hero_x, W - rival_x
    return [hero_x, rival_x], 640.0, ground, lanes


def outcome_record(scene, index, count, progress=1.0):
    """Verifiable outcome state for one scene (export gate input)."""
    outcome = scene_outcome(scene)
    p = scene_story_progress(scene, index, count, progress)
    positions, _h, _g, _lanes = race_layout(
        2, scene_energy(scene, index, count),
        getattr(scene, "action", "stand"), 1, outcome, p)
    hero_x, rival_x = positions
    state = race_state(p, outcome) if outcome else {}
    goal = race_goal(outcome)
    # Crossing wall-time only when the real timeline length is
    # derivable (scene duration over its timeline span); otherwise
    # None rather than a fabricated seconds value.
    crossing_time_s = None
    start = getattr(scene, "timeline_start", None)
    end = getattr(scene, "timeline_end", None)
    duration = float(getattr(scene, "duration", 0) or 0)
    if goal and start is not None and end is not None \
            and float(end) > float(start) and duration > 0:
        total_s = duration / (float(end) - float(start))
        crossing_time_s = round(goal["crossing_progress"] * total_s, 2)
    return {"kind": outcome, "story_progress": round(p, 3),
            "hero_x": round(hero_x), "rival_x": round(rival_x),
            "hero_m": round(state.get("hero_m", 0.0), 1),
            "rival_m": round(state.get("rival_m", 0.0), 1),
            "hero_v": round(state.get("hero_v", 0.0), 2),
            "rival_v": round(state.get("rival_v", 0.0), 2),
            "hero_ahead": state.get("hero_m", 0) > state.get("rival_m", 0) + 2,
            "rival_ahead": state.get("rival_m", 0) > state.get("hero_m", 0) + 2,
            "finish_m": round(goal["finish_m"], 1) if goal else None,
            "start_m": goal["start_m"] if goal else None,
            "crossing_progress": goal["crossing_progress"] if goal else None,
            "crossing_time_s": crossing_time_s,
            "hero_crossed": bool(state.get("hero_crossed")),
            "rival_crossed": bool(state.get("rival_crossed"))}


def outcome_issues(outcome, final_record):
    """Export-blocking issues when the planned payoff is not shown."""
    record = final_record or {}
    issues = []
    if outcome == "hero_wins" and not record.get("hero_ahead"):
        issues.append("planned outcome is a hero win but the final scene "
                      "does not show the hero ahead of the rival")
    if outcome == "hero_loses" and not record.get("rival_ahead"):
        issues.append("planned outcome is a hero loss but the final scene "
                      "does not show the rival ahead of the hero")
    if outcome == "draw" and record and (
            record.get("hero_ahead") or record.get("rival_ahead")):
        issues.append("planned outcome is a draw but the final scene "
                      "does not show the runners level")
    # Finish-line payoff: only judged when the record carries the
    # goal fields (older/hand-built records keep the ahead checks).
    if outcome in RACE_OUTCOMES and record.get("finish_m") is not None:
        winner_crossed = record.get("rival_crossed") \
            if outcome == "hero_loses" else record.get("hero_crossed")
        if not winner_crossed:
            issues.append("planned outcome payoff never crosses the "
                          "finish line in the final scene")
        if outcome == "hero_wins" and record.get("rival_crossed"):
            issues.append("rival also crosses the finish line, so the "
                          "hero win is not shown")
        if outcome == "hero_loses" and record.get("hero_crossed"):
            issues.append("hero also crosses the finish line, so the "
                          "hero loss is not shown")
        if outcome == "draw" and not record.get("rival_crossed"):
            issues.append("draw payoff does not show both runners "
                          "crossing the finish line together")
    return issues


def bpm_for_energy(energy):
    """156 BPM at full sprint activeness, heartbeat pace at rest."""
    return round(72 + 84 * clamp(energy))


# ------------------------------------------------------------------- rig
def ik(root, target, l1, l2, bend=1):
    dx, dy = target[0] - root[0], target[1] - root[1]
    dist = min(math.hypot(dx, dy), (l1 + l2) * 0.999) or 1e-6
    a = (l1 * l1 - l2 * l2 + dist * dist) / (2 * dist)
    h = math.sqrt(max(0.0, l1 * l1 - a * a))
    ux, uy = dx / math.hypot(dx, dy), dy / math.hypot(dx, dy)
    mid = (root[0] + ux * a - uy * h * bend, root[1] + uy * a + ux * h * bend)
    end = (root[0] + ux * dist, root[1] + uy * dist)
    return mid, end


# Measured reference-family body plan (units of figure height):
# torso is a real segment, not a short connector between over-long
# legs; arms hang to mid-thigh; hip height follows leg length.
BODY = {"hip_h": 0.472, "torso": 0.285, "thigh": 0.255,
        "shin": 0.255, "upper_arm": 0.155, "forearm": 0.145}


class Pose:
    """Joint targets relative to hip, units of figure height h."""

    def __init__(self):
        self.hip_h = BODY["hip_h"]
        self.hip_dx = 0.0
        self.lean = 0.008
        self.head_dx = 0.008
        self.head_dy = 0.0
        self.shoulder_dy = BODY["torso"]
        self.gaze = 1.0
        self.feet = [(-0.075, BODY["hip_h"]), (0.085, BODY["hip_h"])]
        self.hands = [(-0.105, 0.275), (0.115, 0.265)]
        self.shoulder_dx = [0.0, 0.0]      # counter-rotation offsets
        self.shoulder_dy_i = [0.0, 0.0]
        # bend=-1 joint forward (knee), bend=+1 joint back (elbow)
        self.knee_bend = [-1, -1]
        self.elbow_bend = [1, 1]
        self.alpha = 1.0


# Sprint swing keyframes (u, x/amp, lift/h); stance is linear backward
# travel at ground speed (no skating), flight when stance < 0.5.
_SWING_KEYS = [(0.0, -1.00, 0.015), (0.24, -0.74, 0.20), (0.42, -0.12, 0.295),
               (0.62, 0.46, 0.30), (0.84, 0.88, 0.175), (0.94, 1.03, 0.055),
               (1.0, 1.00, 0.0)]


def _foot_traj(u, amp, lift_scale, stance):
    u %= 1.0
    if u < stance:
        return amp * (1.0 - 2.0 * u / stance), 0.0
    k = (u - stance) / (1.0 - stance)
    for (u0, x0, l0), (u1, x1, l1) in zip(_SWING_KEYS, _SWING_KEYS[1:]):
        if u0 <= k <= u1:
            f = (k - u0) / (u1 - u0)
            f = f * f * (3 - 2 * f)
            return amp * lerp(x0, x1, f), lerp(l0, l1, f) * lift_scale
    return amp, 0.0


def gait_pose(phase, speed=1.0, arm_amp=1.0, stride=1.0, walk=False):
    """Sprint (stance .38, flight) or walk (stance .62, double support).

    Arms are forward kinematics from the shoulder: upper arm swings in
    the sagittal plane, elbow held ~90 degrees (81 front / 109 back),
    hand travels cheek-to-pocket; shoulders counter-rotate against
    the pelvis, phase-locked opposite the same-side leg.
    """
    p = Pose()
    s = clamp(speed, 0, 1.3)
    stance = 0.62 if walk else 0.38
    p.lean = (0.006 + 0.008 * s if walk else 0.014 + 0.016 * s) \
        + 0.008 * s * math.sin(phase * 2 * math.pi)
    p.shoulder_dy = BODY["torso"] + 0.006 * s * math.sin(phase * 2 * math.pi)
    p.hip_h = (0.490 if walk else 0.480) - 0.006 * (1 - s) \
        - (0.005 if walk else 0.012) * s * math.cos(phase * 4 * math.pi)
    p.hip_dx = 0.006 * math.sin(phase * 2 * math.pi)
    p.head_dx = 0.014 + 0.010 * s
    p.head_dy = -0.004 * math.cos(phase * 4 * math.pi)
    amp = ((0.088 + 0.048 * s) if walk else (0.110 + 0.052 * s)) * stride
    lift_scale = (0.16 + 0.18 * s) if walk else (0.26 + 0.30 * s)
    upper, fore = BODY["upper_arm"], BODY["forearm"]
    alpha_amp = math.radians((13 + 7 * s) if walk else (20 + 8 * s)) \
        * clamp(arm_amp, 0, 1.2)
    alpha_mid = math.radians(-6 if walk else -10)
    for i in range(2):
        u = (phase + i * 0.5) % 1.0
        fx, lift = _foot_traj(u, amp, lift_scale, stance)
        p.feet[i] = (fx, p.hip_h - lift)
        w = math.tanh(1.35 * -math.cos(u * 2 * math.pi)) / math.tanh(1.35)
        alpha = alpha_mid + alpha_amp * w
        # Elbow bend varies strongly through the swing (tight ~64deg
        # driving forward, open ~118deg sweeping back): stiff
        # near-constant elbows read as horizontal mannequin arms.
        elbow_ang = math.radians((112 - 16 * w) if walk
                                 else (100 - 22 * w))
        ex, ey = upper * math.sin(alpha), upper * math.cos(alpha)
        beta = alpha + (math.pi - elbow_ang)
        hx = ex + fore * math.sin(beta)
        hy = ey + fore * math.cos(beta)
        rot = 0.016 * (0.35 + 0.65 * s) * clamp(arm_amp, 0, 1.2)
        p.shoulder_dx[i] = (0.008 if i else -0.008) + rot * w
        p.shoulder_dy_i[i] = 0.006 * w
        p.hands[i] = (p.shoulder_dx[i] + hx, p.shoulder_dy_i[i] + hy)
    return p


def gait_cycle_travel(speed=1.0, walk=False, stride=1.0, h=1.82):
    """World metres the body must travel per gait cycle so the
    stance foot is stationary on the ground (no moonwalk/skating):
    stance foot travels 2*amp*h backward during the stance fraction
    of the cycle, so body travel per cycle = 2*amp*h/stance."""
    s = clamp(speed, 0, 1.3)
    amp = ((0.088 + 0.048 * s) if walk else (0.110 + 0.052 * s)) * stride
    stance = 0.62 if walk else 0.38
    return 2.0 * amp * h / stance


def gait_audit(walk=False, speed=1.0, body_speed=None, cycle_hz=None,
               h=1.82, samples=64):
    """Measured generic gait gate (Raj standing rule).

    Samples a full cycle and measures: same-side hand/foot are in
    opposite phase (hand forward when foot back), hands never cross
    the torso centreline into each other, hip height stays in the
    proportionate band (legs not over-long, hips not seated), leg
    reach never exceeds segment length, and -- when body_speed and
    cycle_hz are given -- stance-foot world speed ratio (moonwalk
    detector: 0 = planted, >0.15 = sliding/moonwalking)."""
    poses = [gait_pose(k / samples, speed=speed, walk=walk)
             for k in range(samples)]
    issues = []
    opp = 0.0
    for p in poses:
        for i in (0, 1):
            opp += -p.hands[i][0] * p.feet[i][0]
    if opp <= 0:
        issues.append("hands swing in phase with same-side legs")
    cross = min(abs(p.hands[0][0] - p.hands[1][0]) for p in poses)
    hand_span = max(max(hx for hx, _ in p.hands)
                    - min(hx for hx, _ in p.hands) for p in poses)
    if hand_span > 0.46:
        issues.append(f"hand travel span {hand_span:.3f} crosses torso")
    hip_lo = min(p.hip_h for p in poses)
    hip_hi = max(p.hip_h for p in poses)
    if not (0.44 <= hip_lo and hip_hi <= 0.51):
        issues.append(f"hip height {hip_lo:.3f}-{hip_hi:.3f} disproportionate")
    reach = max(math.hypot(fx, fy) for p in poses for fx, fy in p.feet)
    leg_len = BODY["thigh"] + BODY["shin"]
    if reach > leg_len:
        issues.append(
                f"leg reach {reach:.3f} exceeds segment length "
                f"{leg_len:.3f}")
    moonwalk = None
    if body_speed is not None and cycle_hz:
        required = gait_cycle_travel(speed, walk, h=h) * cycle_hz
        moonwalk = abs(body_speed - required) / max(required, 1e-6)
        if moonwalk > 0.15:
            issues.append(
                f"stance foot slides: body {body_speed:.2f} m/s vs "
                f"gait-required {required:.2f} m/s (moonwalk)")
    return {"ok": not issues, "issues": issues,
            "opposite_phase": round(opp, 4),
            "hand_min_separation": round(cross, 4),
            "hand_span": round(hand_span, 4),
            "hip_h_range": [round(hip_lo, 4), round(hip_hi, 4)],
            "leg_reach": round(reach, 4),
            "moonwalk_ratio": None if moonwalk is None
            else round(moonwalk, 4),
            "cycle_travel_m": round(gait_cycle_travel(speed, walk, h=h), 4)}



def elbow_angle_deg(pose, i=1):
    """Interior elbow angle implied by a pose's hand target (degrees)."""
    sx, sy = pose.shoulder_dx[i], pose.shoulder_dy_i[i]
    hx, hy = pose.hands[i]
    d = min(math.hypot(hx - sx, hy - sy), 0.30 * 0.999)
    cosang = ((BODY["upper_arm"] ** 2 + BODY["forearm"] ** 2 - d ** 2)
              / (2 * BODY["upper_arm"] * BODY["forearm"]))
    return math.degrees(math.acos(clamp(cosang, -1, 1)))


def action_pose(action, t, energy=0.5):
    """Generic pose per scene action at scene-local time t."""
    if action == "run":
        return gait_pose(t * (1.15 + 0.75 * energy), speed=0.55 + 0.6 * energy)
    if action in ("walk", "carry", "hold"):
        p = gait_pose(t * (0.62 + 0.3 * energy), speed=0.4 + 0.4 * energy,
                      arm_amp=0.25 if action != "walk" else 0.8, walk=True)
        if action == "carry":
            p.hands = [(0.13, 0.17), (0.17, 0.15)]
        if action == "hold":
            p.hands = [(0.10, 0.10), (0.16, 0.02)]
        return p
    if action == "climb":
        # Stair climb: walk gait, forward lean into the steps, swing
        # foot lifted clear of the next riser, arms counter-swinging.
        p = gait_pose(t * (0.55 + 0.25 * energy), speed=0.5,
                      arm_amp=0.7, walk=True)
        p.lean = 0.058
        p.hip_h = 0.468
        p.feet = [(fx, fy - 0.055 if fy < p.hip_h - 0.02 else fy)
                  for fx, fy in p.feet]
        return p
    p = Pose()
    sway = math.sin(t * 1.6) * 0.006
    p.hip_dx = sway
    p.hands = [(-0.105, 0.275), (0.115, 0.265)]  # relaxed at sides
    p.feet = [(-0.075, BODY["hip_h"]), (0.085, BODY["hip_h"])]
    if action == "stand":
        # Upright, not hunched: shoulder over hip, head over shoulder,
        # arms hanging with a soft elbow, feet under the hips.
        p.lean = 0.002
        p.head_dx = 0.003
        p.hip_h = 0.502
        p.feet = [(-0.020, 0.502), (0.030, 0.502)]
        p.hands = [(-0.070, 0.290), (0.080, 0.280)]
    if action == "sit":
        # Seat surface at hip_h: thighs forward near-horizontal,
        # shins near-vertical, feet flat on the floor, torso upright.
        p.hip_h = 0.302
        p.feet = [(0.20, 0.302), (0.27, 0.302)]
        p.hands = [(0.05, 0.20), (0.13, 0.19)]
        p.lean = 0.012
    elif action == "jump":
        cyc = (t * 0.8) % 1.0
        air = math.sin(math.pi * clamp(cyc / 0.7)) if cyc < 0.7 else 0.0
        p.hip_h = BODY["hip_h"] + 0.14 * air
        p.feet = [(-0.07, BODY["hip_h"]), (0.09, 0.475)]
        p.hands = [(-0.20, -0.10 - 0.08 * air), (0.22, -0.12 - 0.08 * air)]
    elif action == "wave":
        p.hands = [(-0.16, 0.18),
                   (0.20 + 0.05 * math.sin(t * 7), -0.24)]
    elif action == "point":
        p.hands = [(-0.16, 0.18), (0.30, -0.02)]
        p.gaze = 1.0
    elif action == "think":
        p.hands = [(-0.10, 0.20), (0.10, -0.10)]
        p.head_dy = 0.012
        p.lean = 0.06
    elif action == "talk":
        p.hands = [(-0.14, 0.14 + 0.03 * math.sin(t * 3.1)),
                   (0.18, 0.12 + 0.03 * math.sin(t * 3.1 + 1.7))]
    elif action == "sleep":
        # Reclined rest on the seat: hips on the seat, torso leaned
        # BACK, head settled, feet on the floor -- never a forward
        # seated slump that reads as sitting/leaning awake.
        p.hip_h = 0.302
        p.lean = -0.11
        p.head_dx = -0.01
        p.head_dy = 0.025
        p.gaze = 0.3
        p.feet = [(0.20, 0.302), (0.27, 0.302)]
        p.hands = [(0.0, 0.20), (0.10, 0.19)]
    elif action == "water":
        p.lean = 0.10
        p.hands = [(0.16, 0.16), (0.24, 0.10 + 0.02 * math.sin(t * 2.2))]
    return p


# ------------------------------------------------------------ pose gates
_LOCOMOTION = ("run", "walk", "carry", "hold", "climb")


def _pose_joints(pose):
    """Pose-space joints (x forward, y up, units of figure height)."""
    hip = (pose.hip_dx, pose.hip_h)
    shoulder = (pose.hip_dx + pose.lean, pose.hip_h + pose.shoulder_dy)
    out = {"hip": hip, "shoulder": shoulder, "knees": [], "feet": [],
           "elbows": [], "hands": []}
    for i in (0, 1):
        knee_d, _f = ik((0, 0), pose.feet[i], BODY["thigh"], BODY["shin"],
                        bend=pose.knee_bend[i])
        out["knees"].append((hip[0] + knee_d[0], hip[1] - knee_d[1]))
        out["feet"].append((hip[0] + pose.feet[i][0],
                            hip[1] - pose.feet[i][1]))
        sh = (shoulder[0] + pose.shoulder_dx[i],
              shoulder[1] + pose.shoulder_dy_i[i])
        elbow_d, _h = ik((0, 0),
                         (pose.hands[i][0] - pose.shoulder_dx[i],
                          pose.hands[i][1] - pose.shoulder_dy_i[i]),
                         BODY["upper_arm"], BODY["forearm"], bend=pose.elbow_bend[i])
        out["elbows"].append((sh[0] + elbow_d[0], sh[1] - elbow_d[1]))
        out["hands"].append((shoulder[0] + pose.hands[i][0],
                             shoulder[1] - pose.hands[i][1]))
    return out


def _angle_from_down(a, b):
    """Angle (deg) of segment a->b away from straight down."""
    return math.degrees(math.atan2(abs(b[0] - a[0]), -(b[1] - a[1])))


def pose_quality(pose, action):
    """Automated pose gates; returns a list of defect strings ([]=ok).

    Generic for every action/cast/story: locomotion must never read
    as seated (hip height, thigh fold, feet alternating below the
    hips), knees fold forward and elbows back, torso lean is
    bounded, run hands stay cheek-to-pocket, sitting happens only
    on a seat surface with thighs horizontal / shins vertical /
    feet on the floor, and sleep is reclined, not a seated lean.
    """
    issues = []
    J = _pose_joints(pose)
    thigh = [_angle_from_down(J["hip"], J["knees"][i]) for i in (0, 1)]
    shin = [_angle_from_down(J["knees"][i], J["feet"][i]) for i in (0, 1)]
    for i in (0, 1):                    # fold directions
        mid_leg_x = (J["hip"][0] + J["feet"][i][0]) / 2
        if J["knees"][i][0] < mid_leg_x - 0.02:
            issues.append(f"knee{i} folds backward")
        sh_x = J["shoulder"][0] + pose.shoulder_dx[i]
        mid_arm_x = (sh_x + J["hands"][i][0]) / 2
        if action in _LOCOMOTION and J["elbows"][i][0] > mid_arm_x + 0.06:
            issues.append(f"elbow{i} folds forward")
    if action in _LOCOMOTION:
        if not 0.44 <= pose.hip_h <= 0.51:
            issues.append(f"locomotion hip_h {pose.hip_h:.3f} seated/high")
        if pose.hip_h < 0.45 and min(thigh) > 60:
            issues.append("seated pose during locomotion")
        if not -0.03 <= pose.lean <= 0.11:
            issues.append(f"locomotion lean {pose.lean:.3f} unbounded")
        fx = [f[0] for f in pose.feet]
        if max(fx) < -0.02:   # passing moment: lead foot ~under hip
            issues.append("no foot reaches forward of the hip")
        if min(fx) > 0.16:
            issues.append("both feet ahead of the hip (seated reach)")
        if action == "run":
            for i in (0, 1):            # cheek-to-pocket hand travel
                hx, hy = pose.hands[i]
                if not -0.28 <= hx <= 0.32 or not -0.08 <= hy <= 0.32:
                    issues.append(f"run hand{i} outside cheek-to-pocket")
    elif action in ("sit", "sleep"):
        if not 0.26 <= pose.hip_h <= 0.36:
            issues.append(f"{action} hip not on a seat surface")
        for i in (0, 1):
            if not 55 <= thigh[i] <= 110:
                issues.append(f"{action} thigh{i} not near-horizontal")
            if shin[i] > 42:
                issues.append(f"{action} shin{i} not near-vertical")
            if abs(J["feet"][i][1]) > 0.03:
                issues.append(f"{action} foot{i} not on the floor")
        if action == "sit" and not -0.03 <= pose.lean <= 0.08:
            issues.append("sit torso lean unbounded")
        if action == "sleep" and pose.lean > 0.0:
            issues.append("sleep is a forward seated lean, not reclined")
    else:
        if not -0.04 <= pose.lean <= 0.12:
            issues.append(f"{action} lean {pose.lean:.3f} unbounded")
        if action == "stand" and not -0.015 <= pose.lean <= 0.035:
            issues.append(f"stand lean {pose.lean:.3f} hunched/backward")
        if action != "jump" and not 0.44 <= pose.hip_h <= 0.51:
            issues.append(f"{action} hip_h {pose.hip_h:.3f} off standing")
    return issues


def blend_pose(a, b, k):
    """Interpolate two poses (sit->stand / stand->sit transitions)."""
    k = clamp(k)
    out = Pose()
    out.hip_h = lerp(a.hip_h, b.hip_h, k)
    out.hip_dx = lerp(a.hip_dx, b.hip_dx, k)
    out.lean = lerp(a.lean, b.lean, k)
    out.head_dx = lerp(a.head_dx, b.head_dx, k)
    out.head_dy = lerp(a.head_dy, b.head_dy, k)
    out.shoulder_dy = lerp(a.shoulder_dy, b.shoulder_dy, k)
    out.gaze = lerp(a.gaze, b.gaze, k)
    out.feet = [(lerp(a.feet[i][0], b.feet[i][0], k),
                 lerp(a.feet[i][1], b.feet[i][1], k)) for i in range(2)]
    out.hands = [(lerp(a.hands[i][0], b.hands[i][0], k),
                  lerp(a.hands[i][1], b.hands[i][1], k)) for i in range(2)]
    out.shoulder_dx = [lerp(a.shoulder_dx[i], b.shoulder_dx[i], k)
                       for i in range(2)]
    out.shoulder_dy_i = [lerp(a.shoulder_dy_i[i], b.shoulder_dy_i[i], k)
                         for i in range(2)]
    return out


def sanitize_pose(pose, action):
    """Adjust pose parameters generically so gated-bad poses are
    never emitted (clamp lean/hip/hands to the action's envelope)."""
    if action in _LOCOMOTION:
        pose.hip_h = clamp(pose.hip_h, 0.445, 0.505)
        pose.lean = clamp(pose.lean, -0.02, 0.095)
        pose.hands = [(clamp(hx, -0.26, 0.30), clamp(hy, -0.06, 0.30))
                      for hx, hy in pose.hands]
    elif action in ("sit", "sleep"):
        pose.hip_h = 0.302
        pose.lean = clamp(pose.lean, -0.14, 0.0) if action == "sleep" \
            else clamp(pose.lean, -0.02, 0.06)
        pose.feet = [(clamp(fx, 0.16, 0.30), pose.hip_h)
                     for fx, _fy in pose.feet]
    elif action != "jump":
        pose.hip_h = clamp(pose.hip_h, 0.44, 0.51)
        pose.lean = (clamp(pose.lean, -0.015, 0.035)
                     if action == "stand"
                     else clamp(pose.lean, -0.03, 0.10))
    return pose


# ---------------------------------------------------------------- canvas
class _Ctx:
    """One frame in 1080x1920 design coords, supersampled by ss."""

    def __init__(self, ss, sky_top=INK, sky_bot=INK2):
        from PIL import Image, ImageDraw
        self.ss = ss
        self.cw, self.ch = int(W * ss), int(H * ss)
        self.img = _gradient(self.cw, self.ch, sky_top, sky_bot)
        self.d = ImageDraw.Draw(self.img, "RGBA")

    def pt(self, p):
        return (p[0] * self.ss, p[1] * self.ss)

    def line(self, pts, fill, width):
        self.d.line([self.pt(p) for p in pts], fill=fill,
                    width=max(1, int(width * self.ss)), joint="curve")

    def ellipse(self, box, fill=None, outline=None, width=1):
        self.d.ellipse([v * self.ss for v in box], fill=fill,
                       outline=outline, width=max(1, int(width * self.ss)))

    def rect(self, box, fill=None, outline=None, width=1):
        self.d.rectangle([v * self.ss for v in box], fill=fill,
                         outline=outline, width=max(1, int(width * self.ss)))

    def poly(self, pts, fill=None, outline=None, width=1):
        self.d.polygon([self.pt(p) for p in pts], fill=fill,
                       outline=outline, width=max(1, int(width * self.ss)))

    def text(self, xy, s, size, fill, anchor="mm", spacing=0):
        font = _font(int(size * self.ss), s)
        x, y = xy[0] * self.ss, xy[1] * self.ss
        if spacing:
            widths = [self.d.textlength(ch, font=font) for ch in s]
            total = sum(widths) + spacing * self.ss * max(0, len(s) - 1)
            cx = x - total / 2
            for ch, wch in zip(s, widths):
                self.d.text((cx + 2 * self.ss, y + 2 * self.ss), ch,
                            font=font, fill=(0, 0, 0, 190), anchor="lm")
                self.d.text((cx, y), ch, font=font, fill=fill, anchor="lm")
                cx += wch + spacing * self.ss
            return total / self.ss
        self.d.text((x + 2 * self.ss, y + 2 * self.ss), s, font=font,
                    fill=(0, 0, 0, 190), anchor=anchor)
        self.d.text((x, y), s, font=font, fill=fill, anchor=anchor)
        return self.d.textlength(s, font=font) / self.ss

    def text_w(self, s, size):
        return self.d.textlength(s, font=_font(int(size * self.ss), s)) / self.ss

    def finish(self, width, height, cam_scale=1.0, cam_cx=540, cam_cy=960):
        from PIL import Image
        img = self.img
        if cam_scale != 1.0:
            cw, ch = self.cw / cam_scale, self.ch / cam_scale
            cx, cy = cam_cx * self.ss, cam_cy * self.ss
            x0 = clamp(cx - cw / 2, 0, self.cw - cw)
            y0 = clamp(cy - ch / 2, 0, self.ch - ch)
            img = img.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch)))
        img = img.resize((width, height), Image.LANCZOS)
        return Image.composite(Image.new("RGB", (width, height), (0, 0, 0)),
                               img, _vignette(width, height))


_cache = {}


def _gradient(cw, ch, top, bot):
    key = ("grad", cw, ch, top, bot)
    if key not in _cache:
        from PIL import Image
        strip = Image.new("RGB", (1, ch))
        strip.putdata([mix(top, bot, y / max(1, ch - 1)) for y in range(ch)])
        _cache[key] = strip.resize((cw, ch))
    return _cache[key].copy()


def _vignette(cw, ch):
    key = ("vig", cw, ch)
    if key not in _cache:
        from PIL import Image, ImageDraw, ImageFilter
        mask = Image.new("L", (cw, ch), 0)
        d = ImageDraw.Draw(mask)
        d.ellipse([-cw * 0.22, -ch * 0.16, cw * 1.22, ch * 1.16], fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(cw * 0.16))
        _cache[key] = mask.point(lambda v: int((255 - v) * 0.36))
    return _cache[key]


def _font(size, text=""):
    key = ("font", size, any("\u0900" <= c <= "\u097f" for c in text))
    if key not in _cache:
        from tara.stick_caption import caption_font
        _cache[key] = caption_font(size, text or "Ag")[0]
    return _cache[key]


def _glow(ctx, cx, cy, r, color, alpha):
    from PIL import Image, ImageDraw, ImageFilter
    s = max(8, int(r * 2 * ctx.ss))
    key = ("glow", s, color, round(alpha, 2))
    if key not in _cache:
        layer = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        d.ellipse([s * 0.18, s * 0.18, s * 0.82, s * 0.82],
                  fill=color + (int(255 * alpha),))
        _cache[key] = layer.filter(ImageFilter.GaussianBlur(s * 0.16))
    g = _cache[key]
    ctx.img.paste(g, (int((cx - r) * ctx.ss), int((cy - r) * ctx.ss)), g)
    ctx.d = ImageDraw.Draw(ctx.img, "RGBA")


def _seg_draw(ctx, p1, p2, w1, w2, color, outline=None):
    mx, my = (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2
    if outline is not None:
        # Dark under-stroke: separates limbs from the backdrop, the
        # glow and the other figure wherever they cross.
        pad = max(7.0, (w1 + w2) * 0.22)
        ctx.line([p1, (mx, my), p2], outline, max(w1, w2) + pad)
    ctx.line([p1, (mx, my)], color, w1)
    ctx.line([(mx, my), p2], color, w2)
    for p, w in ((p1, w1), ((mx, my), (w1 + w2) / 2), (p2, w2)):
        r = w / 2
        ctx.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=color)


def draw_figure(ctx, x, gy, h, color, pose, facing=1, token=None,
                token_kind="cap", shoe=None):
    """Bean-head glow figure. Returns (head, hip, joints) design coords."""
    ss = ctx.ss
    hip = (x + pose.hip_dx * h * facing, gy - pose.hip_h * h)
    shoulder = (hip[0] + pose.lean * h * facing, hip[1] - pose.shoulder_dy * h)
    head_r = h / 12.6          # bean head ~1/6 of body height
    head = (shoulder[0] + (pose.head_dx * h + 0.015 * h) * facing,
            shoulder[1] - 0.045 * h - head_r * 1.14 + pose.head_dy * h)
    col = color + (int(255 * pose.alpha),)
    torso_w, limb_w, shin_w = h * 0.060, h * 0.040, h * 0.032
    thigh, shin = BODY["thigh"] * h, BODY["shin"] * h
    upper, fore = BODY["upper_arm"] * h, BODY["forearm"] * h
    far = mix(color, (10, 12, 20), 0.34) + (col[3],)
    edge = OUTLINE + (col[3],)
    joints = {}
    for i in (0, 1):
        foot = (hip[0] + pose.feet[i][0] * h * facing, hip[1] + pose.feet[i][1] * h)
        joints[("leg", i)] = ik(hip, foot, thigh, shin,
                                bend=pose.knee_bend[i] * facing)
    shoulders = [(shoulder[0] + pose.shoulder_dx[i] * h * facing,
                  shoulder[1] + pose.shoulder_dy_i[i] * h) for i in (0, 1)]
    for i in (0, 1):
        hand = (shoulder[0] + pose.hands[i][0] * h * facing,
                shoulder[1] + pose.hands[i][1] * h)
        joints[("arm", i)] = ik(shoulders[i], hand, upper, fore,
                                bend=pose.elbow_bend[i] * facing)
    arm_w = [(limb_w * 0.88, limb_w * 0.74), (limb_w * 1.08, limb_w * 0.92)]
    for kind, i, c in (("arm", 0, far), ("leg", 0, far)):
        mid, end = joints[(kind, i)]
        root = shoulders[i] if kind == "arm" else hip
        w1, w2 = arm_w[i] if kind == "arm" else (limb_w, limb_w * 0.85)
        _seg_draw(ctx, root, mid, w1, w2, c, outline=edge)
        _seg_draw(ctx, mid, end, w2, shin_w if kind == "leg" else w2 * 0.82, c,
                  outline=edge)
    _seg_draw(ctx, hip, shoulder, torso_w, torso_w * 0.92, col, outline=edge)
    _seg_draw(ctx, shoulders[0], shoulders[1], torso_w * 0.80, torso_w * 0.80, col,
              outline=edge)
    for kind, i in (("leg", 1), ("arm", 1)):
        mid, end = joints[(kind, i)]
        root = shoulders[i] if kind == "arm" else hip
        w1, w2 = arm_w[i] if kind == "arm" else (limb_w, limb_w * 0.85)
        _seg_draw(ctx, root, mid, w1, w2, col, outline=edge)
        _seg_draw(ctx, mid, end, w2, shin_w if kind == "leg" else w2 * 0.82, col,
                  outline=edge)
    for i in (0, 1):
        (exx, eyy), (hx, hy) = joints[("arm", i)]
        dl = math.hypot(hx - exx, hy - eyy) or 1.0
        ux, uy = (hx - exx) / dl, (hy - eyy) / dl
        la, lb = h * (0.030 if i else 0.027), h * (0.022 if i else 0.020)
        cx, cy = hx + ux * la * 0.35, hy + uy * la * 0.35
        pts = [(cx + ux * math.cos(k / 14 * 2 * math.pi) * la
                - uy * math.sin(k / 14 * 2 * math.pi) * lb,
                cy + uy * math.cos(k / 14 * 2 * math.pi) * la
                + ux * math.sin(k / 14 * 2 * math.pi) * lb) for k in range(14)]
        ctx.poly(pts, fill=col if i else far, outline=edge, width=max(2.0, h * 0.008))
        fx, fy = joints[("leg", i)][1]
        sc = (shoe + (col[3],)) if shoe else (col if i else far)
        ctx.poly([(fx - 0.030 * h * facing, fy - 0.010 * h),
                  (fx + 0.062 * h * facing, fy - 0.010 * h),
                  (fx + 0.070 * h * facing, fy + 0.013 * h),
                  (fx - 0.030 * h * facing, fy + 0.013 * h)], fill=sc,
                 outline=edge, width=max(2.0, h * 0.008))
    _seg_draw(ctx, shoulder, (head[0], head[1] + head_r * 0.6),
              h * 0.032, h * 0.030, col, outline=edge)
    # Bean head: taller than wide, shadow crescent on the far side,
    # dark outline so a white head never merges with glow/backdrop.
    ctx.ellipse([head[0] - head_r, head[1] - head_r * 1.12,
                 head[0] + head_r, head[1] + head_r * 1.12], fill=col,
                outline=edge, width=max(3.0, h * 0.016))
    crescent = [(head[0] + head_r * math.cos(math.radians(a)),
                 head[1] + head_r * 1.12 * math.sin(math.radians(a)))
                for a in range(-70, 71, 14)]
    crescent += [(head[0] + head_r * 0.45, head[1] + head_r * 0.7),
                 (head[0] + head_r * 0.35, head[1]),
                 (head[0] + head_r * 0.45, head[1] - head_r * 0.7)]
    ctx.poly(crescent, fill=mix(color, (10, 12, 20), 0.18) + (col[3],))
    if token:
        tc = token + (col[3],)
        if token_kind == "band":
            ctx.d.arc([(head[0] - head_r) * ss, (head[1] - head_r * 1.12) * ss,
                       (head[0] + head_r) * ss, (head[1] + head_r * 1.12) * ss],
                      start=195, end=345, fill=tc,
                      width=max(2, int(h * 0.028 * ss)))
        elif token_kind == "scarf":
            ctx.ellipse([head[0] - head_r * 0.9, head[1] + head_r * 0.75,
                         head[0] + head_r * 0.9, head[1] + head_r * 1.25],
                        fill=tc)
            ctx.poly([(head[0] - head_r * 0.6, head[1] + head_r),
                      (head[0] - head_r * 1.7, head[1] + head_r * 1.55),
                      (head[0] - head_r * 0.4, head[1] + head_r * 1.6)],
                     fill=tc)
        else:  # cap: low crown on the bean, short down-angled brim
            gz = pose.gaze * facing
            brow_y = head[1] - head_r * 0.62
            ctx.d.pieslice([(head[0] - head_r * 1.02) * ss,
                            (head[1] - head_r * 1.16) * ss,
                            (head[0] + head_r * 1.02) * ss,
                            (brow_y + head_r * 0.42) * ss],
                           start=180, end=360, fill=tc)
            ctx.poly([(head[0] + gz * head_r * 0.30, brow_y - head_r * 0.10),
                      (head[0] + gz * head_r * 1.62, brow_y + head_r * 0.16),
                      (head[0] + gz * head_r * 1.58, brow_y + head_r * 0.34),
                      (head[0] + gz * head_r * 0.30, brow_y + head_r * 0.16)],
                     fill=tc)
    ex = head[0] + pose.gaze * facing * head_r * 0.52
    ey = head[1] + head_r * 0.05
    r = max(2.2, h * 0.011)
    ctx.ellipse([ex - r, ey - r, ex + r, ey + r], fill=(12, 14, 22, col[3]))
    return head, hip, joints


def _composite(ctx, layer_img, gy, shadow_x):
    """Glow + floor reflection + contact shadow under a figure layer."""
    from PIL import Image, ImageDraw, ImageFilter
    for sx, sw in shadow_x:
        ctx.ellipse([sx - sw, gy - 5, sx + sw, gy + 10], fill=(0, 0, 0, 105))
    bbox = layer_img.getbbox()
    if bbox is None:
        return
    ss = ctx.ss
    pad = int(90 * ss)
    x0, y0 = max(0, bbox[0] - pad), max(0, bbox[1] - pad)
    x1 = min(ctx.cw, bbox[2] + pad)
    y1 = min(ctx.ch, bbox[3] + pad)
    crop = layer_img.crop((x0, y0, x1, y1))
    gy_px = int(gy * ss)
    top = max(y0, gy_px - int(340 * ss))
    if gy_px > top:
        band = layer_img.crop((x0, top, x1, gy_px)).transpose(
            Image.FLIP_TOP_BOTTOM)
        band = band.resize((max(8, band.width // 2), max(8, band.height // 2)),
                           Image.BILINEAR).filter(
            ImageFilter.GaussianBlur(3 * ss)).resize(band.size, Image.BILINEAR)
        alpha = band.split()[3].point(lambda v: int(v * 0.30))
        # fade with depth via a vertical gradient mask
        fade = Image.linear_gradient("L").resize((band.width, band.height))
        fade = fade.point(lambda v: int((255 - v) / 255 * 255))
        from PIL import ImageChops
        band.putalpha(ImageChops.multiply(alpha, fade))
        ctx.img.paste(band, (x0, gy_px + int(4 * ss)), band)
    small = crop.resize((max(8, crop.width // 3), max(8, crop.height // 3)),
                        Image.BILINEAR)
    for blur, k in ((3, 0.55), (9, 0.25)):
        g = small.filter(ImageFilter.GaussianBlur(blur * ss))
        g.putalpha(g.split()[3].point(lambda v, k=k: int(v * k)))
        g = g.resize(crop.size, Image.BILINEAR)
        ctx.img.paste(g, (x0, y0), g)
    ctx.img.paste(crop, (x0, y0), crop)
    ctx.d = ImageDraw.Draw(ctx.img, "RGBA")


# ------------------------------------------------------------- backdrop
STAIR_LEFT, STAIR_STEP_W, STAIR_STEP_H, STAIR_BASE = 40.0, 125.0, 42.0, 1560.0


def stair_top(x):
    """Top surface y of the staircase step under design x."""
    step = clamp(int((float(x) - STAIR_LEFT) // STAIR_STEP_W), 0, 7)
    return STAIR_BASE - step * STAIR_STEP_H


def _draw_staircase(ctx, warm=0.0):
    """Visible ascending staircase: the set for a steps/climb story.

    A steps story rendered on a flat track (the smoke defect) loses
    its metaphor; the staircase, gold step edges and a handrail make
    the climb readable in every frame and the poster.
    """
    body = mix((30, 40, 66), (66, 50, 48), warm) + (255,)
    face = mix((22, 30, 52), (52, 40, 40), warm) + (255,)
    edge = GOLD + (235,)
    for i in range(8):
        x0 = STAIR_LEFT + i * STAIR_STEP_W
        top = STAIR_BASE - i * STAIR_STEP_H
        ctx.rect([x0, top, x0 + STAIR_STEP_W, 1700], fill=face if i % 2 else body)
        ctx.rect([x0, top, x0 + STAIR_STEP_W, top + 7], fill=edge)
        ctx.line([(x0, top), (x0, top + STAIR_STEP_H)],
                 (120, 140, 180, 200), 3)
    # handrail following the ascent
    rail = [(STAIR_LEFT + i * STAIR_STEP_W,
             STAIR_BASE - i * STAIR_STEP_H - 300) for i in range(9)]
    ctx.line(rail, (190, 205, 235, 220), 8)
    for x, y in rail[::2]:
        ctx.line([(x, y), (x, y + 300)], (150, 168, 205, 190), 6)


def _backdrop(ctx, scene, t, cam_d, warm, energy):
    """Parallax silhouette layers by place; ground lane with speed dashes."""
    place = getattr(scene, "place", "village")
    horizon = 1180
    if warm > 0:
        _glow(ctx, 540, 1250, 780, (244, 170, 80), 0.26 * warm)
    # far layer (parallax 0.15): skyline / hills / trees
    far_col = mix((34, 46, 74), (74, 56, 58), warm) + (255,)
    off = -(cam_d * 0.15) % 360
    for i in range(-1, 5):
        x = off + i * 360
        if place in ("city", "market", "school"):
            bh = 300 + (i * 137) % 260
            ctx.rect([x + 30, horizon - bh, x + 210, horizon], fill=far_col)
            for wy in range(int(horizon - bh + 40), horizon - 40, 64):
                for wx in range(int(x + 55), int(x + 190), 48):
                    if (wx * 7 + wy * 13) % 5:
                        ctx.rect([wx, wy, wx + 16, wy + 22],
                                 fill=(255, 214, 130, 150))
        elif place in ("river", "farm"):
            ctx.poly([(x - 60, horizon), (x + 180, horizon - 190),
                      (x + 420, horizon)], fill=far_col)
        else:
            ctx.ellipse([x + 90, horizon - 330, x + 270, horizon - 150],
                        fill=far_col)
            ctx.rect([x + 168, horizon - 190, x + 192, horizon], fill=far_col)
    # mid layer (parallax 0.45)
    mid_col = mix((20, 28, 48), (52, 40, 46), warm) + (255,)
    off = -(cam_d * 0.45) % 520
    for i in range(-1, 4):
        x = off + i * 520
        if place in ("house", "village", "temple"):
            ctx.rect([x + 60, horizon - 190, x + 340, horizon], fill=mid_col)
            ctx.poly([(x + 30, horizon - 190), (x + 200, horizon - 310),
                      (x + 370, horizon - 190)], fill=mid_col)
            ctx.rect([x + 170, horizon - 120, x + 230, horizon],
                     fill=(255, 214, 130, 175))
        elif place in ("city", "market", "school"):
            ctx.rect([x + 80, horizon - 260, x + 300, horizon], fill=mid_col)
        else:
            ctx.ellipse([x + 120, horizon - 300, x + 320, horizon - 110],
                        fill=mid_col)
            ctx.rect([x + 208, horizon - 150, x + 232, horizon], fill=mid_col)
    # ground + lane
    ctx.rect([0, horizon, W, H], fill=mix((16, 22, 38), (42, 34, 38), warm) + (255,))
    ctx.rect([0, horizon, W, horizon + 6], fill=(130, 152, 190, 210))
    if scene_is_stairs(scene):
        _draw_staircase(ctx, warm)
    elif place == "track" or getattr(scene, "outcome", ""):
        ctx.rect([0, 1400, W, 1700],
                 fill=mix((24, 30, 52), (54, 42, 40), warm) + (255,))
        for lane_y in (1400, 1546, 1692):
            ctx.rect([0, lane_y, W, lane_y + 6], fill=(210, 220, 240, 190))
    # speed dashes: ground travels at gait ground speed (no skating)
    dash_off = -(cam_d % 240)
    speed_alpha = int(110 + 130 * energy)
    for lane_y, dash_w in ((1420, 90), (1620, 130)):
        for i in range(-1, 7):
            x = dash_off + i * 240
            ctx.rect([x, lane_y, x + dash_w, lane_y + 7],
                     fill=(165, 188, 224, speed_alpha))
    # spotlight pool under the action
    _glow(ctx, 540, 1400, 620, (190, 215, 255), 0.17 + 0.10 * energy)
    # weather particles
    weather = getattr(scene, "weather", "")
    if weather in ("rain", "sun") or getattr(scene, "time_of_day", "") == "night":
        kind = "rain" if weather == "rain" else "dust"
        _particles(ctx, t, kind, n=42 if kind == "rain" else 30)


def _particles(ctx, t, kind, n=36, seed=3):
    import random
    rng = random.Random(seed)
    for i in range(n):
        bx, by = rng.random(), rng.random()
        if kind == "rain":
            x = ((bx - t * 0.10) % 1.0) * W
            y = ((by + t * 0.55) % 1.0) * H
            ctx.line([(x, y), (x - 7, y + 30)], (200, 215, 240, 90), 2)
        else:
            x = ((bx - t * 0.045) % 1.0) * W
            y = by * H + math.sin(t * 0.7 + i) * 8
            r = 1.2 + rng.random() * 2.4
            ctx.ellipse([x - r, y - r, x + r, y + r],
                        fill=(200, 215, 240, int(26 + 40 * rng.random())))


# ---------------------------------------------------------------- camera
# A running figure's feet/hands/cap reach about this fraction of its
# height either side of its centre; layout and camera both budget for
# it so figures neither overlap each other nor leave the frame.
FIGURE_EXTENT = 0.33


def figure_layout(count, energy=0.5, action="stand", direction=1):
    """(positions, figure_height, ground_y) in 1080x1920 design coords.

    Multi-cast spacing is a hard minimum: adjacent centres are at
    least 2*FIGURE_EXTENT*height + margin apart, so extended limbs
    cannot overlap.  The rival's energy drift is small and clamped
    inside that spacing and inside the frame -- it can never drift
    into the hero or out of shot, whatever the scene energy.
    """
    count = max(1, int(count or 1))
    if count == 1:
        return [540.0], 740.0, 1540.0
    if count == 2:
        height, ground = 660.0, 1540.0
        hero, rival = 292.0, 788.0
        if action in ("run", "walk", "carry", "hold"):
            drift = clamp((0.5 - clamp(energy)) * 72.0, -36.0, 36.0)
            rival += drift * (1 if direction >= 0 else -1)
        min_sep = 2 * FIGURE_EXTENT * height + 36.0
        rival = clamp(rival, hero + min_sep, W - FIGURE_EXTENT * height - 24.0)
        return [hero, rival], height, ground
    # 3+: spread across the safe width, shrink figures to keep the
    # same no-overlap spacing instead of crowding them together.
    left, right = 215.0, 865.0
    spacing = (right - left) / (count - 1)
    height = clamp((spacing - 28.0) / (2 * FIGURE_EXTENT), 300.0, 520.0)
    return [left + spacing * i for i in range(count)], height, 1500.0


def camera_framing(positions, height, margin=56.0):
    """(max_scale, cx, cy, left, right) framing EVERY figure.

    max_scale is the tightest zoom whose crop still contains every
    figure's full extent plus margin; multi-cast shots are capped at
    it, so no close-up, zoom or finish can crop a cast member out.
    """
    positions = [float(x) for x in positions] or [540.0]
    extent = FIGURE_EXTENT * float(height)
    left = min(positions) - extent
    right = max(positions) + extent
    span = max(1.0, right - left + 2 * margin)
    return W / span, (left + right) / 2.0, 1080.0, left, right


def shot_list(duration, figures=1, energy=0.5):
    """Camera shots for a scene: framing change every ~2.3s.

    Returns [(t_start, scale, focus_index_or_-1)].  Single-cast scenes
    alternate wide and hero close-up.  Multi-cast scenes NEVER focus
    one figure: every shot (opening, mid-scene and the finish, at any
    energy) frames the whole cast, alternating wide with a gentle
    push-in that camera_framing() caps in the renderer.  The old
    single-figure close-ups cropped the rival out for whole shots --
    and, when the last shot was one, for the finish too.
    """
    duration = max(0.5, float(duration or 0.5))
    n = max(1, round(duration / 2.3))
    shots = []
    multi = figures >= 2
    for i in range(n):
        t0 = duration * i / n
        if multi:
            scale = 1.06 if i == 0 else 1.0 if i % 2 == 1 else \
                1.12 + 0.04 * clamp(energy)
            if i == n - 1 and n > 1:
                scale = 1.10          # finish: both, slightly pushed in
            focus = -1
        elif i == 0:
            scale, focus = 1.38, 0
        elif i % 2 == 1:
            scale, focus = 1.14, -1
        else:
            scale, focus = 1.82 + 0.18 * clamp(energy), 0
        shots.append((round(t0, 3), round(scale, 3), focus))
    return shots


def camera_at(shots, t, focus_x):
    """Interpolated (scale, cx, cy); focus_x maps index/-1 to design x."""
    if not shots:
        return 1.14, 540, 1025
    if t <= shots[0][0]:
        _, scale, focus = shots[0]
        return scale, focus_x(focus), 1120 if scale > 1.3 else 1025
    for (t0, s0, f0), (t1, s1, f1) in zip(shots, shots[1:]):
        if t0 <= t <= t1:
            # hold each shot, move in its last 0.7s (cut-like reframing)
            k = seg(t, max(t0, t1 - 0.7), t1)
            scale = lerp(s0, s1, k)
            cx = lerp(focus_x(f0), focus_x(f1), k)
            cy = lerp(1120 if s0 > 1.3 else 1025,
                      1120 if s1 > 1.3 else 1025, k)
            return scale, cx, cy
    _, scale, focus = shots[-1]
    return scale, focus_x(focus), 1120 if scale > 1.3 else 1025


# ------------------------------------------------------------------- HUD
_STOP = {"the", "a", "an", "and", "of", "to", "in", "on", "is", "was",
         "he", "she", "it", "his", "her", "they", "with", "for", "at"}


def accent_word(text):
    words = [w.strip(".,!?\"'") for w in str(text or "").split()]
    content = [w for w in words if w.lower() not in _STOP and len(w) > 2]
    return max(content, key=len).lower() if content else ""


def caption_phrases(text, max_words=4):
    """Split a caption line into short sequential phrases.

    A single planner line stretched over a whole scene read as one
    caption for the entire video; phrases change through the scene
    like channel captions (one short beat at a time).  A phrase
    never ends on a stopword ("...beat a" / "...fast in the"):
    the break moves so every shown phrase is a complete beat, and
    the final phrase is never a lone trailing word.
    """
    words = str(text or "").split()
    if not words:
        return []
    phrases, current = [], []
    for word in words:
        current.append(word)
        ends_clause = word.endswith((",", ";", ":", ".", "!", "?"))
        stop_end = word.strip(".,!?\"'").lower() in _STOP
        if (len(current) >= max_words and not stop_end) or \
                (ends_clause and len(current) >= 2):
            phrases.append(current)
            current = []
    if current:
        if phrases and len(current) == 1:
            phrases[-1].extend(current)
        else:
            phrases.append(current)
    return [" ".join(p) for p in phrases]


def caption_chunk(text, progress):
    """Caption text visible at cue progress: the WHOLE cue.

    One cue per scene, visible in full from the cue's first frame
    and held for its whole duration.  Word-by-word reveal read as
    fragments at sampled frames (Mac 7fc2afa: race 0.5s
    "Consistency beats", 8.5s "Consistency", bench 0.5s "A quiet")
    even though the reveal completed by 60% -- a viewer pausing or
    sampling any early frame saw a broken sentence.  No reveal, no
    fragment: the displayed text is always exactly the current cue,
    never a prefix of it and never part of another cue.
    ``progress`` is accepted for call-site compatibility.
    """
    return " ".join(str(text or "").split())


# ------------------------------------------- race caption/state alignment
# Generic contract: a cue that narrates a race event (catching up,
# overtaking, winning/losing, finishing level) must not start before
# the rendered race state supports it.  The word-paced schedule put
# "Continuously catches up" on screen while the gap was still
# widening to ~9 m and "Overtakes the rival" while the rival was
# still +7 m ahead (Mac race smoke, 2027-01-01): captions paced by
# word count alone drift ahead of the speed curves.  Event times are
# derived from the race model itself (race_speeds/race_distances),
# never hardcoded, and cue durations are re-timed -- total, order,
# whole cues and the payoff hold preserved -- so that:
#   catch-up  starts only once the gap is actually narrowing,
#   overtake  starts only once the pass is imminent (gap <= 4 m)
#             and the pass itself lands inside the cue,
#   win/lose  starts only once the winner is ahead and the finish
#             crossing lands inside the cue,
#   draw      the level crossing lands inside the cue.
# hero_loses is the mirror image (the rival is the overtaker).
# Opening thesis/hook lines ("Steady steps win the race." repeated
# as the payoff), timeless aphorisms ("wins every time"), modal or
# negated mentions are not event narration and stay unconstrained.
_RACE_CONTEXT_RE = re.compile(
    r"\b(race|racing|track|rival|opponent|competitor|sprint|"
    r"sprinting|finish line|overtak\w*|catch(?:es|ing)? up|"
    r"ahead|behind|runner|runners)\b|आगे निकल|दौड़", re.I)
_RIVAL_ACTOR_RE = re.compile(
    r"\b(rival|opponent|competitor|other runner|other one|"
    r"fast starter|faster runner)\b|प्रतिद्वंद्वी", re.I)
_HERO_ACTOR_RE = re.compile(
    r"\b(hero|heroine|protagonist|he|she|him|her|his|hers)\b", re.I)
_RACE_EVENT_PATTERNS = [
    ("draw_finish", re.compile(
        r"\b(dead heat|level finish|finish(?:es|ed)? together|"
        r"cross(?:es|ed)? (?:the line )?together|both finish|"
        r"tie[ds]? (?:in )?(?:the )?(?:race|finish)|"
        r"(?:race|finish) (?:is |was |ends? in )?(?:a )?(?:draw|tie)|"
        r"ends? in a (?:draw|tie))\b", re.I)),
    ("fall_behind", re.compile(
        r"\b(fall(?:s|ing)? behind|fell behind|drop(?:s|ped|ping)? "
        r"behind|slip(?:s|ped|ping)? behind|losing ground|"
        r"gap (?:is )?(?:widening|growing|opening))\b|पीछे रह", re.I)),
    ("left_behind", re.compile(r"\bleft behind\b", re.I)),
    ("level", re.compile(
        r"\b(draws? level|pulls? level|comes? level|neck and neck|"
        r"side by side|level with|draws? alongside|"
        r"pulls? alongside)\b|बराबर आ", re.I)),
    ("catch", re.compile(
        r"\b(catch(?:es|ing)? up|caught up|closing (?:the )?"
        r"(?:gap|distance)|closes? (?:the )?(?:gap|distance)|"
        r"gap (?:is )?(?:closing|narrowing|shrinking)|"
        r"narrow(?:s|ing)? (?:the )?(?:gap|distance)|"
        r"gains? (?:ground )?on|gaining on|reels? (?:him|her|them|"
        r"the rival|in)|draws? closer|drawing closer|gets? closer|"
        r"getting closer|coming back|closes? in)\b|"
        r"दूरी कम|करीब आ", re.I)),
    ("overtake", re.compile(
        r"\b(overtak\w+|pass(?:es|ed|ing)? (?:\w+ ){0,2}?"
        r"(?:rival|opponent|competitor|him|her|them|ahead)|"
        r"goes? past|gets? past|moves? ahead|pulls? ahead|"
        r"surges? ahead|takes? (?:the )?lead|into the lead|"
        r"in the lead now)\b|आगे निकल", re.I)),
    ("ahead", re.compile(
        r"\b((?:is|now|stays|remains|still) ahead|in front|"
        r"leading the race|leads the race)\b|आगे है", re.I)),
    ("behind", re.compile(
        r"\b((?:is|now|stays|remains|still) behind|trailing|"
        r"behind the (?:rival|opponent|leader))\b|पीछे है", re.I)),
    ("win", re.compile(
        r"\b(win|wins|won|winning|victory|triumph\w*|champion|"
        r"finish(?:es|ed)? first|comes? first|came first|"
        r"cross(?:es|ed)? (?:the )?(?:finish )?line (?:first|ahead)|"
        r"beats? (?:the )?(?:rival|opponent|competitor|him|her|them|"
        r"everyone|all))\b|जीत", re.I)),
    ("lose", re.compile(
        r"\b(lose|loses|lost|losing|defeat(?:ed|s)?|"
        r"finish(?:es|ed)? last|comes? last|came last)\b|हार", re.I)),
    ("cross", re.compile(
        r"\b(cross(?:es|ed|ing)? (?:the )?(?:finish )?line|"
        r"reach(?:es|ed)? the finish)\b", re.I)),
]
_APHORISM_RE = re.compile(
    r"\b(every time|every race|always|each time|every day wins)\b",
    re.I)
_MODAL_BEFORE_RE = re.compile(
    r"\b(will|can|could|would|wants? to|hopes? to|trying to|"
    r"going to|dreams? of|to)\s+(?:\w+\s+)?$", re.I)
_NEGATED_BEFORE_RE = re.compile(
    r"\b(never|not|no|cannot|can't|couldn't|doesn't|didn't|"
    r"won't|isn't|aren't)\s+(?:\w+\s+){0,2}$", re.I)


def timing_race_outcome(text):
    """Race outcome for caption timing, or '' when not a race story.

    Mirrors the renderer's outcome detection (story_outcome over
    brief + title + narration) so captions align with the race that
    will actually be drawn, but a generic win/lose with no race
    context (a scholarship, a chess game) is not a track race and
    must not be re-timed against the speed curves.  Draw/time-trial
    phrases are race-specific by construction.
    """
    text = str(text or "")
    outcome = story_outcome(text)
    if outcome in ("draw", "time_trial"):
        return outcome
    if outcome and _RACE_CONTEXT_RE.search(text):
        return outcome
    if not outcome and _RACE_CONTEXT_RE.search(text):
        # Event narration with no win/lose word for story_outcome
        # to find ("takes the lead", "crosses the line first"):
        # infer the implied payoff so its cues still align.  This
        # only fires when the renderer detected no outcome either,
        # so it can never contradict the drawn race.
        kinds = {kind for kind, _actor, _off
                 in _race_cue_events(text)}
        if "draw_finish" in kinds:
            return "draw"
        if "lose" in kinds or "left_behind" in kinds:
            return "hero_loses"
        if kinds & {"overtake", "win", "cross", "catch"}:
            return "hero_wins"
    return ""


_race_event_cache = {}


def race_event_progress(outcome):
    """Story-progress fractions of the rendered race events.

    Derived numerically from race_speeds/race_distances so the
    caption contract follows the model if the curves change:
    ``narrowing`` (overtaker first faster than the leader, so the
    gap starts closing), ``imminent`` (gap first <= 4 m while
    closing), ``pass`` (overtaker draws level/ahead) and
    ``crossing`` (winner reaches the finish).  Draw/time-trial have
    no pass; only the crossing is an event.
    """
    if outcome not in RACE_OUTCOMES:
        return None
    if outcome in _race_event_cache:
        return dict(_race_event_cache[outcome])
    events = {"crossing": RACE_CROSSING_PROGRESS}
    if outcome in ("hero_wins", "hero_loses"):
        hero_overtakes = outcome == "hero_wins"
        narrowing = imminent = passed = None
        for k in range(1001):
            p = k / 1000.0
            vh, vr = race_speeds(p, outcome)
            overtaker_v, leader_v = (vh, vr) if hero_overtakes \
                else (vr, vh)
            if narrowing is None and overtaker_v > leader_v:
                narrowing = p
            if narrowing is not None:
                hero_m, rival_m = race_distances(p, outcome)
                gap = (rival_m - hero_m) if hero_overtakes \
                    else (hero_m - rival_m)   # leader's lead, metres
                if imminent is None and gap <= 4.0:
                    imminent = p
                if passed is None and gap <= 0.0:
                    passed = p
        events.update({
            "narrowing": narrowing if narrowing is not None else 0.5,
            "imminent": imminent if imminent is not None
            else (passed if passed is not None else 0.75),
            "pass": passed if passed is not None else 0.75})
    _race_event_cache[outcome] = events
    return dict(events)


def _race_cue_events(text):
    """[(kind, actor, offset_frac)] race events narrated by a cue.

    ``actor`` is 'rival'/'hero' when the clause names one, else ''
    (the eventual overtaker/winner is implied by the outcome).
    ``offset_frac`` is where in the cue the event phrase sits, so a
    merged multi-beat cue is judged by when the viewer reads the
    event words, not only by the cue's first frame.
    """
    text = str(text or "")
    words = text.split()
    events, seen = [], set()
    for kind, pattern in _RACE_EVENT_PATTERNS:
        for match in pattern.finditer(text):
            clause_start = max(text.rfind(sep, 0, match.start())
                               for sep in ".,;:!?") + 1
            prefix = text[clause_start:match.start()]
            if _NEGATED_BEFORE_RE.search(prefix):
                continue
            if kind == "win" and (_APHORISM_RE.search(text)
                                  or _MODAL_BEFORE_RE.search(prefix)):
                continue
            actor = ""
            if _RIVAL_ACTOR_RE.search(prefix):
                actor = "rival"
            elif _HERO_ACTOR_RE.search(prefix):
                actor = "hero"
            # Passive: "overtaken/passed/beaten by the rival".
            tail = text[match.end():match.end() + 24]
            if re.match(r"\s+by\s+(?:the\s+)?(?:rival|opponent|"
                        r"competitor)\b", tail, re.I):
                actor = "rival"
            if (kind, actor) in seen:
                continue
            seen.add((kind, actor))
            # The event clause (subject included) is what the
            # viewer reads; judge a merged cue by where that clause
            # starts, not by the verb alone.
            offset = len(text[:clause_start].split()) \
                / max(1, len(words))
            events.append((kind, actor, clamp(offset)))
    return events


def _race_cue_bounds(cues, durations, total, outcome):
    """Per-cue (earliest_start, latest_start, earliest_end) bounds.

    Seconds, ``None`` where a side is unconstrained.  A small margin
    keeps the bounds true after production_timing quantises scene
    durations to whole frames.
    """
    events_at = race_event_progress(outcome)
    if not events_at or not cues:
        return [None] * len(cues)
    margin = min(0.12, total * 0.012)
    grace = 0.04 * total
    overtaker = "rival" if outcome == "hero_loses" else "hero"
    leader = "hero" if overtaker == "rival" else "rival"
    per_cue = [_race_cue_events(text) for text in cues]
    bounds = []
    for i, (text, duration, cue_events) in enumerate(
            zip(cues, durations, per_cue)):
        earliest = latest = earliest_end = None

        def at(progress, offset=0.0, extra=margin):
            return progress * total + extra - offset * duration

        for kind, actor, offset in cue_events:
            # Opening thesis/hook: a win line that the story then
            # earns (later event cues, or the same line repeated as
            # the payoff) is a promise, not event narration.
            if i == 0 and kind == "win" and (
                    any(per_cue[j] for j in range(1, len(cues)))
                    or " ".join(text.split()).casefold() in
                    [" ".join(c.split()).casefold()
                     for c in cues[1:]]):
                continue
            who = actor or (leader if kind in (
                "fall_behind", "left_behind", "lose") else overtaker)
            e = l = ee = None
            if outcome in ("hero_wins", "hero_loses"):
                narrow = events_at["narrowing"]
                imminent = events_at["imminent"]
                passed = events_at["pass"]
                crossing = events_at["crossing"]
                if kind == "catch" and who == overtaker:
                    e, l = at(narrow, offset), at(passed, offset,
                                                  -margin)
                elif kind == "level":
                    e = at(max(narrow, passed - 0.06), offset)
                    l = at(passed, offset, grace - margin)
                    ee = at(passed, 0.0, margin * 0.5)
                elif kind == "overtake" and who == overtaker:
                    e = at(imminent, offset)
                    l = at(passed, offset, grace - margin)
                    ee = at(passed, 0.0, margin * 0.5)
                elif kind == "overtake" and who == leader:
                    l = at(narrow, offset, -margin)
                elif kind == "ahead" and who == overtaker:
                    e = at(passed, offset)
                elif kind == "ahead" and who == leader:
                    l = at(passed, offset, -margin)
                elif kind == "behind" and who == overtaker:
                    l = at(passed, offset, -margin)
                elif kind == "behind" and who == leader:
                    e = at(passed, offset)
                elif kind == "fall_behind" and who == leader:
                    e = at(narrow, offset)
                    l = at(passed, offset, grace - margin)
                elif kind == "fall_behind" and who == overtaker:
                    l = at(narrow, offset, -margin)
                elif kind == "left_behind" and who == leader:
                    e = at(passed, offset)
                elif kind == "win" and who == overtaker:
                    e = at(passed, offset)
                    ee = at(crossing, 0.0, margin * 0.5)
                elif kind == "lose" and who == leader:
                    e = at(passed, offset)
                    ee = at(crossing, 0.0, margin * 0.5)
                elif kind == "cross" and who == overtaker:
                    e = at(passed, offset)
                    ee = at(crossing, 0.0, margin * 0.5)
                # Actor/outcome contradictions (the rival "catches
                # up" in a hero win) describe no rendered event and
                # are left unconstrained rather than distorting the
                # schedule around an impossible beat.
            else:  # draw / time_trial: only the crossing is an event
                crossing = events_at["crossing"]
                if kind in ("draw_finish", "win", "cross") and \
                        not (outcome == "draw" and kind == "win"
                             and actor == "rival"):
                    window = min(duration, 0.25 * total)
                    e = crossing * total - window + margin \
                        - offset * duration
                    ee = at(crossing, 0.0, margin * 0.5)
            if e is not None:
                earliest = e if earliest is None else max(earliest, e)
            if l is not None:
                latest = l if latest is None else min(latest, l)
            if ee is not None:
                earliest_end = ee if earliest_end is None \
                    else max(earliest_end, ee)
        if earliest is None and latest is None \
                and earliest_end is None:
            bounds.append(None)
        else:
            bounds.append((earliest, latest, earliest_end))
    return bounds


def _align_race_durations(cues, spans, durations, total, outcome,
                          scene_count, floors_override=None):
    """Re-time cue durations so race-event cues match the picture.

    Total duration, cue order and whole cues are preserved; no cue
    shrinks below a readable floor and the payoff cue keeps its hold
    (and never becomes the runt of the schedule).  When the bounds
    cannot all hold under those floors -- merged multi-beat cues in
    fewer scenes than cues, a single all-in-one cue -- they are
    relaxed proportionally toward the word-paced schedule, getting
    as close as the floors allow instead of breaking them.
    """
    n = len(cues)
    if n < 2 or outcome not in RACE_OUTCOMES:
        return list(durations)
    bounds = _race_cue_bounds(cues, durations, total, outcome)
    if not any(bounds):
        return list(durations)
    d0 = [float(d) for d in durations]
    starts0 = [0.0]
    for d in d0:
        starts0.append(starts0[-1] + d)
    floors = []
    for i, (text, span) in enumerate(zip(cues, spans)):
        words = len(str(text).split())
        floor = min(d0[i], max(1.0, 0.7 + 0.16 * words))
        if total / max(1, scene_count) >= 2.0:
            floor = min(d0[i], max(floor, 1.2 * span))
        if floors_override is not None:
            floor = min(d0[i], max(floor, float(floors_override[i])))
        floors.append(floor)
    payoff_floor = min(d0[-1], max(floors[-1], 0.14 * total))
    floors[-1] = payoff_floor
    if sum(floors) > total:      # degenerate: scale floors to fit
        scale = total / sum(floors)
        floors = [f * scale for f in floors]
        payoff_floor = floors[-1]
    max_share = max(d / max(1, s) for d, s in zip(d0, spans))
    cap_share = max(max_share,
                    payoff_floor / (0.6 * max(1, spans[-1])))
    caps = [cap_share * max(1, s) for s in spans]
    caps[-1] = total             # a longer payoff only helps

    def relaxed(alpha):
        out = []
        for i, bound in enumerate(bounds):
            if bound is None:
                out.append((None, None, None))
                continue
            e, l, ee = bound
            if e is not None and e > starts0[i]:
                e = starts0[i] + alpha * (e - starts0[i])
            if l is not None and l < starts0[i]:
                l = starts0[i] + alpha * (l - starts0[i])
            if ee is not None and ee > starts0[i + 1]:
                ee = starts0[i + 1] + alpha * (ee - starts0[i + 1])
            out.append((e, l, ee))
        return out

    def propagate(active, fixed=None):
        lo = [0.0] * (n + 1)
        hi = [total] * (n + 1)
        lo[0] = hi[0] = 0.0
        lo[n] = hi[n] = total
        for i, (e, l, ee) in enumerate(active):
            if e is not None and i > 0:
                lo[i] = max(lo[i], e)
            if l is not None and i > 0:
                hi[i] = min(hi[i], l)
            if ee is not None:
                lo[i + 1] = max(lo[i + 1], ee)
        for i, value in (fixed or {}).items():
            lo[i] = hi[i] = value
        for _ in range(n + 2):
            for i in range(n):
                lo[i + 1] = max(lo[i + 1], lo[i] + floors[i])
                hi[i + 1] = min(hi[i + 1], hi[i] + caps[i])
                lo[i] = max(lo[i], lo[i + 1] - caps[i])
                hi[i] = min(hi[i], hi[i + 1] - floors[i])
            if any(lo[i] > hi[i] + 1e-9 for i in range(n + 1)):
                return None
        return lo, hi

    if propagate(relaxed(1.0)) is not None:
        alpha = 1.0
    else:
        low_a, high_a = 0.0, 1.0
        for _ in range(28):
            mid = (low_a + high_a) / 2.0
            if propagate(relaxed(mid)) is not None:
                low_a = mid
            else:
                high_a = mid
        alpha = low_a
    active = relaxed(alpha)
    starts = [0.0] * (n + 1)
    starts[n] = total
    fixed = {0: 0.0, n: total}
    for i in range(1, n):
        lo, hi = propagate(active, fixed)
        starts[i] = clamp(starts0[i], lo[i], hi[i])
        fixed[i] = starts[i]

    def feasible(candidate):
        if abs(candidate[0]) > 1e-9 or abs(candidate[n] - total) > 1e-9:
            return False
        for i in range(n):
            gap = candidate[i + 1] - candidate[i]
            if gap < floors[i] - 1e-9 or gap > caps[i] + 1e-9:
                return False
            e, l, ee = active[i]
            if i > 0 and e is not None and candidate[i] < e - 1e-9:
                return False
            if i > 0 and l is not None and candidate[i] > l + 1e-9:
                return False
            if ee is not None and candidate[i + 1] < ee - 1e-9:
                return False
        return True

    def deviation(candidate):
        return sum(((candidate[i + 1] - candidate[i] - d0[i])
                    / max(d0[i], 0.5)) ** 2 for i in range(n))

    # Smooth the feasible starts back toward the word-paced pacing
    # (coordinate moves that keep every bound/floor/cap true).
    for step in (0.1, 0.05, 0.025, 0.0125):
        for _ in range(60):
            improved = False
            for i in range(1, n):
                for delta in (step, -step):
                    trial = list(starts)
                    trial[i] += delta
                    if feasible(trial) and \
                            deviation(trial) < deviation(starts) - 1e-12:
                        starts = trial
                        improved = True
            if not improved:
                break
    return [starts[i + 1] - starts[i] for i in range(n)]


def align_race_scene_counts(counts, scene_texts, outcome, fps,
                            min_counts):
    """Frame-count version for voice narration timing.

    Same contract as the caption schedule, applied to measured
    narration scenes: total frames preserved exactly, no scene
    shrinks below ``min_counts`` (its voice clip plus lead/breath),
    so delaying an event cue borrows only silence, never speech.
    """
    counts = [int(c) for c in counts]
    if len(counts) < 2 or outcome not in RACE_OUTCOMES or fps <= 0:
        return counts
    total = sum(counts) / fps
    durations = [c / fps for c in counts]
    aligned = _align_race_durations(
        list(scene_texts), [1] * len(counts), durations, total,
        outcome, len(counts),
        floors_override=[float(m) / fps for m in min_counts])
    if aligned == durations:
        return counts
    starts, cursor = [], 0.0
    for d in aligned:
        starts.append(cursor)
        cursor += d
    frame_starts = [int(round(s * fps)) for s in starts]
    frame_starts.append(sum(counts))
    out = [frame_starts[i + 1] - frame_starts[i]
           for i in range(len(counts))]
    # Rounding must never eat into a voice clip: repay any scene
    # below its minimum from the scene with the most slack.
    for i in range(len(out)):
        while out[i] < int(min_counts[i]):
            donor = max(range(len(out)),
                        key=lambda j: out[j] - int(min_counts[j]))
            if donor == i or out[donor] <= int(min_counts[donor]):
                return counts
            out[donor] -= 1
            out[i] += 1
    return out


def caption_cue_schedule(texts, scene_count, total_seconds,
                         outcome=""):
    """Per-scene caption entries paced across the whole duration.

    One whole cue per scene: a cue is NEVER split into phrase
    fragments to fill scenes (the bench smoke split "A quiet
    moment on / a busy street." across two scenes) and never
    repeated as a new cue.  Fewer cues than scenes: a cue spans
    consecutive scenes (extra scenes go to the longest cues) and
    every spanned entry carries the same ``cue_index`` /
    ``cue_start`` / ``cue_duration`` so the renderer reveals it
    once across the span.  More cues than scenes: adjacent whole
    cues merge into one scene block (payoff pair last).  Consecutive
    identical cues dedupe into one spanning cue.  Returns one entry
    per scene [{text, start, duration, end, scenes, cue_index,
    cue_start, cue_duration}]; total duration preserved exactly.

    Race stories (``outcome``, or detected from the cues when it
    names a race) additionally re-time the word-paced durations so
    catch-up/overtake/win/lose/draw cues never start before the
    rendered race state supports them; see _align_race_durations.
    """
    scene_count = max(1, int(scene_count or 1))
    total = max(0.5, float(total_seconds or 0.5))
    base = [str(text or "").strip() for text in texts or []]
    base = [text for text in base if text] or [""]
    cues, spans = [], []
    for text in base:
        if cues and " ".join(cues[-1].split()).casefold() == \
                " ".join(text.split()).casefold():
            spans[-1] += 1
        else:
            cues.append(text)
            spans.append(1)
    if len(cues) > scene_count:
        # Merge smallest adjacent whole-cue pair until cues fit
        # scenes; the payoff pair merges only as a last resort.
        spans = [1] * len(cues)
        while len(cues) > scene_count:
            limit = len(cues) - 1
            candidates = range(limit - 1) if limit > 1 else range(limit)
            i = min(candidates,
                    key=lambda k: len(cues[k].split())
                    + len(cues[k + 1].split()))
            cues[i:i + 2] = [cues[i] + " " + cues[i + 1]]
            spans[i:i + 2] = [1]
    else:
        # Distribute spare scenes to the longest cues (they need
        # the reading time); each spanned cue stays ONE cue.
        spans = [1] * len(cues)
        spare = scene_count - len(cues)
        order = sorted(range(len(cues)),
                       key=lambda k: -len(cues[k].split()))
        k = 0
        while spare > 0 and order:
            spans[order[k % len(order)]] += 1
            spare -= 1
            k += 1
    weights = [max(1, len(c.split())) for c in cues]
    minimums = [clamp(0.9 + 0.28 * w, 1.2, 3.2) * span
                for w, span in zip(weights, spans)]
    minimums[-1] += 0.6                      # payoff hold
    if sum(minimums) <= total:
        extra = total - sum(minimums)
        durations = [m + extra * w / sum(weights)
                     for m, w in zip(minimums, weights)]
    else:
        share = [w + (2.0 if i == len(weights) - 1 else 0.0)
                 for i, w in enumerate(weights)]
        floor = min(1.2, total / max(1, len(cues)) * 0.8)
        durations = [floor] * len(cues)
        remaining = total - floor * len(cues)
        for i, w in enumerate(share):
            durations[i] += remaining * w / sum(share)
    race_outcome = str(outcome or "").strip().lower()
    race_outcome = _OUTCOME_ALIASES.get(
        race_outcome.replace("-", "_").replace(" ", "_"), race_outcome)
    if race_outcome not in RACE_OUTCOMES:
        race_outcome = timing_race_outcome(" ".join(cues))
    if race_outcome in RACE_OUTCOMES:
        durations = _align_race_durations(
            cues, spans, durations, total, race_outcome, scene_count)
    schedule, cursor = [], 0.0
    for cue_index, (text, duration, span) in enumerate(
            zip(cues, durations, spans)):
        cue_start = cursor
        for _ in range(span):
            share_d = duration / span
            schedule.append({
                "text": text, "start": round(cursor, 3),
                "duration": round(share_d, 3),
                "end": round(cursor + share_d, 3), "scenes": span,
                "cue_index": cue_index,
                "cue_start": round(cue_start, 3),
                "cue_duration": round(duration, 3)})
            cursor += share_d
    schedule[-1]["end"] = round(total, 3)
    schedule[-1]["duration"] = round(
        total - schedule[-1]["start"], 3)
    return schedule


def tableau_shown(word_count, progress):
    """Words of payoff text revealed at scene progress.

    Reveal is paced to the scene, not a fixed words/second rate: a
    long payoff line in a short final scene still shows every word
    (including the win) by 55% of the scene, so the payoff frame
    never shows a phrase truncated mid-thought ("...fast in the").
    """
    if word_count <= 0:
        return 0
    return min(word_count,
               max(1, int(clamp(progress) / 0.55 * word_count + 0.999)))


def tableau_layout(ctx, text, top=240):
    """(lines, size, first_y, bottom) for payoff text.

    All words are laid out (no silent truncation past three lines),
    shrunk to fit the width, and the block bottom is capped above
    the figure-label zone so payoff text never overlaps a label.
    """
    words = str(text or "").split()
    if not words:
        return [], 72, top, top
    per_line = 4
    lines = [" ".join(words[i:i + per_line])
             for i in range(0, len(words), per_line)]
    size = 76
    while size > 40 and any(ctx.text_w(l, size) > 940 for l in lines):
        size -= 6
    line_h = int(size * 1.24)
    while size > 36 and top + line_h * len(lines) > top + 300:
        size -= 6
        line_h = int(size * 1.24)
    return lines, size, top, top + line_h * len(lines)


def scene_is_stairs(scene):
    """Staircase set only for a literal staircase/climb story.

    "Steady steps beat a fast start" is a metaphor on a flat track;
    drawing a staircase for it was the irrelevant-set defect.
    """
    text = " ".join(str(getattr(scene, key, "") or "")
                    for key in ("narration", "title"))
    if literal_stairs(text):
        return True
    if metaphorical(text):
        return False
    return getattr(scene, "place", "") == "stairs" and not text.strip()


def counter_value(scene, t, index=0):
    """Generic HUD counter: distance for locomotion, step otherwise."""
    action = getattr(scene, "action", "stand")
    start = float(getattr(scene, "counter_start", 0) or 0)
    if scene_is_stairs(scene):
        # Steps climbed, not metres: the counter matches the set.
        return start + t * (2.2 if action == "run" else 1.1), "STEP"
    if action == "run":
        return start + t * 7.5, "M"
    if action in ("walk", "carry", "hold"):
        return start + t * 1.6, "M"
    return float(index + 1), "STEP"


def caption_lines(ctx, chunk, max_w=920):
    """Fit caption text inside the pill: shrink, then wrap to 2 lines.

    Returns (lines, size).  Every line measures <= max_w design units,
    so the pill (line + padding) can never clip at the frame edges,
    however long the planner's line is.
    """
    words = str(chunk or "").split()
    if not words:
        return [], 64
    for size in range(64, 39, -4):
        if ctx.text_w(chunk, size) <= max_w:
            return [chunk], size
    # Wrap to at most 3 lines, shrinking as needed: EVERY word of
    # the cue is shown (dropping leading words was a truncation
    # defect), the pill just grows upward from the safe zone.
    for size in range(56, 27, -4):
        lines, line = [], ""
        for w in words:
            trial = (line + " " + w).strip()
            if line and ctx.text_w(trial, size) > max_w:
                lines.append(line)
                line = w
            else:
                line = trial
        if line:
            lines.append(line)
        if len(lines) <= 3 and all(ctx.text_w(l, size) <= max_w
                                   for l in lines):
            return lines, size
    size = 28
    per = (len(words) + 2) // 3
    return [" ".join(words[i:i + per])
            for i in range(0, len(words), per)][:3], size


def hud_counter_values(scene, t, index, count):
    """(displayed int values, unit) for the two-figure HUD.

    The gap pill derives from these same displayed integers, so the
    pill can never disagree with the counters by one (0 vs 2 showing
    "+3", or 13 vs 14 showing "LEVEL").
    """
    value, unit = counter_value(scene, t, index)
    outcome = effective_outcome(scene)
    if outcome in RACE_OUTCOMES and not scene_is_stairs(scene):
        progress = float(getattr(scene, "_hud_progress", 0.0) or 0.0)
        state = race_state(scene_story_progress(scene, index, count, progress), outcome)
        if outcome == "time_trial" or \
                len(getattr(scene, "figures", None) or [0]) < 2:
            return [int(state["hero_m"])], "M"
        return [int(state["hero_m"]), int(state["rival_m"])], "M"
    if outcome in RACE_OUTCOMES:
        progress = float(getattr(scene, "_hud_progress", 0.0) or 0.0)
        swap = _smoothstep(
            (story_progress(index, count, progress) - 0.5) / 0.38)
        diff = lerp(-3.0, 3.0, swap)
        if outcome == "hero_loses":
            diff = -diff
        elif outcome in ("draw", "time_trial"):
            diff = 0.0
        vals = [max(0.0, value + diff / 2), max(0.0, value - diff / 2)]
    else:
        gap = (scene_energy(scene, index, count) - 0.5) * t * \
            (4 if unit == "M" else 1.2)
        vals = [value, max(0.0, value - gap)]
    return [int(v) for v in vals], unit


def hud_gap_label(names, vals, unit):
    """Gap pill text from the displayed counter integers."""
    diff = int(vals[0]) - int(vals[1])
    suffix = " M" if unit == "M" else " STEPS"
    if diff > 0:
        return f"{names[0]} +{diff}{suffix}"
    if diff < 0:
        return f"{names[1]} +{-diff}{suffix}"
    return "LEVEL"


def goal_hud_geometry(state, y=386.0):
    """Progress-to-finish bar geometry in 1080x1920 design coords.

    The bar scale runs to finish_m * 1.12 so the winner's dot is
    seen to pass the checkered flag, not stop on it.  Dot positions
    derive from the exact race distances behind the HUD counters
    (counter = int(distance)), so bar, counters and the world
    finish line can never disagree.  Reserved zones, top to bottom:
    START/FINISH text row, then the bar with dots and flag -- dots
    ride ON the bar and can never overlap the text, at any distance.
    The block sits below the gap pill (ends y=304) and above the
    figure-label zone.
    """
    finish_m = float(state["finish_m"])
    x0, x1 = 150.0, 930.0
    scale_max = finish_m * 1.12

    def x_of(m):
        return x0 + (x1 - x0) * clamp(float(m) / scale_max)

    bar_y = y + 8.0
    return {"x0": x0, "x1": x1, "y": float(y), "bar_y": bar_y,
            "finish_m": finish_m,
            "flag_x": x_of(finish_m), "start_x": x_of(0.0),
            "hero_x": x_of(state["hero_m"]),
            "rival_x": x_of(state["rival_m"]),
            "text_rect": (x0 - 16, y - 58, x1 + 16, y - 18),
            "dot_r": 13.0,
            "rect": (x0 - 16, y - 70, x1 + 16, y + 30)}


def _draw_goal_bar(ctx, state, y=386.0, solo=False):
    """START -> FINISH progress bar with hero/rival dots (t=0 on)."""
    g = goal_hud_geometry(state, y)
    x0, x1, flag_x, bar_y = g["x0"], g["x1"], g["flag_x"], g["bar_y"]
    ctx.d.rounded_rectangle(
        [(x0 - 16) * ctx.ss, (y - 70) * ctx.ss,
         (x1 + 16) * ctx.ss, (y + 30) * ctx.ss],
        radius=18 * ctx.ss, fill=(6, 9, 17, 205),
        outline=(110, 128, 158, 160), width=max(1, int(2 * ctx.ss)))
    # reserved text row: nothing else is drawn in this band
    ctx.text((x0, y - 38), "START", 27, MUTED + (255,), anchor="lm")
    ctx.text((x1, y - 38), f"FINISH {int(round(g['finish_m']))} M", 30,
             GOLD_TXT + (255,), anchor="rm")
    ctx.line([(x0, bar_y), (x1, bar_y)], (120, 138, 168, 255), 7)
    leader = max(g["hero_x"], g["rival_x"]) if not solo else g["hero_x"]
    ctx.line([(x0, bar_y), (leader, bar_y)], GOLD + (255,), 7)
    # checkered flag strip centred on the bar, below the text row
    sq = 10.0
    for i in range(4):
        for j in range(2):
            ctx.rect([flag_x - sq + j * sq, bar_y - 20 + i * sq,
                      flag_x + j * sq, bar_y - 20 + (i + 1) * sq],
                     fill=(238, 242, 248, 255) if (i + j) % 2 == 0
                     else (14, 18, 30, 255))
    crossed = state.get("hero_crossed") or state.get("rival_crossed")
    if crossed:                          # payoff flash ring on the flag
        ctx.ellipse([flag_x - 30, bar_y - 30, flag_x + 30, bar_y + 30],
                    outline=GOLD_TXT + (235,), width=5)
    dots = [(g["hero_x"], bar_y - 10, WHITE, GOLD_TXT)]
    if not solo:
        dots.append((g["rival_x"], bar_y + 10, RIVAL, WHITE))
    for dx, dy, fill, ring in dots:
        r = g["dot_r"]
        ctx.ellipse([dx - r, dy - r, dx + r, dy + r],
                    fill=fill + (255,), outline=ring + (255,), width=4)
    return g


def _goal_state_for_hud(scene, progress, index, count):
    """Race state for the HUD bar, or None (non-race / stairs race).

    A literal-stairs competition's goal is the top step in the world,
    not a metre bar; a metaphorical-steps race is flat and gets the
    bar.  Non-competition scenes get neither.
    """
    outcome = effective_outcome(scene)
    if outcome not in RACE_OUTCOMES or scene_is_stairs(scene):
        return None, outcome
    p = scene_story_progress(scene, index, count, progress)
    return race_state(p, outcome), outcome


def draw_goal_overlay(img, scene, progress=0.0):
    """Progress-to-finish bar for non-growth styles (same model).

    Every style shows the goal from t=0 and the crossing payoff on
    the bar; the growth renderer additionally builds the world
    gantry.  Non-competition scenes are returned untouched.
    """
    from PIL import ImageDraw
    index = int(getattr(scene, "scene_index", 0) or 0)
    count = int(getattr(scene, "scene_count", 1) or 1)
    state, outcome = _goal_state_for_hud(scene, progress, index, count)
    if state is None:
        return img
    ctx = _Ctx.__new__(_Ctx)
    ctx.ss = img.width / W
    ctx.cw, ctx.ch = img.width, img.height
    ctx.img = img.convert("RGB")
    ctx.d = ImageDraw.Draw(ctx.img, "RGBA")
    _draw_goal_bar(ctx, state, y=386.0, solo=outcome == "time_trial"
                   or len(getattr(scene, "figures", None) or [0]) < 2)
    return ctx.img


def _hud_counters(ctx, cast, scene, t, progress, index, count):
    for i in range(40):
        ctx.rect([0, i * 10, W, i * 10 + 10],
                 fill=(3, 5, 10, int(150 * (1 - i / 40))))
    idxs = scene.figures or [0]
    names = [cast[i % len(cast)].name.upper()[:14] for i in idxs[:2]]
    scene._hud_progress = progress
    vals, unit = hud_counter_values(scene, t, index, count)
    ctx.text((540, 52), "DISTANCE" if unit == "M" else "STEPS",
             34, MUTED + (255,), spacing=16)
    cols = [WHITE, RIVAL]
    for n, (name, val) in enumerate(zip(names, vals)):
        cx = 272 if n == 0 else 808
        ctx.text((cx, 104), name, 45,
                 (GOLD_TXT if n == 0 else RIVAL) + (255,), spacing=2)
        ctx.text((cx, 182), f"{val} {unit}" if unit == "M" else f"{val}",
                 100, cols[n] + (255,))
    ctx.line([(540, 80), (540, 222)], (100, 114, 142, 170), 2)
    if t > 0.05:
        diff = vals[0] - vals[1]
        label = hud_gap_label(names, vals, unit)
        col = GOLD_TXT if diff >= 0 else RIVAL
        w = ctx.text_w(label, 44) + 56
        ctx.d.rounded_rectangle(
            [(540 - w / 2) * ctx.ss, 240 * ctx.ss,
             (540 + w / 2) * ctx.ss, 304 * ctx.ss],
            radius=32 * ctx.ss, fill=(8, 11, 20, 220),
            outline=col + (220,), width=max(1, int(3 * ctx.ss)))
        ctx.text((540, 273), label, 44, col + (255,), spacing=2)
    state, outcome = _goal_state_for_hud(scene, progress, index, count)
    if state is not None and len(vals) >= 2:
        _draw_goal_bar(ctx, state)


def caption_progress_for(scene, progress):
    """Cue progress for a scene: across the whole cue when the
    scene carries cue timing (spanning cues never restart)."""
    base = getattr(scene, "caption_progress_base", None)
    span = getattr(scene, "caption_progress_span", None)
    if base is None or span is None:
        return clamp(progress)
    return clamp(float(base) + float(span) * clamp(progress))


def _caption_pill(ctx, scene, progress, fmt):
    """Caption pill: ALWAYS bottom safe-zone, every format/scene.

    Tableau payoff included -- caption text never moves to the top
    and never loses its pill (bench smoke late frames).  One cue,
    word-prefix reveal complete by 60% of the cue, then hold.
    Returns the displayed text ("" when no caption) for tests.
    """
    if not format_has_captions(fmt):
        return ""
    text = (getattr(scene, "narration", "") or "").strip()
    if not text:
        return ""
    chunk = caption_chunk(text, caption_progress_for(scene, progress))
    if not chunk:
        return ""
    accent = accent_word(text)
    lines, size = caption_lines(ctx, chunk, max_w=920)
    line_h = int(size * 1.28)
    pill_h = line_h * len(lines) + 36
    total = max(ctx.text_w(l, size) for l in lines)
    # Bottom-anchored safe zone: pill bottom at 1840 design units
    # (above the platform UI strip), growing upward if wrapped.
    y = 1840 - pill_h / 2
    x0 = max(24, 540 - total / 2 - 34)
    x1 = min(W - 24, 540 + total / 2 + 34)
    ctx.d.rounded_rectangle(
        [round(x0 * ctx.ss), round((y - pill_h / 2) * ctx.ss),
         round(x1 * ctx.ss), round((y + pill_h / 2) * ctx.ss)],
        radius=max(1, round(26 * ctx.ss)), fill=(4, 6, 12, 238),
        outline=(244, 183, 64, 90), width=max(1, int(2 * ctx.ss)))
    ly = y - line_h * (len(lines) - 1) / 2
    for line in lines:
        words = line.split()
        widths = [ctx.text_w(w + " ", size) for w in words]
        x = 540 - (sum(widths) - ctx.text_w(" ", size)) / 2
        for w, ww in zip(words, widths):
            col = GOLD_TXT if w.strip(".,!?").lower() == accent else WHITE
            ctx.text((x, ly), w, size, col + (255,), anchor="lm")
            x += ww
        ly += line_h
    return chunk


def _hud(ctx, cast, scene, t, progress, index, count, fmt, tableau):
    """Counters (competition/literal-counter only) + caption pill.

    HUD gating: a single non-race figure gets NO distance/race HUD
    (step counter only for a literal staircase); captions are
    drawn regardless of counters/tableau, always in the bottom
    pill.  The tableau payoff is the final cue in that same pill
    as one block -- never top text, never two cues together.
    """
    idxs = scene.figures or [0]
    if getattr(scene, "hud", True) and hud_relevant(scene, len(idxs)):
        if len(idxs) >= 2:
            _hud_counters(ctx, cast, scene, t, progress, index, count)
        else:
            for i in range(40):
                ctx.rect([0, i * 10, W, i * 10 + 10],
                         fill=(3, 5, 10, int(150 * (1 - i / 40))))
            value, unit = counter_value(scene, t, index)
            name = cast[idxs[0] % len(cast)].name.upper()[:18]
            state, _outcome = _goal_state_for_hud(
                scene, progress, index, count)
            if state is not None:
                value, unit = state["hero_m"], "M"
            ctx.text((540, 58), name, 44, GOLD_TXT + (255,), spacing=6)
            ctx.text((540, 150),
                     f"{int(value)} {unit}" if unit == "M"
                     else f"STEP {int(value)} / {count}",
                     92, WHITE + (255,))
            if state is not None:
                _draw_goal_bar(ctx, state, y=330.0, solo=True)
    return _caption_pill(ctx, scene, progress, fmt)


# ---------------------------------------------------------------- render
_TOKEN_KINDS = {"cap": "cap", "band": "band", "scarf": "scarf",
                "hat": "cap", "bow": "band", "glasses": "band",
                "flower": "band", "tie": "scarf"}


def _figure_label(ctx, x, y, name, color, alpha=255):
    """Name pill above a figure's head, in its body/accent colour.

    ``alpha`` is the figure's whole-entrance alpha: the label fades
    in WITH the figure, never at full opacity over an invisible
    body (head/label-first entrance defect).
    """
    if alpha <= 0:
        return (x, y - 34, x, y + 34)
    size = 42
    w = ctx.text_w(name, size) + 44
    x0 = clamp(x - w / 2, 16, W - w - 16)
    ctx.d.rounded_rectangle(
        [x0 * ctx.ss, (y - 34) * ctx.ss, (x0 + w) * ctx.ss, (y + 34) * ctx.ss],
        radius=34 * ctx.ss, fill=(5, 7, 13, int(218 * alpha / 255)),
        outline=color + (alpha,), width=max(2, int(4 * ctx.ss)))
    ctx.text((x0 + w / 2, y), name, size, WHITE + (alpha,), spacing=2)
    return (x0, y - 34, x0 + w, y + 34)


def label_layout(marks, widths, banner_rect=None, min_y=462.0):
    """Place figure name labels: always present, never stacked.

    marks: (head_x, head_top_y, name, colour) design coords.
    Returns [(x, y, name, colour, head_x, head_top_y, visible)].
    Every cast member in frame keeps a visible label: a label that
    would cover the FINISH banner is OFFSET below/above it (with a
    leader line in the caller), never removed (RIVAL label missing
    at 9.9s).  Pairwise minimum separation holds on BOTH axes:
    labels are separated sideways by (w1+w2)/2+26 or vertically by
    84, whichever the frame allows, so overtake labels cannot
    stack over each other's heads.
    """
    placed = []                     # (x, y, w)
    order = sorted(range(len(marks)), key=lambda i: marks[i][0])
    result = [None] * len(marks)
    for idx in order:
        hx, top_y, name, col = marks[idx][:4]
        w = widths[idx]
        x = clamp(hx, w / 2 + 16, W - w / 2 - 16)
        y = max(top_y - 46, min_y)
        if banner_rect and name:
            bx0, by0, bx1, by1 = banner_rect
            if (x - w / 2 < bx1 + 8 and x + w / 2 > bx0 - 8
                    and y - 34 < by1 + 8 and y + 34 > by0 - 8):
                # Offset, never suppress: below the banner if that
                # stays above the heads' zone, else above it.
                below = by1 + 46
                y = below if below < top_y + 120 else max(min_y,
                                                          by0 - 46)
        for _ in range(40):
            clash = None
            for px, py, pw in placed:
                if abs(y - py) < 84 and abs(x - px) < (w + pw) / 2 + 26:
                    clash = (px, py, pw)
                    break
            if clash is None:
                break
            px, py, pw = clash
            need = (w + pw) / 2 + 26
            side = 1 if hx >= px else -1
            moved = clamp(px + side * need, w / 2 + 16, W - w / 2 - 16)
            if abs(moved - px) >= need - 1:
                x = moved
            else:
                # No sideways room: stagger vertically (down first,
                # it keeps labels near their heads; up if clamped).
                y = py + 84 if py + 84 < 1500 else py - 84
                y = max(y, min_y)
                x = clamp(hx, w / 2 + 16, W - w / 2 - 16)
        visible = bool(name)
        if visible:
            placed.append((x, y, w))
        alpha = int(marks[idx][4]) if len(marks[idx]) > 4 else 255
        result[idx] = (x, y, name, col, hx, top_y, visible, alpha)
    return result


def _draw_labels(ctx, marks, banner_rect=None):
    widths = [ctx.text_w(mark[2], 42) + 44 if mark[2] else 0
              for mark in marks]
    for x, y, name, col, hx, top_y, visible, alpha in label_layout(
            marks, widths, banner_rect):
        if not visible or alpha <= 0:
            continue
        if abs(x - hx) > 40 or abs(y - (top_y - 46)) > 40:
            # leader line + dot from label to its head
            ctx.line([(x, y + 34 if y < top_y else y - 34),
                      (hx, top_y - 6)], col + (int(200 * alpha / 255),), 3)
            ctx.ellipse([hx - 7, top_y - 13, hx + 7, top_y + 1],
                        fill=col + (alpha,))
        _figure_label(ctx, x, y, name, col, alpha=alpha)


def render_2_5d_frame(cast, scene, t, width=576, height=1024,
                        labels=False, zoom=1.0, progress=0.0, palette=None,
                        previous_direction=None):
    """Clean 2.5D frame: layered parallax, HUD/captions retained."""
    from PIL import Image, ImageDraw
    from tara.stick_2_5d import render_2_5d_scene
    index = int(getattr(scene, "scene_index", 0) or 0)
    count = int(getattr(scene, "scene_count", 1) or 1)
    theme = scene_theme(scene, index, count)
    fmt = caption_format(getattr(scene, "caption_format", None),
                         captions=bool(getattr(scene, "captions", False)))
    tableau = count > 1 and index == count - 1 and theme == "warm"
    warm = seg(progress, 0.15, 0.9) if theme == "warm" else 0.0
    img, marks, info = render_2_5d_scene(
        cast, scene, t, width, height, progress=progress, zoom=zoom,
        warm=warm, tableau=tableau)
    ctx = _Ctx.__new__(_Ctx)
    ctx.ss = width / W
    ctx.cw, ctx.ch = width, height
    ctx.img = img.convert("RGB")
    ctx.d = ImageDraw.Draw(ctx.img, "RGBA")
    if labels or len(getattr(scene, "figures", None) or [0]) >= 2:
        banner = None
        finish_screen = info.get("finish_screen") or {}
        if finish_screen.get("visible"):
            banner = finish_screen.get("banner_rect")
        _draw_labels(ctx, marks, banner)
    _hud(ctx, cast, scene, t, progress, index, count, fmt, tableau)
    return ctx.img


def _prop(ctx, prop, x, y, h, t):
    """Simple token prop in the hero's hand (generic, story-derived)."""
    gold = GOLD + (255,)
    if prop == "umbrella":
        ctx.line([(x, y + h * 0.18), (x, y - h * 0.30)], (200, 205, 220, 255), 7)
        ctx.d.pieslice([(x - h * 0.30) * ctx.ss, (y - h * 0.52) * ctx.ss,
                        (x + h * 0.30) * ctx.ss, (y - h * 0.08) * ctx.ss],
                       start=180, end=360, fill=(198, 52, 48, 255))
    elif prop in ("lamp", "lantern"):
        _glow(ctx, x, y, h * 0.30, (244, 183, 64), 0.35)
        ctx.ellipse([x - h * 0.05, y - h * 0.07, x + h * 0.05, y + h * 0.07],
                    fill=gold)
    elif prop == "ball":
        ctx.ellipse([x - h * 0.09, y - h * 0.09, x + h * 0.09, y + h * 0.09],
                    fill=(198, 52, 48, 255))
    elif prop == "book":
        ctx.rect([x - h * 0.09, y - h * 0.12, x + h * 0.09, y + h * 0.02],
                 fill=(45, 196, 182, 255))
    elif prop in ("basket", "bag", "box", "pot", "watering_can"):
        ctx.poly([(x - h * 0.11, y - h * 0.04), (x + h * 0.11, y - h * 0.04),
                  (x + h * 0.08, y + h * 0.12), (x - h * 0.08, y + h * 0.12)],
                 fill=(176, 116, 62, 255))
    elif prop == "kite":
        kx, ky = x + h * 0.3, y - h * 0.55 + math.sin(t * 2) * 14
        ctx.line([(x, y), (kx, ky)], (220, 226, 240, 200), 3)
        ctx.poly([(kx, ky - h * 0.14), (kx + h * 0.10, ky),
                  (kx, ky + h * 0.18), (kx - h * 0.10, ky)], fill=gold)
    elif prop == "stick":
        ctx.line([(x, y - h * 0.05), (x + h * 0.06, y + h * 0.42)],
                 (176, 140, 90, 255), 9)


def render_poster(cast, scene, title, tagline="", width=1080, height=1920):
    """9:16 poster/thumbnail: whole cast, title with gold accent word.

    A multi-cast scene shows the rival too, in its distinct colour
    with its name label -- a poster that silently drops the rival
    mis-sells the story and hides the cast the video is about.
    """
    from PIL import Image, ImageDraw
    index = int(getattr(scene, "scene_index", 0) or 0)
    count = int(getattr(scene, "scene_count", 1) or 1)
    energy = max(0.55, scene_energy(scene, index, count))
    idxs = list(getattr(scene, "figures", None) or range(min(2, len(cast))))
    idxs = idxs[:3] or [0]
    poster_scene = scene
    saved_figures = getattr(scene, "figures", None)
    try:
        scene.figures = idxs
        from tara.stick_2_5d import render_2_5d_scene
        img, marks, _info = render_2_5d_scene(
            cast, poster_scene, 1.2, width, height, progress=0.85,
            warm=0.45, poster=True)
    finally:
        scene.figures = saved_figures
    ctx = _Ctx.__new__(_Ctx)
    ctx.ss = width / W
    ctx.cw, ctx.ch = width, height
    ctx.img = img.convert("RGB")
    ctx.d = ImageDraw.Draw(ctx.img, "RGBA")
    if len(idxs) >= 2:
        banner = ((_info.get("finish_screen") or {}).get("banner_rect")
                  if isinstance(_info, dict) else None)
        _draw_labels(ctx, marks, banner)
    title = str(title or "Tiny Stories. Big Motivation.").strip()
    accent = accent_word(title)
    words = title.upper().split()
    # Shrink the title until it fits above the cast in <=4 lines.
    size = 104
    while size > 60:
        lines, line = [], ""
        for w in words:
            if line and ctx.text_w(line + " " + w, size) > 950:
                lines.append(line)
                line = w
            else:
                line = (line + " " + w).strip()
        if line:
            lines.append(line)
        if len(lines) <= 3:
            break
        size -= 10
    y = 195
    for line in lines[:3]:
        line_words = line.split()
        widths = [ctx.text_w(w + " ", size) for w in line_words]
        x = 540 - (sum(widths) - ctx.text_w(" ", size)) / 2
        for w, ww in zip(line_words, widths):
            col = GOLD_TXT if w.strip(".,!?").lower() == accent else WHITE
            ctx.text((x, y), w, size, col + (255,), anchor="lm")
            x += ww
        y += int(size * 1.16)
    if tagline:
        ctx.text((540, 1785), str(tagline).upper(), 44,
                 (226, 234, 248, 255), spacing=8)
    return ctx.img


# ------------------------------------------------------------------ score
def score_plan(segments, prev_energy=None):
    """Activeness arc -> per-segment music direction (testable, pure).

    segments: [{duration, energy, theme}].  A sharp energy drop is a
    falter (stutter + dissonant dip + half-time drag); a sharp rise is
    a comeback (riser + full-tempo return); low energy is heartbeat;
    a warm final segment resolves on piano/pad.
    """
    plan = []
    prev = prev_energy
    for i, segm in enumerate(segments):
        energy = clamp(float(segm.get("energy", 0.5)))
        theme = segm.get("theme", "drive")
        if theme == "warm" and i == len(segments) - 1:
            kind = "warm_tableau"
        elif prev is not None and energy < prev - 0.3:
            kind = "falter"
        elif prev is not None and energy > prev + 0.3 and energy > 0.65:
            kind = "comeback"
        elif energy < 0.28:
            kind = "heartbeat"
        elif energy < 0.55:
            kind = "tentative"
        else:
            kind = "driving"
        plan.append({"duration": max(0.3, float(segm.get("duration", 3.0))),
                     "energy": energy, "theme": theme, "kind": kind,
                     "bpm": bpm_for_energy(energy)})
        prev = energy
    return plan


def render_score(path, segments, sample_rate=48000, prev_energy=None):
    """Procedural score matched to scene activeness/theme. No samples."""
    import wave
    import numpy as np
    plan = score_plan(segments, prev_energy=prev_energy)
    total = sum(p["duration"] for p in plan)
    sr = sample_rate
    out = np.zeros((int(total * sr) + sr // 2, 2))
    rng = np.random.default_rng(20270101)

    def add(y, at, pan=0.0):
        i = int(at * sr)
        j = min(len(out), i + len(y))
        if j <= i or i < 0:
            return
        segm = y[:j - i]
        out[i:j, 0] += segm * math.sqrt(max(0.0, (1 - pan) / 2)) * math.sqrt(2)
        out[i:j, 1] += segm * math.sqrt(max(0.0, (1 + pan) / 2)) * math.sqrt(2)

    def tone(freq, dur, vol=0.2, kind="piano"):
        n = max(1, int(dur * sr))
        t = np.arange(n) / sr
        if kind == "pad":
            y = np.sin(2 * np.pi * freq * t) \
                + 0.35 * np.sin(2 * np.pi * freq * 1.004 * t) \
                + 0.18 * np.sin(4 * np.pi * freq * t)
            env = np.minimum(1, t / 0.45) \
                * np.minimum(1, np.maximum(0, dur - t) / 0.45)
        elif kind == "bass":
            y = np.sin(2 * np.pi * freq * t) \
                + 0.32 * np.sin(4 * np.pi * freq * t)
            env = np.minimum(1, t / 0.012) * np.exp(-t * 2.6)
        else:
            y = np.sin(2 * np.pi * freq * t) \
                + 0.42 * np.sin(4 * np.pi * freq * t) \
                + 0.16 * np.sin(6 * np.pi * freq * t)
            env = np.minimum(1, t / 0.01) * np.exp(-t * 2.4)
        return y * env * vol

    def kick(vol=0.5):
        n = int(0.22 * sr)
        t = np.arange(n) / sr
        f = 145 * np.exp(-t * 26) + 48
        return np.sin(np.cumsum(2 * np.pi * f / sr)) * np.exp(-t * 13) * vol

    def noise_hit(dur, vol, decay):
        n = int(dur * sr)
        t = np.arange(n) / sr
        noise = np.convolve(rng.standard_normal(n), np.ones(5) / 5,
                            mode="same")
        return noise * np.exp(-t * decay) * vol

    def heartbeat(vol=0.42):
        y = np.zeros(int(0.42 * sr))
        for off, v in ((0, 1.0), (0.17, 0.62)):
            n = int(0.16 * sr)
            t = np.arange(n) / sr
            f = 68 * np.exp(-t * 18) + 42
            i = int(off * sr)
            y[i:i + n] += np.sin(np.cumsum(2 * np.pi * f / sr)) \
                * np.exp(-t * 16) * v
        return y * vol

    # Dm Bb F C -- race/warm progression; frustrated variant swaps in A.
    chords = [(73.42, [293.66, 349.23, 440.0]),
              (58.27, [293.66, 349.23, 466.16]),
              (87.31, [349.23, 440.0, 523.25]),
              (130.81, [329.63, 392.0, 523.25])]

    def driving_bar(t0, bpm, root, chord, inten, thin=False, syncopate=False):
        beat = 60.0 / bpm
        bar = beat * 4
        for cn in chord:
            add(tone(cn / 2, bar, 0.045 * (0.4 + 0.6 * inten), "pad"),
                t0, pan=-0.15)
        for b in range(4):
            bt = t0 + b * beat
            add(kick(0.46 * inten), bt)
            if b in (1, 3):
                add(noise_hit(0.16, 0.30 * inten, 24), bt, pan=0.08)
            steps = 4 if inten > 0.75 and not thin else 2
            for s in range(steps):
                add(noise_hit(0.045, 0.055 * inten
                              * (1.0 if s % 2 == 0 else 0.65), 95),
                    bt + s * beat / steps, pan=0.25 if s % 2 else -0.25)
        for s8 in range(8):
            if thin and s8 % 2 == 1:
                continue
            bt = t0 + s8 * beat / 2 \
                + (beat * 0.18 if syncopate and s8 % 2 == 1 else 0)
            add(tone(root, beat * 0.44, 0.20 * inten, "bass"), bt)
        pat = [0, 1, 2, 1, 2, 1, 0, 1, 0, 1, 2, 1, 2, 1, 2, 1]
        for s16, ci in enumerate(pat):
            if thin and s16 % 2 == 1:
                continue
            bt = t0 + s16 * beat / 4 \
                + (beat * 0.12 if syncopate and s16 % 4 == 2 else 0)
            add(tone(chord[ci] * (2 if s16 in (6, 14) else 1), beat * 1.3,
                     0.075 * (0.35 + 0.65 * inten)),
                bt, pan=-0.3 if s16 % 2 == 0 else 0.3)

    cursor = 0.0
    for i, p in enumerate(plan):
        dur, kind, energy = p["duration"], p["kind"], p["energy"]
        end = cursor + dur
        if kind == "heartbeat":
            root, chord = chords[i % 4]
            for cn in chord:
                add(tone(cn / 2, dur, 0.04, "pad"), cursor, pan=-0.1)
            t = cursor + 0.06
            while t < end - 0.4:
                add(heartbeat(0.40), t)
                add(tone(chord[2] * 2, 0.7, 0.05), t + 0.1, pan=0.2)
                t += 1.05
        elif kind == "falter":
            for j, off in enumerate((0.0, 0.23, 0.40)):
                if cursor + off < end:
                    add(kick(0.40 - 0.09 * j), cursor + off)
            for j, freq in enumerate((440.0, 415.3, 392.0, 370.0)):
                add(tone(freq, 0.55, 0.085), cursor + 0.05 + j * 0.19,
                    pan=0.25 - 0.15 * j)
            add(tone(155.56, min(1.4, dur), 0.10, "pad"), cursor + 0.8,
                pan=-0.15)
            add(tone(146.83, min(1.4, dur), 0.09, "pad"), cursor + 0.8,
                pan=0.15)
            t = cursor + 0.95
            while t < end - 0.2:      # half-time drag while activeness falls
                add(kick(0.32), t)
                t += 0.77
        elif kind == "warm_tableau":
            t = cursor
            bar_i = 0
            while t < end - 0.3:
                root, chord = chords[bar_i % 4]
                bar = min(2.4, end - t)
                for cn in chord:
                    add(tone(cn / 2, bar, 0.05, "pad"), t, pan=-0.12)
                for j, cn in enumerate(chord):
                    add(tone(cn * 2, 1.1, 0.055), t + j * 0.42,
                        pan=-0.2 + 0.2 * j)
                add(tone(root * 2, bar, 0.06, "bass"), t)
                t += bar
                bar_i += 1
        else:
            bpm = 156.0 if kind in ("driving", "comeback") and energy > 0.85 \
                else float(p["bpm"])
            if kind == "comeback":
                # riser + snare roll into the full-tempo return
                riser_t = max(cursor, end - min(dur, 1.6))
                for j in range(14):
                    add(noise_hit(0.09, 0.05 + 0.012 * j, 40),
                        riser_t + j * 0.07)
                for j, freq in enumerate((293.66, 349.23, 440.0, 587.33)):
                    add(tone(freq * 2, 0.5, 0.06), riser_t + j * 0.18,
                        pan=0.12)
            bar = 60.0 / bpm * 4
            t, bar_i = cursor, 0
            inten = 0.92 if kind in ("driving", "comeback") else 0.55
            while t < end - 0.1:
                root, chord = chords[bar_i % 4]
                driving_bar(t, bpm, root, chord, inten=inten,
                            thin=(kind == "tentative"),
                            syncopate=(p["theme"] == "tense"
                                       and kind == "tentative"))
                t += bar
                bar_i += 1
        cursor = end
    out = out[:int(total * sr)]
    peak = float(np.max(np.abs(out))) if out.size else 0.0
    if peak > 0.92:
        out *= 0.92 / peak
    # gentle fade in/out so segment joins never click
    fade = min(int(0.03 * sr), len(out) // 2)
    if fade > 0:
        ramp = np.linspace(0, 1, fade)[:, None]
        out[:fade] *= ramp
        out[-fade:] *= ramp[::-1]
    pcm = (np.clip(out, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sr)
        wav.writeframes(pcm.tobytes())
    return {"path": str(path), "duration": total, "plan": plan,
            "peak": round(peak, 3)}


def mix_score(narration_wav, score_wav, out_wav, score_gain=0.32):
    """Duck the score under narration (or pass score alone if no voice).

    Both inputs are 48kHz stereo 16-bit WAV (the stick pipeline's
    narration slice format).  Returns the output path.
    """
    import wave
    import numpy as np

    def read(path):
        with wave.open(str(path), "rb") as wav:
            frames = wav.readframes(wav.getnframes())
            channels, rate = wav.getnchannels(), wav.getframerate()
        data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768
        if channels == 1:
            data = np.repeat(data[:, None], 2, axis=1)
        else:
            data = data.reshape(-1, channels)[:, :2]
        return data, rate

    score, rate = read(score_wav)
    if narration_wav:
        voice, _ = read(narration_wav)
        n = max(len(voice), len(score))
        mixed = np.zeros((n, 2), dtype=np.float32)
        mixed[:len(voice)] += voice
        # sidechain-style duck: score dips where voice is present
        env = np.zeros(n, dtype=np.float32)
        env[:len(voice)] = np.max(np.abs(voice), axis=1)
        window = max(1, rate // 20)
        kernel = np.ones(window, dtype=np.float32) / window
        env = np.convolve(env, kernel, mode="same")
        duck = 1.0 - 0.65 * np.clip(env * 3.0, 0, 1)
        mixed[:len(score)] += score * (score_gain * duck[:len(score)])[:, None]
    else:
        mixed = score * 0.9
    peak = float(np.max(np.abs(mixed))) if mixed.size else 0.0
    if peak > 0.95:
        mixed *= 0.95 / peak
    pcm = (np.clip(mixed, -1, 1) * 32767).astype("<i2")
    with wave.open(str(out_wav), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm.tobytes())
    return str(out_wav)
