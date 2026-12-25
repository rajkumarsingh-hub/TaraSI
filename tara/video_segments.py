"""Prepare bounded local renders for a longer video timeline."""

from copy import deepcopy
import re


def culinary_visual_prompt(text: str, manifest: dict) -> str:
    """Keep production labels and dialogue out of the visual encoder's input."""
    speech = []
    pattern = r"(?ims)^[ \t]*(DIALOGUE|SOUND|VOICE PERFORMANCE|SCENE SOUND MIX)[ \t]*:[ \t]*(.*?)(?=^[ \t]*[A-Z][A-Z 0-9_-]*[ \t]*:|^[ \t]*SCENE\s+\d+|\Z)"
    def remove(match):
        if match.group(1).upper() == "DIALOGUE":
            line = match.group(2).strip().strip('"“”')
            if line:
                speech.append(line)
        return "\n"
    visual = re.sub(pattern, remove, text)
    visual = re.sub(r"(?im)^[ \t]*(?:ACTION|LOCATION|CAMERA|ENVIRONMENT|LIGHTING|PROP CONTINUITY|TOOLS AND PROPS|ENDING STATE)[ \t]*:[ \t]*", "", visual)
    visual = re.sub(r"(?im)^[ \t]*SCENE\s+\d+[^\n]*\n?", "", visual)
    visual = re.sub(r"(?im)^Depict only this scene:.*?\. Show the chef", "Show the chef", visual)
    return visual.strip()


def culinary_dialogue_text(text):
    blocks = re.findall(r"(?ims)^[ \t]*DIALOGUE[ \t]*:[ \t]*(.*?)(?=^[ \t]*[A-Z][A-Z 0-9_-]*[ \t]*:|^[ \t]*SCENE\s+\d+|\Z)", text)
    return " ".join(block.strip().strip('"“”') for block in blocks if block.strip())


def culinary_dialogue_words(script):
    # Unicode word-boundary regexes split Devanagari vowel marks from their
    # letters, greatly overcounting Hindi speech. Count whitespace tokens.
    return len(culinary_dialogue_text(script).split())


def culinary_speech_manifest(project):
    """Expose the supplied dialogue to speech verification without changing the draft."""
    manifest = project.get("manifest") or {}
    if not is_culinary_direct(manifest):
        return manifest
    scenes = culinary_scenes(project["prompt"], float(project["target_duration"]), int(project["frame_rate"]))
    cues = []
    for start, _, _, _, body in scenes:
        match = re.search(r"(?ims)^[ \t]*DIALOGUE\s*:[ \t]*(.*?)(?=^[ \t]*[A-Z][A-Z 0-9_-]*[ \t]*:|\Z)", body)
        if match and match.group(1).strip():
            cues.append({"time_seconds": start / int(project["frame_rate"]),
                         "text": match.group(1).strip().strip('"“”'), "speaker": "Chef"})
    plan = dict(manifest.get("story_plan") or {})
    fps = int(project["frame_rate"])
    plan["shots"] = [{"start_seconds": start / fps, "end_seconds": end / fps,
                      "scene_title": heading, "action": context + "\n" + body}
                     for start, end, context, heading, body in scenes]
    plan["dialogues"] = cues if manifest.get("lip_synced_requested") else []
    plan["narration"] = cues if manifest.get("narration_requested") else []
    return {**manifest, "story_plan": plan}


def validate_culinary_speech(project):
    manifest = project.get("manifest") or {}
    if not is_culinary_direct(manifest) or not manifest.get("lip_synced_requested"):
        return
    scenes = culinary_scenes(project["prompt"], float(project["target_duration"]), int(project["frame_rate"]))
    if not scenes or not any(culinary_dialogue_text(body) for _, _, _, _, body in scenes):
        raise ValueError("For culinary lip sync, add SCENE headings and DIALOGUE: lines to the supplied script.")
    words = culinary_dialogue_words(project["prompt"])
    duration = float(project["target_duration"])
    if words > duration * 3:
        import math
        minimum = math.ceil(words / 3)
        raise ValueError(
            f"The culinary script has {words} spoken words for {duration:g} seconds. "
            f"Allow at least {minimum} seconds for speech, preferably longer for cooking actions. "
            "For 9:16, shorten the dialogue to fit the 60 second limit or choose 16:9 with a longer duration."
        )


