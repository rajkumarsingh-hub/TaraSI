"""Deterministic stick-figure animation: no LTX, no gallery character.

Tara draws a proportionate story world with Pillow vector shapes and
encodes with FFmpeg.  Everything is sized from one world unit -- the
character's height -- so doors, houses, trees and props stay in believable
proportion (see ``WORLD`` / ``proportion_report``).  Scenery is layered
(sky, hills, mid-ground buildings/trees, foreground path/grass) with
parallax camera movement, figures use a jointed skeleton with a real
walk cycle and eased pose transitions, and frames are supersampled for
anti-aliasing.  Driven only by the brief/story plan and screen settings
(cast mode single/multiple, labels on/off, zoom).  Narration timing is
measured outside (TTS) and passed in as per-scene durations/audio;
scene length derives from narration, lines never overlap.
"""
from __future__ import annotations

import math
import random
import re
import subprocess
from dataclasses import dataclass, field

STICK_STYLE = "stick_figure"
CAST_MODES = {"single", "multiple"}
PALETTE_MODES = {"colour", "black_white", "sepia", "pastel", "night"}
ACTIONS = {"stand", "walk", "run", "sit", "point", "wave", "carry",
           "hold", "jump", "think", "talk", "sleep", "water"}
EXPRESSIONS = {"happy", "sad", "surprised", "neutral", "angry"}
# Outfit colours (the figure's clothes), skin tones and hair per cast slot.
PALETTE = [(196, 48, 49), (35, 92, 168), (24, 138, 84), (232, 126, 26),
           (128, 62, 176), (0, 140, 150), (198, 62, 128), (84, 96, 110)]
SKIN = [(255, 219, 185), (242, 194, 152), (214, 160, 116), (255, 228, 200),
        (232, 178, 132), (198, 142, 102), (255, 219, 185), (242, 194, 152)]
HAIR = [(43, 32, 28), (24, 20, 18), (74, 48, 30), (30, 26, 24),
        (96, 64, 38), (43, 32, 28), (120, 82, 48), (24, 20, 18)]
ACCESSORIES = ["cap", "bow", "scarf", "glasses", "hat", "band", "flower", "tie"]
LEAD_SECONDS = 0.3
BREATH_SECONDS = 0.6
MIN_SCENE_SECONDS = 2.5
SUPERSAMPLE = 2

# World scale: every object sized in character heights (H = 1.0).
# A door is a little taller than a person, a house wall about one and a
# half people, its roof peak over two, a mature tree two and a half.
from tara.story_world import OBJECT_SIZES as WORLD  # shared proportion contract


def proportion_report(character_px=210.0):
    """Pixel sizes of world objects for a character of ``character_px``."""
    return {name: round(ratio * character_px, 1)
            for name, ratio in WORLD.items()}


STICK_STAGES = [
    ("planning", "Plan Story"), ("narration_script", "Narration Script"),
    ("voice", "Prepare Voice"), ("timing", "Measure Narration"),
    ("animations", "Render Stick Animation"),
    ("video_review", "Approve Scenes"), ("assembly", "Join Scenes"),
    ("sound", "Mix Audio"), ("quality", "Verify Video/Audio"),
    ("export", "Save to Library"), ("complete", "Video Ready"),
]


def is_stick_figure(manifest_or_style) -> bool:
    style = (manifest_or_style.get("visual_style")
             if isinstance(manifest_or_style, dict) else manifest_or_style)
    return style == STICK_STYLE


def render_mode(value) -> str:
    """Canonical stick render mode: growth, depth3d, depth, or doodle."""
    value = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    if value in {"growth", "drawn_to_growth", "drawn_growth", "shorts",
                 "glow", "cinematic_glow"}:
        return "growth"
    if value in {"depth3d", "threejs", "three_js", "real_3d"}:
        return "depth3d"
    return "depth" if value in {
        "depth", "cinematic", "3d", "cinematic_depth"} else "doodle"


def render_mode_label(value) -> str:
    mode = render_mode(value)
    return ("Drawn to Growth glow stick (9:16 Shorts)" if mode == "growth"
            else "Real 3D stick set (three.js)" if mode == "depth3d"
            else "3D cinematic depth stick" if mode == "depth"
            else "Tile-doodle stick")


def cast_mode(value) -> str:
    return value if value in CAST_MODES else "single"


def palette_mode(value) -> str:
    value = str(value or "colour").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {"color": "colour", "bw": "black_white", "b_w": "black_white",
               "monochrome": "black_white", "grayscale": "black_white",
               "greyscale": "black_white"}
    value = aliases.get(value, value)
    return value if value in PALETTE_MODES else "colour"


def detect_palette(brief, setting=None) -> str:
    """Palette from explicit setting, else words in the prompt/brief."""
    if setting:
        return palette_mode(setting)
    low = str(brief or "").lower()
    if re.search(r"\b(black\s*(?:and|&)\s*white|monochrome|grayscale|greyscale|b&w)\b", low):
        return "black_white"
    if re.search(r"\bsepia\b", low):
        return "sepia"
    if re.search(r"\bpastel\b", low):
        return "pastel"
    if re.search(r"\b(night palette|moonlit palette|dark blue palette)\b", low):
        return "night"
    return "black_white"  # tile doodle is black & white by default


@dataclass
class Figure:
    name: str
    color: tuple = PALETTE[0]
    accessory: str = ""
    scale: float = 1.0
    skin: tuple = SKIN[0]      # retained for saved-cast compatibility; not drawn
    hair: tuple = HAIR[0]      # retained for saved-cast compatibility; not drawn
    skirt: bool = False        # only when the character definition asks for it


@dataclass
class Scene:
    narration: str = ""
    action: str = "stand"
    expression: str = "neutral"
    place: str = "village"
    prop: str = ""
    weather: str = ""
    time_of_day: str = ""          # "", "morning", "sunset", "night"
    figures: list = field(default_factory=list)  # indices into cast
    duration: float = 0.0          # measured narration seconds
    arc_role: str = "hook"
    direction: int = 1             # movement/facing: +1 right, -1 left
    palette: str = "black_white"
    render_style: str = "doodle"  # doodle=tile 2D; depth=cinematic parallax world
    camera: str = "dolly"  # dolly|pan|zoom_in|zoom_out|static
    captions: bool = False
    backwards: bool = False        # only when the brief explicitly asks
    time_offset: float = 0.0       # per-scene pose/gait phase (variety)
    pose_variant: int = 0          # gesture/framing variant per scene
    set_variant: int = 0           # set-dressing variant per scene
    caption_format: str = "narration"  # narration|captions_only|music_only
    hud: bool = True               # counters/labels overlay (growth mode)
    music: bool = True             # activeness-matched score (growth mode)
    energy: float = None           # explicit activeness override 0..1
    scene_index: int = 0
    scene_count: int = 1
    counter_start: float = 0.0     # cumulative HUD counter offset
    title: str = ""                # poster/thumbnail title
    outcome: str = ""              # hero_wins|hero_loses|"" story payoff
    action_sequence: list = field(default_factory=list)  # brief beats
    prev_action: str = ""          # previous beat (sit/stand transition)
    show_bench: bool = False       # bench set visible this scene
    bench_offset: float = 0.0      # bench rel. figure (ahead/behind)
    mobility: dict = field(default_factory=dict)  # object mobility map
    caption_progress_base: float = None   # cue-spanning caption reveal
    caption_progress_span: float = None


_FEMALE_CUES = ("she", "her", "girl", "woman", "female", "lady",
                "mother", "sister", "daughter")
_MALE_CUES = ("he", "him", "his", "boy", "man", "male", "father",
              "brother", "son")


def figure_gender(text):
    """'female'/'male'/None from explicit brief cues only."""
    import re as _re
    words = set(_re.findall(r"[a-z]+", str(text or "").casefold()))
    female = bool(words & set(_FEMALE_CUES))
    male = bool(words & set(_MALE_CUES))
    if female == male:
        return None
    return "female" if female else "male"


# Planner cast entries that are not people: language/format/setting
# words leaked into the cast ("English" became the hero's name label
# in the growth smoke) and generic numbered placeholders.  They must
# never reach a name label or HUD counter.
_NON_NAME_WORDS = {
    "english", "hindi", "hinglish", "urdu", "spanish", "french",
    "german", "language", "captions", "caption", "narration",
    "narrator", "music", "voice", "stick", "figure", "figures",
    "character", "characters", "person", "people", "someone",
    "anyone", "everyone", "unknown", "unnamed", "shorts", "video",
    "story", "moral", "motivation", "growth", "drawn", "the",
}
_GENERIC_NAME_RE = re.compile(
    r"^(?:the\s+)?(?:stick\s+figures?|friend|rival|companion|hero|"
    r"character|person)\s*\d*$", re.I)


def clean_cast_names(names):
    """Real cast names only, de-duplicated, order preserved."""
    cleaned, seen = [], set()
    for raw in names or []:
        name = re.sub(r"\s+", " ", str(raw or "")).strip(" .,-")
        name = re.sub(r"^(?:the|a|an)\s+", "", name, flags=re.I)
        if not name or _GENERIC_NAME_RE.match(name):
            continue
        words = [w.casefold() for w in re.findall(r"[^\W\d_]+", name)]
        if not words or all(w in _NON_NAME_WORDS for w in words):
            continue
        if name.casefold() in seen:
            continue
        seen.add(name.casefold())
        cleaned.append(name[:24])
    return cleaned


def _default_cast_name(index, brief):
    """Role label for an unnamed cast member, from the brief's cues.

    A race/competition second figure is the Rival, a friendly story's
    is the Friend; numbered placeholders ("Friend 1") never label a
    figure.  The lead is the Hero.
    """
    if index == 0:
        return "Hero"
    low = str(brief or "").casefold()
    if re.search(r"\b(race|racing|compete|competition|versus|vs\.?|"
                 r"rival|faster|fast start|win|wins|winning|beat|"
                 r"ahead|behind|chase|overtake|finish line)\b", low):
        role = "Rival"
    elif re.search(r"\b(friend|friends|together|help|helps|helped|"
                   r"share|shared|kind)\b", low):
        role = "Friend"
    else:
        role = "Companion"
    return role if index == 1 else f"{role} {index}"


def build_cast(mode, names=None, count=None, brief=""):
    """Cast from settings/brief names. Single forces exactly one figure.

    A female lead (explicit she/her/girl cues in the brief) keeps one
    consistent bow + skirt outline in every scene; no gallery character
    is ever mapped into stick figure.  Non-name planner entries
    (languages, formats, generic placeholders) are dropped and the
    slot gets a role label instead.
    """
    mode = cast_mode(mode)
    names = clean_cast_names(names)
    if mode == "single":
        names = names[:1] or ["Hero"]
    else:
        wanted = count or max(2, len(names))
        names = (names + [_default_cast_name(i, brief)
                           for i in range(len(names), wanted)])[:wanted]
    female_lead = figure_gender(brief) == "female"
    return [Figure(name=n, color=PALETTE[i % len(PALETTE)],
                   accessory=("bow" if i == 0 and female_lead else
                              ACCESSORIES[i % len(ACCESSORIES)] if i else ""),
                   skirt=bool(i == 0 and female_lead),
                   scale=1.0 if i == 0 else 0.94,
                   skin=SKIN[i % len(SKIN)], hair=HAIR[i % len(HAIR)])
            for i, n in enumerate(names)]


