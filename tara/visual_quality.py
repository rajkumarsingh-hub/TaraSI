"""Generic visual-physics, camera, exposure and line-scheduling rules.

Everything here is derived from the shot/brief text and UI settings of the
current project.  No character, story, prop or lyric is hardcoded: the same
rules apply to any brief (a kitchen, a garden, a workshop, a song, ...).

The module is deliberately dependency-free so it can be unit tested without
the renderers, and so prompt construction, review checklists and the
deterministic post-processing (camera move, exposure) all share one source
of truth instead of drifting apart.
"""
from __future__ import annotations

import math
import re

# Review dimensions added on top of the existing style/identity checks.
# Each name maps to one concrete, visible failure mode a reviewer can
# verify from sampled frames.
VISUAL_CHECKS = (
    "single_instance_props",
    "weather_boundary",
    "openable_state",
    "gravity_contact",
    "camera_movement",
    "hand_anatomy",
    "prop_contact",
    "location_continuity",
    "face_readable",
    "exposure",
    "room_detail",
)

_INTERIOR = re.compile(
    r"\b(room|bedroom|kitchen|bathroom|classroom|office|living room|dining|"
    r"nursery|playroom|hallway|study|library|workshop|shop|restaurant|"
    r"cafe|hospital|clinic|church|school|indoors?|interior|inside)\b", re.I)
# Food/drink mass nouns are contents, not countable props.
_MASS_NOUNS = {"tea", "coffee", "milk", "water", "juice", "oil", "rice",
               "flour", "sugar", "salt", "soup", "food", "bread",
               "butter", "cheese", "honey"}
_WEATHER = re.compile(
    r"\b(rain|raining|rainy|storm|thunder|snow|snowing|hail|sleet|drizzle|"
    r"downpour|shower|wind|windy|fog|mist)\b", re.I)
# Briefs that explicitly put liquid indoors: only then may water appear
# inside.  Derived from the brief's own words, never assumed.
_INDOOR_LIQUID = re.compile(
    r"\b(flood|flooding|leak|leaking|burst pipe|spill|spilled|spilling|"
    r"bucket|mop|puddle on the floor|water on the floor|sink|bathtub|bath|"
    r"shower room|aquarium|fish tank|watering can)\b", re.I)
_CLEARING = re.compile(
    r"\b(sun|sunny|sunshine|sunlight|clear(s|ing)? up|rain (stops|eases|"
    r"ends)|sky clears|brightens?)\b", re.I)
_NIGHT = re.compile(
    r"\b(night|midnight|dark|dim|dusk|evening|candle|moonlight|"
    r"low light|shadowy)\b", re.I)
_MAGIC = re.compile(
    r"\b(magic|magical|floating|levitat\w*|enchanted|supernatural|"
    r"weightless|zero gravity|sticky|adhesive|magnet\w*)\b", re.I)
_OPENABLES = ("door", "gate", "window", "lid", "cupboard", "wardrobe",
              "drawer", "curtain", "hatch", "trapdoor")
_PROP_STOP = {
    "the", "a", "an", "and", "or", "with", "in", "on", "of", "to", "for",
    "scene", "shot", "character", "characters", "background", "setting",
}


def _shot_text(shot, manifest=None):
    parts = [str((shot or {}).get(k) or "") for k in
             ("scene_title", "location", "environment", "action",
              "staging", "camera", "lighting", "props")]
    if manifest:
        parts.append(str(manifest.get("source_brief") or ""))
        plan = manifest.get("story_plan") or {}
        for env in plan.get("environments", []) or []:
            if isinstance(env, dict):
                parts.append(str(env.get("description") or ""))
    return " ".join(parts)