def culinary_scenes(script: str, duration: float, fps: int):
    """Return a frame-aligned schedule for authored scenes, including untimed headings."""
    headers = list(re.finditer(r"(?im)^[ \t]*SCENE\s+\d+\b[^\n]*", script))
    if not headers:
        return []
    timed = [re.search(r"(\d+(?:\.\d+)?)\s*[-–—]\s*(\d+(?:\.\d+)?)\s*(?:seconds?|s)\b", h.group(), re.I)
             for h in headers]
    total = round(duration * fps)
    if total < len(headers):
        raise ValueError("The video is too short for the number of culinary scenes.")
    use_times = all(timed) and all(float(m.group(2)) > float(m.group(1)) for m in timed)
    if use_times:
        bounds = [round(float(m.group(1)) * fps) for m in timed] + [total]
        use_times = bounds[0] == 0 and all(a < b for a, b in zip(bounds, bounds[1:])) and all(
            abs(float(m.group(2)) * fps - bounds[i + 1]) <= 1 for i, m in enumerate(timed))
    if not use_times:
        bounds = [round(total * i / len(headers)) for i in range(len(headers) + 1)]
    prefix = script[:headers[0].start()].strip()
    # Keep production context, but omit the title and ingredient inventory from visual instructions.
    context = []
    for match in re.finditer(r"(?im)^[ \t]*(ENVIRONMENT|LIGHTING|PROP CONTINUITY|TOOLS AND PROPS)\s*:\s*\n([\s\S]*?)(?=^[A-Z][A-Z 0-9_-]+\s*:|\Z)", prefix):
        context.append(match.group(1) + ": " + match.group(2).strip())
    result = []
    for i, header in enumerate(headers):
        body = script[header.end():headers[i + 1].start() if i + 1 < len(headers) else len(script)].strip()
        # Later document sections are not part of the last scene.
        body = re.split(r"(?im)^[ \t]*(?:GENERATION PROMPT|AUTHORITATIVE ORIGINAL STORY BRIEF|AUDIO DIRECTION|VISUAL DIRECTION)\s*:", body, maxsplit=1)[0].strip()
        result.append((bounds[i], bounds[i + 1], "\n\n".join(context), header.group().strip(), body))
    return result


def is_culinary_direct(manifest):
    return manifest.get("input_mode") == "video_prompt" and manifest.get("visual_style") in {
        "culinary_stylized_3d", "culinary_photorealistic_3d"}


def needs_scene_render(project):
    manifest = project.get("manifest") or {}
    if is_culinary_direct(manifest):
        return bool(culinary_scenes(project["prompt"], float(project["target_duration"]), int(project["frame_rate"])))
    if manifest.get("input_mode") == "video_prompt":
        from tara.video_prompt_structure import parse_prompt_scenes
        scenes, _ = parse_prompt_scenes(project.get("prompt", ""), float(project["target_duration"]), int(project["frame_rate"]))
        return len(scenes) > 1
    plan = manifest.get("story_plan") or {}
    shots = plan.get("shots") or []
    return bool(shots and not manifest.get("story_plan_text_edited") and
                (float(project["target_duration"]) > 15 or
                 len({shot.get("scene_id") for shot in shots if isinstance(shot, dict)}) > 1))


def scene_at_frame(project, frame):
    """Identify a planned location for continuity without carrying it into a new scene."""
    fps = int(project["frame_rate"])
    manifest = project.get("manifest") or {}
    if manifest.get("input_mode") == "video_prompt":
        from tara.video_prompt_structure import parse_prompt_scenes
        scenes, _ = parse_prompt_scenes(project.get("prompt", ""), float(project["target_duration"]), fps)
        return next((scene["shot"].get("scene_id") for scene in scenes if scene["start"] <= frame < scene["end"]), None)
    if manifest.get("story_plan_text_edited"):
        return None
    plan = manifest.get("story_plan") or {}
    for shot in plan.get("shots") or []:
        if not isinstance(shot, dict):
            continue
        try:
            if round(float(shot["start_seconds"]) * fps) <= frame < round(float(shot["end_seconds"]) * fps):
                return shot.get("scene_id")
        except (KeyError, TypeError, ValueError):
            continue
    return None