_ACTION_WORDS = [
    ("water", r"\b(water|waters|watering|watered)\b"),
    ("sit", r"\b(sit|sits|sitting|sat|seated|rest|rested|waited)\b"),
    ("stand", r"\b(stand|stands|standing|stood|gets up|got up|rises|rose)\b"),
    ("sleep", r"\b(sleep|sleeps|sleeping|slept|dream)\b"),
    ("run", r"\b(run|runs|running|ran|chase|hurried|rushed|sprint|sprints|sprinting)\b"),
    ("walk", r"\b(walk|walks|walking|walked|goes|went|travel|returned|reached|climb|climbs|climbing)\b"),
    ("point", r"\b(point|points|pointing|shows|look|saw|noticed)\b"),
    ("wave", r"\b(wave|waves|waving|hello|goodbye|greet|welcomed)\b"),
    ("carry", r"\b(carry|carries|carrying|bring|brings|brought|planted)\b"),
    ("hold", r"\b(hold|holds|holding|umbrella|opened)\b"),
    ("jump", r"\b(jump|jumps|hop|leap|celebrated)\b"),
    ("think", r"\b(think|thinks|wonder|idea|plan|decided)\b"),
    ("talk", r"\b(say|says|talk|talks|ask|asks|tell|tells|promised)\b"),
]
_PLACE_WORDS = [
    ("bench", r"\bbench\b"),
    ("stairs", r"\b(stairs|staircase|stairway|flight of steps|steps up|up the steps)\b|\bclimb(?:s|ed|ing)?\s+(?:up\s+)?(?:the\s+)?(?:steps|stairs|staircase|ladder)\b"),
    ("track", r"\b(track|race|racing|sprint|sprinting|finish line)\b"),
    ("room", r"\b(room|bedroom|kitchen|living room)\b"),
    ("street", r"\b(street|road|pavement|sidewalk)\b"),
    ("temple", r"\b(temple|mosque|church|gurudwara|prayer)\b"),
    ("market", r"\b(market|shop|bazaar|store)\b"), ("school", r"\b(school|class|teacher)\b"),
    ("city", r"\b(city|traffic|building)\b"), ("river", r"\b(river|lake|pond|bridge)\b"),
    ("farm", r"\b(farm|field|crop|farmer|garden|planted|sapling)\b"),
    ("house", r"\b(house|home|door)\b"),
    ("village", r"\b(village|tree|park)\b"),
]
_PROP_WORDS = ["watering_can", "umbrella", "ball", "book", "bag", "basket", "lantern", "box", "kite", "pot", "stick"]
# Generic prop synonyms -> drawable prop. A named required prop (lamp,
# torch, diya...) must be drawn gripped/visible, never silently absent
# because only the exact word "lantern" was recognised.
_PROP_SYNONYMS = [
    ("lamp", r"\b(lamp|lantern|diya|deepak|torch|flashlight|oil lamp)\b|लालटेन|दीपक|दीया|मशाल"),
    ("umbrella", r"\bumbrella\b|छाता"),
    ("basket", r"\bbasket\b|टोकरी"),
    ("bag", r"\b(bag|sack|satchel)\b|झोला|बैग"),
    ("book", r"\b(book|notebook)\b|किताब"),
    ("ball", r"\bball\b|गेंद"),
    ("kite", r"\bkite\b|पतंग"),
    ("pot", r"\b(pot|sapling|plant)\b|गमला|पौधा"),
    ("box", r"\b(box|parcel|package)\b|डिब्बा|पार्सल"),
    ("watering_can", r"watering can|हजारा"),
    ("stick", r"\bstick(?![\s-]+figure)\b|\b(staff|cane)\b|लाठी"),
]
_PROP_RELEASE_RE = re.compile(
    r"\b(put|puts|putting|set|sets|placed?|left|leaves|dropped?|"
    r"handed|gave|given)\b[^.]{0,40}\b(down|aside|away|back)\b|"
    r"\bwithout (the|his|her|a)\b|रख दिया|छोड़ दिया", re.I)


def detect_prop(text):
    low = str(text or "").lower()
    for prop, pattern in _PROP_SYNONYMS:
        if re.search(pattern, low):
            return prop
    return ""