def named_props(shot, staging=None):
    """Important props named by the plan/staging, de-duplicated by head noun."""
    names = []
    raw = (shot or {}).get("props")
    if isinstance(raw, (list, tuple)):
        names.extend(str(p.get("name") if isinstance(p, dict) else p)
                     for p in raw)
    elif isinstance(raw, str):
        names.extend(re.split(r"[,;]", raw))
    for prop in ((staging or {}).get("props") or []):
        if isinstance(prop, dict) and prop.get("name"):
            names.append(str(prop["name"]))
    result, seen = [], set()
    for name in names:
        clean = re.sub(r"\s+", " ", name).strip(" .").lower()
        clean = re.sub(r"^(the|a|an)\s+", "", clean)
        if (not clean or clean in _PROP_STOP or len(clean) > 60
                or clean.split()[-1] in _MASS_NOUNS):
            continue
        head = clean.split()[-1]
        if head in seen:
            continue
        seen.add(head)
        result.append(clean)
    return result[:6]


def openables_in(text):
    lowered = str(text or "").lower()
    return [name for name in _OPENABLES
            if re.search(r"\b" + name + r"s?\b", lowered)]


def _openable_direction(shot, text):
    """State rule for doors/gates/windows derived from the shot's action."""
    found = openables_in(text)
    if not found:
        return ""
    action = " ".join(str((shot or {}).get(k) or "")
                      for k in ("action", "staging"))
    rules = []
    for name in found:
        opens = re.search(
            r"\b(open|opens|opening|push|pull|swing|swings)\b[^.]{0,40}\b"
            + name + r"\b|\b" + name + r"\b[^.]{0,20}\b(opens|is opened)\b",
            action, re.I)
        closes = re.search(
            r"\b(close|closes|closing|shut|shuts)\b[^.]{0,40}\b" + name +
            r"\b|\b" + name + r"\b[^.]{0,20}\b(closes|is closed)\b",
            action, re.I)
        starts_open = re.search(
            r"\bopen\s+" + name + r"\b|\b" + name +
            r"\s+(is|stands|stays|remains)\s+open\b", text, re.I)
        if opens and not closes:
            rules.append(
                f"The {name} starts closed and is opened once, in one "
                f"direction only, by a visible character's hand making "
                f"contact with its handle; it then stays in that open "
                f"position for the rest of the shot. It never swings "
                f"back, never opens the opposite way and never moves "
                f"on its own.")
        elif closes and not opens:
            rules.append(
                f"The {name} is closed once, in one direction only, by a "
                f"visible character's hand, and stays closed. It never "
                f"reopens or moves on its own.")
        elif starts_open:
            rules.append(
                f"The {name} stays in its established open position, "
                f"hinged on the same side, for the whole shot; it does "
                f"not swing, close or reopen.")
        else:
            rules.append(
                f"The {name} stays closed and still for the whole shot, "
                f"hinged on one fixed side; nobody opens it, so it never "
                f"swings in either direction or moves on its own.")
    return " ".join(rules)


def camera_plan(shot, speaking=False):
    """Deterministic camera move + framing for one shot.

    The plan is executed twice: as prompt direction for the video model
    and as a measured crop move in post (see camera_filter), so movement
    does not depend on the model obeying prose alone.
    """
    camera = str((shot or {}).get("camera") or "")
    text = (camera + " " + str((shot or {}).get("action") or "")).lower()
    if re.search(r"\b(static camera|locked.off|locked camera|"
                 r"fixed camera|tripod( shot)?|camera (stays|remains) "
                 r"(still|fixed|static|locked))\b", text):
        movement = "static"
    elif re.search(r"\b(pull(s|ing)? back|zoom(s|ing)? out|dolly out|"
                   r"widen)\b", text):
        movement = "pull_back"
    elif re.search(r"\b(pan|pans|panning)\b[^.]{0,20}\bleft\b", text):
        movement = "pan_left"
    elif re.search(r"\b(pan|pans|panning)\b", text):
        movement = "pan_right"
    elif re.search(r"\b(track|tracking|follow|following|dolly)\b", text):
        movement = "track"
    else:
        # Default for a performed/spoken beat: a slow push-in keeps the
        # face readable and gives every shot purposeful motion.
        movement = "push_in"
    if re.search(r"\b(close.up|close shot|close reaction)\b", text):
        fraction = 0.85
    elif re.search(r"\bmedium close\b", text):
        fraction = 0.75
    elif re.search(r"\bmedium shot\b", text):
        fraction = 0.65
    elif re.search(r"\b(wide|establishing|full shot|long shot)\b", text):
        fraction = 0.45
    else:
        fraction = 0.65
    if speaking:
        # A speaking/singing face must stay readable at delivery size;
        # a wide establishing frame is only kept when the brief's own
        # camera text explicitly asks for it AND nobody is speaking.
        fraction = max(fraction, 0.62)
    return {"movement": movement, "subject_fraction": fraction,
            "speaking": bool(speaking)}


