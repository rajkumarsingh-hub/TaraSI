"""Render timed speech separately from the visual conditioning prompt."""
from pathlib import Path
from copy import deepcopy
import hashlib
import math
import re
import subprocess

from tara.character_voice import modulation_filter, voice_modulation
from tara.culinary_narration import hindi_for_speech, local_voice


def uses_scene_speech(manifest):
    plan = manifest.get("story_plan") or {}
    return bool(manifest.get("separate_scene_speech")) or (manifest.get("input_mode") != "video_prompt" and not manifest.get("story_plan_text_edited")
            and bool(plan.get("shots"))
            and ((manifest.get("lip_synced_requested") and bool(plan.get("dialogues")))
                 or (manifest.get("narration_requested") and bool(plan.get("narration")))))


_SPEECH_HEADER = re.compile(
    r"(?ims)^[ \t]*(?:#{1,4}[ \t]*)?(DIALOGUE|DIALOG|OFF.SCREEN NARRATION|NARRATION|VOICE.?OVER)"
    r"[ \t]*(?::[ \t]*|$)(.*?)(?=^[ \t]*(?:#{1,4}[ \t]*)?[A-Z][A-Z 0-9_-]{1,40}[ \t]*:|"
    r"^[ \t]*(?:DIALOGUE|DIALOG|OFF.SCREEN NARRATION|NARRATION|VOICE.?OVER|SCENE\s+\d+)\s*$|\Z)")
_QUOTED_SPEECH = re.compile(
    r'(?i)\b(?:says?|said|asks?|asked|replies|replied|speaks?|saying|asking|narrates?)'
    r'\s*[:,]?\s*["“]([^"”\n]+)["”]')


def visual_only_prompt(prompt, manifest):
    """Remove speech payloads and display instructions from visual conditioning."""
    text = _SPEECH_HEADER.sub("\n", str(prompt))
    text = _QUOTED_SPEECH.sub(lambda m: m.group(0).split(m.group(1))[0].rstrip(' "“:,'), text)
    # Caption and title blocks are never visual instructions for these renders.
    text = re.sub(r"(?ims)^[ \t]*(?:#{1,4}[ \t]*)?(?:LYRICS?|SUBTITLES?|CAPTIONS?|ON.SCREEN TEXT|"
                  r"TEXT OVERLAY|TITLE CARD)[ \t]*:[ \t]*.*?"
                  r"(?=^[ \t]*[A-Z][A-Z 0-9_-]{1,40}[ \t]*:|\Z)", "\n", text)
    # Remove inline instructions to draw words as well as block labels.
    text = re.sub(r"(?im)(?:^|(?<=[.!?])\s+)[^\n.!?]*\b(?:subtitles?|captions?|"
                  r"on.screen text|text overlays?|title cards?|screen reads|words? (?:appear|displayed))"
                  r"\b[^\n.!?]*[.!?]?", "", text)
    plan = manifest.get("story_plan") or {}
    cues = list(plan.get("dialogues") or []) + list(plan.get("narration") or [])
    if manifest.get("character_video_dialogue"):
        cues.append({"text": manifest["character_video_dialogue"]})
    for shot in plan.get("shots") or []:
        if isinstance(shot, dict):
            cues.extend(shot.get("dialogue") or [])
            if shot.get("narration"):
                cues.append({"text": shot["narration"]})
    for cue in cues:
        if isinstance(cue, dict) and str(cue.get("text") or "").strip():
            text = re.sub(re.escape(str(cue["text"]).strip()), "", text, flags=re.I)
    return text.strip()