def location_at_frame(project, frame):
    """Match a returning location by its description even across different scene IDs."""
    scene = scene_at_frame(project, frame)
    if scene is None:
        return None
    shots = ((project.get("manifest") or {}).get("story_plan") or {}).get("shots") or []
    fps = int(project["frame_rate"])
    for shot in shots:
        if not isinstance(shot, dict) or shot.get("scene_id") != scene:
            continue
        if round(float(shot["start_seconds"]) * fps) <= frame < round(float(shot["end_seconds"]) * fps):
            description = str(shot.get("environment") or "").strip()
            title = str(shot.get("scene_title") or "").strip()
            return " ".join((description or title or str(scene)).casefold().split())
    return None


def relay_culinary_segments(project, enabled=False, max_culinary_seconds=20):
    """Share one model load for adjacent silent shots when temporal relay is available."""
    manifest = project.get("manifest") or {}
    scenes = list(video_segments(project, max_culinary_seconds))
    if (not enabled or max_culinary_seconds < 20 or not is_culinary_direct(manifest)
            or any(manifest.get(key) for key in ("lip_synced_requested", "narration_requested"))):
        yield from scenes
        return
    fps = int(project["frame_rate"])
    index = 0
    while index < len(scenes):
        first = scenes[index]
        if index + 1 < len(scenes):
            second = scenes[index + 1]
            if (first[1] == second[0] and first[1] - first[0] >= 2 * fps
                    and second[1] - second[0] >= 2 * fps and second[1] - first[0] <= 12 * fps):
                from tara.video import video_frame_count
                total_latent = (video_frame_count((second[1] - first[0]) / fps, fps) - 1) // 8 + 1
                first_latent = min(total_latent - 1, max(1, round((first[1] - first[0]) / 8)))
                clip = {**first[2], "target_duration": (second[1] - first[0]) / fps,
                        "prompt": "A continuous cooking demonstration in the same kitchen. "
                                  "The chef and the work surface remain visible. "
                                  "Maintain the same lighting, utensils and food state throughout.\n\n"
                                  + "\n".join(culinary_scenes(project["prompt"], float(project["target_duration"]), fps)[0][2:3]),
                        "manifest": {k: v for k, v in first[2]["manifest"].items()
                                     if k != "culinary_shot_visual"},
                        "relay_segments": [(first[2]["manifest"].get("culinary_shot_visual") or
                                            culinary_visual_prompt(first[2]["prompt"], manifest), first_latent),
                                           (second[2]["manifest"].get("culinary_shot_visual") or
                                            culinary_visual_prompt(second[2]["prompt"], manifest), total_latent - first_latent)]}
                yield first[0], second[1], clip
                index += 2
                continue
        yield first
        index += 1