def camera_direction(shot, speaking=False):
    plan = camera_plan(shot, speaking)
    pct = round(plan["subject_fraction"] * 100)
    move = {
        "static": "The camera is locked off for this shot only, as "
                  "requested; subjects still move naturally.",
        "push_in": "The camera makes one slow, smooth push-in toward the "
                   "subject across the whole shot, ending noticeably "
                   "closer than it starts, with no shake, jump or cut.",
        "pull_back": "The camera makes one slow, smooth pull-back across "
                     "the whole shot, revealing more of the setting, "
                     "with no shake, jump or cut.",
        "pan_left": "The camera pans slowly and smoothly to the left "
                    "across the whole shot, following the action, with "
                    "no shake, jump or cut.",
        "pan_right": "The camera pans slowly and smoothly to the right "
                     "across the whole shot, following the action, with "
                     "no shake, jump or cut.",
        "track": "The camera tracks smoothly alongside the subject at a "
                 "steady distance across the whole shot, keeping the "
                 "subject framed, with no shake, jump or cut.",
    }[plan["movement"]]
    face = (" The speaking character's face stays visible, unobstructed "
            "and large enough to read mouth movement throughout."
            if speaking else "")
    return (f"Camera: {move} The main subject occupies about {pct}% of "
            f"the frame height; do not shrink the subject into a distant "
            f"wide view.{face}")