def prepare_scene_speech(project):
    """Extract authored speech before rendering; retain the original project for review."""
    manifest = dict(project.get("manifest") or {})
    if manifest.get("character_video") or manifest.get("separate_scene_speech"):
        return project
    from tara.video_segments import is_culinary_direct
    if is_culinary_direct(manifest):
        return project  # Culinary scenes already use their dedicated audio guide.
    plan = dict(manifest.get("story_plan") or {})
    if manifest.get("input_mode") == "video_prompt" or manifest.get("story_plan_text_edited"):
        prompt = str(project.get("prompt") or "")
        dialogue, narration = [], []
        if manifest.get("input_mode") == "video_prompt":
            profiles = manifest.get("character_profiles") or []
            speaker = next((str(p.get("name")) for p in profiles
                            if isinstance(p, dict) and p.get("name")), "Character")
            from tara.video_prompt_structure import parse_prompt_scenes
            _, dialogue = parse_prompt_scenes(prompt, float(project["target_duration"]),
                                               int(project["frame_rate"]), speaker)
        for match in _SPEECH_HEADER.finditer(prompt):
            line = match.group(2).strip().strip('"“”')
            if line:
                target = dialogue if match.group(1).upper() in {"DIALOGUE", "DIALOG"} else narration
                for entry in line.splitlines():
                    entry = entry.strip()
                    if not entry:
                        continue
                    named = re.match(r"^([\w][\w .'-]{0,60}):\s*(.+)$", entry)
                    speaker, words = (named.group(1), named.group(2)) if named else ("Character", entry)
                    target.append({"text": words.strip().strip('"“”'), "speaker": speaker})
        if not dialogue and not narration:
            dialogue = [{"text": m.group(1), "speaker": "Character"} for m in _QUOTED_SPEECH.finditer(prompt)]
        duration = float(project["target_duration"])
        total = len(dialogue) + len(narration)
        for i, cue in enumerate(dialogue + narration):
            if "time_seconds" not in cue:
                cue["time_seconds"] = duration * i / max(1, total)
        total = len(dialogue) + len(narration)
        if not total and (manifest.get("lip_synced_requested") or manifest.get("narration_requested")):
            raise ValueError("Add spoken lines under DIALOGUE: or NARRATION: (or quote them after 'says') "
                             "so Tara can generate audio separately from the picture.")
        plan.update(dialogues=dialogue, narration=narration,
                    shots=[{"start_seconds": 0, "end_seconds": duration}])
    enabled = ((manifest.get("lip_synced_requested") and plan.get("dialogues")) or
               (manifest.get("narration_requested") and plan.get("narration")))
    if enabled:
        manifest.update(story_plan=plan, separate_scene_speech=True)
        return {**project, "manifest": manifest}
    return project


def _cue_key(cue, visible):
    return hashlib.sha256((str(visible) + "\0" + str(cue.get("speaker") or "") + "\0" +
                           str(cue.get("text") or "")).encode()).hexdigest()


def _speech_seconds(path):
    return float(subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
         "default=nw=1:nk=1", str(path)], capture_output=True, text=True, check=True,
        timeout=15).stdout.strip())


def _manifest_language(manifest, text):
    from tara.character_references import speech_language
    languages = (manifest or {}).get("video_languages") or []
    code = languages[0].get("code") if languages and isinstance(languages[0], dict) else None
    return speech_language(text, code)


