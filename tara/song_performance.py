"""Generate and align one continuous sung performance before scene rendering."""
import json
import os
from pathlib import Path
import re
import shutil
import sys
import wave

from tara.config import DATA_DIR
from tara.scene_audio import _words


def runtime_python():
    return DATA_DIR / "runtime" / "ace-step-1.5" / ".venv" / "bin" / "python"


def align_lyrics(cues, words):
    """Require one exact, contiguous Whisper match for every requested lyric."""
    tokens = [(token, float(w["start"]), float(w["start"]) + float(w["duration"]))
              for w in words for token in _words(w["text"]).split()]
    expected = [_words(c["text"]).split() for c, _ in cues]
    flat = [word for line in expected for word in line]
    if not flat or any(not line for line in expected):
        raise ValueError("No lyrics were provided.")
    observed = [t[0] for t in tokens]
    if observed != flat:
        raise ValueError("The singing model did not reproduce all requested lyrics clearly.")
    index, intervals = 0, []
    for line in expected:
        intervals.append((tokens[index][1], tokens[index + len(line) - 1][2]))
        index += len(line)
    return intervals


def _song_section(prompt):
    text = str(prompt or "")
    match = re.search(r"(?ims)^\s*(?:VOICE\s+AND\s+MUSIC|MUSIC\s+DIRECTION|AUDIO\s+DIRECTION)\s*\n(.*?)(?=^\s*[A-Z][A-Z0-9 &/-]{2,}\s*$|\Z)", text)
    return " ".join(line.strip(" -*•\t") for line in match.group(1).splitlines() if line.strip()) if match else ""