def physics_direction(shot, manifest=None, staging=None, speaking=False):
    """One generic physical-continuity block for image and video prompts."""
    text = _shot_text(shot, manifest)
    rules = []
    props = named_props(shot, staging)
    if props:
        listed = ", ".join(f"exactly one {p}" for p in props)
        rules.append(
            f"Prop count is fixed: {listed} exists in this scene. The "
            f"same single instance is tracked through every frame: when "
            f"it is held it is not also resting somewhere else, when it "
            f"rests it is not also in a hand, and no second copy, "
            f"duplicate or look-alike appears anywhere in the frame.")
    rules.append(
        "Hand anatomy is exact for every character: exactly two arms "
        "and two hands per character, five separate fingers on each "
        "visible hand, never an extra or missing arm, hand or finger "
        "and never merged fingers. When the action says a character "
        "holds, carries or grips a prop, that character's hand "
        "visibly wraps the prop's handle or body with fingers in "
        "contact and the prop's weight supported by that grip; a held "
        "prop never floats beside or above the hand and is never "
        "held by nobody. The other hand does only what the action "
        "states; simplify the pose rather than inventing limbs.")
    rules.append(
        "Every prop obeys gravity and contact: it rests on a supporting "
        "surface with a contact shadow, is held in a visible hand, or "
        "moves along a continuous physical path after a visible push, "
        "throw or release, then falls, bounces or rolls and settles. "
        "Props never float, fly on their own, hover, or stick to walls, "
        "windows or ceilings"
        + (", except where the brief's stated magical rules require it."
           if _MAGIC.search(text) else "."))
    openable = _openable_direction(shot, text)
    if openable:
        rules.append(openable)
    interior = bool(_INTERIOR.search(text))
    weather = bool(_WEATHER.search(text))
    # Designed place kind decides the weather boundary: semi-open
    # places (balcony, courtyard, market, station, worship courtyard)
    # get a dry covered zone, not generic outdoor weather.
    from tara.scene_design import detect_place
    spec = detect_place(text)
    if spec is not None and spec.kind == "indoor":
        interior = True
    if spec is not None and spec.kind == "semi_open" and weather:
        rules.append(
            "Weather boundary for this semi-open place: the covered "
            "area stays dry; precipitation falls beyond the roof, "
            "awning or canopy edge and its drip line, wet ground only "
            "outside the covered zone, and no splash reaches into the "
            "dry zone or the covered interior.")
    elif interior and weather and not _INDOOR_LIQUID.search(text):
        rules.append(
            "Weather stays outside the building: rain, snow, wind and "
            "spray are visible only beyond windows, doors and other "
            "openings, on the outdoor ground and plants. The interior "
            "stays dry for the whole shot: no splashing, dripping, "
            "pouring or pooling water inside the room, no wet floor, "
            "and no water entering through walls, ceiling or a closed "
            "window.")
    elif weather:
        rules.append(
            "Weather effects come from the sky/outside and land on "
            "outdoor surfaces; their amount matches the stated weather "
            "and they never appear from an unexplained indoor source.")
    if _CLEARING.search(text):
        rules.append(
            "As the weather clears and sunlight arrives, precipitation "
            "eases and stops; no new water appears, splashes or spreads "
            "during the sunny part, and existing outdoor wetness simply "
            "glistens and dries.")
    if interior:
        rules.append(
            "The room is fully dressed for its function with foreground, "
            "midground and background detail: suitable furniture at real "
            "scale, wall and floor materials, soft furnishings, storage "
            "and small everyday objects in fixed positions. It is a "
            "lived-in space, never an empty or near-empty box, and its "
            "layout does not rearrange between frames.")
    if _NIGHT.search(text):
        rules.append(
            "Lighting matches the stated time of day, with readable "
            "faces and clear separation between subject and background; "
            "no crushed-black areas hide the action.")
    else:
        rules.append(
            "Bright, even, readable exposure: faces and clothing colours "
            "are clearly lit, whites are not blown out and shadows keep "
            "visible detail; the scene is never murky or underexposed.")
    rules.append(camera_direction(shot, speaking))
    return " ".join(rules)


def weather_state_direction(shot):
    """Sky/weather state for THIS shot only, from its lighting/action.

    A story may clear later; an early overcast shot must not borrow the
    later sunshine, and precipitation stays outside interior glass.
    """
    lighting = str((shot or {}).get("lighting") or "")
    title = str((shot or {}).get("scene_title") or "")
    action = str((shot or {}).get("action") or "")
    text = (lighting + " " + title).lower()
    sunny = bool(re.search(r"\b(sunlight|sunshine|sunny|warm sun|sun shines|bright sun)\b", text))
    brightening = bool(re.search(r"\b(brighten|brightens|brightening|clearing|clears up|rain (stops|eases|ends))\b", text))
    overcast = bool(re.search(r"\b(cloud|overcast|rain|rainy|grey|gray|diffused daylight)\b", text))
    if sunny and not overcast:
        return ("Weather state for this shot: the sky has cleared; warm "
                "sunlight and a clear sky are correct now, and no rain "
                "falls anywhere in this shot.")
    if brightening:
        return ("Weather state for this shot: light is only beginning to "
                "brighten through thinning cloud; the sky is still mostly "
                "overcast, with no full blue sky or strong sunbeams yet, "
                "and any remaining rain is outside the glass only.")
    if overcast:
        return ("Weather state for this shot: overcast and rainy outside; "
                "the sky beyond the window is grey cloud with no blue sky, "
                "no sunshine and no sunbeams in this shot. Rain is visible "
                "only outside, beyond the closed window glass; the interior "
                "is completely dry with no rain streaks on walls, ceiling, "
                "furniture or floor, and no splashing, dripping or pooling "
                "inside.")
    return ""