def _synthesize_cue(cue, visible, manifest, folder, index, run, settings):
    from tara.vocal_performance import performance_direction
    if performance_direction(manifest)[0] == "song":
        raise ValueError("Use the scene production flow to prepare a continuous sung performance.")
    profiles = {str(p.get("name", "")).casefold(): p for p in manifest.get("character_profiles", [])
                if isinstance(p, dict)}
    profile = profiles.get(str(cue.get("speaker", "")).casefold(), {}) if visible else {}
    text = str(cue["text"])
    language = _manifest_language(manifest, text)
    if language == "hi":
        text = hindi_for_speech(text, settings)
    # Narration voice preset (deep narrator / energetic Hindi): a
    # Qwen3-TTS clone of the locally imported channel reference.
    # No system-voice substitute and no pitch shift -- both made the
    # previous A/B muffled. Missing reference fails with instructions.
    from tara.voice_presets import manifest_preset, preset_id
    voice_preset = None if visible else manifest_preset(manifest)
    if voice_preset:
        from tara.narration_reference import installed_reference, synthesize_preset_narration
        chosen = preset_id(manifest.get("voice_preset"))
        found = installed_reference(chosen)
        ref_key = hashlib.sha256(found[0].read_bytes()).hexdigest()[:12] if found else "missing"
        cache_key = hashlib.sha256(
            (text + "\0" + chosen + "\0" + language + "\0" + ref_key
             + "\0clarity-v3").encode()).hexdigest()[:16]
        audio = folder / f"line-{index}-{cache_key}.wav"
        if audio.is_file() and audio.stat().st_size:
            try:
                if _speech_seconds(audio) > 0:
                    return audio, True
            except (OSError, ValueError, subprocess.SubprocessError):
                audio.unlink(missing_ok=True)
        synthesize_preset_narration(chosen, text, audio, run, language=language)
        return audio, True
    if not visible and not profile.get("voice_reference_video_id"):
        # Narration export voice: prefer a saved Qwen3-TTS reference
        # voice (Apache-2.0, monetisable) over macOS `say`, whose
        # recorded output is not licensed for monetised use.  The
        # selected character's voice narrates; stick figures need no
        # gallery character on screen to use it.
        profile = next((p for p in manifest.get("character_profiles", [])
                        if isinstance(p, dict)
                        and p.get("voice_reference_video_id")), profile)
    reference = profile.get("voice_reference_video_id")
    cache_key = hashlib.sha256(
        (text + "\0" + str(reference or profile.get("voice_name") or "")
         + "\0" + language + "\0clarity-v3").encode()
    ).hexdigest()[:16]
    if reference:
        from tara.character_references import synthesize_reference_voice
        audio = folder / f"line-{index}-{cache_key}.wav"
        if audio.is_file() and audio.stat().st_size:
            try:
                if _speech_seconds(audio) > 0:
                    return audio, True
            except (OSError, ValueError, subprocess.SubprocessError):
                audio.unlink(missing_ok=True)
        synthesize_reference_voice(
            text, reference, audio, run, cue.get("speaker"),
            character_profile=profile if visible else None, language=language)
    else:
        say, default_voice, _code = local_voice(manifest)
        cache_key = hashlib.sha256(
            (text + "\0" + str(profile.get("voice_name") or default_voice)
             + "\0" + language + "\0clarity-v3").encode()).hexdigest()[:16]
        audio = folder / f"line-{index}-{cache_key}.aiff"
        if audio.is_file() and audio.stat().st_size:
            try:
                if _speech_seconds(audio) > 0:
                    return audio, False
            except (OSError, ValueError, subprocess.SubprocessError):
                audio.unlink(missing_ok=True)
        source = folder / f"line-{index}-{cache_key}.txt"
        source.write_text(text, encoding="utf-8")
        _, rate = voice_modulation(profile)
        run([say, "-v", profile.get("voice_name") or default_voice, "-r", str(rate),
             "-f", str(source), "-o", str(audio)])
    return audio, bool(reference)


