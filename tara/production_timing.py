"""Measure voices and allocate scene frames before rendering any images."""
import math
from pathlib import Path


def prepare_timing(project, root, settings, stop, progress=None):
    from tara.video_production import schedule, speech_manifest, run, check_stop
    from tara.scene_speech import _cue_key, _speech_seconds, _synthesize_cue, scene_speech
    from tara.video_format import brief_video_format

    scenes = schedule(project)
    manifest = speech_manifest(project)
    plan = manifest.get("story_plan") or {}
    from tara.vocal_performance import performance_direction
    if performance_direction(manifest)[0] == "song":
        from tara.song_performance import prepare_song
        return prepare_song(project, root, settings, stop, progress)
    from tara.still_narration import is_still_narration
    from tara.stick_figure import is_stick_figure
    still = is_still_narration(manifest) or is_stick_figure(manifest)
    cues = sorted([(dict(c), True) for c in plan.get("dialogues", []) if manifest.get("lip_synced_requested") and not still]
                  + [(dict(c), False) for c in plan.get("narration", []) if manifest.get("narration_requested") or still],
                  key=lambda x: float(x[0]["time_seconds"]))
    if still and not cues:
        raise ValueError(
            "This visual style uses narration, but the "
            "plan has no narration script. Generate the prompt again so "
            "Tara writes one narration line per scene.")
    if not cues:
        return project, scenes, False
    # Wordless stick formats (captions-only / music-only): scene time
    # comes from caption reading time, no voice is synthesized, and
    # the speech mix is silence that the score replaces per scene.
    from tara.stick_growth import canonical_caption_settings
    _fmt, _caps = canonical_caption_settings(
        manifest.get("stick_caption_format"),
        bool(manifest.get("stick_captions")))
    manifest = {**manifest, "stick_caption_format": _fmt,
                "stick_captions": _caps}
    no_voice = bool(still and is_stick_figure(manifest)
                    and _fmt != "narration")
    folder = Path(root) / "speech"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Voice prep is proportional to audio length: synthesize unique
    # lines in parallel (macOS say / cached clips are cheap; reference
    # Qwen clips are content-cached), measure with ffprobe, no LLM or
    # Whisper in this stage. Progress reports real line counts.
    import time as _time
    from concurrent.futures import ThreadPoolExecutor
    unique, seen = [], set()
    for cue, visible in cues:
        key = _cue_key(cue, visible)
        if key not in seen:
            seen.add(key)
            unique.append((key, cue, visible))
    files, lengths = {}, {}
    started = _time.monotonic()
    done = 0
    def _one(item):
        index, (key, cue, visible) = item
        check_stop(stop)
        audio, _ = _synthesize_cue(cue, visible, manifest, folder, index,
                                     lambda cmd: run(cmd, stop), settings)
        seconds = _speech_seconds(audio)
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("A voice clip has no usable duration.")
        return key, str(audio), seconds
    if no_voice:
        for key, cue, _visible in unique:
            words = len(str(cue.get("text") or "").split())
            lengths[key] = max(1.6, words / 2.4 + 0.6)  # reading time
            files[key] = ""
        if progress:
            progress("Caption timing ready (no voice in this format)…",
                     stage="voice", fraction=1.0)
    with ThreadPoolExecutor(max_workers=min(4, len(unique) or 1)) as pool:
        for key, audio, seconds in pool.map(
                _one, enumerate([] if no_voice else unique)):
            files[key], lengths[key] = audio, seconds
            done += 1
            if progress:
                # Voice synthesis is the real long work: it belongs to
                # the voice stage (narration voice for stick/still,
                # character voices for dialogue), with real line counts,
                # elapsed and ETA. Measuring/allocating afterwards is
                # the fast timing stage.
                elapsed = _time.monotonic() - started
                eta = elapsed / done * (len(unique) - done) if done else 0
                progress(
                    f"Preparing {'narration' if still else 'character'} "
                    f"voice… line {done}/{len(unique)} "
                    f"({round(100 * done / len(unique))}%, "
                    f"{elapsed:.0f}s elapsed, ~{eta:.0f}s left)",
                    stage="voice", fraction=done / len(unique))
    fps = int(project["frame_rate"])
    if progress:
        progress(
            "Measuring narration and allocating scene time…"
            if still else
            "Measuring dialogue and allocating scene time…",
            stage="timing", fraction=0.5)
    # Race caption/state alignment: detect the outcome exactly as
    # the renderer will (brief + title + narration), so catch-up /
    # overtake / win cues are timed against the race actually
    # drawn, never ahead of it.
    race_outcome = ""
    if is_stick_figure(manifest) and cues:
        from tara.stick_growth import timing_race_outcome
        race_outcome = timing_race_outcome(" ".join([
            str(manifest.get("source_brief") or ""),
            str(project.get("title") or ""),
            " ".join(str(c.get("text") or "") for c, _v in cues)]))
    caption_schedule = None
    if no_voice and cues and scenes:
        # Captions-only pacing: one cue per scene, scene time
        # proportional to phrase word count with a minimum readable
        # duration and a payoff hold, across the planned total.
        # (Planner cue times / end-merging compressed captions 3+4+5
        # into the final payoff block while early scenes idled.)
        from tara.stick_growth import caption_cue_schedule
        total_seconds = sum(max(1, s["end"] - s["start"])
                            for s in scenes) / fps
        caption_schedule = caption_cue_schedule(
            [str(c.get("text") or "") for c, _v in cues],
            len(scenes), total_seconds, outcome=race_outcome)
        # One narration cue per distinct caption cue: a cue spanning
        # scenes stays ONE cue (unique in the manifest, revealed
        # once across the span), never split fragments or repeats.
        unique_entries, seen_cues = [], set()
        for entry in caption_schedule:
            if entry["cue_index"] not in seen_cues:
                seen_cues.add(entry["cue_index"])
                unique_entries.append(entry)
        cues = [({**cues[min(i, len(cues) - 1)][0],
                  "text": entry["text"],
                  "time_seconds": entry["cue_start"],
                  "duration_seconds": entry["cue_duration"],
                  "scene_span": entry.get("scenes", 1)}, False)
                for i, entry in enumerate(unique_entries)]
        for cue, visible in cues:
            lengths[_cue_key(cue, visible)] = max(
                1.6, len(str(cue.get("text") or "").split()) / 2.4 + 0.6)
    groups = [[] for _ in scenes]
    if no_voice and caption_schedule:
        # The cue belongs to the first scene of its span; later
        # spanned scenes show the same cue continuing (renderer
        # reads cue timing), not a restarted fragment.
        cue_by_index = {entry["cue_index"]: cue
                        for entry, (cue, _v) in zip(
                            [e for e in caption_schedule
                             if e["start"] == e["cue_start"]], cues)}
        for scene_index, entry in enumerate(caption_schedule):
            if entry["start"] == entry["cue_start"] \
                    and scene_index < len(groups):
                cue = cue_by_index[entry["cue_index"]]
                groups[scene_index].append(
                    (cue, False, lengths[_cue_key(cue, False)]))
    else:
        for cue, visible in cues:
            at = float(cue["time_seconds"])
            index = next((i for i, s in enumerate(scenes)
                          if s["start"]/fps <= at < s["end"]/fps),
                         len(scenes)-1)
            groups[index].append(
                (cue, visible, lengths[_cue_key(cue, visible)]))
    original = [s["end"]-s["start"] for s in scenes]
    if still:
        # Scene duration is derived from measured narration + breath.
        # The voice is never sped up and lines never overlap.
        from tara.still_narration import layout_narration
        if no_voice:
            # Wordless formats keep the planned timeline exactly: the
            # plan duration is the contract (a 10s plan must not become
            # 26s of reading-time + per-scene lead/breath/minimum).
            # Caption reveal speed adapts inside each planned scene.
            total_frames = sum(max(1, s["end"] - s["start"])
                               for s in scenes)
            counts = [max(1, round(entry["duration"] * fps))
                      for entry in caption_schedule[:len(scenes)]]
            # Preserve the planned total exactly (rounding drift
            # lands on the longest scene, never the payoff hold).
            drift = total_frames - sum(counts)
            if drift and counts:
                longest = max(range(len(counts) - 1 or 1),
                              key=lambda k: counts[k]) if len(counts) > 1 else 0
                counts[longest] = max(1, counts[longest] + drift)
            positions = []
            for scene_index, entry in enumerate(caption_schedule):
                group = groups[scene_index] \
                    if scene_index < len(groups) else []
                lead = min(0.3, entry["cue_duration"] * 0.08) \
                    if entry["start"] == entry["cue_start"] else 0.0
                step = max(0.0, (entry["duration"] - lead)
                           / max(1, len(group)))
                positions.append([lead + step * k
                                  for k in range(len(group))])
        else:
            counts, positions = layout_narration(
                scenes,
                [[(cue, seconds) for cue, _visible, seconds in group]
                 for group in groups], fps)
            if race_outcome:
                # Voice narration carries the same captions: delay
                # race-event cues to the visual state by borrowing
                # only silence (lead/breath slack), preserving the
                # total frames and every voice clip untouched.
                from tara.stick_growth import align_race_scene_counts
                scene_texts = [
                    " ".join(str(cue.get("text") or "")
                             for cue, _visible, _seconds in group)
                    for group in groups]
                min_counts = []
                for index, group in enumerate(groups):
                    if group:
                        need = 0.3 + sum(s for _c, _v, s in group) \
                            + 0.35 * (len(group) - 1) \
                            + (0.6 if index == len(groups) - 1
                               else 0.25)
                    else:
                        need = 1.4 if index == len(groups) - 1 else 1.2
                    min_counts.append(min(
                        counts[index],
                        max(1, math.ceil(need * fps))))
                counts = align_race_scene_counts(
                    counts, scene_texts, race_outcome, fps, min_counts)
        timed, timeline, cursor = {True: [], False: []}, [], 0
        for scene, group, starts, count in zip(scenes, groups, positions, counts):
            for (cue, visible, _seconds), at in zip(group, starts):
                timed[visible].append(
                    {**cue, "time_seconds": (cursor + round(at * fps)) / fps})
            timeline.append({**scene, "start": cursor, "end": cursor + count,
                             "part": 0, "parts": 1})
            cursor += count
        duration = cursor / fps
        timing = {"scenes": [{k: s[k] for k in ("start", "end", "shot", "part", "parts")}
                             for s in timeline],
                  "dialogues": [], "narration": timed[False],
                  "dialogue_intervals": []}
        updated_manifest = {**project["manifest"], "production_timing": timing,
                            "stick_caption_format": _fmt,
                            "stick_captions": _caps,
                            "narration_requested": True,
                            "lip_synced_requested": False}
        speech = {**manifest, "prepared_speech_files": files,
                  "story_plan": {**plan, "dialogues": [],
                                 "narration": timed[False]}}
        check_stop(stop)
        if no_voice:
            import wave as _wave
            with _wave.open(str(folder / "mix.wav"), "wb") as wav:
                wav.setnchannels(2)
                wav.setsampwidth(2)
                wav.setframerate(48000)
                wav.writeframes(b"\x00\x00\x00\x00"
                                * int(duration * 48000))
            updated_manifest["narration_requested"] = False
        else:
            scene_speech(speech, duration, folder,
                         lambda cmd: run(cmd, stop), settings)
        return ({**project, "target_duration": duration,
                 "manifest": updated_manifest}, timeline, True)

    def layout(speed):
        offsets, minimum = [], []
        for scene, group in zip(scenes, groups):
            cursor, positions = 0.0, []
            for cue, visible, seconds in group:
                at = max(float(cue["time_seconds"])-scene["start"]/fps, cursor)
                positions.append((cue, visible, at))
                # Phrase gap: lines must not run into each other.
                cursor = at + seconds/speed + .30
            offsets.append(positions)
            # Preserve at least a brief readable visual beat, without forcing
            # every shot to retain its original length when speech needs room.
            minimum.append(max(min(scene["end"]-scene["start"], fps), math.ceil(cursor*fps)))
        return offsets, minimum

    explicit = brief_video_format(str(project["manifest"].get("source_brief") or
                                      (project["prompt"] if project["manifest"].get("input_mode") == "video_prompt" else "")))
    auto = project["manifest"].get("auto_duration") is True and "target_duration" not in explicit
    limit = (60 if project["aspect_ratio"] == "9:16" else 600)*fps
    speed = 1.0
    offsets, minimum = layout(1.0)
    counts = [max(a, b) for a, b in zip(original, minimum)]
    # Reallocate spare time from later visual beats before extending an automatic
    # plan. Growing each shot independently adds unnecessary time to the video.
    budget = sum(original)
    if sum(counts) > budget:
        if auto and sum(minimum) > budget:
            budget = min(limit, sum(minimum))
        if sum(minimum) > budget:
            speed = 1.30
            offsets, minimum = layout(speed)
        if sum(minimum) > budget:
            raise ValueError("The selected voices need more time than the requested video allows. "
                             "Shorten the dialogue or request a longer video.")
        total = min(limit, max(sum(original), sum(minimum))) if auto else sum(original)
        spare = total-sum(minimum)
        weights = [max(0, a-b) for a, b in zip(original, minimum)]
        if not sum(weights):
            weights = [1]*len(weights)
        shares = [spare*w/sum(weights) for w in weights]
        counts = [n+int(s) for n, s in zip(minimum, shares)]
        for i in sorted(range(len(counts)), key=lambda n: shares[n] % 1, reverse=True)[:total-sum(counts)]:
            counts[i] += 1
    # Freeze the adjusted cue times and split long visual clips at the model limit.
    timed, timeline, intervals, cursor = {True: [], False: []}, [], [], 0
    for scene, positions, count in zip(scenes, offsets, counts):
        for cue, visible, at in positions:
            time = (cursor+round(at*fps))/fps
            timed[visible].append({**cue, "time_seconds": time})
            if visible:
                intervals.append([time, time+lengths[_cue_key(cue, visible)]/speed])
        parts = max(1, math.ceil(count/(12*fps)))
        for part in range(parts):
            a, b = cursor+round(count*part/parts), cursor+round(count*(part+1)/parts)
            timeline.append({**scene, "start": a, "end": b, "part": part, "parts": parts})
        cursor += count
    duration = cursor/fps
    timing = {"scenes": [{k: s[k] for k in ("start", "end", "shot", "part", "parts")} for s in timeline],
              "dialogues": timed[True], "narration": timed[False], "dialogue_intervals": intervals}
    updated_manifest = {**project["manifest"], "production_timing": timing}
    speech = {**manifest, "prepared_speech_files": files,
              "story_plan": {**plan, "dialogues": timed[True], "narration": timed[False]}}
    check_stop(stop)
    scene_speech(speech, duration, folder, lambda cmd: run(cmd, stop), settings)
    return {**project, "target_duration": duration, "manifest": updated_manifest}, timeline, True