def review_instruction(shot, manifest=None, staging=None, speaking=False):
    """Concrete reject criteria shared by image and clip review."""
    props = named_props(shot, staging)
    prop_text = (", ".join(props) if props else "each named prop")
    return (
        "Reject the result if any of these are visible: a character who "
        "does not match the reference design's face, hair, age, body "
        "proportions and outfit colours (a generic substitute person is "
        "a failure, however plausible); more than one "
        f"copy of {prop_text} (including one held and another resting), "
        "or a named prop in the wrong colour, material or pattern; "
        "rain streaks, splashing, dripping or pooling inside a room that "
        "the brief keeps dry (precipitation belongs only beyond the "
        "window/door glass), or new splashing/pooling after the weather "
        "clears; outdoor vegetation such as a full tree growing inside "
        "a room, or unrequested animals/figures; "
        "buildings or houses differing from the location reference: "
        "changed building count, wall or roof colour, roof shape, "
        "door/window count or position, relative size, left/right "
        "position swap, or extra/missing buildings, path, fence or "
        "trees moved from the reference layout; a "
        "door, gate or window opening by itself, swinging both ways, "
        "changing hinge side, or changing open/closed state without a "
        "visible hand causing it; extra or missing arms or hands on "
        "any character (count them), or missing, merged or extra "
        "fingers on any visible hand; a prop the action says is held, "
        "carried or gripped when no hand visibly grips its handle or "
        "body, the hand is not in contact with it, or it floats beside "
        "or above the character held by nobody; a prop floating, "
        "flying, hovering or "
        "stuck to a wall/window/ceiling without a visible cause; a "
        "static camera when a move was planned, or a subject so small "
        "that the face and mouth cannot be read during speech; a dark, "
        "murky or blown-out exposure; an empty or near-empty room when "
        "a furnished interior was planned; furniture, layout or "
        "clothing colours changing between frames. "
        + physics_direction(shot, manifest, staging, speaking))


# --- Deterministic post-processing ---------------------------------------

def camera_filter(plan, width, height, duration):
    """ffmpeg filter executing the planned camera move on a rendered clip.

    The clip is scaled up by the move amount and a same-size window is
    cropped along a smooth path, so the delivered clip measurably moves
    even when the video model held a static frame.  Push-in is centred
    slightly high so faces are not cropped out.
    """
    movement = (plan or {}).get("movement", "push_in")
    duration = max(0.5, float(duration or 0.5))
    if movement == "static":
        return f"scale={width}:{height}:flags=lanczos,setsar=1"
    zoom = 1.12
    scaled_w = int(round(width * zoom / 2)) * 2
    scaled_h = int(round(height * zoom / 2)) * 2
    span_x = scaled_w - width
    span_y = scaled_h - height
    # progress 0..1 across the clip, eased so the move starts/stops gently
    p = f"(0.5-0.5*cos(PI*min(t/{duration:.3f},1)))"
    if movement == "push_in":
        x = f"{span_x / 2:.1f}*{p}"
        y = f"{span_y * 0.35:.1f}*{p}"
        # Start from the full frame: crop window shrinks is not possible,
        # so scale grows instead via zoompan-free two-step: use crop of
        # the scaled frame moving from corner-to-centre is a pan, not a
        # push.  A true push-in needs a growing scale; express it with
        # scale eval per frame then crop centre.
        return (
            f"scale=w='ceil({width}*(1+0.12*{p})/2)*2':"
            f"h='ceil({height}*(1+0.12*{p})/2)*2':eval=frame:flags=lanczos,"
            f"crop={width}:{height}:(in_w-out_w)/2:(in_h-out_h)*0.35,"
            f"setsar=1")
    if movement == "pull_back":
        q = f"(1-{p})"
        return (
            f"scale=w='ceil({width}*(1+0.12*{q})/2)*2':"
            f"h='ceil({height}*(1+0.12*{q})/2)*2':eval=frame:flags=lanczos,"
            f"crop={width}:{height}:(in_w-out_w)/2:(in_h-out_h)*0.35,"
            f"setsar=1")
    if movement == "pan_left":
        x = f"{span_x:.1f}*(1-{p})"
    else:  # pan_right / track
        x = f"{span_x:.1f}*{p}"
    y = f"{span_y * 0.35:.1f}"
    return (f"scale={scaled_w}:{scaled_h}:flags=lanczos,"
            f"crop={width}:{height}:x='{x}':y='{y}',setsar=1")