def _song_tempo(project, cues):
    text = str(project.get("prompt") or "")
    explicit = re.search(r"(?i)(?:tempo|bpm)[^\d]{0,30}(\d{2,3})\s*(?:bpm)?", text)
    if explicit:
        return max(60, min(180, int(explicit.group(1))))
    gaps = [float(b[0]["time_seconds"]) - float(a[0]["time_seconds"])
            for a, b in zip(cues, cues[1:])]
    median_gap = sorted(gaps)[len(gaps) // 2] if gaps else 2.0
    return max(60, min(180, round(240 / median_gap))) if median_gap > 0 else 120


def prepare_song(project, root, settings, stop):
    from tara.video_production import schedule, speech_manifest, run, check_stop
    from tara.video_speech_review import _english_segments
    manifest = speech_manifest(project)
    plan = manifest.get("story_plan") or {}
    cues = sorted([(dict(c), True) for c in plan.get("dialogues", []) if manifest.get("lip_synced_requested")]
                  + [(dict(c), False) for c in plan.get("narration", []) if manifest.get("narration_requested")],
                  key=lambda item: float(item[0]["time_seconds"]))
    if not cues:
        return project, schedule(project), False
    languages = [str(l.get("code", "")).lower() for l in manifest.get("video_languages", [])]
    if languages and any(code != "en" for code in languages):
        raise ValueError("Song alignment currently supports English. Choose English or use a recorded performance.")
    speakers = {str(c.get("speaker") or "Narrator").casefold() if visible else "narrator" for c, visible in cues}
    if len(speakers) > 1:
        raise ValueError("Song performance currently supports one singer per video.")
    python = runtime_python()
    if not python.is_file():
        raise ValueError("Install the ACE-Step singing runtime with scripts/install_singing_macos.sh.")
    runtime = python.parents[2]
    script = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "scripts" / "tara-sing-ace.py"
    folder = Path(root) / "speech"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    fps = int(project["frame_rate"])
    old_duration = float(project["target_duration"])
    duration = max(10.0, old_duration) if manifest.get("auto_duration") else old_duration
    timeline_scenes = schedule(project)
    verses, previous_scene = [], None
    for cue, visible in cues:
        at = float(cue["time_seconds"])
        scene_index = next((i for i, scene in enumerate(timeline_scenes)
                            if scene["start"] / fps <= at < scene["end"] / fps), 0)
        if previous_scene is None or scene_index != previous_scene:
            verses.append([])
        verses[-1].append(str(cue["text"]).strip())
        previous_scene = scene_index
    lyrics = "\n\n".join("[Verse " + str(i + 1) + "]\n" + "\n".join(lines)
                          for i, lines in enumerate(verses))
    if len(lyrics) > 4000:
        raise ValueError("The song exceeds the singing model's lyric limit.")
    from tara.vocal_performance import performance_direction
    _, direction = performance_direction(manifest)
    bpm = _song_tempo(project, cues)
    profile_note = ""
    profiles = {str(p.get("name", "")).casefold(): p for p in manifest.get("character_profiles", [])}
    if cues[0][1]:
        profile = profiles.get(str(cues[0][0].get("speaker", "")).casefold(), {})
        profile_note = str(profile.get("voice_description") or "").strip()[:100]
    music_note = _song_section(project.get("prompt"))[:180]
    style = ("Make a bright, melodic children's nursery-rhyme performance in English. One youthful solo lead, "
             "close, clean and clearly foregrounded. Articulate every consonant and word; use natural, "
             "steady sing-song phrasing with sustained vowels. Keep any accompaniment soft beneath the lead. "
             "No backing or harmony voices, ad-libs, spoken intro, extra words, or outro. Sing the supplied "
             "verse lines verbatim, once each and in order. ")
    caption = (style + ("Singer character: " + profile_note + ". " if profile_note else "") +
               ("User's music direction: " + music_note + ". " if music_note else "") + direction)[:500]
    reference = None
    if cues[0][1]:
        ref_id = profiles.get(str(cues[0][0].get("speaker", "")).casefold(), {}).get("voice_reference_video_id")
        if ref_id:
            from tara.character_references import reference_path
            ref = reference_path(ref_id, "voice.wav")
            if ref.is_file():
                reference = str(ref)
    import tempfile
    with tempfile.TemporaryDirectory(prefix="song-", dir=folder) as tmp:
        tmp = Path(tmp)
        for seed in range(42, 50):
            check_stop(stop)
            intervals = None
            request = {"root": str(runtime), "output_dir": str(tmp), "result": str(tmp / "result.json"),
                       "caption": caption, "lyrics": lyrics, "language": "en", "bpm": bpm,
                       "timesignature": "4", "inference_steps": 12,
                       "duration": max(10, duration), "seed": seed, "reference_audio": reference}
            req = tmp / "request.json"
            req.write_text(json.dumps(request))
            run([python, script, req], stop, {**os.environ, "ACESTEP_LM_BACKEND": "mlx",
                                            "ACESTEP_CHECKPOINTS_DIR": str(runtime / "checkpoints")})
            result = Path(json.loads((tmp / "result.json").read_text())["path"])
            wav = tmp / "recognition.wav"
            filtered = tmp / "recognition-clear.wav"
            run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", result, "-ac", "1", "-ar", "16000", wav], stop)
            run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", result, "-af",
                 "highpass=f=120,lowpass=f=6500", "-ac", "1", "-ar", "16000", filtered], stop)
            recognition_available = False
            for recognition_wav in (wav, filtered):
                words = _english_segments(recognition_wav, include_low_confidence=True)
                if words is None:
                    continue
                recognition_available = True
                try:
                    intervals = align_lyrics(cues, words)
                    if intervals[-1][1] + .15 > duration:
                        raise ValueError("The sung lyrics exceed the requested video duration.")
                    break
                except ValueError:
                    intervals = None
            if intervals is not None:
                break
            if not recognition_available:
                raise ValueError("Install Whisper base English to align the sung lyrics.")
            if seed == 49:
                raise ValueError("The singing model did not reproduce all requested lyrics clearly after eight takes. Tara kept exact word-for-word Whisper verification; no mismatched take was accepted.")
        for name in (["mix.wav", "dialogue.wav"] if cues[0][1] else ["mix.wav"]):
            run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", result, "-af", "apad",
                 "-t", str(duration), "-ar", "48000", "-ac", "1", folder / name], stop)
    timeline = timeline_scenes
    # Map shot boundaries between actual lyric intervals, preserving shot order.
    import bisect
    original = [float(c["time_seconds"]) for c, _ in cues]
    total = round(duration * fps)
    edges = [0]
    for scene in timeline[:-1]:
        boundary = scene["end"] / fps
        i = bisect.bisect_left(original, boundary)
        low = intervals[i-1][1] if i else 0
        high = intervals[i][0] if i < len(intervals) else duration
        fraction = boundary / old_duration
        candidate = round(max(low, min(high, fraction * duration)) * fps)
        edges.append(max(edges[-1]+1, min(total-(len(timeline)-len(edges)), candidate)))
    edges.append(total)
    for i, scene in enumerate(timeline):
        scene.update(start=edges[i], end=edges[i+1], part=0, parts=1)
    timed = {True: [], False: []}
    for (cue, visible), (start, end) in zip(cues, intervals):
        timed[visible].append({**cue, "time_seconds": start})
    timing = {"scenes": [{k: s[k] for k in ("start", "end", "shot", "part", "parts")} for s in timeline],
              "dialogues": timed[True], "narration": timed[False],
              "dialogue_intervals": [list(t) for t, (_, visible) in zip(intervals, cues) if visible]}
    updated = {**project["manifest"], "production_timing": timing}
    return {**project, "target_duration": duration, "manifest": updated}, timeline, True
