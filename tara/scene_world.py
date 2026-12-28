"""Persistent spatial direction for scene production, shared by all formats."""
import re


_ROOMS = (
    (r"bedroom|bedchamber", "bedroom", "bed, bedside table, lamp, wardrobe"),
    (r"kitchen|kitchenette", "kitchen", "counter, cabinets, sink, appropriate cooking utensils"),
    (r"classroom|schoolroom", "classroom", "desks, chairs, teaching board, learning materials"),
    (r"playroom|nursery|kids.? room|child.?s room", "playroom", "low shelves, toy storage, age appropriate toys, play mat"),
    (r"living room|lounge|sitting room", "living room", "sofa, side table, seating, rug"),
    (r"office|study|workspace", "office", "desk, chair, task lighting, work materials"),
    (r"bathroom|washroom", "bathroom", "sink, mirror, appropriate fixtures"),
    (r"dining room", "dining room", "dining table and correctly sized chairs"),
)


def world_spec(shot, manifest):
    """Use scene-wide context so a close-up cannot redesign the room or cast."""
    plan = manifest.get("story_plan") or {}
    sid = shot.get("scene_id")
    siblings = [s for s in plan.get("shots", []) if sid and s.get("scene_id") == sid] or [shot]
    environments = [e for e in plan.get("environments", []) if sid and e.get("scene_id") == sid]
    setting = " ".join(str(s.get(k) or "") for s in [*environments, *siblings]
                       for k in ("location", "environment", "description", "staging", "action"))
    room = next(((name, furnishings) for pattern, name, furnishings in _ROOMS
                 if re.search(r"\b(?:" + pattern + r")\b", setting, re.I)), None)
    if room is None and re.search(r"\b(room|indoors|interior)\b", setting, re.I):
        room = ("room appropriate to the brief", "functional furniture appropriate to the room's purpose")
    cast = list(dict.fromkeys(str(n) for s in siblings for n in s.get("characters", []) if isinstance(n, str)))
    return {"scene_id": sid, "setting": setting[:5000], "room": room[0] if room else "",
            "furnishings": room[1] if room else "", "cast": cast}


def world_constraints(shot, manifest):
    world = world_spec(shot, manifest)
    action_context = " ".join(str(shot.get(key) or "") for key in ("action", "staging", "environment"))
    visible = shot.get("characters")
    cast = ", ".join(str(n) for n in visible) if isinstance(visible, list) else "only subjects explicitly named in this shot"
    room = (f"Room type: {world['room']}. Design functional, age appropriate furnishings such as "
            f"{world['furnishings']}. Choose only suitable items; establish their fixed positions, "
            "dimensions, materials and colors once for the scene. Reveal them only as framing permits. "
            if world["room"] else "")
    gentle_water = (" Slow movement through shallow water creates only small local ripples and tiny "
                    "footstep splashes at the point of contact. Do not add spray, large splashes, waves "
                    "or airborne droplets unless explicitly requested.") if (
                        re.search(r"\b(?:slow(?:ly)?|gentle(?:ly)?)\b", action_context, re.I)
                        and re.search(r"\b(?:walk|walking|step|stepping|wade|wading|move|moving)\b", action_context, re.I)
                        and re.search(r"\b(?:water|puddle|pond|stream|river|shallow)\b", action_context, re.I)) else ""
    environment = ""
    plan = (manifest or {}).get("story_plan") or {}
    sid = shot.get("scene_id")
    for env in plan.get("environments", []) or []:
        if sid and isinstance(env, dict) and env.get("scene_id") != sid:
            continue
        text = str(env.get("description") or env.get("environment") or "").strip()
        if text:
            environment = text
            break
    if not environment:
        environment = str(shot.get("environment") or "").strip()
    performance = ""
    brief_text = " ".join(str((manifest or {}).get(k) or "")
                          for k in ("brief", "topic", "voice_performance",
                                    "performance", "source_brief"))
    if re.search(r"\b(nursery rhyme|rhyme|poem|song|singing|sung)\b",
                 brief_text + " " + action_context, re.I):
        performance = ("PERFORMANCE: this is a musical rhyme/poem. The "
                       "character sings each line as a complete musical "
                       "phrase with clear rhythm and melody, mouth "
                       "opening and closing on the syllables, a natural "
                       "breath pause between lines, and expression and "
                       "gentle body sway following the music. Lines "
                       "never overlap. ")
    sections = ("CINEMATIC CONTINUITY: one continuous scene in one "
                "designed place; layout, clothing, props and light "
                "direction stay consistent across cuts while the "
                "camera moves - a stable layout never means a static "
                "camera. CAMERA: one smooth motivated move per shot "
                "(push-in, pull-back, pan or track as directed), "
                "ending at a visibly different framing than it "
                "starts. PHYSICS: gravity, contact, hinge and weather "
                "boundaries below are literal. ")
    return (("ENVIRONMENT: " + environment + " " if environment else "")
            + sections + performance
            + room + f"Visible cast for this shot: {cast or 'none'}. Do not invent people, animals, dolls, "
            "faces or creatures as decoration, including outdoors, unless explicitly requested. "
            "Keep the same room geometry, doors, windows, furniture, garden and prop positions across shots. "
            "Use real relative dimensions: compare every living subject and object to the same scale, "
            "including child versus adult, furniture versus child, plants versus windows and hand versus prop. "
            "Maintain consistent perspective, contact, shadows, occlusion and anatomy. No oversized garden "
            "figures, duplicates, morphing or unexplained entrances. Keep cause and effect physically scaled: "
            "the force, mass and amount of material in an action must match the size of its visible result. "
            "A gentle current or a small amount of loose material can cause only localized, proportionate "
            "ripples, splashes or displacement; it must not create a large wave, move heavy structures, or "
            "leave debris unless the prompt clearly establishes that event and its source. Water effects must "
            "begin at the point of contact, follow the direction of motion and gravity, and settle naturally. "
            "Do not add a new object at the waterline after a splash. "
            "Let expressions and gestures progress with the dialogue and mood. Preserve intentional cuts. "
            + gentle_water + " " + _physics(shot, manifest))


def continuity_direction(scenes, index):
    if not index:
        return "Establish the opening state of each visible prop and subject."
    previous, current = scenes[index-1]["shot"], scenes[index]["shot"]
    same = (current.get("scene_id") and current.get("scene_id") == previous.get("scene_id")) or (
        current.get("location") and current.get("location") == previous.get("location"))
    if not same:
        return "Respect the intended location change and carry any retained props with their owners."
    return ("Previous shot action: " + str(previous.get("action") or "")[:1000] +
            ". Continue from its ending state. A held prop stays held until a visible release; "
            "a pickup requires a prior resting position and a continuous reach. Never introduce "
            "a second copy. Preserve room layout and relative sizes even across camera cuts.")


def _physics(shot, manifest):
    from tara.visual_quality import physics_direction
    plan = (manifest or {}).get("story_plan") or {}
    speaking = bool((manifest or {}).get("lip_synced_requested")
                    and plan.get("dialogues"))
    return physics_direction(shot, manifest, speaking=speaking)


WORLD_CHECKS = ("room_function", "scale", "cast_only", "world_layout", "prop_continuity", "lighting_mood",
                "single_instance_props", "weather_boundary", "openable_state", "gravity_contact",
                "camera_movement", "face_readable", "exposure", "room_detail")
