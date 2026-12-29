"""Generic, data-driven place design for scene prompts.

One shared library of standard place designs, consumed by planner
expansion (``prompt_quality``), scene production (``scene_world``) and
character guidance enrichment (``character_video``).  Everything here is
inferred from the place the brief/UI settings name -- never from a
particular story, character or rhyme.  A named-but-sparse place gets a
complete, recognisable, count-stable design; brief-named objects always
win and are never duplicated.  Cast is never invented: public and
worship places are architecture and furnishings only unless the brief
explicitly asks for more people.

Worship entries are deliberately respectful and architectural: entrance,
courtyard/veranda, hall, pillars, windows, lamps and seating/floor area
only.  No ritual, clergy, congregation, symbol or sacred text is ever
invented, iconography is never mixed between religions, and an
unspecified "place of worship" stays a neutral hall/courtyard without
assigning a religion.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class PlaceSpec:
    """Standard design for one kind of place."""

    id: str
    name: str
    aliases: tuple
    kind: str  # "indoor" | "semi_open" | "outdoor"
    anchors: tuple  # fixed layout zones, in staging order
    objects: tuple  # standard furnishings/features, count-stable
    lighting: str  # practical source; face fill is added generically
    camera: str  # subject zone, entrance path, background depth
    public: bool = False  # closed-cast + plain-surface rules apply
    worship: bool = False
    weather_note: str = ""  # place-specific addition to the kind rule


def _p(id, name, aliases, kind, anchors, objects, lighting, camera,
       public=False, worship=False, weather_note=""):
    return PlaceSpec(id, name, tuple(aliases), kind, tuple(anchors),
                     tuple(objects), lighting, camera, public, worship,
                     weather_note)


_PLACES = (
    # --- Home -------------------------------------------------------
    _p("bedroom", "bedroom", ("bedroom", "bedchamber", "child's bedroom",
       "kids bedroom"), "indoor",
       ("window centred on the back wall", "door on the right-hand wall",
        "bed along the left wall", "clear floor centre"),
       ("bed", "bedside table", "lamp", "wardrobe", "rug", "shelf",
        "window", "curtains"),
       "soft daylight from the window, warm bedside lamp at night",
       "subject in the clear floor centre or beside the bed, entrance "
       "through the side door, window and wardrobe giving background depth"),
    _p("living_room", "living room", ("living room", "sitting room",
       "lounge", "drawing room"), "indoor",
       ("window with curtains on the back wall", "door on the side wall",
        "seating grouped around a low table", "rug in the centre"),
       ("sofa", "table", "rug", "lamp", "shelf", "window", "curtains"),
       "bright even daylight from the window, floor lamp in the evening",
       "subject by the seating group, entrance through the side door, "
       "window wall behind for depth"),
    _p("kitchen", "kitchen", ("kitchen", "kitchenette"), "indoor",
       ("counter run along the back wall", "sink under the window",
        "door on the side wall", "clear floor centre"),
       ("counter", "stove", "sink", "table", "chair", "shelf", "window"),
       "bright task light over the counter plus window daylight",
       "subject at the counter or table, entrance through the side door, "
       "counter run and window behind for depth"),
    _p("dining_room", "dining room", ("dining room", "dining area"),
       "indoor",
       ("window on the back wall", "door on the side wall",
        "dining table in the centre", "sideboard against a wall"),
       ("table", "chair", "sideboard", "lamp", "rug", "window"),
       "warm even light from a pendant lamp and the window",
       "subject at the table, entrance through the side door, window "
       "and sideboard behind for depth"),
    _p("bathroom", "bathroom", ("bathroom", "washroom", "shower room"),
       "indoor",
       ("basin and mirror on one wall", "bath or shower along the back "
        "wall", "small frosted window high on a wall", "door on the "
        "side wall"),
       ("sink", "mirror", "cabinet", "towel rail", "window"),
       "bright even light with no harsh mirror glare",
       "subject by the basin, entrance through the side door, tiled "
       "back wall behind for depth"),
    _p("study", "study", ("study", "study room", "home office"), "indoor",
       ("desk by the window", "bookshelf along a side wall",
        "door on the opposite wall", "clear floor centre"),
       ("desk", "chair", "bookshelf", "lamp", "rug", "window"),
       "window daylight with a desk lamp filling the face",
       "subject at the desk, entrance through the door, bookshelf and "
       "window behind for depth"),
    _p("playroom", "playroom", ("playroom", "nursery", "kids room",
       "child's room", "children's room"), "indoor",
       ("window on the back wall", "door on the side wall",
        "low shelves along a wall", "play mat in the centre"),
       ("low shelf", "toy storage", "play mat", "small table", "chair",
        "rug", "window"),
       "bright soft daylight from the window",
       "subject on or beside the play mat, entrance through the side "
       "door, shelves and window behind for depth"),
    _p("hallway", "hallway", ("hallway", "corridor", "passageway"),
       "indoor",
       ("doors along both side walls", "runner rug down the centre",
        "window or doorway at the far end"),
       ("runner rug", "wall lamp", "small table", "picture frames"),
       "even light from wall lamps and the far doorway",
       "subject on the runner rug, entrance from a side door, the "
       "hallway receding behind for depth"),
    _p("balcony", "balcony", ("balcony", "terrace"), "semi_open",
       ("railing along the open edge", "sliding door to the interior",
        "potted plants by the railing", "view beyond the railing"),
       ("railing", "potted plants", "small chair", "small table",
        "sliding door"),
       "open daylight with the face filled from the interior side",
       "subject between the sliding door and the railing, entrance "
       "from the interior, the view beyond the railing for depth"),
    _p("courtyard", "courtyard", ("courtyard", "veranda", "verandah",
       "porch", "house courtyard"), "semi_open",
       ("open sky over the centre", "covered veranda edge on one side",
        "doors to the rooms under the cover", "tree or plant pots at "
        "the edge"),
       ("veranda roof edge", "steps", "potted plants", "door", "tree"),
       "daylight in the open centre, soft shade under the veranda",
       "subject crossing between the covered edge and the open centre, "
       "entrance through a room door, walls and tree behind for depth"),
    # --- Public / work ---------------------------------------------
    _p("classroom", "classroom", ("classroom", "schoolroom"), "indoor",
       ("plain board on the front wall", "windows along one side wall",
        "rows of desks facing the board", "door at the back"),
       ("desk", "chair", "board", "bookshelf", "window"),
       "bright window daylight with face fill from the board side",
       "subject in the aisle or at a desk, entrance through the back "
       "door, desk rows and board behind for depth", public=True),
    _p("school", "school", ("school", "school building"), "indoor",
       ("entrance steps and doorway", "corridor with classroom doors",
        "windows along one side", "notice area with plain surfaces"),
       ("entrance door", "steps", "bench", "windows", "plain board"),
       "bright daylight from the corridor windows",
       "subject by the entrance or in the corridor, entrance through "
       "the main door, corridor and doors receding behind for depth",
       public=True),
    _p("library", "library", ("library", "reading room"), "indoor",
       ("bookshelves forming aisles", "reading tables in the centre",
        "windows on the back wall", "door on the side wall"),
       ("bookshelf", "table", "chair", "lamp", "window"),
       "soft window daylight with reading lamps",
       "subject at a reading table or in an aisle, entrance through "
       "the side door, shelf aisles behind for depth", public=True),
    _p("office", "office", ("office", "workspace"), "indoor",
       ("window wall at the back", "desks in the centre",
        "door on the side wall", "shelf along a wall"),
       ("desk", "chair", "shelf", "lamp", "window"),
       "even bright light plus window daylight, screens blank or off",
       "subject at a desk, entrance through the side door, window "
       "wall behind for depth", public=True),
    _p("workshop", "workshop", ("workshop", "work bench area"), "indoor",
       ("workbench along the back wall", "tool shelf on a side wall",
        "window above the bench", "door on the opposite wall"),
       ("bench", "shelf", "cabinet", "stool", "window"),
       "bright task light over the bench plus window daylight",
       "subject at the bench, entrance through the door, bench and "
       "shelves behind for depth"),
    _p("shop", "shop", ("shop", "store", "small shop"), "indoor",
       ("counter across the middle", "shelves along the back wall",
        "window front beside the door", "clear floor before the counter"),
       ("counter", "shelf", "window", "door"),
       "bright even interior light with daylight from the window front",
       "subject before the counter, entrance through the shop door, "
       "shelves behind the counter for depth", public=True),
    _p("market", "market", ("market", "market square", "bazaar",
       "market stall"), "semi_open",
       ("stalls with awnings along both sides", "clear lane down the "
        "centre", "crates by the stalls", "plain shopfronts behind"),
       ("stall", "awning", "crates", "counter"),
       "daylight with soft shade under the awnings",
       "subject in the lane beside a stall, entrance along the lane, "
       "stalls receding behind for depth", public=True),
    _p("restaurant", "restaurant", ("restaurant", "cafe", "café",
       "coffee shop", "eatery"), "indoor",
       ("tables with chairs across the floor", "counter at the back",
        "window front on one side", "door beside the window"),
       ("table", "chair", "counter", "lamp", "window"),
       "warm pendant lamps plus window daylight",
       "subject at a table, entrance through the front door, counter "
       "and window front behind for depth", public=True),
    _p("hospital", "hospital", ("hospital", "clinic", "hospital room",
       "clinic room"), "indoor",
       ("bed or examination couch along a wall", "window on the back "
        "wall", "door on the side wall", "cabinet by the bed"),
       ("bed", "side table", "cabinet", "chair", "window"),
       "bright clean even light, face clearly readable",
       "subject beside the bed, entrance through the side door, "
       "window and cabinet behind for depth", public=True),
    # --- Worship (architecture only, respectful) ---------------------
    _p("temple", "temple", ("temple", "mandir"), "semi_open",
       ("entrance threshold", "open courtyard", "covered hall with "
        "pillars", "focal area at the far end of the hall only as the "
        "brief names it"),
       ("entrance threshold", "courtyard", "pillars", "windows",
        "lamps", "seating floor area"),
       "soft daylight in the courtyard, calm even light in the hall",
       "subject in the courtyard or hall at a respectful distance, "
       "entrance through the threshold, pillars and hall behind for "
       "depth", public=True, worship=True,
       weather_note="the covered hall interior stays dry"),
    _p("mosque", "mosque", ("mosque", "masjid"), "semi_open",
       ("entrance threshold", "open courtyard", "prayer hall with "
        "pillars", "focal wall at the far end only as the brief names it"),
       ("entrance threshold", "courtyard", "pillars", "windows",
        "plain carpet", "lamps"),
       "calm even hall light, daylight in the courtyard",
       "subject in the courtyard or hall at a respectful distance, "
       "entrance through the threshold, pillars and hall behind for "
       "depth", public=True, worship=True,
       weather_note="the covered hall interior stays dry"),
    _p("church", "church", ("church", "chapel"), "indoor",
       ("entrance at one end", "central aisle", "seating rows on both "
        "sides", "focal area at the far end only as the brief names it",
        "tall windows along the side walls"),
       ("aisle", "bench seating", "tall windows", "pillars", "lamps"),
       "soft window daylight, face readable in the aisle",
       "subject in the aisle or a seating row at a respectful "
       "distance, entrance through the main door, aisle and windows "
       "behind for depth", public=True, worship=True),
    _p("gurudwara", "gurudwara", ("gurudwara", "gurdwara"), "semi_open",
       ("entrance threshold", "open courtyard", "hall with pillars",
        "focal area at the far end only as the brief names it",
        "seating floor area"),
       ("entrance threshold", "courtyard", "pillars", "windows",
        "lamps", "seating floor area"),
       "calm even light in the hall, daylight in the courtyard",
       "subject in the courtyard or hall at a respectful distance, "
       "entrance through the threshold, pillars and hall behind for "
       "depth", public=True, worship=True,
       weather_note="the covered hall interior stays dry"),
    _p("place_of_worship", "place of worship",
       ("place of worship", "prayer hall", "house of worship"),
       "semi_open",
       ("entrance threshold", "courtyard or veranda", "calm hall with "
        "pillars", "seating or floor area", "windows along the walls"),
       ("entrance threshold", "veranda", "pillars", "windows", "lamps",
        "seating floor area"),
       "soft daylight, calm even light in the hall",
       "subject in the courtyard or hall at a respectful distance, "
       "entrance through the threshold, pillars and hall behind for "
       "depth", public=True, worship=True,
       weather_note="the covered hall interior stays dry"),
    # --- Settlements / streets --------------------------------------
    _p("city_street", "city street", ("city street", "busy street",
       "main street", "street", "roadside", "pavement", "sidewalk"),
       "outdoor",
       ("pavement along one side", "road edge beside the pavement",
        "building fronts with plain shopfronts", "streetlight"),
       ("pavement", "road", "building fronts", "streetlight", "tree"),
       "daylight, or streetlight pools at night with the face readable",
       "subject on the pavement, entrance along the pavement, building "
       "fronts and street receding behind for depth", public=True),
    _p("urban_neighbourhood", "urban neighbourhood",
       ("urban neighbourhood", "urban neighborhood", "city neighbourhood",
        "city neighborhood", "apartment block", "housing block"),
       "outdoor",
       ("houses or apartment fronts along the street", "narrow street "
        "in the centre", "small plain shops", "trees and poles"),
       ("building fronts", "street", "plain shopfronts", "trees",
        "streetlight"),
       "daylight with building shade, face filled from the open side",
       "subject on the street edge, entrance along the street, "
       "building fronts behind for depth", public=True),
    _p("semi_urban_neighbourhood", "semi-urban neighbourhood",
       ("semi-urban neighbourhood", "semi-urban neighborhood",
        "semi urban neighbourhood", "semi urban neighborhood",
        "small town street", "town lane"), "outdoor",
       ("houses with verandas along a lane", "small plain shops",
        "trees between the houses", "open ground at the far end"),
       ("houses", "lane", "plain shopfronts", "trees", "poles"),
       "open daylight, soft shade from trees and verandas",
       "subject in the lane, entrance along the lane, houses and "
       "trees behind for depth", public=True),
    _p("village", "village", ("village", "village lane"), "outdoor",
       ("lane through the centre", "houses with doors and verandas "
        "along the lane", "large tree beside the lane", "field edge "
        "in the background"),
       ("lane", "houses", "verandas", "large tree", "fence"),
       "morning or evening daylight, face filled from the open sky",
       "subject in the lane, entrance along the lane, houses, tree "
       "and field edge behind for depth", public=True),
    # --- Nature / open ----------------------------------------------
    _p("park", "park", ("park", "public park"), "outdoor",
       ("path through the centre", "grass on both sides", "trees",
        "bench beside the path"),
       ("path", "grass", "trees", "bench"),
       "daylight with dappled shade, face readable",
       "subject on the path, entrance along the path, trees and grass "
       "behind for depth", public=True),
    _p("playground", "playground", ("playground", "play area",
       "schoolyard"), "outdoor",
       ("open ground in the centre", "play equipment at the edges only "
        "as the brief names it", "fence or trees around", "path in"),
       ("open ground", "path", "fence", "trees", "bench"),
       "bright daylight, face filled from the open sky",
       "subject in the open ground, entrance along the path, fence "
       "and trees behind for depth", public=True),
    _p("garden", "garden", ("garden", "flower garden", "back garden"),
       "outdoor",
       ("path through the centre", "flower beds on both sides",
        "fence or hedge around", "tree or bench at the back"),
       ("path", "flowers", "plants", "fence", "tree", "bench"),
       "daylight with soft shade, face readable",
       "subject on the path, entrance along the path, beds and tree "
       "behind for depth"),
    _p("farm", "farm", ("farm", "field", "farmland", "crop field",
       "paddy field"), "outdoor",
       ("crop rows or open field", "path along the edge", "tree at "
        "the corner", "fence or hedge at the far edge"),
       ("field", "path", "tree", "fence"),
       "open daylight under a clear sky gradient",
       "subject on the path at the field edge, entrance along the "
       "path, field and tree behind for depth"),
    _p("forest", "forest", ("forest", "woods", "woodland", "jungle"),
       "outdoor",
       ("path or clearing in the centre", "trees on both sides",
        "undergrowth at the edges", "canopy overhead"),
       ("path", "trees", "undergrowth", "rocks"),
       "dappled shade with a clear fill on the face",
       "subject in the clearing, entrance along the path, trees "
       "behind for depth"),
    _p("river", "river", ("river", "lake", "pond", "riverbank",
       "river bank", "lakeside", "stream"), "outdoor",
       ("bank or shore in the foreground", "water surface beyond it",
        "reeds or rocks at the waterline", "tree on the bank"),
       ("bank", "water", "reeds", "rocks", "tree"),
       "daylight with reflections off the water, face filled",
       "subject on the bank, entrance along the bank, water and far "
       "shore behind for depth",
       weather_note="the water stays in its bed or basin and moves "
       "with its flow direction; splashes only at a point of contact"),
    _p("beach", "beach", ("beach", "shore", "seashore", "seaside",
       "coast"), "outdoor",
       ("sand in the foreground", "waterline with waves advancing and "
        "retreating", "sea beyond", "rocks at one side"),
       ("sand", "waterline", "waves", "rocks"),
       "bright daylight with face fill against the backlight",
       "subject on the sand near the waterline, entrance along the "
       "shore, sea behind for depth", public=True,
       weather_note="the wet sand band stays at the waterline; waves "
       "advance and retreat in one rhythm"),
    _p("mountains", "mountains", ("mountains", "mountain", "hills",
       "hillside", "hill"), "outdoor",
       ("slope or path in the foreground", "rocks and trees on the "
        "slope", "distant peaks", "open sky"),
       ("path", "rocks", "trees", "distant peaks"),
       "clear daylight, face filled from the open sky",
       "subject on the path, entrance along the path, slope and peaks "
       "behind for depth",
       weather_note="mist, when stated, stays in the background "
       "valleys and never hides the subject"),
    _p("station", "station", ("station", "railway station", "platform",
       "station platform", "train station"), "semi_open",
       ("platform along one side", "track beside the platform edge",
        "roof canopy over the platform", "pillars and a bench",
        "plain board with no lettering"),
       ("platform", "track", "canopy", "pillars", "bench"),
       "daylight with soft shade under the canopy",
       "subject on the platform, entrance along the platform, track "
       "and canopy pillars behind for depth", public=True),
    _p("bridge", "bridge", ("bridge", "footbridge"), "outdoor",
       ("deck through the centre", "railings on both sides",
        "water or ground below", "far bank at the end"),
       ("deck", "railings", "supports"),
       "open daylight, face filled from the sky",
       "subject on the deck, entrance from one end, railings and far "
       "bank behind for depth", public=True,
       weather_note="water below flows in one direction under the deck"),
    _p("harbour", "harbour", ("harbour", "harbor", "port", "dock",
       "quay", "jetty"), "outdoor",
       ("quay or jetty in the foreground", "water beyond the edge",
        "mooring posts along the edge", "plain waterfront buildings "
        "behind"),
       ("quay", "water", "mooring posts", "crates"),
       "daylight with reflections off the water, face filled",
       "subject on the quay, entrance along the quay, water and "
       "waterfront behind for depth", public=True,
       weather_note="the water stays below the quay edge and laps "
       "against it; splashes only at a point of contact"),
)

PLACES = {spec.id: spec for spec in _PLACES}

_WEATHER_RULES = {
    "indoor": ("Weather boundary: the interior stays dry; "
               "precipitation and wind are visible only beyond closed "
               "windows and doors, with no splash, drip or pooling "
               "inside."),
    "semi_open": ("Weather boundary: the covered area stays dry; "
                  "precipitation falls beyond the roof, awning or "
                  "canopy edge and "
                  "its drip line, wet ground only outside the covered "
                  "zone, and no splash reaches into the dry zone."),
    "outdoor": ("Weather boundary: weather reaches the outdoor "
                "surfaces evenly; water flows downhill from a visible "
                "source, collects only in low points, drains or the "
                "water body, and splashes only at a point of contact."),
}


def detect_place(text) -> PlaceSpec | None:
    """The place a brief/setting text names, or None.

    Longest alias match wins, so "living room" beats a bare room word,
    "city street" beats "street", and "place of worship" beats any
    fragment.  Ties go to the earliest mention, then catalogue order.
    Purely generic: only the words in ``text`` decide.
    """
    lowered = str(text or "").casefold()
    if not lowered.strip():
        return None
    # A named worship place wins over a generic sub-area word in the
    # same phrase ("mosque courtyard" is a mosque, whose design already
    # includes its courtyard), even though "courtyard" is longer.
    if any(re.search(r"\b" + re.escape(alias) + r"s?\b", lowered)
           for spec in _PLACES if spec.worship for alias in spec.aliases):
        candidates = [spec for spec in _PLACES if spec.worship]
    else:
        candidates = list(_PLACES)
    best = None  # (alias length, -position, -catalogue index, spec)
    for index, spec in enumerate(candidates):
        for alias in spec.aliases:
            match = re.search(r"\b" + re.escape(alias) + r"s?\b", lowered)
            if not match:
                continue
            key = (len(alias), -match.start(), -index)
            if best is None or key > best[0]:
                best = (key, spec)
    return best[1] if best else None


def standard_objects(place) -> tuple:
    """Count-stable standard objects for a place id, name, spec or text."""
    spec = place if isinstance(place, PlaceSpec) else (
        PLACES.get(str(place or "").strip().casefold().replace(" ", "_"))
        or detect_place(place))
    return spec.objects if spec else ()


_DRY_BOUNDARY = {
    "indoor": ("Boundary: the interior stays dry and enclosed; outside "
               "conditions stay beyond windows and doors."),
    "semi_open": ("Boundary: the covered area stays dry; outside "
                  "conditions stay beyond the roof edge and drip line."),
    "outdoor": ("Boundary: water flows downhill from a visible source, "
                "collects only in low points or the water body, and "
                "splashes only at a point of contact."),
}


def place_design_direction(place, compact=False, weather=True) -> str:
    """Compact prompt paragraph designing the named place.

    ``place`` may be a PlaceSpec or any text naming a place (brief,
    guidance, planner place field).  Returns "" when no known place is
    named, so callers never invent a setting the brief did not ground.
    ``weather=False`` states the same dry-zone boundary without naming
    precipitation, for briefs that state no weather (naming rain in a
    sunny scene can prime the renderer to draw it).
    """
    spec = place if isinstance(place, PlaceSpec) else detect_place(place)
    if spec is None:
        return ""
    if compact:
        text = (
            f"Place design ({spec.name}, {spec.kind.replace('_', '-')}): "
            + "; ".join(spec.anchors)
            + ". Objects fixed and count-stable: "
            + ", ".join(spec.objects)
            + f". Lighting: {spec.lighting}; bright readable face. "
            + (_WEATHER_RULES[spec.kind] if weather
               else _DRY_BOUNDARY[spec.kind])
            + (f" Here, {spec.weather_note}." if spec.weather_note else "")
            + f" Camera staging: {spec.camera}.")
        if spec.public:
            text += (" Only the named cast appears, no invented crowd, "
                     "congregation or passers-by; signs, boards and "
                     "clothing plain and unmarked.")
        if spec.worship:
            text += (" Respectful architecture only: no invented ritual, "
                     "clergy, congregation, symbol or sacred text.")
        return text
    parts = [
        f"Place design ({spec.name}, {spec.kind.replace('_', '-')}): "
        + "; ".join(spec.anchors) + ".",
        "Standard objects in fixed, count-stable positions: "
        + ", ".join(spec.objects)
        + "; brief-named objects replace their standard counterpart "
          "and are never duplicated, and rows or sets keep the same "
          "count and layout in every shot.",
        f"Lighting: {spec.lighting}; bright, readable face light from "
        "the camera side, no crushed shadow hiding the face.",
        (_WEATHER_RULES[spec.kind] if weather
         else _DRY_BOUNDARY[spec.kind])
        + (f" Here, {spec.weather_note}." if spec.weather_note else ""),
        f"Camera staging: {spec.camera}; one smooth motivated camera "
        "move per shot unless a static camera is explicitly requested.",
    ]
    if spec.public:
        parts.append(
            "Only the named cast appears: no invented crowd, "
            "congregation or passers-by. Signs, boards, book covers, "
            "menus and clothing stay plain and unmarked, with no "
            "lettering.")
    if spec.worship:
        parts.append(
            "Respectful architecture and furnishings only, as named in "
            "the brief or designed above: no invented ritual, clergy, "
            "congregation, symbol or sacred text, and no iconography "
            "borrowed from another religion.")
    return " ".join(parts)


__all__ = ["PlaceSpec", "PLACES", "detect_place", "standard_objects",
           "place_design_direction"]