def exposure_filter(mean_luma, night=False):
    """Correct measured exposure toward a readable mid-bright range.

    mean_luma is the average Y (0-255) sampled across the clip.  Night
    scenes are only lifted when they are crushed to near-black.
    """
    try:
        value = float(mean_luma)
    except (TypeError, ValueError):
        return ""
    if not math.isfinite(value):
        return ""
    target = 82.0 if night else 122.0
    floor = 42.0 if night else 104.0
    if floor <= value <= (150.0 if night else 168.0):
        return ""
    # eq brightness is additive in [-1, 1]; gamma lifts shadows.
    delta = max(-0.12, min(0.16, (target - value) / 255.0))
    gamma = 1.0
    if value < floor:
        gamma = max(1.0, min(1.35, 1.0 + (floor - value) / 220.0))
    elif value > 168.0 and not night:
        gamma = 0.94
    return (f"eq=brightness={delta:.3f}:gamma={gamma:.3f}:"
            f"saturation=1.04")


def parse_mean_luma(ffmpeg_stderr):
    values = [float(v) for v in
              re.findall(r"YAVG=([\d.]+)", str(ffmpeg_stderr or ""))]
    return sum(values) / len(values) if values else None


def finish_filter(plan, width, height, duration, mean_luma=None,
                  night=False):
    """Camera move + exposure + mild sharpening for one rendered clip."""
    parts = [camera_filter(plan, width, height, duration)]
    exposure = exposure_filter(mean_luma, night)
    if exposure:
        parts.append(exposure)
    parts.append("unsharp=5:5:0.55:5:5:0.0")
    return ",".join(parts)


def export_dimensions(width, height):
    """Delivery size: a gentle lanczos upscale of the model render.

    Rendering larger costs GPU memory the 24GB machine does not have;
    upscaling the finished clip is free and keeps faces/texture crisper
    on phones than delivering the raw model size.
    """
    short = min(width, height)
    target_short = min(720, max(short, round(short * 1.25 / 2) * 2))
    scale = target_short / short
    return (int(round(width * scale / 2)) * 2,
            int(round(height * scale / 2)) * 2)


# --- Spoken/sung line scheduling ------------------------------------------

def schedule_lines(cues, clips, duration, min_gap=0.35, beat_seconds=None):
    """Place verified line clips without overlap, on a musical grid.

    cues: planned cue dicts with time_seconds.  clips: measured
    {begin, end} lyric offsets inside each clip.  Returns a list of
    (place_at, begin, end) absolute times.  Raises ValueError when the
    lines cannot fit: overlapping lines are never silently produced by
    clamping the last line backwards over the previous one.
    """
    if len(cues) != len(clips):
        raise ValueError("Every spoken line needs a measured clip.")
    placed, cursor = [], 0.0
    for cue, info in zip(cues, clips):
        begin, end = float(info["begin"]), float(info["end"])
        if end <= begin:
            raise ValueError("A spoken line clip has no usable duration.")
        start = max(float(cue.get("time_seconds") or 0.0), cursor)
        if beat_seconds and beat_seconds > 0:
            # Snap the phrase start up to the next beat so lines land
            # like a poem/song instead of at arbitrary offsets, while
            # never moving a line earlier into the previous one.
            beat = float(beat_seconds)
            start = math.ceil((start - 1e-6) / beat) * beat
            if start < cursor:
                start = math.ceil((cursor - 1e-6) / beat) * beat
        place_at = max(0.0, start - begin)
        line_begin, line_end = place_at + begin, place_at + end
        if line_end > float(duration) + 1e-6:
            raise ValueError(
                "The spoken/sung lines need more time than the video "
                f"allows (a line would end at {line_end:.2f}s of "
                f"{float(duration):.2f}s with a {min_gap:.2f}s phrase "
                "gap). Request a longer video or shorter lines; lines "
                "were not overlapped to force a fit.")
        placed.append((place_at, line_begin, line_end))
        cursor = line_end + min_gap
    return placed