def plan_scenes(brief, mode="single", names=None, count=None, palette=None):
    """Generic scene plan: one scene per sentence/beat of the brief."""
    cast = build_cast(mode, names, count, brief=brief)
    chosen_palette = detect_palette(brief, palette)
    beats = [b.strip() for b in re.split(r"(?<=[.!?])\s+|\n+", str(brief or "")) if b.strip()]
    if not beats:
        raise ValueError("A stick-figure story needs a brief with at least one scene.")
    from tara.story_world import arc_roles
    roles = arc_roles(len(beats[:12]))
    scenes = []
    continuity = {"prop": "", "place": "", "time_of_day": "", "weather": ""}
    for beat_index, (beat, role) in enumerate(zip(beats[:12], roles)):
        low = beat.lower()
        # Earliest action verb in the beat wins (sequence order),
        # never a priority scan where "walk/path" outranks a later
        # "sits on the bench" in the same shot text.
        _found = [(m.start(), order, a)
                  for order, (a, pat) in enumerate(_ACTION_WORDS)
                  for m in [re.search(pat, low)] if m]
        action = min(_found)[2] if _found else "stand"
        from tara.stick_growth import literal_stairs as _literal_stairs
        if _literal_stairs(beat) and action == "stand":
            action = "walk"   # literal climb is locomotion, not standing
        place = next((p for p, pat in _PLACE_WORDS if re.search(pat, low)), "village")
        prop = detect_prop(low) or ("watering_can" if action == "water" else "")
        if prop in ("umbrella", "lamp", "lantern") and action in ("stand", "walk"):
            action = "hold"
        if prop in ("basket", "bag", "box", "pot") and action in ("stand", "walk"):
            action = "carry"
        expr = ("happy" if re.search(r"\b(happy|smile|joy|laugh|sun|bright|home)\b", low)
                else "sad" if re.search(r"\b(sad|cry|lost|rain|dark|worried|storm)\b", low)
                else "surprised" if re.search(r"\b(suddenly|wow|surprise|magic)\b", low)
                else "neutral")
        weather = "rain" if re.search(r"\b(rain|storm|shower)\b", low) else \
            "sun" if re.search(r"\b(sun|sunny|morning|bright)\b", low) else ""
        tod = "sunset" if re.search(r"\b(sunset|evening|dusk)\b", low) else \
            "night" if re.search(r"\b(night|moon|stars)\b", low) else \
            "morning" if "morning" in low else ""
        figures = [0] if cast_mode(mode) == "single" else list(range(len(cast)))
        backwards = bool(re.search(
            r"\b(walk(?:s|ing)? backwards|moonwalk|backwards walk)\b", low))
        direction = -1 if re.search(
            r"\b(return|returned|returning|back home|went back|came back|homeward)\b",
            low) else 1
        # Continuity: a required prop, place and story time persist
        # across beats until the story changes/releases them, so a
        # lamp lit at night does not vanish (or daylight return) in
        # the next scene merely because that beat does not repeat it.
        if not prop and continuity["prop"] and not _PROP_RELEASE_RE.search(low):
            prop = continuity["prop"]
            if prop in ("umbrella", "lamp", "lantern") and action in ("stand", "walk"):
                action = "hold"
        if place == "village" and continuity["place"]:
            place = continuity["place"]
        tod = tod or continuity["time_of_day"]
        weather = weather or continuity["weather"]
        continuity = {"prop": prop, "place": place,
                      "time_of_day": tod, "weather": weather}
        # Pose variety: repeated beats start at a different gait/
        # gesture phase instead of the identical pose every scene, and
        # neutral repeated expressions rotate so faces change too.
        if scenes and action == scenes[-1].action and action == "stand":
            action = ("point", "wave", "think", "talk")[beat_index % 4]
        if scenes and expr == "neutral" and scenes[-1].expression == "neutral":
            expr = ("happy", "surprised", "neutral", "happy")[beat_index % 4]
        scene = Scene(narration=beat, action=action, expression=expr,
                      place=place, prop=prop, weather=weather,
                      time_of_day=tod, figures=figures, arc_role=role,
                      direction=direction, palette=chosen_palette,
                      backwards=backwards,
                      time_offset=beat_index * 0.37,
                      pose_variant=beat_index % 4,
                      set_variant=(beat_index // 2) % 4)
        # Explicit brief action sequence (bench sit/stand/walk...)
        # drives the plan deterministically when it names a
        # physical place or a posture action; ordinary stories keep
        # the sentence-derived plan above.
        from tara.stick_growth import (apply_brief_semantics,
                                       parse_brief_semantics)
        sem_beats = parse_brief_semantics(brief)
        if len(sem_beats) >= 2 and any(
                b["place"] == "bench" or b["action"] in
                ("sit", "stand", "sleep") for b in sem_beats):
            apply_brief_semantics(scene, sem_beats, beat_index,
                                  len(beats[:12]))
        scenes.append(scene)
    return cast, scenes


def demo_story():
    """A complete person story: beginning, problem, effort, resolution.

    Used as the quality reference/demo; narration durations are estimates
    for synthetic rendering (production measures real TTS).
    """
    cast = build_cast("single", ["Asha"])
    lines = [
        ("One bright morning, Asha left her little house in the village, "
         "carrying a basket of mangoes for the market.", "carry", "happy",
         "village", "basket", "sun", "morning"),
        ("Halfway along the path, dark clouds gathered and the rain began "
         "to fall. Asha opened her red umbrella and hurried on.",
         "hold", "sad", "village", "umbrella", "rain", ""),
        ("Under the big tree she waited, watching the puddles grow, and "
         "wondered if the mangoes would ever reach the market.",
         "sit", "sad", "village", "umbrella", "rain", ""),
        ("Then the rain softened, the sun returned, and Asha walked on "
         "with hope in her heart.", "carry", "happy", "farm", "basket", "sun", ""),
        ("At the market she shared her mangoes, planted a mango sapling "
         "by the path, and promised to care for it every day.",
         "carry", "happy", "market", "pot", "sun", ""),
        ("That evening Asha returned home under a golden sky, knowing "
         "that patience and kindness always find their way.",
         "wave", "happy", "house", "", "sun", "sunset"),
    ]
    from tara.story_world import arc_roles
    scenes = []
    for (narration, action, expr, place, prop, weather, tod), role in \
            zip(lines, arc_roles(len(lines))):
        scenes.append(Scene(narration=narration, action=action, expression=expr,
                            place=place, prop=prop, weather=weather, time_of_day=tod,
                            figures=[0],
                            duration=max(3.0, len(narration.split()) / 3.1), arc_role=role,
                            direction=-1 if "returned home" in narration else 1,
                            pose_variant=len(scenes) % 4,
                            set_variant=(len(scenes) // 2) % 4,
                            time_offset=len(scenes) * 0.37))
    return cast, scenes


def scene_seconds(scene):
    exact = getattr(scene, "exact_seconds", None)
    if exact:
        return float(exact)
    return max(MIN_SCENE_SECONDS,
               LEAD_SECONDS + float(scene.duration or 0) + BREATH_SECONDS)


# --- skeleton -----------------------------------------------------------
def _smoothstep(x):
    x = max(0.0, min(1.0, x))
    return x * x * (3 - 2 * x)


def _two_bone(origin, target, len1, len2, bend=1.0):
    """Joint position for a two-segment limb reaching ``target``."""
    dx, dy = target[0] - origin[0], target[1] - origin[1]
    dist = max(1e-6, min(math.hypot(dx, dy), (len1 + len2) * 0.999))
    ux, uy = dx / math.hypot(dx, dy), dy / math.hypot(dx, dy)
    a = (len1 * len1 - len2 * len2 + dist * dist) / (2 * dist)
    h = math.sqrt(max(0.0, len1 * len1 - a * a))
    return (origin[0] + ux * a - uy * h * bend,
            origin[1] + uy * a + ux * h * bend)


def _gait_foot(cycle, stride, lift_height):
    """One foot in a biped gait cycle.

    ``cycle`` 0..1.  Stance (60%): foot planted, travelling backwards
    relative to the hips at ground level.  Swing (40%): foot leaves the
    ground, knee bends, foot travels forwards and lands heel-first.
    Returns (relative_x, lift, toe_angle_degrees).
    """
    stance = 0.60
    if cycle < stance:
        k = cycle / stance
        return stride * (0.5 - k), 0.0, -6.0 + 10.0 * k
    k = (cycle - stance) / (1.0 - stance)
    x = stride * (-0.5 + _smoothstep(k))
    lift = math.sin(math.pi * k) * lift_height
    toe = 24.0 * math.sin(math.pi * min(1.0, k * 1.15)) - 8.0 * k
    return x, lift, toe


def _pose(action, t, x, ground, size, facing=1):
    """Joint targets for one action. ``size`` is character height in px.

    Canonical pose faces right; ``facing=-1`` mirrors every joint around
    ``x`` so the figure always faces its direction of travel.
    """
    H = size
    moving = action in ("walk", "run", "carry", "hold")
    speed = 2.35 if action == "run" else 1.45   # full gait cycles / second
    phase = t * math.pi * 2 * speed
    ramp = _smoothstep(t / 0.45) if moving else 1.0
    bob = jump = lean = 0.0
    if moving:
        # Two small vertical oscillations per gait cycle; torso upright.
        bob = (0.5 - 0.5 * math.cos(phase * 2)) * H * 0.014 * ramp
        lean = H * (0.035 if action == "run" else 0.008) * ramp
    elif action == "jump":
        cyc = (t * 0.7) % 1.0
        jump = (math.sin(math.pi * min(1.0, max(0.0,(cyc-0.18)/0.64))) * H * 0.22) if 0.18 < cyc < 0.82 else -H*0.035*math.sin(math.pi*min(1.0,cyc/0.18))  # anticipation crouch
    elif action == "stand":
        bob = math.sin(t * 1.6) * H * 0.004     # breathing
    hip_y = ground - H * (0.38 if action == "sit" else 0.50) - bob - jump
    shoulder_y = hip_y - H * 0.30
    head_r = H * 0.105
    head = (x + lean, shoulder_y - head_r - H * 0.035)
    hip = (x, hip_y)
    shoulder = (x + lean * 0.8, shoulder_y)
    toe_angles = [0.0, 0.0]
    if action == "sit":
        feet = [(x + H * 0.04, ground), (x + H * 0.25, ground)]
    elif moving:
        stride = H * (0.46 if action == "run" else 0.30) * ramp
        lift_h = H * (0.12 if action == "run" else 0.065) * ramp
        feet = []
        for n, offset in enumerate((0.0, 0.5)):
            rel, lift, toe = _gait_foot((t * speed + offset) % 1.0, stride, lift_h)
            feet.append((x + rel, ground - lift - jump))
            toe_angles[n] = toe
    elif action == "jump":
        feet = [(x - H * 0.13, ground - jump - H * 0.03),
                (x + H * 0.15, ground - jump - H * 0.06)]
        toe_angles = [28.0, 28.0]
    else:
        feet = [(x - H * 0.115, ground), (x + H * 0.115, ground)]
    # Knees bend forwards (direction of travel), never backwards.
    knees = [_two_bone(hip, f, H * 0.265, H * 0.265, bend=-1.0) for f in feet]
    toes = []
    for foot, angle in zip(feet, toe_angles):
        a = math.radians(angle)
        toes.append((foot[0] + math.cos(a) * H * 0.085,
                     foot[1] + math.sin(a) * H * 0.085))
    swing = math.sin(phase) * H * 0.16 * ramp
    wave = math.sin(t * 7.0) * H * 0.055
    talk = math.sin(t * 6.0) * H * 0.035
    rest_y = shoulder_y + H * 0.34
    hands = {
        "stand": [(x - H * 0.20, rest_y), (x + H * 0.20, rest_y)],
        "walk": [(x - swing, rest_y), (x + swing, rest_y)],
        "run": [(x - swing * 1.2, shoulder_y + H * 0.24),
                (x + swing * 1.2, shoulder_y + H * 0.24)],
        "sit": [(x - H * 0.20, hip_y + H * 0.03), (x + H * 0.22, hip_y + H * 0.03)],
        "point": [(x - H * 0.20, rest_y), (x + H * 0.40, shoulder_y - H * 0.02)],
        "wave": [(x - H * 0.20, rest_y), (x + H * 0.30 + wave, shoulder_y - H * 0.36)],
        "carry": [(x - H * 0.13, shoulder_y + H * 0.30),
                  (x + H * 0.13, shoulder_y + H * 0.30)],
        "hold": [(x - swing, rest_y), (x + H * 0.16, shoulder_y + H * 0.17)],
        "jump": [(x - H * 0.34, shoulder_y - H * 0.26),
                 (x + H * 0.34, shoulder_y - H * 0.26)],
        "think": [(x - H * 0.20, rest_y),
                  (head[0] + head_r * 0.75, head[1] + head_r * 0.85)],
        "talk": [(x - H * 0.24, shoulder_y + H * 0.26 + talk),
                 (x + H * 0.24, shoulder_y + H * 0.26 - talk)],
        "sleep": [(x - H * 0.20, rest_y), (x + H * 0.20, rest_y)],
        "water": [(x - H * 0.16, rest_y), (x + H * 0.30, shoulder_y + H * 0.30)],
    }[action]
    # Elbows bend backwards, opposite the knees.
    elbows = [_two_bone(shoulder, h, H * 0.19, H * 0.19, bend=1.0) for h in hands]
    pose = {"head": head, "head_r": head_r, "shoulder": shoulder, "hip": hip,
            "knees": knees, "feet": feet, "toes": toes,
            "toe_angles": toe_angles, "elbows": elbows, "hands": hands,
            "facing": 1 if facing >= 0 else -1, "lean": lean}
    if facing < 0:
        def mirror(pt):
            return (2 * x - pt[0], pt[1])
        for key in ("head", "shoulder", "hip"):
            pose[key] = mirror(pose[key])
        for key in ("knees", "feet", "toes", "elbows", "hands"):
            pose[key] = [mirror(pt) for pt in pose[key]]
        pose["lean"] = -lean
    return pose


def facing_factor(progress, direction, previous_direction=None):
    """Horizontal facing scale through a turn-around transition.

    Same direction: constant.  Direction change: the figure squashes
    through a side-on pose in the first 18% of the scene and emerges
    facing the new direction -- it never walks backwards.
    """
    direction = -1 if direction < 0 else 1
    if previous_direction is None or (-1 if previous_direction < 0 else 1) == direction:
        return float(direction)
    k = min(1.0, max(0.0, progress) / 0.18)
    return direction * -math.cos(math.pi * k)


def skeleton(action, t, x, ground, size, facing=1, facing_scale=None):
    """Joint positions, eased from a standing pose into the action.

    ``facing_scale`` (-1..1) squashes horizontal offsets for turn
    transitions; its sign is the facing direction.
    """
    if action not in ACTIONS:
        action = "stand"
    scale = float(facing if facing_scale is None else facing_scale)
    sign = -1 if scale < 0 else 1
    target = _pose(action, t, x, ground, size, facing=sign)
    if not (action in ("stand", "walk", "run", "carry", "hold", "jump") or t >= 0.7):
        start = _pose("stand", t, x, ground, size, facing=sign)
        k = _smoothstep(t / 0.7)
        def blend(a, b):
            return (a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k)
        out = dict(target)
        for key in ("head", "shoulder", "hip"):
            out[key] = blend(start[key], target[key])
        for key in ("knees", "feet", "toes", "elbows", "hands"):
            out[key] = [blend(a, b) for a, b in zip(start[key], target[key])]
        target = out
    if abs(abs(scale) - 1.0) > 1e-6:
        def squash(pt):
            return (x + (pt[0] - x) * abs(scale), pt[1])
        for key in ("head", "shoulder", "hip"):
            target[key] = squash(target[key])
        for key in ("knees", "feet", "toes", "elbows", "hands"):
            target[key] = [squash(pt) for pt in target[key]]
    target["facing"] = sign
    target["facing_scale"] = scale
    return target


# --- scenery ------------------------------------------------------------
def _lerp(a, b, k):
    return tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3))


def _shade(color, k):
    return tuple(max(0, min(255, int(c * k))) for c in color)


_SKY_CACHE = {}


def _sky(width, height, weather, tod):
    key = (width, height, weather, tod)
    if key in _SKY_CACHE:
        return _SKY_CACHE[key].copy()
    from PIL import Image, ImageDraw
    if tod == "sunset":
        top, bottom = (86, 92, 168), (252, 176, 106)
    elif tod == "night":
        top, bottom = (18, 26, 64), (62, 78, 128)
    elif weather == "rain":
        top, bottom = (104, 124, 150), (176, 192, 204)
    elif tod == "morning":
        top, bottom = (120, 190, 238), (226, 244, 252)
    else:
        top, bottom = (84, 172, 238), (214, 240, 252)
    img = Image.new("RGB", (width, height), top)
    draw = ImageDraw.Draw(img)
    for y in range(height):
        draw.line([0, y, width, y], fill=_lerp(top, bottom, y / max(1, height)))
    _SKY_CACHE[key] = img
    return img.copy()


def _cloud(draw, x, y, s, tone=(255, 255, 255), alpha_tone=None):
    base = alpha_tone or tone
    for dx, dy, r in ((-0.55, 0.10, 0.34), (-0.18, -0.12, 0.46),
                      (0.28, -0.05, 0.40), (0.62, 0.12, 0.30)):
        draw.ellipse([x + (dx - r) * s, y + (dy - r * 0.62) * s,
                      x + (dx + r) * s, y + (dy + r * 0.62) * s], fill=base)
    draw.ellipse([x - 0.55 * s, y + 0.08 * s, x + 0.62 * s, y + 0.30 * s],
                 fill=_shade(base, 0.96))


def _house(draw, x, base, H, wall=(252, 238, 214), roof=(196, 84, 52),
           door=(122, 76, 44), lit=False, scale=1.0):
    """Detailed house sized from character height H (world proportions)."""
    w = WORLD["house_width"] * H * scale
    wall_h = WORLD["house_wall_height"] * H * scale
    peak = WORLD["house_peak_height"] * H * scale
    top = base - wall_h
    # soft shadow
    draw.ellipse([x - w * 0.06, base - H * 0.045 * scale,
                  x + w * 1.08, base + H * 0.055 * scale], fill=(96, 150, 84))
    # side wall shading + main wall
    draw.rectangle([x, top, x + w, base], fill=wall)
    draw.rectangle([x + w * 0.78, top, x + w, base], fill=_shade(wall, 0.90))
    draw.rectangle([x, top, x + w, base], outline=_shade(wall, 0.72),
                   width=max(2, int(H * 0.012 * scale)))
    # plinth
    draw.rectangle([x - w * 0.015, base - H * 0.09 * scale, x + w * 1.015, base],
                   fill=(176, 150, 128))
    # pitched tiled roof with overhang
    roof_pts = [(x - w * 0.09, top), (x + w * 0.5, base - peak), (x + w * 1.09, top)]
    draw.polygon(roof_pts, fill=roof)
    draw.polygon([(x + w * 0.5, base - peak), (x + w * 1.09, top), (x + w * 0.5, top)],
                 fill=_shade(roof, 0.86))
    for i in range(1, 5):  # tile rows
        k = i / 5
        y = top - (peak - wall_h) * k
        inset = w * 0.59 * k
        draw.line([x - w * 0.09 + inset, y, x + w * 1.09 - inset, y],
                  fill=_shade(roof, 0.78), width=max(2, int(H * 0.010 * scale)))
    draw.line([x - w * 0.09, top, x + w * 0.5, base - peak, x + w * 1.09, top],
              fill=_shade(roof, 0.66), width=max(3, int(H * 0.02 * scale)), joint="curve")
    # chimney
    cx = x + w * 0.74
    draw.rectangle([cx, base - peak * 0.94, cx + w * 0.11, base - peak * 0.72],
                   fill=(168, 104, 84), outline=(128, 76, 60), width=2)
    # door: 1.24H tall, arched top, panels, knob, steps
    dw, dh = WORLD["door_width"] * H * scale, WORLD["door_height"] * H * scale
    dx = x + w * 0.40
    draw.rounded_rectangle([dx, base - dh, dx + dw, base], radius=dw * 0.42,
                           fill=door, outline=_shade(door, 0.66),
                           width=max(2, int(H * 0.014 * scale)))
    draw.rounded_rectangle([dx + dw * 0.14, base - dh * 0.88, dx + dw * 0.86,
                            base - dh * 0.52], radius=dw * 0.2,
                           outline=_shade(door, 0.72), width=2)
    draw.rounded_rectangle([dx + dw * 0.14, base - dh * 0.42, dx + dw * 0.86,
                            base - dh * 0.10], radius=dw * 0.12,
                           outline=_shade(door, 0.72), width=2)
    knob = H * 0.028 * scale
    draw.ellipse([dx + dw * 0.78 - knob, base - dh * 0.48 - knob,
                  dx + dw * 0.78 + knob, base - dh * 0.48 + knob], fill=(246, 198, 84))
    for i, sw in enumerate((1.35, 1.7)):
        draw.rectangle([dx + dw / 2 - dw * sw / 2, base + i * H * 0.035 * scale,
                        dx + dw / 2 + dw * sw / 2, base + (i + 1) * H * 0.035 * scale],
                       fill=(196, 172, 148))
    # windows: frame, cross bars, curtains, warm light at dusk/night
    win_w, win_h = w * 0.20, WORLD["window_height"] * H * scale
    for wx in (x + w * 0.09, x + w * 0.73):
        wy = top + wall_h * 0.20
        glass = (255, 214, 120) if lit else (168, 218, 244)
        draw.rounded_rectangle([wx - 4, wy - 4, wx + win_w + 4, wy + win_h + 4],
                               radius=6, fill=(255, 252, 244),
                               outline=_shade(wall, 0.66), width=2)
        draw.rectangle([wx, wy, wx + win_w, wy + win_h], fill=glass)
        draw.polygon([(wx, wy), (wx + win_w * 0.34, wy), (wx, wy + win_h * 0.55)],
                     fill=(255, 255, 255))
        draw.polygon([(wx + win_w, wy), (wx + win_w * 0.66, wy),
                      (wx + win_w, wy + win_h * 0.55)], fill=(244, 150, 140))
        draw.line([wx + win_w / 2, wy, wx + win_w / 2, wy + win_h],
                  fill=(255, 252, 244), width=max(2, int(H * 0.014 * scale)))
        draw.line([wx, wy + win_h / 2, wx + win_w, wy + win_h / 2],
                  fill=(255, 252, 244), width=max(2, int(H * 0.014 * scale)))
        draw.rectangle([wx - 5, wy + win_h + 3, wx + win_w + 5, wy + win_h + 10],
                       fill=(255, 252, 244))
        for fx in (0.2, 0.5, 0.8):  # flower box
            draw.ellipse([wx + win_w * fx - 6, wy + win_h - 2,
                          wx + win_w * fx + 6, wy + win_h + 10], fill=(226, 84, 104))
    return {"x": x, "base": base, "width": w, "peak_y": base - peak,
            "door": (dx, base - dh, dw, dh)}


def _tree(draw, x, base, H, sway=0.0, fruit=True, scale=1.0, seed=7):
    """Mature tree: tapered trunk, branches, layered foliage clusters."""
    rng = random.Random(seed)
    height = WORLD["tree_height"] * H * scale
    canopy_w = WORLD["tree_canopy_width"] * H * scale
    trunk_top = base - height * 0.52
    draw.ellipse([x - canopy_w * 0.42, base - H * 0.04 * scale,
                  x + canopy_w * 0.42, base + H * 0.05 * scale], fill=(96, 150, 84))
    tw = H * 0.085 * scale
    draw.polygon([(x - tw, base), (x - tw * 0.45, trunk_top),
                  (x + tw * 0.45, trunk_top), (x + tw, base)], fill=(116, 78, 48))
    draw.line([x - tw * 0.3, base, x - tw * 0.15, trunk_top],
              fill=(92, 60, 36), width=max(2, int(H * 0.016 * scale)))
    branches = [(-0.34, 0.78), (-0.16, 0.92), (0.05, 1.0), (0.24, 0.88), (0.38, 0.72)]
    for bx, by in branches:
        draw.line([x, trunk_top + height * 0.06,
                   x + bx * canopy_w + sway, base - height * by],
                  fill=(104, 70, 42), width=max(3, int(H * 0.030 * scale)))
    greens = [(52, 138, 66), (70, 162, 78), (92, 186, 92), (44, 120, 58)]
    clusters = []
    for i in range(64):
        ang = rng.uniform(0, math.tau)
        rad = rng.uniform(0.08, 0.48)
        cx = x + math.cos(ang) * rad * canopy_w + sway * (1 - rad)
        cy = base - height * (0.80 + math.sin(ang) * rad * 0.42)
        r = canopy_w * rng.uniform(0.07, 0.13)
        clusters.append((cy, cx, r, greens[i % len(greens)]))
    for cy, cx, r, green in sorted(clusters, reverse=True):
        draw.ellipse([cx - r, cy - r * 0.82, cx + r, cy + r * 0.82], fill=green)
        draw.ellipse([cx - r * 0.55, cy - r * 0.62, cx + r * 0.25, cy - r * 0.05],
                      fill=_shade(green, 1.08))
    if fruit:
        for _ in range(14):
            fx = x + rng.uniform(-0.42, 0.42) * canopy_w + sway * 0.6
            fy = base - height * rng.uniform(0.62, 0.98)
            r = H * 0.026 * scale
            draw.ellipse([fx - r, fy - r, fx + r, fy + r], fill=(244, 150, 44),
                         outline=(196, 104, 28), width=1)
    return {"x": x, "base": base, "top_y": base - height, "canopy_width": canopy_w}


def _bush(draw, x, base, s, seed=3, flowers=True):
    rng = random.Random(seed)
    for dx, r in ((-0.32, 0.30), (0.0, 0.42), (0.34, 0.30)):
        draw.ellipse([x + (dx - r) * s, base - r * 1.5 * s,
                      x + (dx + r) * s, base], fill=(64, 152, 76))
        draw.ellipse([x + (dx - r * 0.5) * s, base - r * 1.42 * s,
                      x + (dx + r * 0.2) * s, base - r * 0.8 * s], fill=(88, 178, 94))
    if flowers:
        for _ in range(9):
            fx, fy = x + rng.uniform(-0.5, 0.5) * s, base - rng.uniform(0.12, 0.55) * s
            col = rng.choice([(240, 110, 140), (252, 206, 84), (255, 255, 255)])
            r = s * 0.045
            for a in range(5):
                px, py = fx + math.cos(a * math.tau / 5) * r, fy + math.sin(a * math.tau / 5) * r
                draw.ellipse([px - r * 0.7, py - r * 0.7, px + r * 0.7, py + r * 0.7], fill=col)
            draw.ellipse([fx - r * 0.45, fy - r * 0.45, fx + r * 0.45, fy + r * 0.45],
                         fill=(250, 190, 60))


def _foreground(draw, w, h, horizon, H, t, weather, cam):
    """Ground, winding path, grass, flowers, stones, puddles."""
    draw.rectangle([0, horizon, w, h], fill=(128, 196, 104))
    draw.rectangle([0, horizon, w, horizon + (h - horizon) * 0.22], fill=(146, 208, 116))
    # winding path in perspective
    path = [(w * 0.44 + cam, horizon), (w * 0.58 + cam, horizon),
            (w * 0.86 + cam * 1.6, h), (w * 0.10 + cam * 1.6, h)]
    draw.polygon(path, fill=(232, 206, 160))
    rng = random.Random(42)
    for i in range(64):  # path stones
        k = rng.random()
        y = horizon + (h - horizon) * k
        spread = w * (0.07 + 0.30 * k)
        x = w * 0.51 + cam * (1 + 0.6 * k) + rng.uniform(-spread, spread)
        r = H * (0.018 + 0.05 * k)
        draw.ellipse([x - r, y - r * 0.4, x + r, y + r * 0.4], fill=(206, 184, 150))
    for i in range(90):  # grass tufts + flowers
        x = (rng.random() * w + cam * 1.4) % w
        y = horizon + rng.random() ** 0.7 * (h - horizon)
        s = H * (0.03 + 0.07 * (y - horizon) / max(1, h - horizon))
        sway = math.sin(t * 1.8 + i) * s * 0.18
        for blade in (-0.35, 0.0, 0.35):
            draw.line([x, y, x + blade * s + sway, y - s], fill=(74, 164, 82),
                      width=max(2, int(s * 0.16)))
        if i % 6 == 0:
            col = rng.choice([(240, 110, 140), (252, 206, 84), (255, 255, 255), (170, 130, 240)])
            draw.ellipse([x - s * 0.22, y - s * 1.25, x + s * 0.22, y - s * 0.8], fill=col)
    if weather == "rain":
        for i in range(7):  # puddles with expanding ripples
            px = w * (0.14 + 0.12 * i) + cam * 1.4
            py = horizon + (h - horizon) * (0.35 + 0.09 * (i % 3))
            pw = H * (0.34 + 0.05 * (i % 3))
            draw.ellipse([px - pw / 2, py - pw * 0.10, px + pw / 2, py + pw * 0.10],
                         fill=(150, 196, 226))
            ripple = ((t * 0.9 + i * 0.37) % 1.0)
            rw = pw * (0.15 + 0.35 * ripple)
            draw.ellipse([px - rw / 2, py - rw * 0.10, px + rw / 2, py + rw * 0.10],
                         outline=(220, 240, 252), width=2)


def _background(img, scene, t, cam, H):
    from PIL import ImageDraw
    draw = ImageDraw.Draw(img, "RGBA")
    w, h = img.size
    horizon = h * 0.735
    base = h * 0.845                    # shared ground line for main objects
    lit = scene.time_of_day in ("sunset", "night")
    # sun / moon with glow
    if scene.time_of_day == "night":
        mx, my, mr = w * 0.82 + cam * 0.2, h * 0.11, H * 0.16
        for k in (2.2, 1.6, 1.25):
            draw.ellipse([mx - mr * k, my - mr * k, mx + mr * k, my + mr * k],
                         fill=(220, 230, 255, 26))
        draw.ellipse([mx - mr, my - mr, mx + mr, my + mr], fill=(244, 246, 255))
        draw.ellipse([mx - mr * 0.2, my - mr * 1.05, mx + mr * 1.05, my + mr * 0.9],
                     fill=(62, 78, 128))
        rng = random.Random(9)
        for _ in range(70):
            sx, sy = rng.random() * w, rng.random() * h * 0.42
            draw.ellipse([sx - 2, sy - 2, sx + 2, sy + 2], fill=(255, 255, 255))
    elif scene.weather != "rain":
        sx = w * (0.16 if scene.time_of_day == "morning" else
                  0.84 if scene.time_of_day == "sunset" else 0.82) + cam * 0.2
        sy = h * (0.34 if scene.time_of_day == "sunset" else 0.12)
        sr = H * 0.21
        for k, alpha in ((2.2, 20), (1.6, 34), (1.3, 48)):
            draw.ellipse([sx - sr * k, sy - sr * k, sx + sr * k, sy + sr * k],
                         fill=(255, 214, 92, alpha))
        draw.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill=(255, 216, 84),
                     outline=(244, 180, 52), width=max(3, int(H * 0.016)))
    # clouds drift; grey and low in rain
    cloud_tone = (148, 160, 176) if scene.weather == "rain" else (255, 255, 255)
    for i, (cx, cy, cs) in enumerate(((0.22, 0.10, 0.34), (0.62, 0.07, 0.27),
                                      (0.88, 0.17, 0.30), (0.40, 0.20, 0.22))):
        drift = ((t * (4 + i) + i * 180) % (w * 1.5)) - w * 0.25
        _cloud(draw, drift + cam * 0.3, h * cy, H * cs * 2.2, tone=cloud_tone)
    # distant hills (two parallax layers)
    for layer, (amp, col, shift) in enumerate((
            (0.10, (150, 198, 168), 0.35), (0.07, (116, 184, 124), 0.6))):
        pts = [(0, horizon)]
        for i in range(25):
            x = w * i / 24
            y = horizon - h * amp * (0.55 + 0.45 * math.sin(i * 0.9 + layer * 2.1))
            pts.append((x + cam * shift, y))
        pts.append((w, horizon))
        draw.polygon(pts, fill=col)
    _foreground(draw, w, h, horizon, H, t, scene.weather, cam)
    sway = math.sin(t * 1.4) * H * 0.012
    place = scene.place
    if place in ("village", "house"):
        _house(draw, w * 0.70 + cam, horizon + H * 0.10, H, scale=0.52,
               wall=(250, 232, 204), roof=(176, 96, 66), lit=lit)   # distant house
        _house(draw, w * 0.035 + cam, base, H, lit=lit)
        _tree(draw, w * 0.845 + cam, base, H, sway=sway, seed=11)
        _bush(draw, w * 0.66 + cam, base + H * 0.02, H * 0.42, seed=5)
        # picket fence
        for i in range(7):
            fx = w * 0.60 + cam + i * H * 0.085
            draw.rounded_rectangle([fx, base - H * 0.34, fx + H * 0.045, base],
                                   radius=H * 0.02, fill=(252, 248, 238),
                                   outline=(196, 178, 152), width=2)
        draw.line([w * 0.60 + cam, base - H * 0.24, w * 0.60 + cam + H * 0.56,
                   base - H * 0.24], fill=(252, 248, 238), width=max(3, int(H * 0.025)))
    elif place == "market":
        _house(draw, w * 0.04 + cam, base, H, wall=(255, 240, 210), lit=lit)
        # striped awning + stall with produce
        ax, ay = w * 0.58 + cam, base - H * 1.02
        for i in range(6):
            col = (220, 72, 72) if i % 2 == 0 else (255, 250, 240)
            draw.polygon([(ax + i * H * 0.14, ay), (ax + (i + 1) * H * 0.14, ay),
                          (ax + (i + 1) * H * 0.14 - H * 0.05, ay + H * 0.24),
                          (ax + i * H * 0.14 - H * 0.05, ay + H * 0.24)], fill=col)
        for px in (ax + H * 0.03, ax + H * 0.78):
            draw.line([px, ay + H * 0.20, px, base], fill=(130, 92, 56),
                      width=max(3, int(H * 0.028)))
        draw.rectangle([ax, base - H * 0.52, ax + H * 0.84, base - H * 0.40],
                       fill=(150, 104, 64))
        draw.rectangle([ax + H * 0.04, base - H * 0.40, ax + H * 0.80, base],
                       fill=(176, 128, 80))
        for i, col in enumerate(((244, 150, 44), (226, 60, 60), (96, 190, 84))):
            bx = ax + H * (0.08 + i * 0.27)
            draw.rectangle([bx, base - H * 0.66, bx + H * 0.22, base - H * 0.52],
                           fill=(176, 128, 80))
            for j in range(5):
                draw.ellipse([bx + H * (0.03 + 0.04 * j), base - H * 0.72,
                              bx + H * (0.09 + 0.04 * j), base - H * 0.63], fill=col)
        _tree(draw, w * 0.93 + cam, base, H, sway=sway, scale=0.8, seed=13)
    elif place == "school":
        _house(draw, w * 0.16 + cam, base, H, wall=(252, 246, 226),
               roof=(84, 120, 180), lit=lit)
        pole_x = w * 0.82 + cam
        draw.line([pole_x, base, pole_x, base - H * 2.3], fill=(120, 120, 128),
                   width=max(3, int(H * 0.02)))
        flag_wave = math.sin(t * 3.2) * H * 0.03
        draw.polygon([(pole_x, base - H * 2.3), (pole_x + H * 0.52, base - H * 2.18 + flag_wave),
                      (pole_x, base - H * 2.02)], fill=(240, 140, 48))
        _tree(draw, w * 0.08 + cam, base, H, sway=sway, scale=0.85, seed=17)
    elif place == "temple":
        tx = w * 0.30 + cam
        draw.rectangle([tx, base - H * 1.15, tx + H * 1.7, base], fill=(252, 246, 230),
                        outline=(196, 164, 110), width=3)
        for i in range(4):  # stepped shikhara
            sw = H * (1.15 - i * 0.24)
            sy = base - H * (1.15 + i * 0.34)
            draw.polygon([(tx + H * 0.85 - sw / 2, sy), (tx + H * 0.85, sy - H * 0.42),
                          (tx + H * 0.85 + sw / 2, sy)], fill=(238, 190, 96))
        draw.ellipse([tx + H * 0.78, base - H * 2.72, tx + H * 0.92, base - H * 2.58],
                     fill=(246, 198, 84))
        draw.rounded_rectangle([tx + H * 0.66, base - H * 0.95, tx + H * 1.04, base],
                               radius=H * 0.18, fill=(122, 76, 44))
        for px in (tx + H * 0.14, tx + H * 1.42):
            draw.rectangle([px, base - H * 1.05, px + H * 0.13, base], fill=(240, 226, 198))
        _tree(draw, w * 0.10 + cam, base, H, sway=sway, scale=0.9, seed=19)
        _tree(draw, w * 0.92 + cam, base, H, sway=-sway, scale=0.9, seed=23)
    elif place == "city":
        rng = random.Random(31)
        for i, bh in enumerate((2.5, 3.4, 2.1, 3.0)):
            bx = w * (0.02 + i * 0.25) + cam
            bw = H * 1.05
            col = [(206, 214, 232), (232, 214, 196), (198, 226, 220), (226, 204, 214)][i]
            draw.rectangle([bx, base - H * bh, bx + bw, base], fill=col,
                           outline=_shade(col, 0.72), width=3)
            draw.rectangle([bx - 4, base - H * bh - H * 0.07, bx + bw + 4,
                            base - H * bh], fill=_shade(col, 0.8))
            for r in range(int(bh / 0.42)):
                for c in range(3):
                    wx, wy = bx + bw * (0.14 + c * 0.28), base - H * bh + H * (0.22 + r * 0.42)
                    glass = (255, 220, 130) if lit or rng.random() < 0.3 else (168, 214, 240)
                    draw.rounded_rectangle([wx, wy, wx + bw * 0.18, wy + H * 0.26],
                                           radius=4, fill=glass)
        _tree(draw, w * 0.90 + cam, base, H, sway=sway, scale=0.72, seed=29)
    elif place == "river":
        _tree(draw, w * 0.13 + cam, base - H * 0.28, H, sway=sway, scale=0.92, seed=37)
        _house(draw, w * 0.68 + cam, base - H * 0.30, H, scale=0.62, lit=lit)
        river_y = base + H * 0.10
        draw.rectangle([0, river_y, w, h], fill=(96, 186, 236))
        for i in range(16):  # moving reflections / ripples
            rx = (i * 137 + int(t * 46)) % int(w)
            ry = river_y + (i * 53) % int(h - river_y - 10)
            draw.line([rx, ry, rx + H * 0.16, ry], fill=(196, 234, 252),
                      width=max(2, int(H * 0.014)))
        # arched bridge
        draw.arc([w * 0.18 + cam, base - H * 0.62, w * 0.82 + cam, base + H * 0.42],
                 180, 360, fill=(166, 124, 86), width=int(H * 0.09))
        for i in range(7):
            bx = w * (0.24 + i * 0.085) + cam
            by = base - H * 0.10 - math.sin(i / 6 * math.pi) * H * 0.34
            draw.line([bx, by, bx, by + H * 0.30], fill=(146, 108, 74),
                      width=max(3, int(H * 0.025)))
    elif place == "farm":
        _house(draw, w * 0.03 + cam, base, H, scale=0.82, lit=lit)
        for i in range(5):  # crop rows right of the path, in perspective
            x0 = w * (0.60 + i * 0.09) + cam
            draw.line([x0, horizon + H * 0.10, x0 + (i - 1) * H * 0.16, h],
                      fill=(110, 186, 100), width=max(2, int(H * 0.014)))
            for j in range(4):
                k = j / 4
                cx = x0 + (i - 1) * H * 0.16 * k
                cy = horizon + H * 0.16 + (h - horizon) * 0.72 * k
                _bush(draw, cx, cy, H * (0.06 + 0.09 * k), seed=i * 10 + j,
                      flowers=False)
        _tree(draw, w * 0.92 + cam, base, H, sway=sway, scale=0.9, seed=41)
    else:
        _house(draw, w * 0.05 + cam, base, H, lit=lit)
        _tree(draw, w * 0.86 + cam, base, H, sway=sway, seed=43)
    if scene.weather == "rain":  # outdoors only
        for i in range(110):
            rx = (i * 173 + int(t * 620)) % int(w + 80) - 40
            ry = (i * 211 + int(t * 980)) % int(h * 0.92)
            length = H * 0.11
            draw.line([rx, ry, rx - length * 0.28, ry + length],
                      fill=(120, 168, 226, 190), width=max(2, int(H * 0.011)))
    return base