def prepare_speech_timeline(project, folder, run, settings):
    """Fit measured speech to the storyboard before the visual render starts.

    Keep the requested total duration and shot order. Reallocate shot frames
    only when the authored cue gaps cannot accommodate the generated voice.
    """
    manifest = project.get("manifest") or {}
    plan = manifest.get("story_plan") or {}
    if (manifest.get("character_video") or manifest.get("input_mode") == "video_prompt"
            or manifest.get("story_plan_text_edited") or not plan.get("shots")
            or not uses_scene_speech(manifest)):
        return project
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    plan = deepcopy(plan)
    shots = plan["shots"]
    fps = int(project["frame_rate"])
    duration = float(project["target_duration"])
    total = round(duration * fps)
    old_bounds = [(float(s["start_seconds"]), float(s["end_seconds"])) for s in shots]
    groups = [[] for _ in shots]
    if manifest.get("lip_synced_requested"):
        for i, shot in enumerate(shots):
            groups[i].extend((c, True) for c in shot.get("dialogue") or [])
    if manifest.get("narration_requested"):
        for cue in plan.get("narration") or []:
            at = float(cue["time_seconds"])
            index = next((i for i, (a, b) in enumerate(old_bounds) if a <= at < b), len(shots) - 1)
            groups[index].append((cue, False))
    files, measured = {}, {}
    for group in groups:
        group.sort(key=lambda item: float(item[0]["time_seconds"]))
        for cue, visible in group:
            key = _cue_key(cue, visible)
            if key not in files:
                audio, _ = _synthesize_cue(cue, visible, manifest, folder, len(files), run, settings)
                files[key] = str(audio)
                measured[key] = _speech_seconds(audio)
    if not files:
        return project
    def length(cue, visible):
        return measured[_cue_key(cue, visible)]
    all_cues = sorted((float(c["time_seconds"]), length(c, v)) for group in groups for c, v in group)
    fits = all(at + seconds / 1.30 + 0.12 <= (all_cues[i + 1][0] if i + 1 < len(all_cues) else duration)
               for i, (at, seconds) in enumerate(all_cues))
    fits = fits and all(not group or max(float(c["time_seconds"]) + length(c, v) / 1.30 + 0.12
                                         for c, v in group) <= old_bounds[i][1] + 0.001
                        for i, group in enumerate(groups))
    if not fits:
        # Reserve enough frames for every line at a natural maximum speed.
        minimum = [max(1, math.ceil(max(min(0.5, b - a),
                    sum(length(c, v) / 1.30 + 0.12 for c, v in group) + (0.04 if group else 0)) * fps))
                   for (a, b), group in zip(old_bounds, groups)]
        if sum(minimum) > total:
            needed = sum(minimum) / fps
            raise ValueError(f"The selected voice needs at least {needed:.1f}s for these lines and shots; "
                             f"this video is {duration:g}s. Increase the duration or shorten the dialogue.")
        extra = total - sum(minimum)
        weights = [max(0.0, (b - a) * fps - n) for (a, b), n in zip(old_bounds, minimum)]
        if not sum(weights):
            weights = [b - a for a, b in old_bounds]
        shares = [extra * w / sum(weights) for w in weights]
        frames = [n + int(share) for n, share in zip(minimum, shares)]
        for i in sorted(range(len(frames)), key=lambda i: shares[i] % 1, reverse=True)[:total - sum(frames)]:
            frames[i] += 1
        cursor = 0
        for i, (shot, group, count) in enumerate(zip(shots, groups, frames)):
            start, end = cursor / fps, (cursor + count) / fps
            shot.update(start_frame=cursor, end_frame_exclusive=cursor + count,
                        start_seconds=start, end_seconds=end)
            cursor += count
            if group:
                speech = sum(length(c, v) for c, v in group)
                available = end - start - 0.04 - 0.12 * len(group)
                speed = max(1.0, speech / available)
                at = start + 0.04
                for cue, visible in group:
                    cue["time_seconds"] = round(at, 4)
                    at += length(cue, visible) / speed + 0.12
        by_id = {s["id"]: s for s in shots}
        for scene in plan.get("scenes") or []:
            members = [by_id[key] for key in scene["shot_ids"]]
            scene.update(start_seconds=members[0]["start_seconds"], end_seconds=members[-1]["end_seconds"],
                         start_frame=members[0]["start_frame"], end_frame_exclusive=members[-1]["end_frame_exclusive"])
        plan["dialogues"] = [{**c, "shot_id": s["id"], "scene_id": s["scene_id"]}
                             for s in shots for c in s.get("dialogue") or []]
        def remap_time(at):
            for (a, b), shot in zip(old_bounds, shots):
                if a <= at <= b:
                    return shot["start_seconds"] + (at - a) / (b - a) * (shot["end_seconds"] - shot["start_seconds"])
            return at
        for cue in plan.get("soundscape") or []:
            cue["start_seconds"], cue["end_seconds"] = remap_time(float(cue["start_seconds"])), remap_time(float(cue["end_seconds"]))
        from tara.diagnostics import log_event
        log_event("video", "speech_timeline", "retimed", duration=duration, cue_count=len(all_cues))
    manifest = {**manifest, "story_plan": plan, "prepared_speech_files": files, "separate_scene_speech": True}
    if not fits:
        from tara.video import render_video_story_plan
        project = {**project, "prompt": render_video_story_plan(plan, manifest.get("character_profiles"))}
    return {**project, "manifest": manifest}


