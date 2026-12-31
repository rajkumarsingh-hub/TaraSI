"""Generic story / world / quality core shared by Tara's visual styles.

One core, many renderers: a story arc planner, a world bible (places and
objects sized in character-height units), a character bible, scene
composition, continuity locks and quality gates.  Comic book and stick
figure are implemented and verified on this core now; cartoon, cinematic,
whiteboard, explainer, line-art, clay and photoreal styles plug into the
same ``StyleRenderer`` interface and prompt/quality blocks when wired.

Driven only by the user brief, selected character data and screen
settings -- no story-, character- or prop-specific instructions.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# --- story arc -----------------------------------------------------------
ARC_ROLES = ("hook", "problem", "effort", "turn", "resolution", "moral")
_ROLE_EMOTION = {"hook": "happy", "problem": "sad", "effort": "neutral",
                 "turn": "surprised", "resolution": "happy", "moral": "happy"}
_ROLE_CAMERA = {"hook": "slow push-in", "problem": "gentle pan following the subject",
                "effort": "tracking move with the action",
                "turn": "push-in to the turning point",
                "resolution": "slow pull-back revealing the place",
                "moral": "calm wide shot, slow zoom-out"}


def arc_roles(count):
    """Arc role per scene for ``count`` scenes (any length >= 1)."""
    if count <= 0:
        return []
    if count == 1:
        return ["hook"]
    if count == 2:
        return ["hook", "resolution"]
    if count == 3:
        return ["hook", "problem", "resolution"]
    if count == 4:
        return ["hook", "problem", "effort", "resolution"]
    if count == 5:
        return ["hook", "problem", "effort", "turn", "resolution"]
    roles = ["hook", "problem"] + ["effort"] * (count - 5) + \
        ["turn", "resolution", "moral"]
    return roles[:count]


# --- world bible ---------------------------------------------------------
# Object sizes in character heights (H = 1.0): the proportion contract
# every renderer must honour, drawn or generated.
OBJECT_SIZES = {
    "character": 1.0, "door_height": 1.16, "door_width": 0.38,
    "house_wall_height": 1.52, "house_peak_height": 2.28,
    "house_width": 1.86, "window_height": 0.52,
    "tree_height": 2.62, "tree_canopy_width": 1.52,
    "shoulder_width": 0.44, "umbrella_canopy_width": 0.92,
    "basket_width": 0.42, "ball_diameter": 0.30, "bench_height": 0.36,
    "fence_height": 0.34, "stall_counter_height": 0.52,
}

PLACE_LAYERS = {
    "village": ("layered hills and drifting clouds",
                "detailed houses with tiled roofs, doors, lit windows, "
                "mature trees, picket fence",
                "winding stone path, grass, flowers, bushes"),
    "house": ("sky and distant hills", "the house with garden and tree",
              "path, grass, flowers"),
    "market": ("sky and rooftops", "stalls with striped awnings and produce",
               "path, baskets, crates"),
    "school": ("sky and hills", "school building, flag pole, tree",
               "path, grass, flowers"),
    "temple": ("sky and hills", "temple with stepped tower, pillars, trees",
               "path, lamps, flowers"),
    "city": ("sky and distant towers", "buildings with many windows, street trees",
             "pavement, planters"),
    "river": ("hills and clouds", "arched bridge, bank trees and house",
              "river with reflections and ripples"),
    "farm": ("hills and clouds", "farmhouse and mature tree",
             "crop rows, path, grass"),
}


@dataclass
class WorldBible:
    place: str = "village"
    palette: str = "warm natural colours"
    lighting: str = "bright readable daylight"
    weather: str = ""
    time_of_day: str = ""
    objects: dict = field(default_factory=lambda: dict(OBJECT_SIZES))

    def layers(self):
        return PLACE_LAYERS.get(self.place, PLACE_LAYERS["village"])


@dataclass
class CharacterBible:
    name: str
    identity: str = ""       # face/hair/age from selected gallery character
    clothing: str = ""
    voice: str = ""
    source: str = "gallery"  # gallery | stick_cast | brief

    def lock(self):
        parts = [p for p in (self.identity, self.clothing) if p]
        return f"{self.name}: " + ("; ".join(parts) if parts else
                                   "same face, hair, clothing and proportions in every scene")


@dataclass
class SceneBeat:
    narration: str
    arc_role: str = "hook"
    action: str = "stand"
    emotion: str = "neutral"
    place: str = "village"
    prop: str = ""
    weather: str = ""
    time_of_day: str = ""

    @property
    def camera(self):
        return _ROLE_CAMERA.get(self.arc_role, "gentle push-in")

    def composition(self):
        bg, mid, fg = PLACE_LAYERS.get(self.place, PLACE_LAYERS["village"])
        return (f"Background: {bg}. Mid-ground: {mid}. Foreground: {fg}. "
                f"Subject on a rule-of-thirds focal point, head clear of the "
                f"horizon, full body visible with breathing room. "
                f"Camera: {self.camera} with parallax between layers.")


def plan_arc(beats):
    """Assign arc roles/emotions to narration beats (list of dicts/str)."""
    roles = arc_roles(len(beats))
    out = []
    for beat, role in zip(beats, roles):
        if isinstance(beat, str):
            beat = {"narration": beat}
        out.append(SceneBeat(
            narration=str(beat.get("narration") or ""),
            arc_role=role,
            action=str(beat.get("action") or "stand"),
            emotion=str(beat.get("emotion") or _ROLE_EMOTION[role]),
            place=str(beat.get("place") or "village"),
            prop=str(beat.get("prop") or ""),
            weather=str(beat.get("weather") or ""),
            time_of_day=str(beat.get("time_of_day") or "")))
    return out


# --- continuity + quality gates ------------------------------------------
CONTINUITY_LOCKS = (
    "same character identity, clothing and proportions in every scene",
    "same houses/buildings: count, position, colours, roof and doors unchanged",
    "exactly one of each named prop, canonical colour, held or resting as stated",
    "weather outdoors only; rain never inside a room",
    "door/prop state changes only by a visible cause, then stays",
    "no extra characters, animals or objects beyond the cast and plan",
)

QUALITY_GATES = (
    "proportion: door a little taller than the character, house peak over "
    "twice character height, tree two to three times character height",
    "identity: selected character recognisable, no substitute character",
    "anatomy: exactly two arms/hands, fingers complete, held prop gripped",
    "prop count/colour exact; no duplication or floating props",
    "weather boundary respected; lighting matches time of day",
    "no panels, bubbles, captions, lettering or garbled text",
    "no scene copying the character reference pose/framing",
    "emotion and action match the story beat; movement is meaningful",
    "narration lines complete, in order, never overlapping",
)


def quality_issues(beats, cast_names=None):
    """Plan-level gate: arc coverage, cast, narration completeness."""
    issues = []
    if not beats:
        return ["story plan has no scenes"]
    roles = [b.arc_role for b in beats]
    if len(beats) >= 4 and "problem" not in roles:
        issues.append("story arc has no problem beat")
    if len(beats) >= 3 and "resolution" not in roles:
        issues.append("story arc has no resolution beat")
    for i, beat in enumerate(beats):
        if not beat.narration.strip():
            issues.append(f"scene {i + 1} has no narration")
        if beat.prop and beat.action in ("stand",) and beat.prop == "umbrella":
            issues.append(f"scene {i + 1}: umbrella must be held, not standing")
    if cast_names is not None and not [c for c in cast_names if str(c).strip()]:
        issues.append("story plan has no cast")
    return issues


# --- style renderer interface --------------------------------------------
@dataclass
class StyleRenderer:
    style: str
    kind: str                # drawn | generated_stills | generated_video
    implemented: bool        # wired + verified in Tara now
    narration_only: bool = True
    lip_sync: bool = False


STYLE_RENDERERS = {
    "stick_figure": StyleRenderer("stick_figure", "drawn", True),
    "comic_book": StyleRenderer("comic_book", "generated_stills", True),
    "cartoon": StyleRenderer("cartoon", "generated_video", False, False, True),
    "cinematic": StyleRenderer("cinematic", "generated_video", False, False, True),
    "whiteboard": StyleRenderer("whiteboard", "drawn", False),
    "animated_explainer": StyleRenderer("animated_explainer", "generated_stills", False),
    "line_art": StyleRenderer("line_art", "generated_stills", False),
    "claymation": StyleRenderer("claymation", "generated_video", False, False, True),
    "photorealistic": StyleRenderer("photorealistic", "generated_video", False, False, True),
}


def proportion_prompt():
    """Proportion contract as prompt text for generated styles (comic)."""
    return (
        "PROPORTIONS (character height = 1 unit): door 1.16 units tall and "
        "0.38 wide; house wall 1.52, roof peak 2.28, house width 1.86; "
        "mature tree 2.62 tall with 1.52-wide layered canopy on a tapered "
        "trunk with branches; umbrella canopy 0.92 wide, segmented with "
        "ribs and scalloped edge, curved handle gripped in the hand; "
        "basket 0.42 wide. Never draw the character taller than a door, "
        "never shrink houses or trees to toy size."
    )


def world_prompt(world, characters, beat):
    """Shared world/character/composition block for generated styles."""
    locks = "; ".join(CONTINUITY_LOCKS)
    cast = " | ".join(c.lock() for c in characters) or "listed cast only"
    return (
        f"WORLD: {world.place}, {world.palette}, {world.lighting}"
        + (f", weather {world.weather}" if world.weather else "")
        + (f", {world.time_of_day}" if world.time_of_day else "")
        + f". {beat.composition()} Story beat: {beat.arc_role}, "
        f"emotion {beat.emotion}, action {beat.action}"
        + (f", exactly one {beat.prop}" if beat.prop else "")
        + f". CAST LOCK: {cast}. CONTINUITY: {locks}. {proportion_prompt()}"
    )