def _umbrella(draw, hand, H, color=(198, 32, 44), t=0.0):
    """Segmented canopy, ribs, scalloped edge, curved handle in the hand."""
    x, y = hand
    canopy_w = WORLD["umbrella_canopy_width"] * H
    shaft_top = y - H * 0.66
    # curved handle below the gripping hand
    draw.arc([x - H * 0.075, y - H * 0.02, x + H * 0.075, y + H * 0.15],
             0, 180, fill=(70, 52, 40), width=max(3, int(H * 0.022)))
    draw.line([x, y + H * 0.02, x, shaft_top - H * 0.10],
              fill=(70, 52, 40), width=max(3, int(H * 0.022)))
    left, right = x - canopy_w / 2, x + canopy_w / 2
    dome_h = canopy_w * 0.44
    # Solid opaque dome first: the canopy never shows sky/rain through it.
    draw.pieslice([left, shaft_top - dome_h, right, shaft_top + dome_h],
                  180, 360, fill=color)
    # canopy as alternating shaded segments between ribs
    segments = 6
    for i in range(segments):
        a0 = math.pi * (1 - i / segments)
        a1 = math.pi * (1 - (i + 1) / segments)
        pts = [(x, shaft_top - dome_h)]
        for a in (a0, (a0 + a1) / 2, a1):
            pts.append((x + math.cos(a) * canopy_w / 2,
                        shaft_top - math.sin(a) * dome_h))
        draw.polygon(pts, fill=_shade(color, 1.08) if i % 2 == 0 else _shade(color, 0.78))
    for i in range(segments + 1):  # ribs
        a = math.pi * (1 - i / segments)
        draw.line([x, shaft_top - dome_h,
                   x + math.cos(a) * canopy_w / 2, shaft_top - math.sin(a) * dome_h],
                  fill=_shade(color, 0.62), width=max(2, int(H * 0.012)))
    # scalloped lower edge
    scallop = canopy_w / segments
    for i in range(segments):
        sx = left + i * scallop
        draw.arc([sx, shaft_top - scallop * 0.30, sx + scallop,
                  shaft_top + scallop * 0.30], 0, 180,
                 fill=_shade(color, 0.62), width=max(2, int(H * 0.012)))
    draw.ellipse([x - H * 0.022, shaft_top - dome_h - H * 0.055,
                  x + H * 0.022, shaft_top - dome_h + H * 0.01], fill=(246, 198, 84))
    # Dark underside band + rain dripping from the scalloped edge.
    draw.arc([left, shaft_top - dome_h * 0.28, right, shaft_top + dome_h * 0.28],
             0, 180, fill=_shade(color, 0.55), width=max(3, int(H * 0.02)))
    for i in range(7):
        dx = left + canopy_w * (i + 0.5) / 7
        drip = ((t * 1.6 + i * 0.23) % 1.0) * H * 0.10
        draw.line([dx, shaft_top + H * 0.01 + drip, dx, shaft_top + H * 0.055 + drip],
                  fill=(96, 156, 220), width=max(2, int(H * 0.011)))
    return canopy_w