def validate_intervals(intervals, min_gap=0.0):
    """Return a list of overlap problems in (begin, end) intervals."""
    problems, previous_end = [], None
    for index, (begin, end) in enumerate(intervals):
        if end <= begin:
            problems.append(f"line {index + 1} ends before it starts")
        if previous_end is not None and begin < previous_end + min_gap:
            problems.append(
                f"line {index + 1} starts at {begin:.2f}s before the "
                f"previous line plus {min_gap:.2f}s gap ends "
                f"({previous_end + min_gap:.2f}s)")
        previous_end = max(previous_end or end, end)
    return problems


def fit_schedule(cues, clips, duration, min_gap=0.35, beat_seconds=None,
                 max_tempo=1.25):
    """Schedule lines, tempo-fitting them if they slightly overflow.

    Returns (schedule, tempo).  A modest uniform tempo increase keeps
    the musical phrasing and phrase gaps intact; overlapping lines or
    clamping the last line backwards are never used.  Raises ValueError
    when even the maximum tempo cannot fit the lines.
    """
    try:
        return schedule_lines(cues, clips, duration, min_gap,
                             beat_seconds), 1.0
    except ValueError:
        pass
    # Beat snapping is a nicety; drop it before touching tempo.
    try:
        return schedule_lines(cues, clips, duration, min_gap, None), 1.0
    except ValueError:
        pass
    first = min(float(c.get("time_seconds") or 0.0) for c in cues)
    for tempo in (1.05, 1.10, 1.15, 1.20, 1.25):
        if tempo > max_tempo:
            break
        scaled_cues = [{**c, "time_seconds":
                        first + (float(c.get("time_seconds") or 0.0)
                                 - first) / tempo} for c in cues]
        scaled_clips = [{"begin": float(i["begin"]) / tempo,
                         "end": float(i["end"]) / tempo} for i in clips]
        try:
            return (schedule_lines(scaled_cues, scaled_clips, duration,
                                   min_gap, None), tempo)
        except ValueError:
            continue
    raise ValueError(
        "The spoken/sung lines need more time than the video allows "
        f"even at {max_tempo:.2f}x tempo with a {min_gap:.2f}s phrase "
        "gap. Request a longer video or shorter lines; lines were not "
        "overlapped to force a fit.")


_DEFECT_PATTERNS = (
    (r"\banother identical\b", "duplicate prop described"),
    (r"\bsecond identical\b", "duplicate prop described"),
    (r"\btwo identical\b", "duplicate prop described"),
    (r"\bduplicate\b(?!\s*(?:is\s+)?(?:absent|none|not))", "duplicate described"),
    (r"\b(?:water|splash\w*|puddle|pool)\b[^.]{0,40}\b(?:inside|indoors|on the floor|in the room)\b",
     "indoor water described"),
    (r"\bdoor\b[^.]{0,40}\b(?:opens itself|swings? (?:back|both)|open on its own)\b",
     "self-opening door described"),
    (r"\b(?:floating|hovering|stuck (?:to|on) (?:the )?(?:window|wall|ceiling))\b",
     "gravity/contact violation described"),
    (r"\bgarbled (?:text|letters|words)\b", "garbled text described"),
)