def relay_video_segments(project, enabled=False, max_culinary_seconds=20):
    """Group short, silent planned scenes when one LTX 2.5 render can cover them."""
    manifest = project.get("manifest") or {}
    if is_culinary_direct(manifest):
        yield from relay_culinary_segments(project, enabled, max_culinary_seconds)
        return
    clips = list(video_segments(project, max_culinary_seconds))
    if (not enabled or manifest.get("input_mode") == "video_prompt"
            or manifest.get("story_plan_text_edited") or manifest.get("brief_reference_image_ids")
            or any(manifest.get(k) for k in ("lip_synced_requested", "narration_requested", "ambience_requested"))):
        yield from clips
        return
    fps = int(project["frame_rate"])
    index = 0
    while index < len(clips):
        first = clips[index]
        if index + 1 < len(clips):
            second = clips[index + 1]
            first_scene = scene_at_frame(project, first[0])
            second_scene = scene_at_frame(project, second[0])
            if (first[1] == second[0] and first_scene and second_scene and first_scene != second_scene
                    and min(first[1] - first[0], second[1] - second[0]) >= 2 * fps
                    and second[1] - first[0] <= 12 * fps):
                a, b = first[2]["manifest"], second[2]["manifest"]
                pa, pb = a.get("story_plan") or {}, b.get("story_plan") or {}
                def visual(plan):
                    return "\n".join(" ".join(str(s.get(k) or "") for k in
                        ("environment", "action", "staging", "camera", "lighting"))
                        for s in plan.get("shots") or [])
                if pa.get("shots") and pb.get("shots"):
                    from tara.video import video_frame_count
                    total_latent = (video_frame_count((second[1] - first[0]) / fps, fps) - 1) // 8 + 1
                    first_latent = min(total_latent - 1, max(1, round((first[1] - first[0]) / 8)))
                    offset = (second[0] - first[0]) / fps
                    shots = list(pa["shots"]) + [{**s, "start_seconds": float(s["start_seconds"]) + offset,
                        "end_seconds": float(s["end_seconds"]) + offset} for s in pb["shots"]]
                    merged = {**first[2], "target_duration": (second[1] - first[0]) / fps,
                              "manifest": {**a, "story_plan": {**pa, "shots": shots,
                                  "duration_seconds": (second[1] - first[0]) / fps}},
                              "relay_segments": [(visual(pa), first_latent),
                                  (visual(pb), total_latent - first_latent)]}
                    yield first[0], second[1], merged
                    index += 2
                    continue
        yield first
        index += 1


def culinary_script_segment(script: str, start: float, end: float) -> str:
    """Select authored timed scenes without generating or rewriting dialogue."""
    number = r"\d+(?:\.\d+)?"
    span = rf"({number})\s*[-–—]\s*({number})"
    header = re.compile(
        rf"(?im)^[ \t]*(?:SCENE\s+\d+[^\n]*\(\s*{span}\s*(?:seconds?|s)\s*\)"
        rf"|{span}\s*s\s*·[^\n]*frames\s+\d+)", re.I)
    matches = list(header.finditer(script))
    if not matches:
        return (f"Render only the {start:g}–{end:g} second interval of this supplied script. "
                "Continue the same kitchen, chef and recipe state.\n\n" + script)
    tail = re.search(r"(?im)^[ \t]*(?:AUTHORITATIVE ORIGINAL STORY BRIEF|GENERATION PROMPT|(?:DIALOGUE|VOICE PERFORMANCE|SCENE SOUND MIX)[ \t]*$|(?:AUDIO DIRECTION|VISUAL DIRECTION)[ \t]*:)",
                     script[matches[-1].end():])
    stop = matches[-1].end() + tail.start() if tail else len(script)
    selected = []
    for index, match in enumerate(matches):
        groups = match.groups()
        a, b = (groups[0], groups[1]) if groups[0] is not None else (groups[2], groups[3])
        if float(a) < end and float(b) > start:
            selected.append(script[match.start():matches[index + 1].start() if index + 1 < len(matches) else stop].strip())
    dialogue = re.search(r"(?ims)^DIALOGUE\s*\n(.*?)(?=^\s*(?:VOICE PERFORMANCE|SCENE SOUND MIX|OFF-SCREEN NARRATION|GENERATION PROMPT)\b|\Z)", script)
    lines = []
    if dialogue:
        for line in dialogue.group(1).splitlines():
            cue = re.match(rf"\s*({number})s\s*·", line)
            if cue and start <= float(cue.group(1)) < end:
                lines.append(line)
    prefix = script[:matches[0].start()].strip()
    suffix_match = re.search(r"(?im)^[ \t]*(?:AUDIO DIRECTION|VISUAL DIRECTION)\s*:", script[stop:])
    suffix = script[stop + suffix_match.start():].strip() if suffix_match and groups[0] is not None else ""
    if suffix:
        suffix = re.split(r"(?im)^\s*(?:DIALOGUE|VOICE PERFORMANCE|SCENE SOUND MIX|GENERATION PROMPT)\s*$", suffix, maxsplit=1)[0].strip()
    return (f"Render only the {start:g}–{end:g} second interval. Times below are absolute. "
            "Continue the same kitchen, chef and recipe state.\n\n" + prefix + "\n\n"
            + "\n\n".join(selected) + ("\n\nDIALOGUE\n" + "\n".join(lines) if lines else "")
            + ("\n\n" + suffix if suffix else ""))