def _prop(draw, prop, hand, H, t):
    x, y = hand
    if prop == "umbrella":
        _umbrella(draw, hand, H, t=t)
    elif prop == "ball":
        r = WORLD["ball_diameter"] * H / 2
        draw.ellipse([x - r, y - r, x + r, y + r], fill=(232, 64, 64),
                     outline=(150, 36, 36), width=max(2, int(H * 0.014)))
        draw.arc([x - r, y - r, x + r, y + r], 300, 60, fill=(255, 255, 255),
                 width=max(3, int(H * 0.03)))
        draw.arc([x - r * 0.4, y - r, x + r * 0.4, y + r], 90, 270,
                 fill=(255, 214, 84), width=max(3, int(H * 0.03)))
    elif prop in ("basket", "bag", "box", "pot", "book"):
        bw = WORLD["basket_width"] * H
        if prop == "basket":
            draw.polygon([(x - bw / 2, y), (x + bw / 2, y),
                          (x + bw * 0.38, y + bw * 0.62), (x - bw * 0.38, y + bw * 0.62)],
                         fill=(196, 142, 78), outline=(140, 96, 48), width=3)
            for i in range(4):
                yy = y + bw * (0.12 + i * 0.15)
                draw.line([x - bw * (0.48 - i * 0.03), yy, x + bw * (0.48 - i * 0.03), yy],
                          fill=(160, 112, 58), width=2)
            for i, col in enumerate(((244, 150, 44), (226, 60, 60), (250, 196, 64),
                                     (244, 150, 44))):  # mangoes
                mx = x - bw * 0.32 + i * bw * 0.21
                r = bw * 0.13
                draw.ellipse([mx - r, y - r * 1.5, mx + r, y + r * 0.3], fill=col)
            draw.arc([x - bw * 0.42, y - bw * 0.55, x + bw * 0.42, y + bw * 0.25],
                     180, 360, fill=(140, 96, 48), width=max(3, int(H * 0.02)))
        elif prop == "pot":  # sapling in a clay pot
            draw.polygon([(x - bw * 0.36, y), (x + bw * 0.36, y),
                          (x + bw * 0.26, y + bw * 0.55), (x - bw * 0.26, y + bw * 0.55)],
                         fill=(188, 96, 62), outline=(138, 66, 42), width=3)
            draw.rectangle([x - bw * 0.40, y - bw * 0.10, x + bw * 0.40, y],
                           fill=(206, 112, 72))
            draw.line([x, y - bw * 0.08, x, y - bw * 0.52], fill=(92, 140, 70),
                      width=max(3, int(H * 0.02)))
            for dx, dy in ((-0.26, -0.48), (0.26, -0.48), (0.0, -0.64)):
                draw.ellipse([x + (dx - 0.16) * bw, y + (dy - 0.10) * bw,
                              x + (dx + 0.16) * bw, y + (dy + 0.10) * bw],
                             fill=(84, 178, 92))
        elif prop == "book":
            draw.polygon([(x - bw * 0.42, y - bw * 0.5), (x, y - bw * 0.38),
                          (x, y + bw * 0.42), (x - bw * 0.42, y + bw * 0.3)],
                         fill=(255, 252, 240), outline=(120, 90, 60), width=2)
            draw.polygon([(x + bw * 0.42, y - bw * 0.5), (x, y - bw * 0.38),
                          (x, y + bw * 0.42), (x + bw * 0.42, y + bw * 0.3)],
                         fill=(248, 244, 228), outline=(120, 90, 60), width=2)
        else:
            draw.rounded_rectangle([x - bw / 2, y - bw * 0.1, x + bw / 2, y + bw * 0.62],
                                   radius=bw * 0.1, fill=(232, 168, 84),
                                   outline=(160, 112, 52), width=3)
            draw.arc([x - bw * 0.3, y - bw * 0.5, x + bw * 0.3, y + bw * 0.1],
                     180, 360, fill=(120, 84, 44), width=max(3, int(H * 0.02)))
    elif prop == "lamp":
        # Hand lamp gripped at the stem: warm glow, shade, bulb, base.
        glow = H * 0.24
        draw.ellipse([x - glow, y - glow * 1.15, x + glow, y + glow * 0.75],
                     fill=(255, 220, 130, 80))
        draw.polygon([(x - H * 0.11, y - H * 0.06), (x + H * 0.11, y - H * 0.06),
                      (x + H * 0.065, y - H * 0.20), (x - H * 0.065, y - H * 0.20)],
                     fill=(255, 196, 84), outline=(150, 100, 36),
                     width=max(2, int(H * 0.014)))
        draw.ellipse([x - H * 0.045, y - H * 0.085, x + H * 0.045, y + H * 0.005],
                     fill=(255, 244, 190), outline=(180, 130, 50), width=2)
        draw.line([x, y, x, y + H * 0.13], fill=(90, 70, 40),
                  width=max(3, int(H * 0.022)))  # stem through the grip
        draw.polygon([(x - H * 0.085, y + H * 0.17), (x + H * 0.085, y + H * 0.17),
                      (x + H * 0.05, y + H * 0.12), (x - H * 0.05, y + H * 0.12)],
                     fill=(120, 84, 44), outline=(80, 56, 28), width=2)
    elif prop == "lantern":
        glow = H * 0.20
        draw.ellipse([x - glow, y - glow * 0.4, x + glow, y + glow * 1.5],
                     fill=(255, 224, 130, 90))
        draw.rounded_rectangle([x - H * 0.075, y, x + H * 0.075, y + H * 0.20],
                               radius=H * 0.03, fill=(255, 222, 128),
                               outline=(140, 100, 40), width=3)
        draw.line([x, y, x, y - H * 0.09], fill=(90, 70, 40),
                  width=max(2, int(H * 0.016)))
    elif prop == "kite":
        kx = x + H * 0.42 + math.sin(t * 1.7) * H * 0.05
        ky = y - H * 0.95 + math.cos(t * 2.3) * H * 0.05
        s = H * 0.20
        draw.line([x, y, kx, ky], fill=(90, 90, 96), width=2)
        draw.polygon([(kx, ky - s), (kx + s * 0.72, ky), (kx, ky + s * 1.15),
                      (kx - s * 0.72, ky)], fill=(240, 124, 44),
                     outline=(176, 82, 28), width=2)
        draw.polygon([(kx, ky - s), (kx + s * 0.72, ky), (kx, ky)], fill=(250, 190, 64))
        for i in range(4):  # tail bows
            tx, ty = kx - i * H * 0.045, ky + s * 1.15 + i * H * 0.09
            draw.polygon([(tx, ty), (tx - H * 0.045, ty + H * 0.035),
                          (tx + H * 0.045, ty + H * 0.035)], fill=(220, 72, 96))
    elif prop == "stick":
        draw.line([x, y, x + H * 0.10, y + H * 0.42], fill=(130, 92, 54),
                   width=max(3, int(H * 0.026)))