def review_contradictions(reason, instruction=""):
    """Defects a reviewer described while still passing the media.

    Vision models sometimes narrate a defect and approve anyway; a pass
    whose own evidence describes a defect is not a pass.
    """
    text = str(reason or "").lower()
    found = []
    # Expected prop colours come from the review instruction itself
    # ("more than one copy of red ball, ..."): evidence naming that prop
    # in another colour / multicoloured contradicts a pass.
    colours = ("red", "blue", "green", "yellow", "orange", "purple",
               "pink", "white", "black", "brown", "grey", "gray", "gold",
               "silver", "multicolored", "multicoloured", "multi-colored",
               "multi-coloured", "patterned", "striped", "polka-dot")
    match = re.search(r"copy of ([^,(]+)", str(instruction or "").lower())
    if match:
        for name in re.split(r",|\band\b", match.group(1)):
            words = name.strip().split()
            if len(words) < 2 or words[0] not in colours:
                continue
            expected, head = words[0], words[-1]
            for colour in colours:
                if colour == expected:
                    continue
                if re.search(r"\b" + re.escape(colour) +
                             r"(?:[/\- ]\w+)?\s+" + re.escape(head) + r"\b", text):
                    found.append(f"prop colour mismatch described ({colour} {head}, expected {expected})")
                    break
            if re.search(r"\b" + re.escape(head) + r"\b[^.]{0,30}\b(?:multicolou?red|patterned|striped)\b", text):
                found.append("prop pattern mismatch described")
    if re.search(r"\brain\b[^.]{0,40}\b(?:inside|indoors|in the room|on the (?:floor|walls?|ceiling))\b", text) and not re.search(r"\b(?:no|not|never|without)\b[^.]{0,30}\brain\b", text):
        found.append("rain inside described")
    if re.search(r"\b(?:blue sky|sunshine|sunbeams?|sunny)\b", text) and re.search(r"overcast|no blue sky|no sunshine", str(instruction or "").lower()):
        # Only a contradiction when evidence asserts it without negation.
        for m in re.finditer(r"\b(?:blue sky|sunshine|sunbeams?|sunny)\b", text):
            before = text[max(0, m.start()-30):m.start()]
            if not re.search(r"\b(no|not|never|without)\b[^.]*$", before):
                found.append("sunshine described in an overcast shot")
                break
    for pattern, label in _DEFECT_PATTERNS:
        for match in re.finditer(pattern, text):
            before = text[max(0, match.start() - 24):match.start()]
            if re.search(r"\b(no|not|never|without|none)\b[^.]*$", before):
                continue
            found.append(label)
            break
    return found


def reference_copy_reason(scene_path, reference_paths, threshold=14.0):
    """Deterministic near-duplicate check: scene vs each reference.

    A scene that merely re-renders a reference sheet (same pose,
    composition and plain/black background) has a very small mean
    absolute pixel difference from that reference at thumbnail
    scale, whatever a vision reviewer claims. Returns a named
    defect string, or "" when no reference is near-duplicated.
    Generic: no character, story or prop is assumed.
    """
    try:
        from PIL import Image
    except Exception:
        return ""
    def thumb(path):
        with Image.open(path) as image:
            return list(image.convert("L").resize((32, 32)).getdata())
    try:
        scene = thumb(scene_path)
    except Exception:
        return ""
    for reference in reference_paths or []:
        try:
            other = thumb(reference)
        except Exception:
            continue
        diff = sum(abs(a - b) for a, b in zip(scene, other)) / len(scene)
        if diff < threshold:
            return ("reference-copy defect: scene is a near-duplicate "
                    "of a reference image (same pose/composition/"
                    f"background, mean pixel diff {diff:.1f}); a new "
                    "pose, action, setting and framing are required, "
                    "with the named location and props visible")
    return ""