def scene_speech(manifest, duration, folder, run, settings):
    """Return a padded dialogue guide and an exact-length speech mix."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    plan = manifest.get("story_plan") or {}
    dialogue = plan.get("dialogues", []) if manifest.get("lip_synced_requested") else []
    narration = plan.get("narration", []) if manifest.get("narration_requested") else []
    cues = sorted([(c, True) for c in dialogue if isinstance(c, dict) and c.get("text")] +
                  [(c, False) for c in narration if isinstance(c, dict) and c.get("text")],
                  key=lambda item: float(item[0]["time_seconds"]))
    if not cues:
        return None, None
    from tara.audio_mix import clarity_filter, narration_volume, volume_filter
    narration_gain = narration_volume(manifest)
    profiles = {str(p.get("name", "")).casefold(): p for p in manifest.get("character_profiles", [])
                if isinstance(p, dict)}
    files, filters, dialogue_labels, all_labels = [], [], [], []
    for i, (cue, visible) in enumerate(cues):
        start = float(cue["time_seconds"])
        end = float(cues[i + 1][0]["time_seconds"]) if i + 1 < len(cues) else duration
        if not 0 <= start < end <= duration + 0.001:
            raise ValueError("Speech cues must have distinct times within the scene.")
        profile = profiles.get(str(cue.get("speaker", "")).casefold(), {}) if visible else {}
        if not visible and not profile.get("voice_reference_video_id"):
            # Narration export voice: prefer a saved Qwen3-TTS reference
            # voice (Apache-2.0, monetisable) over macOS `say`, whose
            # recorded output is not licensed for monetised use.  The
            # selected character's voice narrates; stick figures need no
            # gallery character on screen to use it.
            profile = next((p for p in manifest.get("character_profiles", [])
                            if isinstance(p, dict)
                        and p.get("voice_reference_video_id")), profile)
        reference = profile.get("voice_reference_video_id")
        from tara.voice_presets import manifest_preset as _preset_of
        voice_preset = None if visible else _preset_of(manifest)
        prepared = (manifest.get("prepared_speech_files") or {}).get(_cue_key(cue, visible))
        if prepared and Path(prepared).is_file():
            audio = Path(prepared)
        else:
            audio, _ = _synthesize_cue(cue, visible, manifest, folder, i, run, settings)
        seconds = _speech_seconds(audio)
        speed = max(1.0, seconds / max(0.01, end - start - 0.08))
        if speed > 1.35:
            raise ValueError("A spoken line is too long for its scene. Shorten it or increase the duration.")
        files += ["-i", str(audio)]
        if not visible:
            # Narration intelligibility: presence EQ + de-ess + gentle
            # compression, never a pitch shift (formants drop = muffle).
            style = (voice_preset or {}).get("clarity_style", "neutral")
            modulation = f"aresample=48000,{clarity_filter(style)}"
        else:
            modulation = "aresample=48000" if reference else modulation_filter(profile)
        gain = "" if visible else f",{volume_filter(narration_gain)}"
        filters.append(f"[{i}:a]{modulation},atempo={speed:.6f}{gain},adelay={round(start * 1000)}:all=1[a{i}]")
        all_labels.append(f"[a{i}]")
        if visible:
            dialogue_labels.append(f"[a{i}]")
    def mix(labels, target, extra):
        if not math.isfinite(extra) or extra <= 0:
            raise ValueError("Speech mix duration must be positive and finite.")
        samples = math.ceil(extra * 48000)
        # WAV uses 16-bit mono PCM. Keep an independent file limit below
        # the RIFF size limit even if the filter graph fails to terminate.
        byte_limit = samples * 2 + 65536
        if byte_limit >= 2**32:
            raise ValueError("Speech mix exceeds the supported WAV size.")
        # Split the input streams by rendering each stem independently.
        chosen = [f for f in filters if any(f.endswith(label) for label in labels)]
        graph = ";".join(chosen + ["".join(labels) + f"amix=inputs={len(labels)}:normalize=0,"
                                   f"aresample=48000,apad=whole_len={samples},"
                                   f"atrim=end_sample={samples},asetpts=N/SR/TB[out]"])
        partial = target.with_name(target.stem + ".partial.wav")
        try:
            run(["ffmpeg", "-nostdin", "-v", "error", "-y", *files, "-filter_complex", graph,
                 "-map", "[out]", "-ar", "48000", "-ac", "1", "-t", f"{extra:.6f}",
                 "-fs", str(byte_limit), str(partial)])
            size = partial.stat().st_size
            if size > byte_limit or size < samples * 2 - 4096:
                raise ValueError("Speech mix did not produce the expected bounded audio.")
            partial.replace(target)
        finally:
            partial.unlink(missing_ok=True)
    mixed = folder / "mix.wav"
    mix(all_labels, mixed, duration)
    guide = None
    if dialogue_labels:
        guide = folder / "dialogue.wav"
        mix(dialogue_labels, guide, duration + 1.0)
    return guide, mixed