def _figure(draw, fig, action, expression, t, x, ground, H, label=False,
            facing=1, facing_scale=None):
    """True stick figure: lines only -- head circle, torso line, arm and
    leg lines.  No filled shirt/torso, no skin/hair fills.  Identity is
    the line colour plus a line accessory; a simple skirt triangle is
    drawn only when the character definition asks for it."""
    j = skeleton(action, t, x, ground, H, facing=facing,
                 facing_scale=facing_scale)
    ink = (42, 38, 44)
    line = fig.color
    lw = max(4, int(H * 0.032))
    lift = max(0.0, ground - max(f[1] for f in j["feet"]))
    shadow_w = H * (0.52 - min(0.2, lift / H * 0.5))
    draw.ellipse([x - shadow_w / 2, ground - H * 0.022, x + shadow_w / 2,
                  ground + H * 0.028], fill=(88, 142, 78))
    if action == "sit":
        by = ground - H * 0.36
        draw.rounded_rectangle([x - H * 0.34, by, x + H * 0.38, by + H * 0.07],
                               radius=H * 0.03, fill=(168, 158, 148),
                               outline=(128, 118, 108), width=2)
        for bx in (x - H * 0.26, x + H * 0.28):
            draw.rectangle([bx, by + H * 0.07, bx + H * 0.09, ground],
                           fill=(150, 140, 130))
    # Legs: hip -> knee -> ankle lines, then a heel-toe foot line.
    for knee, foot, toe in zip(j["knees"], j["feet"], j["toes"]):
        draw.line([j["hip"], knee, foot], fill=ink, width=lw, joint="curve")
        draw.line([foot, toe], fill=ink, width=lw)
    # Optional skirt: outline triangle only, never a filled torso.
    if getattr(fig, "skirt", False):
        hx, hy = j["hip"]
        draw.polygon([(hx, hy - H * 0.04), (hx - H * 0.20, hy + H * 0.20),
                      (hx + H * 0.20, hy + H * 0.20)], outline=line,
                     width=max(3, int(H * 0.024)))
    # Torso: a single line, coloured for identity.
    draw.line([j["shoulder"], j["hip"]], fill=line, width=int(lw * 1.15))
    # Arms: shoulder -> elbow -> hand lines; hand is a small ink dot so a
    # grip on a prop shaft/handle reads clearly.
    for elbow, hand in zip(j["elbows"], j["hands"]):
        draw.line([j["shoulder"], elbow, hand], fill=ink, width=lw, joint="curve")
        hr = H * 0.026
        draw.ellipse([hand[0] - hr, hand[1] - hr, hand[0] + hr, hand[1] + hr],
                     fill=ink)
    # Head: outline circle only (scenery shows through -- a stick head).
    cx, cy, r = j["head"][0], j["head"][1], j["head_r"]
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], outline=ink,
                 width=max(3, int(H * 0.026)))
    face = j["facing"]
    turn = H * 0.012 * math.sin(t * 0.9) if action in ("stand", "talk", "think") else 0
    for ex in (-0.36, 0.36):
        exx = cx + ex * r + turn
        draw.ellipse([exx - r * 0.09, cy - r * 0.16, exx + r * 0.09, cy + r * 0.06],
                     fill=ink)
    brow_y = cy - r * 0.34
    mw = max(2, int(H * 0.015))
    if expression == "angry":
        draw.line([cx - r * 0.58, brow_y - r * 0.12, cx - r * 0.14, brow_y + r * 0.08],
                  fill=ink, width=mw)
        draw.line([cx + r * 0.58, brow_y - r * 0.12, cx + r * 0.14, brow_y + r * 0.08],
                  fill=ink, width=mw)
    elif expression in ("sad", "surprised"):
        draw.arc([cx - r * 0.58, brow_y - r * 0.2, cx - r * 0.14, brow_y + r * 0.25],
                 200, 340, fill=ink, width=mw)
        draw.arc([cx + r * 0.14, brow_y - r * 0.2, cx + r * 0.58, brow_y + r * 0.25],
                 200, 340, fill=ink, width=mw)
    if expression == "happy":
        draw.arc([cx - r * 0.42 + turn, cy + r * 0.12, cx + r * 0.42 + turn,
                  cy + r * 0.78], 12, 168, fill=ink, width=mw)
    elif expression == "sad":
        draw.arc([cx - r * 0.38 + turn, cy + r * 0.42, cx + r * 0.38 + turn,
                  cy + r * 1.02], 198, 342, fill=ink, width=mw)
    elif expression == "surprised":
        draw.ellipse([cx - r * 0.17 + turn, cy + r * 0.34, cx + r * 0.17 + turn,
                      cy + r * 0.72], outline=ink, width=mw)
    elif expression == "angry":
        draw.line([cx - r * 0.30 + turn, cy + r * 0.52, cx + r * 0.30 + turn,
                   cy + r * 0.52], fill=ink, width=mw)
    else:
        draw.arc([cx - r * 0.34 + turn, cy + r * 0.18, cx + r * 0.34 + turn,
                  cy + r * 0.66], 25, 155, fill=ink, width=mw)
    # Line accessories (identity without clothing fills).
    acc = fig.accessory
    aw = max(3, int(H * 0.024))
    if acc in ("cap", "hat"):
        draw.arc([cx - r * 1.02, cy - r * 1.28, cx + r * 1.02, cy - r * 0.02],
                 180, 360, fill=line, width=aw)
        draw.line([cx, cy - r * 0.66, cx + face * r * 1.5, cy - r * 0.58],
                  fill=line, width=aw)
    elif acc == "bow":
        bx, by = cx + r * 0.45, cy - r * 0.95
        for sign in (-1, 1):
            draw.polygon([(bx, by), (bx + sign * r * 0.58, by - r * 0.34),
                          (bx + sign * r * 0.58, by + r * 0.34)],
                         outline=line, width=aw)
        draw.ellipse([bx - r * 0.13, by - r * 0.13, bx + r * 0.13, by + r * 0.13],
                     outline=line, width=aw)
    elif acc == "glasses":
        for ex in (-0.36, 0.36):
            draw.ellipse([cx + ex * r - r * 0.30, cy - r * 0.34,
                          cx + ex * r + r * 0.30, cy + r * 0.22],
                         outline=ink, width=mw)
        draw.line([cx - r * 0.06, cy - r * 0.08, cx + r * 0.06, cy - r * 0.08],
                  fill=ink, width=2)
    elif acc == "scarf":
        sx, sy = j["shoulder"]
        draw.arc([sx - r * 0.85, sy - H * 0.075, sx + r * 0.85, sy + H * 0.055],
                 0, 180, fill=line, width=aw)
        draw.line([sx + face * r * 0.55, sy + H * 0.02,
                   sx + face * r * 0.85, sy + H * 0.20], fill=line, width=aw)
    elif acc == "flower":
        fx, fy = cx + r * 0.78, cy - r * 0.72
        for a in range(5):
            px, py = fx + math.cos(a * math.tau / 5) * r * 0.24, \
                fy + math.sin(a * math.tau / 5) * r * 0.24
            draw.ellipse([px - r * 0.19, py - r * 0.19, px + r * 0.19, py + r * 0.19],
                         outline=line, width=mw)
        draw.ellipse([fx - r * 0.12, fy - r * 0.12, fx + r * 0.12, fy + r * 0.12],
                     outline=line, width=mw)
    elif acc == "band":
        draw.arc([cx - r * 1.0, cy - r * 1.05, cx + r * 1.0, cy + r * 0.25],
                 195, 345, fill=line, width=aw)
    elif acc == "tie":
        sx, sy = j["shoulder"]
        draw.polygon([(sx, sy + H * 0.01), (sx - H * 0.035, sy + H * 0.10),
                      (sx, sy + H * 0.20), (sx + H * 0.035, sy + H * 0.10)],
                     outline=line, width=mw)
    if label:
        draw.text((x, ground + H * 0.06), fig.name, fill=ink, anchor="ma")
    return j