def video_segments(project: dict, max_culinary_seconds=20):
    fps = int(project["frame_rate"])
    total = round(float(project["target_duration"]) * fps)
    manifest = project.get("manifest") or {}
    if is_culinary_direct(manifest):
        scenes = culinary_scenes(project["prompt"], float(project["target_duration"]), fps)
        if scenes:
            for scene_index, (first, last, context, heading, body) in enumerate(scenes):
                # Keep each render focused on one authored scene. Long scenes
                # are bounded by the local renderer's clip limit.
                limit = max(1, int(max_culinary_seconds * fps))
                count = max(1, (last - first + limit - 1) // limit)
                for part in range(count):
                    start = first + round((last - first) * part / count)
                    end = first + round((last - first) * (part + 1) / count)
                    part_body = body
                    if count > 1:
                        # Each bounded clip receives only its share of the spoken
                        # line; repeating the entire scene repeats the dialogue.
                        def split_line(match):
                            words = match.group(1).split()
                            a = round(len(words) * part / count)
                            b = round(len(words) * (part + 1) / count)
                            return "DIALOGUE:\n" + " ".join(words[a:b]) + "\n"
                        part_body = re.sub(r"(?ims)^[ \t]*DIALOGUE[ \t]*:[ \t]*(.*?)(?=^[ \t]*[A-Z][A-Z 0-9_-]*[ \t]*:|\Z)", split_line, body)
                    prompt = (f"Depict only this scene: {heading}. "
                              "Use a single continuous shot with one solid, sharply defined chef and natural motion. "
                              "Keep the chef's facial proportions, skin texture and features consistent with the scene reference. "
                              "Keep the face and hands in focus with natural light and realistic detail. "
                              "Show the chef physically performing the actions in order. "
                              "Keep the same chef, kitchen layout, utensils and food state across scenes. "
                              "Show the kitchen around the chef in every shot.\n\n"
                              + context + "\n\n" + part_body)
                    if count > 1:
                        prompt = (f"Part {part + 1} of {count} of this scene; follow the action sequence "
                                  "at the corresponding point without restarting.\n" + prompt)
                    yield start, end, {**project, "target_duration": (end - start) / fps,
                                      "prompt": prompt, "manifest": {**deepcopy(manifest),
                                      "culinary_shot_visual": culinary_visual_prompt(
                                          context + "\n\n" + part_body, {**manifest, "culinary_audio_driven": True}),
                                      "culinary_scene_index": scene_index, "culinary_scene_part": part}}
            return
    if manifest.get("input_mode") == "video_prompt":
        from tara.video_prompt_structure import parse_prompt_scenes
        from tara.scene_speech import visual_only_prompt
        scenes, cues = parse_prompt_scenes(project.get("prompt", ""), float(project["target_duration"]), fps)
        if len(scenes) > 1:
            original_plan = manifest.get("story_plan") or {}
            for index, scene in enumerate(scenes):
                start, end = int(scene["start"]), int(scene["end"])
                start_seconds, end_seconds = start / fps, end / fps
                duration = (end - start) / fps
                shot = {**scene["shot"], "start_seconds": 0, "end_seconds": duration}
                action = re.sub(r"(?im)^\s*GLOBAL\s+TIME\s*:[^\n]*\n?", "", str(shot.get("action") or "")).strip()
                subplan = {**original_plan, "shots": [shot], "scenes": [], "duration_seconds": duration,
                           "dialogues": [{**cue, "time_seconds": float(cue["time_seconds"]) - start_seconds}
                                         for cue in (original_plan.get("dialogues") or cues)
                                         if start_seconds <= float(cue.get("time_seconds", -1)) < end_seconds],
                           "narration": [{**cue, "time_seconds": float(cue["time_seconds"]) - start_seconds}
                                         for cue in (original_plan.get("narration") or [])
                                         if start_seconds <= float(cue.get("time_seconds", -1)) < end_seconds]}
                local_manifest = {**manifest, "story_plan": subplan}
                visual = visual_only_prompt(action, local_manifest)
                prompt = (f"Render scene {index + 1} of {len(scenes)}: {shot.get('scene_title') or f'Scene {index + 1}'}. "
                          "Show only this scene's planned action. Keep the same cast, appearance, and visual style as adjacent scenes.\n\n"
                          + visual)
                yield start, end, {**project, "target_duration": duration, "prompt": prompt,
                                   "manifest": local_manifest}
            return
    plan = manifest.get("story_plan") or {}
    shots = plan.get("shots") or []
    cursor = 0
    while cursor < total:
        remaining = total - cursor
        scene_cuts = []
        if plan and not manifest.get("story_plan_text_edited") and manifest.get("input_mode") != "video_prompt":
            for shot in shots:
                if not isinstance(shot, dict) or "start_seconds" not in shot:
                    continue
                boundary = round(float(shot["start_seconds"]) * fps)
                if cursor < boundary < min(total, cursor + 15 * fps + 1) and (
                    scene_at_frame(project, boundary - 1) != scene_at_frame(project, boundary)
                ):
                    scene_cuts.append(boundary)
        if scene_cuts:
            end = min(scene_cuts)
        elif remaining <= 15 * fps:
            end = total
        else:
            candidates = [round(float(s["end_seconds"]) * fps) for s in shots
                          if isinstance(s, dict) and "end_seconds" in s]
            candidates = [n for n in candidates if cursor + 5 * fps <= n <= cursor + 15 * fps
                          and total - n >= fps]
            location_cuts = [n for n in candidates if scene_at_frame(project, n - 1) != scene_at_frame(project, n)]
            end = min(location_cuts or candidates, key=lambda n: abs(n - cursor - 15 * fps)) if candidates else cursor + 15 * fps
        start_s, end_s = cursor / fps, end / fps
        local = deepcopy(manifest)
        if plan and shots:
            subplan = deepcopy(plan)
            selected = []
            for shot in subplan["shots"]:
                start, stop = float(shot["start_seconds"]), float(shot["end_seconds"])
                if stop <= start_s or start >= end_s:
                    continue
                shot["start_seconds"] = max(start, start_s) - start_s
                shot["end_seconds"] = min(stop, end_s) - start_s
                shot.pop("start_frame", None)
                shot.pop("end_frame_exclusive", None)
                shot["dialogue"] = [{**cue, "time_seconds": float(cue["time_seconds"]) - start_s}
                    for cue in shot.get("dialogue", []) if start_s <= float(cue["time_seconds"]) < end_s]
                selected.append(shot)
            for key in ("dialogues", "narration"):
                subplan[key] = [{**cue, "time_seconds": float(cue["time_seconds"]) - start_s}
                    for cue in plan.get(key, []) if start_s <= float(cue["time_seconds"]) < end_s]
            subplan.update(shots=selected, scenes=[], duration_seconds=end_s - start_s)
            subplan.pop("frame_count", None)
            local["story_plan"] = subplan
        prompt = project["prompt"]
        if manifest.get("input_mode") == "video_prompt" and manifest.get("visual_style") in {
            "culinary_stylized_3d", "culinary_photorealistic_3d"
        }:
            prompt = culinary_script_segment(prompt, start_s, end_s)
        elif not plan or manifest.get("story_plan_text_edited") or manifest.get("input_mode") == "video_prompt":
            prompt = (f"Render only the portion of the video from {start_s:g} to {end_s:g} seconds. "
                      "Continue the same scene and cast; do not restart the story.\n\n" + prompt)
        clip = {**project, "target_duration": end_s - start_s, "prompt": prompt, "manifest": local}
        yield cursor, end, clip
        cursor = end