def apply_palette(img, mode):
    """Rich scenery in the palette the prompt/settings define.

    Shading, texture and layers are preserved; only the colour mapping
    changes, so black & white is as detailed as colour.
    """
    mode = palette_mode(mode)
    if mode == "colour":
        return img
    from PIL import Image, ImageEnhance, ImageOps
    if mode == "black_white":
        grey = ImageOps.autocontrast(ImageOps.grayscale(img), cutoff=0.5)
        return ImageEnhance.Contrast(grey.convert("RGB")).enhance(1.06)
    if mode == "sepia":
        grey = ImageOps.autocontrast(ImageOps.grayscale(img), cutoff=0.5)
        return ImageOps.colorize(grey, black=(38, 26, 18), mid=(168, 124, 82),
                                 white=(252, 240, 214))
    if mode == "pastel":
        soft = Image.blend(img, Image.new("RGB", img.size, (255, 250, 244)), 0.34)
        return ImageEnhance.Color(soft).enhance(0.62)
    if mode == "night":
        dark = ImageEnhance.Brightness(img).enhance(0.62)
        return Image.blend(dark, Image.new("RGB", img.size, (24, 36, 88)), 0.30)
    return img


def render_frame(cast, scene, t, width=576, height=1024, labels=False,
                 zoom=1.0, progress=0.0, palette=None, previous_direction=None):
    """One RGB frame, supersampled then downscaled for anti-aliasing.

    ``progress`` (0..1 through the scene) drives the parallax camera pan;
    ``zoom`` is the camera zoom factor.
    """
    if getattr(scene, "render_style", "doodle") == "growth":
        from tara.stick_growth import render_growth_frame
        return render_growth_frame(
            cast, scene, t, width, height, labels, zoom, progress,
            palette=palette, previous_direction=previous_direction)
    if getattr(scene, "render_style", "doodle") in ("depth", "depth3d"):
        # Cinematic depth: bean-head billboard character in a 3D set.
        from tara.stick_cinematic import render_cinematic_frame
        from tara.stick_growth import draw_goal_overlay
        return draw_goal_overlay(render_cinematic_frame(
            cast, scene, t, width, height, labels, zoom, progress,
            palette=palette, previous_direction=previous_direction),
            scene, progress)
    if getattr(scene, "render_style", "doodle") == "doodle":
        from tara.stick_doodle import render_doodle_frame
        img = render_doodle_frame(cast, scene, t, width, height, labels,
                                  zoom, progress, palette=palette,
                                  previous_direction=previous_direction)
        if getattr(scene, "captions", False):
            from tara.stick_cinematic import _caption_pill
            img = _caption_pill(img, scene.narration, progress)
        from tara.stick_growth import draw_goal_overlay
        return draw_goal_overlay(img, scene, progress)
    from PIL import Image, ImageDraw
    ss = SUPERSAMPLE
    W, Hh = width * ss, height * ss
    img = _sky(W, Hh, scene.weather, scene.time_of_day)
    H = height * 0.222 * ss * (1.0 if len(scene.figures or [0]) == 1 else 0.92)
    direction = -1 if getattr(scene, "direction", 1) < 0 else 1
    if scene.action in ("walk", "run", "carry", "hold"):
        # World moves opposite travel so stance feet do not skate.
        cam = -direction * (progress - 0.5) * W * 0.34
    else:
        cam = (progress - 0.5) * W * 0.045
    base = _background(img, scene, t, cam, H)
    draw = ImageDraw.Draw(img, "RGBA")
    idx = scene.figures or [0]
    ground = base + H * 0.16
    for n, fi in enumerate(idx):
        fig = cast[fi % len(cast)]
        # Facing follows travel; explicit backwards briefs flip facing only.
        face_dir = -direction if getattr(scene, "backwards", False) else direction
        prev = None if previous_direction is None else (
            -previous_direction if getattr(scene, "backwards", False)
            else previous_direction)
        scale = facing_factor(progress, face_dir, prev)
        if len(idx) == 1:
            x = W * 0.52
            if scene.action in ("walk", "run", "carry", "hold"):
                x = W * 0.52  # framed; scenery parallaxes past (no skating)
            elif scene.action == "sit":
                x = W * 0.62
        else:
            x = W * (0.24 + 0.52 * n / max(1, len(idx) - 1))
            from tara.stick_growth import effective_outcome
            outcome = effective_outcome(scene)
            if outcome in ("hero_wins", "hero_loses", "draw") \
                    and len(idx) == 2:
                # Same continuous race in every style: tracking
                # positions from speed differential, no slot swap.
                from tara.stick_growth import race_layout, story_progress
                pos, _h, _g, _lanes = race_layout(
                    2, 0.7, "run", direction, outcome,
                    story_progress(getattr(scene, "scene_index", 0),
                                   getattr(scene, "scene_count", 1),
                                   progress))
                x = pos[n] / 1080.0 * W
        j = _figure(draw, fig, scene.action, scene.expression, t + n * 0.7,
                    x, ground, H * fig.scale, label=labels,
                    facing=face_dir, facing_scale=scale)
        if scene.prop and n == 0:  # exactly one prop, held by first figure
            if scene.prop == "umbrella" or scene.action in ("hold", "point"):
                hand = j["hands"][1]
            else:
                hand = ((j["hands"][0][0] + j["hands"][1][0]) / 2,
                        (j["hands"][0][1] + j["hands"][1][1]) / 2)
            _prop(draw, scene.prop, hand, H * fig.scale, t)
            if scene.prop == "umbrella":  # redraw gripping hand over shaft
                hr = H * 0.038
                draw.ellipse([hand[0] - hr, hand[1] - hr, hand[0] + hr, hand[1] + hr],
                             fill=(42, 38, 44))
    if zoom and abs(zoom - 1.0) > 0.001:
        cw, ch = int(W / zoom), int(Hh / zoom)
        left, top = (W - cw) // 2, int((Hh - ch) * 0.40)
        img = img.crop((left, top, left + cw, top + ch))
    img = apply_palette(img, palette or getattr(scene, "palette", "colour"))
    from tara.stick_growth import draw_goal_overlay
    return draw_goal_overlay(img.resize((width, height), Image.LANCZOS),
                             scene, progress)


def render_video(cast, scenes, output, width=576, height=1024, fps=24,
                 labels=False, narration_audio=None, palette=None,
                 audio_path=None, progress=None, timeout=None):
    """Encode scenes + narration audio (list of wav paths or None).

    Without narration files, a silent track keeps A/V structure; the
    caller supplies measured TTS audio in production. Crossfade is a
    0.35s alpha blend baked into frames at scene boundaries.
    """
    if not scenes:
        raise ValueError("No scenes to render.")
    durations = [scene_seconds(s) for s in scenes]
    total = sum(durations)
    cmd = ["ffmpeg", "-nostats", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{width}x{height}", "-r", str(fps), "-i", "-"]
    audio_inputs = []
    if narration_audio:
        for path in narration_audio:
            if path:
                cmd += ["-i", str(path)]
                audio_inputs.append(len(audio_inputs) + 1)
    if audio_path:
        # Single-pass: exact narration slice muxed while frames render.
        # No silent intermediate + second mux (that spun Mac ffmpeg).
        cmd += ["-i", str(audio_path)]
        silence_idx = None
    else:
        cmd += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        silence_idx = 1 + len(audio_inputs)
    if audio_path:
        # Force stereo 48kHz: mono narration WAV makes Mac ffmpeg 9.1
        # spin at 100% CPU in the mp4 muxer (frame 1, clip 48 bytes);
        # stereo resample completes in <1s. Verified on Raj's Mac.
        cmd += ["-map", "0:v", "-map", "1:a",
                "-af", "aformat=channel_layouts=stereo,aresample=48000"]
    elif audio_inputs:
        parts, labels_out = [], []
        for n, (idx, dur) in enumerate(zip(audio_inputs, durations)):
            start = sum(durations[:n]) + LEAD_SECONDS
            parts.append(f"[{idx}:a]adelay={int(start*1000)}|{int(start*1000)},"
                         f"atrim=0:{total:.3f}[a{n}]")
            labels_out.append(f"[a{n}]")
        filt = ";".join(parts) + ";" + "".join(labels_out) + \
            f"[{silence_idx}:a]amix=inputs={len(labels_out)+1}:duration=first:normalize=0[aout]"
        cmd += ["-filter_complex", filt, "-map", "0:v", "-map", "[aout]"]
    else:
        cmd += ["-map", "0:v", "-map", f"{silence_idx}:a"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-pix_fmt", "yuv420p", "-r", str(fps),
            "-c:a", "aac", "-b:a", "192k", "-t", f"{total:.3f}", str(output)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    import threading
    err_chunks = []
    drain = threading.Thread(
        target=lambda: err_chunks.append(proc.stderr.read()), daemon=True)
    drain.start()
    import time as _time
    _started = _time.monotonic()
    _watchdog = None
    if timeout:
        def _kill():
            if proc.poll() is None:
                proc.kill()
        _watchdog = threading.Timer(timeout, _kill)
        _watchdog.daemon = True
        _watchdog.start()
    _total_frames = sum(int(round(d * fps)) for d in durations)
    _done = 0
    try:
        fade = 0.35
        for si, (scene, dur) in enumerate(zip(scenes, durations)):
            frames = int(round(dur * fps))
            for f in range(frames):
                t = f / fps
                frame_progress = t / dur if dur else 0.0
                cam_mode=getattr(scene,"camera","dolly")
                if cam_mode=="zoom_out": zoom=1.14-0.14*frame_progress
                elif cam_mode=="static": zoom=1.0
                elif cam_mode=="pan": zoom=1.06
                else: zoom=1.0+0.14*_smoothstep(frame_progress)  # dolly-in
                prev_dir = (getattr(scenes[si - 1], "direction", 1)
                            if si else None)
                img = render_frame(cast, scene, t + getattr(scene, 'time_offset', 0.0), width, height, labels,
                                   zoom, frame_progress, palette=palette,
                                   previous_direction=prev_dir)
                if si + 1 < len(scenes) and t > dur - fade:
                    nxt = render_frame(cast, scenes[si + 1], 0, width, height,
                                       labels, 1.08, 0.0, palette=palette,
                                       previous_direction=getattr(scene, "direction", 1))
                    from PIL import Image
                    img = Image.blend(img, nxt, (t - (dur - fade)) / fade)
                proc.stdin.write(img.tobytes())
                _done += 1
                if progress:
                    progress(_done, _total_frames)
                if timeout and _time.monotonic() - _started > timeout:
                    proc.kill()
                    raise TimeoutError(
                        f"Stick render timed out after {timeout:.0f}s at frame "
                        f"{_done}/{_total_frames}; stopped instead of spinning. "
                        "Resume to retry this scene.")
        proc.stdin.close()
        drain.join(timeout=30)
        err = (err_chunks[0] if err_chunks else b"").decode(errors="replace")
        try:
            returncode = proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            proc.kill(); proc.wait()
            raise TimeoutError("Stick render encoder did not finish within 60s "
                               "after the last frame; stopped instead of spinning.")
        if returncode != 0:
            raise RuntimeError(f"FFmpeg stick render failed: {err[-500:]}")
    except BrokenPipeError:
        if timeout and _time.monotonic() - _started > timeout:
            raise TimeoutError(
                f"Stick render timed out after {timeout:.0f}s; encoder "
                "was stopped instead of spinning. Resume to retry.")
        raise RuntimeError("FFmpeg stick render failed (broken pipe).")
    finally:
        if _watchdog:
            _watchdog.cancel()
    return {"output": str(output), "duration": total, "scenes": len(scenes),
            "cast": [f.name for f in cast], "method": "deterministic_vector_no_ltx"}
