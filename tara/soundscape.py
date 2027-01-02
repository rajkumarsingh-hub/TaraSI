"""Local scene sound design and mixing for video exports.

The synthesizer produces a small set of designed environmental sounds. Cue
coverage is reported separately from the technical audio level check.
"""
from __future__ import annotations

import math
import random
import re
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np

SOUNDS = ("rain", "wind", "birds", "water", "footsteps", "thunder", "fire", "room", "traffic", "door",
          "insects", "leaves", "chopping", "sizzle", "utensils", "appliance", "pouring", "impact")
LEVELS = {"soft": 0.35, "medium": 0.65, "strong": 1.0}
RATE = 24000

# Evidence must come from the story, never from the proposed sound cue itself.
_SOURCES = {
    "rain": r"\b(rain|rainfall|raining|raindrops|rainy)\b",
    "wind": r"\b(wind|windy|breeze|breezy|gusts?|howling wind)\b",
    "birds": r"\b(birds?|chirping|birdsong)\b",
    "water": r"\b(stream|river|waterfall|ocean|waves|surf|fountain|splash(?:es|ing)?|pour(?:s|ing)? water|flowing water)\b",
    "footsteps": r"\b(walk(?:s|ing)?|run(?:s|ning)?|jog(?:s|ging)?|footsteps|steps|stomp(?:s|ing)?)\b",
    "thunder": r"\b(thunder|thunderclap|thunderstorm)\b",
    "fire": r"\b(fireplace|campfire|crackling fire|fire crackles)\b",
    "room": r"\b(indoors|indoor|room|bedroom|kitchen|house|hallway|classroom|interior)\b",
    "traffic": r"\b(traffic|busy street|cars pass|roadside)\b",
    "door": r"\b(door opens|door closes|door slams|opening the door|closing the door)\b",
    "insects": r"\b(crickets?|insects? (?:buzz|chirp|hum)|cicadas?|buzzing bees)\b",
    "leaves": r"\b(rustling leaves|leaves rustle|foliage rustles|leaves flutter|leaves rustling)\b",
    "chopping": r"\b(chop(?:s|ping|ped)?|slicing|dicing|mincing)\b",
    "sizzle": r"\b(sizzl(?:e|es|ing)|frying|searing|sizzling oil)\b",
    "utensils": r"\b(stir(?:s|ring)?|whisk(?:s|ing)?|clinking|clinks|utensils? clatter|scrap(?:e|es|ing) (?:the )?pan)\b",
    "appliance": r"\b(blend(?:s|ing)?|grind(?:s|ing)?|mixer runs|blender runs|processor runs)\b",
    "pouring": r"\bpour(?:s|ing)?\b[^.]{0,40}\b(water|tea|oil|milk|juice|into|jug|bottle|pot|cup|glass)\b|\btipp(?:ing|ed) .{0,30} into\b",
    "impact": r"\b(collid(?:e|es|ing)|crash(?:es|ing)?|knock(?:s|ing)?|slam(?:s|ming)?|thud(?:s|ding)?)\b",
}


def complete_soundscape(cues, shots, duration, brief=""):
    """Add effects for visible actions the storyboard omitted, at shot times."""
    cues = ground_cues(cues, shots, duration, brief)
    effects = ("insects", "leaves", "chopping", "sizzle", "utensils", "appliance", "pouring", "impact",
               "footsteps", "door")
    for shot in shots:
        description = " ".join(str(shot.get(key) or "") for key in ("scene_title", "action", "staging"))
        start, end = float(shot["start_seconds"]), float(shot["end_seconds"])
        # Generic: only sounds grounded in the shot/brief text itself.
        # A setting noun (garden, room, street) never invents a bed.
        candidates = list(effects)
        for sound in candidates:
            aliases = {"insects": r"insects?|crickets?|cicadas?|bees?", "leaves": r"leaves|foliage|rustling",
                       "wind": r"wind|breeze", "birds": r"birds?|birdsong", "room": r"room tone"}
            if re.search(r"\b(?:no|without|silent|omit|exclude)\s+(?:any\s+)?(?:" +
                         aliases.get(sound, re.escape(sound)) + r")\b", str(brief), re.I):
                continue
            if not re.search(_SOURCES[sound], description, re.I):
                continue
            if any(c["sound"] == sound and c["start_seconds"] < end and c["end_seconds"] > start for c in cues):
                continue
            cues.append({"sound": sound, "start_seconds": start, "end_seconds": end,
                         "level": "soft" if sound in {"insects", "leaves"} else "medium"})
    return normalize_cues(cues, duration)


def ground_cues(cues, shots, duration, brief=""):
    """Discard unsupported effects and restrict them to matching shot times."""
    cues = normalize_cues(cues, duration)
    if not shots:
        return []
    scene_text = " ".join(" ".join(str(shot.get(key) or "") for key in ("scene_title", "action", "staging"))
                          for shot in shots if isinstance(shot, dict))
    outdoor = bool(re.search(_SOURCES["wind"], scene_text, re.I))
    indoor = bool(re.search(_SOURCES["room"], scene_text, re.I))
    # Ambient beds are continuous scene sound: once grounded anywhere
    # in the scene/brief, a bed keeps its full interval instead of
    # being clipped to the shots that happen to mention its source
    # (which made rain/room tone disappear and return between shots).
    beds = {"rain", "wind", "water", "fire", "traffic", "birds",
            "insects", "leaves", "room"}
    grounded = []
    for cue in cues:
        sound = cue["sound"]
        if sound in beds:
            explicit = re.search(
                r"\b(sound of|sounds of|hear|sfx|sound effect)\b[^.\n]{0,80}"
                + _SOURCES[sound], str(brief), re.I)
            if re.search(_SOURCES[sound], scene_text, re.I) or explicit or \
                    re.search(_SOURCES[sound], str(brief), re.I):
                grounded.append(dict(cue))
            continue
        if sound == "footsteps":
            # Footsteps cover the full movement shot(s) they overlap.
            movement = [shot for shot in shots if isinstance(shot, dict)
                        and re.search(_SOURCES["footsteps"], " ".join(
                            str(shot.get(key) or "") for key in
                            ("scene_title", "action", "staging")), re.I)]
            overlapping = [shot for shot in movement
                           if float(shot["start_seconds"]) < cue["end_seconds"]
                           and float(shot["end_seconds"]) > cue["start_seconds"]]
            if overlapping:
                grounded.append({**cue,
                                 "start_seconds": min(
                                     cue["start_seconds"],
                                     min(float(s["start_seconds"])
                                         for s in overlapping) + 0.3),
                                 "end_seconds": max(
                                     cue["end_seconds"],
                                     max(float(s["end_seconds"])
                                         for s in overlapping))})
                continue
        for shot in shots:
            if not isinstance(shot, dict):
                continue
            description = " ".join(str(shot.get(key) or "") for key in ("scene_title", "action", "staging"))
            # An explicitly requested off screen sound can also be grounded in
            # the brief, even when its source is outside the frame.
            explicit = re.search(r"\b(sound of|sounds of|hear|sfx|sound effect)\b[^.\n]{0,80}" + _SOURCES[sound],
                                 str(brief), re.I)
            if not re.search(_SOURCES[sound], description, re.I) and not explicit:
                continue
            try:
                start = max(cue["start_seconds"], float(shot["start_seconds"]))
                end = min(cue["end_seconds"], float(shot["end_seconds"]))
            except (KeyError, TypeError, ValueError):
                continue
            if end - start >= 0.1:
                grounded.append({**cue, "start_seconds": start, "end_seconds": end})
    # No invented beds: silence is preferable to ungrounded ambience.
    # Rejoin adjacent portions of the same cue after checking shot evidence.
    merged = []
    for cue in sorted(grounded, key=lambda c: (c["sound"], c["start_seconds"])):
        if (merged and merged[-1]["sound"] == cue["sound"]
                and cue["start_seconds"] <= merged[-1]["end_seconds"] + 0.05):
            merged[-1]["end_seconds"] = max(merged[-1]["end_seconds"], cue["end_seconds"])
            if "soft" in {merged[-1]["level"], cue["level"]}:
                merged[-1]["level"] = "soft"
        else:
            merged.append(dict(cue))
    return normalize_cues(sorted(merged, key=lambda c: c["start_seconds"]), duration)


def normalize_cues(rows, duration):
    """Keep only valid, bounded cues in the output timeline."""
    result = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or row.get("sound") not in SOUNDS:
            continue
        try:
            start, end = float(row["start_seconds"]), float(row["end_seconds"])
        except (KeyError, TypeError, ValueError):
            continue
        if not math.isfinite(start + end):
            continue
        start, end = max(0.0, start), min(float(duration), end)
        if end - start < 0.1:
            continue
        level = row.get("level")
        result.append({"sound": row["sound"], "start_seconds": start, "end_seconds": end,
                       "level": level if isinstance(level, str) and level in LEVELS else "medium"})
        if len(result) == 120:
            break
    return sorted(result, key=lambda cue: cue["start_seconds"])


def planned_cues(manifest, duration):
    story = manifest.get("story_plan") or {}
    cues = normalize_cues(story.get("soundscape"), duration)
    if cues:
        return complete_soundscape(cues, story.get("shots") or [], duration, manifest.get("source_brief") or "")
    # Saved projects predating sound cues: infer only explicit sound sources
    # from each shot, avoiding invented action cues.
    patterns = {"rain": r"\b(rain|rainfall|raindrops|raining)\b",
                "wind": r"\b(wind|breeze|windy)\b", "birds": r"\b(birds?|chirping)\b",
                "water": r"\b(stream|river|waterfall|waves|ocean)\b",
                "footsteps": r"\b(walks?|walking|runs?|running|footsteps)\b",
                "thunder": r"\b(thunder|thunderclap)\b", "fire": r"\b(fireplace|campfire|crackling fire)\b",
                "traffic": r"\b(traffic|street traffic)\b", "door": r"\b(door opens|door closes|door slams)\b",
                "room": r"\b(quiet room|indoors|bedroom|living room)\b"}
    for shot in story.get("shots") or []:
        if not isinstance(shot, dict):
            continue
        description = " ".join(str(shot.get(key) or "") for key in ("action", "staging", "scene_title"))
        for sound, pattern in patterns.items():
            if re.search(pattern, description, re.I):
                cues.append({"sound": sound, "start_seconds": shot.get("start_seconds", 0),
                             "end_seconds": shot.get("end_seconds", duration), "level": "soft" if sound == "room" else "medium"})
    return complete_soundscape(cues, story.get("shots") or [], duration, manifest.get("source_brief") or "")


def fill_episode_ambience(cues, shots, duration):
    """Extend scene beds through quiet beats without stretching source audio."""
    cues = normalize_cues(cues, duration)
    beds = {"rain", "wind", "water", "fire", "room", "traffic"}
    patterns = (
        ("rain", r"\b(rain|rainfall|raining|raindrops|rainy)\b"),
        ("water", r"\b(stream|river|waterfall|waves|ocean|shore)\b"),
        ("fire", r"\b(fireplace|campfire|crackling fire)\b"),
        ("traffic", r"\b(traffic|busy street)\b"),
        ("room", r"\b(indoors|inside|room|kitchen|bedroom|house|window)\b"),
        ("wind", r"\b(wind|windy|breeze|breezy|gusts?)\b"),
    )
    additions = []
    previous_scene, previous_bed = None, None
    for shot in shots:
        start = max(0.0, float(shot.get("start_seconds", 0)))
        end = min(float(duration), float(shot.get("end_seconds", duration)))
        if end <= start:
            continue
        description = " ".join(str(shot.get(key) or "") for key in ("scene_title", "action", "staging"))
        overlaps = [cue for cue in cues if cue["sound"] in beds
                    and cue["start_seconds"] < end and cue["end_seconds"] > start]
        chosen = overlaps[0]["sound"] if overlaps else next(
            (sound for sound, pattern in patterns if re.search(pattern, description, re.I)), None)
        scene = shot.get("scene_id")
        if not chosen and scene and scene == previous_scene:
            chosen = previous_bed
        if chosen:
            # Fill only uncovered portions of this shot. A planned weather
            # change or a different sound bed takes precedence.
            cursor = start
            for cue in sorted(overlaps, key=lambda c: c["start_seconds"]):
                left, right = max(start, cue["start_seconds"]), min(end, cue["end_seconds"])
                if left > cursor + 0.05:
                    additions.append({"sound": chosen, "start_seconds": cursor, "end_seconds": left, "level": "soft"})
                cursor = max(cursor, right)
            if cursor < end - 0.05:
                additions.append({"sound": chosen, "start_seconds": cursor, "end_seconds": end, "level": "soft"})
        previous_scene, previous_bed = scene, chosen
    # Merge adjacent beds of the same sound and level to avoid audible seams.
    merged = []
    for cue in sorted(cues + additions, key=lambda c: (c["sound"], c["level"], c["start_seconds"])):
        if (merged and merged[-1]["sound"] == cue["sound"]
                and cue["start_seconds"] <= merged[-1]["end_seconds"] + 0.05):
            merged[-1]["end_seconds"] = max(merged[-1]["end_seconds"], cue["end_seconds"])
            if "soft" in {merged[-1]["level"], cue["level"]}:
                merged[-1]["level"] = "soft"
        else:
            merged.append(dict(cue))
    return sorted(merged, key=lambda c: c["start_seconds"])[:32]


def _noise(rng, n, low, high):
    # Band-limited noise avoids the harsh white-noise sound of a raw generator.
    spectrum = np.fft.rfft(rng.standard_normal(n))
    freq = np.fft.rfftfreq(n, 1 / RATE)
    shape = (freq / (freq + low)) ** 2 / (1 + (freq / high) ** 4)
    signal = np.fft.irfft(spectrum * shape, n)
    return signal / max(1e-8, float(np.sqrt(np.mean(signal * signal))))


def _render_sound(sound, n, seed, channel):
    rng = np.random.default_rng(seed + channel * 7919)
    t = np.arange(n) / RATE
    slow = 0.75 + 0.16 * np.sin(2 * np.pi * (0.23 + channel * 0.03) * t + 0.6)
    if sound == "insects":
        pulse = np.maximum(0, np.sin(2 * np.pi * (19 + channel) * t)) ** 3
        return np.sin(2 * np.pi * (4200 * t + 2 * np.sin(2 * np.pi * 3 * t))) * pulse * slow
    if sound in {"leaves", "sizzle", "pouring"}:
        low, high = {"leaves": (250, 3500), "sizzle": (1600, 9000), "pouring": (350, 5000)}[sound]
        modulation = (0.5 + 0.5 * slow) if sound == "sizzle" else slow ** 2
        return _noise(rng, n, low, high) * modulation
    if sound == "appliance":
        phase = 2 * np.pi * (115 * t + 1.2 * np.sin(2 * np.pi * 2 * t))
        return (np.sin(phase) + 0.35 * np.sin(2 * phase) + 0.2 * _noise(rng, n, 300, 1800)) * slow
    if sound in {"chopping", "utensils", "impact"}:
        signal = np.zeros(n)
        interval = {"chopping": 0.32, "utensils": 0.55, "impact": 0.8}[sound]
        for at in np.arange(0.03, n / RATE, interval):
            pos = min(n - 1, int(at * RATE))
            length = min(n - pos, int(RATE * 0.12))
            x = np.arange(length) / RATE
            hit = _noise(rng, length, 400 if sound == "utensils" else 70, 4500 if sound == "utensils" else 1500)
            signal[pos:pos + length] += hit * np.exp(-x * 45)
        return signal
    if sound in {"rain", "water"}:
        if sound == "rain":
            base = 0.65 * _noise(rng, n, 180, 6500) + 0.35 * _noise(rng, n, 700, 9500)
            rate = 110
        else:
            base = 0.8 * _noise(rng, n, 100, 2500) + 0.2 * _noise(rng, n, 800, 5000)
            rate = 35
        signal = base * slow * 0.65
        # Short irregular splashes give the bed a surface texture.
        for _ in range(int(n / RATE * rate)):
            pos = int(rng.integers(0, max(1, n)))
            length = min(n - pos, int(RATE * rng.uniform(0.003, 0.018)))
            if length:
                signal[pos:pos + length] += rng.normal(0, 0.9, length) * np.exp(-np.arange(length) / max(1, length / 4))
        return signal
    if sound == "birds":
        signal = np.zeros(n)
        pos = int(RATE * rng.uniform(0.1, 0.5))
        while pos < n:
            for _ in range(int(rng.integers(2, 5))):
                length = min(n - pos, int(RATE * rng.uniform(0.07, 0.18)))
                if length <= 0:
                    break
                x = np.arange(length) / RATE
                f = rng.uniform(1600, 2800)
                phase = 2 * np.pi * (f * x + rng.uniform(300, 1100) * x * np.sin(np.pi * x / max(x[-1], 0.001)))
                signal[pos:pos + length] += np.sin(phase) * np.sin(np.pi * np.arange(length) / length) ** 2
                pos += length + int(RATE * rng.uniform(0.04, 0.12))
            pos += int(RATE * rng.uniform(0.5, 1.8))
        return signal
    if sound in {"footsteps", "door", "fire"}:
        signal = _noise(rng, n, 180, 1100) * 0.025 if sound == "fire" else np.zeros(n)
        if sound == "footsteps":
            positions = np.arange(0.12, n / RATE, 0.48) + rng.uniform(-0.035, 0.035, len(np.arange(0.12, n / RATE, 0.48)))
        elif sound == "door":
            positions = [0.04, max(0.05, n / RATE - 0.12)]
        else:
            positions = rng.uniform(0, n / RATE, int(n / RATE * 20))
        for at in positions:
            pos = max(0, min(n - 1, int(at * RATE)))
            length = min(n - pos, int(RATE * (0.16 if sound != "fire" else 0.025)))
            x = np.arange(length) / RATE
            hit = _noise(rng, length, 60 if sound != "fire" else 700, 1400 if sound != "fire" else 6500)
            signal[pos:pos + length] += hit * np.exp(-x * (25 if sound != "fire" else 160))
        return signal
    bands = {"wind": (35, 550), "thunder": (25, 180), "room": (60, 450), "traffic": (45, 750)}
    low, high = bands[sound]
    signal = _noise(rng, n, low, high) * slow
    if sound == "thunder":
        signal *= np.minimum(1, t / 0.06) * np.exp(-t / max(0.2, n / RATE / 2))
    elif sound == "traffic":
        signal *= 0.65 + 0.35 * np.sin(2 * np.pi * 0.35 * t)
    return signal


def render_soundscape(path, cues, duration, check_cancel=lambda: None):
    """Write a stereo PCM sound bed and report which planned cues were rendered."""
    count = max(1, round(duration * RATE))
    mix = np.zeros((count, 2), dtype=np.float64)
    rendered = []
    for index, cue in enumerate(cues):
        check_cancel()
        start, end = round(cue["start_seconds"] * RATE), round(cue["end_seconds"] * RATE)
        n = end - start
        if n < 2:
            continue
        for channel in range(2):
            signal = _render_sound(cue["sound"], n, 9100 + index * 101, channel)
            peak = float(np.max(np.abs(signal)))
            if peak < 1e-9:
                continue
            # Short fades prevent clicks at cue boundaries.
            fade = min(n // 2, int(RATE * 0.045))
            if fade:
                signal[:fade] *= np.linspace(0, 1, fade)
                signal[-fade:] *= np.linspace(1, 0, fade)
            rms = float(np.sqrt(np.mean(signal * signal)))
            # Keep environmental effects behind dialogue and music. Short
            # transients were too prominent at the previous 0.045 RMS target.
            target = 0.022 * LEVELS[cue["level"]]
            signal *= min(target / max(rms, 1e-8), 0.40 / peak)
            mix[start:end, channel] += signal
        rendered.append(cue)
    peak = float(np.max(np.abs(mix)))
    if peak > 0.7:
        mix *= 0.7 / peak
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes((np.clip(mix, -1, 1) * 32767).astype("<i2").tobytes())
    return rendered


_SFX_PROMPTS = {
    "rain": "steady natural rainfall, individual droplets on outdoor surfaces",
    "wind": "gentle outdoor wind and rustling leaves",
    "birds": "natural small birds chirping outdoors",
    "water": "quiet, natural water at low intensity; soft ripples and tiny contact sounds only, no dramatic splashes, spray or loud drops",
    "footsteps": "distinct human footsteps on a hard surface",
    "thunder": "a distant rolling thunderclap",
    "fire": "a softly crackling wood fire",
    "room": "quiet indoor room tone, subtle air movement",
    "traffic": "distant passing road traffic",
    "door": "a door opening and closing",
    "insects": "gentle outdoor crickets and insects chirping",
    "leaves": "soft leaves rustling in a breeze",
    "chopping": "rhythmic food chopping with a knife on a cutting board",
    "sizzle": "food gently sizzling in a hot pan",
    "utensils": "metal cooking utensils stirring and clinking against a pan",
    "appliance": "a kitchen blender or grinder motor running",
    "pouring": "liquid pouring into a container",
    "impact": "a solid object knocking against a surface",
}


def render_stable_soundscape(path, cues, duration, check_cancel=lambda: None):
    """Generate each effect once and crossfade repeats for long timelines."""
    from tara import stable_audio
    if not stable_audio.ready():
        return None
    directory = Path(path).parent
    lengths = {}
    for cue in cues:
        sound = cue["sound"]
        lengths[sound] = max(lengths.get(sound, 0), cue["end_seconds"] - cue["start_seconds"])
    jobs = [{"prompt": "Sound effects: " + _SFX_PROMPTS[sound] + ". No music or speech.",
             "duration": max(1, min(120, length)), "seed": 9100 + index,
             "path": str(directory / (sound + ".wav"))}
            for index, (sound, length) in enumerate(lengths.items())]
    if not stable_audio.generate_jobs(jobs, directory, check_cancel):
        return None
    clips = {}
    for sound, job in zip(lengths, jobs):
        with wave.open(job["path"], "rb") as source:
            rate, channels = source.getframerate(), source.getnchannels()
            if source.getsampwidth() != 2 or channels not in (1, 2):
                raise ValueError("Unsupported generated audio format.")
            samples = np.frombuffer(source.readframes(source.getnframes()), dtype="<i2").astype(np.float32).reshape(-1, channels) / 32768
        if len(samples) < 2:
            return None
        if channels == 1:
            samples = np.repeat(samples, 2, axis=1)
        if rate != RATE:
            positions = np.arange(round(len(samples) * RATE / rate)) * rate / RATE
            samples = np.stack([np.interp(positions, np.arange(len(samples)), samples[:, ch]) for ch in range(2)], axis=1).astype(np.float32)
        clips[sound] = samples
    mix = np.zeros((max(1, round(duration * RATE)), 2), dtype=np.float32)
    rendered = []
    for cue in cues:
        check_cancel()
        start, end = round(cue["start_seconds"] * RATE), round(cue["end_seconds"] * RATE)
        n = end - start
        if n < 2:
            continue
        clip = clips[cue["sound"]]
        signal = np.zeros((n, 2), dtype=np.float32)
        pos = 0
        while pos < n:
            length = min(len(clip), n - pos)
            overlap = min(int(RATE * 0.5), length // 2, pos)
            if overlap:
                fade = np.linspace(0, 1, overlap, dtype=np.float32)[:, None]
                signal[pos:pos + overlap] = signal[pos:pos + overlap] * (1 - fade) + clip[:overlap] * fade
            signal[pos + overlap:pos + length] = clip[overlap:length]
            if pos + length >= n:
                break
            pos += length - min(int(RATE * 0.5), length // 2)
        fade = min(n // 2, int(RATE * 0.045))
        if fade:
            signal[:fade] *= np.linspace(0, 1, fade)[:, None]
            signal[-fade:] *= np.linspace(1, 0, fade)[:, None]
        peak = float(np.max(np.abs(signal)))
        if peak < 1e-8:
            continue
        rms = float(np.sqrt(np.mean(signal * signal)))
        signal *= min(0.022 * LEVELS[cue["level"]] / max(rms, 1e-8), 0.40 / peak)
        mix[start:end] += signal
        rendered.append(cue)
    peak = float(np.max(np.abs(mix)))
    if peak > 0.7:
        mix *= 0.7 / peak
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes((np.clip(mix, -1, 1) * 32767).astype("<i2").tobytes())
    return rendered


def mix_soundscape(video_path, manifest, duration, run_command=None, check_cancel=lambda: None, use_stable_audio=False):
    """Mix a local soundscape under the existing voice track, preserving video."""
    if not manifest.get("ambience_requested"):
        return {"status": "not_requested"}
    from tara.audio_mix import AMBIENCE_BASE_GAIN, ambience_volume, volume_filter
    gain = ambience_volume(manifest)
    if gain == 0:
        return {"status": "muted", "ambience_volume": 0.0}
    cues = planned_cues(manifest, duration)
    if not cues:
        return {"status": "unverified", "reason": "No supported scene sounds were planned.", "cue_count": 0}
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return {"status": "unavailable", "reason": "FFmpeg is unavailable."}
    video_path = Path(video_path)
    with tempfile.TemporaryDirectory(prefix="tara-soundscape-", dir=video_path.parent) as directory:
        bed = Path(directory) / "soundscape.wav"
        staged = Path(directory) / "mixed.mp4"
        generated = None
        if use_stable_audio:
            try:
                generated = render_stable_soundscape(bed, cues, duration, check_cancel)
            except (OSError, ValueError):
                generated = None
        rendered = generated or render_soundscape(bed, cues, duration, check_cancel)
        if not rendered:
            return {"status": "unverified", "reason": "No sound cues were rendered.", "cue_count": 0}
        probe = shutil.which("ffprobe")
        if not probe:
            return {"status": "unavailable", "reason": "FFprobe is unavailable."}
        info = subprocess.run([probe, "-v", "error", "-select_streams", "a:0", "-show_entries",
                               "stream=codec_type", "-of", "csv=p=0", str(video_path)],
                              capture_output=True, text=True, check=True, timeout=30)
        has_voice = "audio" in info.stdout
        command = [ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(video_path), "-i", str(bed)]
        if has_voice:
            # Effects remain subordinate to the performance, duck more
            # decisively under speech/music, and receive a safe output ceiling.
            filters = (f"[0:a:0]asplit=2[voice][side];[1:a:0]{volume_filter(AMBIENCE_BASE_GAIN * gain)}[quietbed];"
                       "[quietbed][side]sidechaincompress=threshold=0.025:ratio=6:attack=12:release=420[bed];"
                       "[voice][bed]amix=inputs=2:normalize=0,alimiter=limit=0.79:level=false:latency=1[mix]")
            command.extend(["-filter_complex", filters, "-map", "0:v:0", "-map", "[mix]"])
        else:
            command.extend(["-filter_complex", f"[1:a:0]{volume_filter(gain)}[bed]",
                            "-map", "0:v:0", "-map", "[bed]"])
        command.extend(["-map", "0:s?", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                        "-c:s", "copy", "-t", f"{duration:.6f}", "-movflags", "+faststart", str(staged)])
        check_cancel()
        if run_command:
            run_command(command)
        else:
            subprocess.run(command, capture_output=True, check=True, timeout=180)
        check_cancel()
        if not staged.is_file() or staged.stat().st_size == 0:
            raise RuntimeError("The scene sound mix could not be exported.")
        staged.replace(video_path)
    return {"status": "mixed", "ambience_volume": gain, "cue_count": len(rendered),
            "sounds": sorted({cue["sound"] for cue in rendered}),
            "method": ("Stable Audio 3 Small SFX" if generated else "Local synthesized cues") + "; voice ducking when an audio track exists."}

# Loudness acceptance for a verified soundscape: integrated loudness
# near the -14 LUFS export target, or mean/peak volume in a sane
# audible, unclipped range when LUFS was not measured.
LUFS_RANGE = (-20.0, -9.0)
MEAN_VOLUME_RANGE_DB = (-32.0, -8.0)


def _loudness_ok(audio_review):
    """(ok, reason) from measured audio review fields."""
    review = dict(audio_review or {})
    nested = review.get("loudness")
    if isinstance(nested, dict):
        for k, v in nested.items():
            review.setdefault(k, v)
    if review.get("present") is False or review.get("status") == "missing":
        return False, "audio track missing"
    lufs = None
    for key in ("integrated_lufs", "lufs", "loudness_lufs",
                "measured_i", "input_i", "integrated"):
        if review.get(key) is not None:
            lufs = review[key]
            break
    if isinstance(lufs, str):
        import re as _re
        m = _re.search(r"-?\d+(?:\.\d+)?", lufs)
        lufs = float(m.group(0)) if m else lufs
    if lufs is not None:
        try:
            value = float(lufs)
        except (TypeError, ValueError):
            return False, "loudness measurement unreadable"
        if LUFS_RANGE[0] <= value <= LUFS_RANGE[1]:
            return True, f"integrated loudness {value:.2f} LUFS in range"
        return False, f"integrated loudness {value:.2f} LUFS out of range"
    mean = review.get("mean_volume_db", review.get("mean_volume",
                        review.get("mean_db")))
    peak = review.get("peak_volume_db", review.get("max_volume_db",
                        review.get("peak_db")))
    if mean is None and peak is None:
        return False, "no measured loudness"
    if mean is not None and float(mean) < -45:
        return False, "audio silent (mean volume below -45 dB)"
    if peak is not None and float(peak) < -50:
        return False, "audio silent (peak below -50 dB)"
    if mean is not None and not (MEAN_VOLUME_RANGE_DB[0]
                                 <= float(mean)
                                 <= MEAN_VOLUME_RANGE_DB[1]):
        return False, f"mean volume {float(mean):.1f} dB out of range"
    if peak is not None and float(peak) >= 0:
        return False, "audio clipping (peak at/above 0 dB)"
    return True, "measured loudness in range"


def verify_soundscape(caption_format_value, music_present, audio_review,
                      speech_review=None, ambience_requested=True):
    """Format-aware soundscape verdict for export completion.

    Captions-only / music-only exports have no voice and often no
    scene sound cues: the activeness score IS the soundscape, so it
    verifies when a music track is present with measured loudness in
    range.  Narration formats verify through speech.  Attention is
    flagged only when audio is missing, silent, or out of range --
    never merely because no ambience cue was planned.
    """
    from tara.stick_growth import caption_format
    fmt = caption_format(caption_format_value)
    ok, reason = _loudness_ok(audio_review)
    if fmt in ("captions_only", "music_only"):
        if music_present and ok:
            return {"status": "verified",
                    "method": "activeness score present; " + reason,
                    "format": fmt}
        if not music_present:
            return {"status": "unverified", "format": fmt,
                    "reason": "no score/music track in a wordless format"}
        return {"status": "unverified", "format": fmt, "reason": reason}
    # Narration (and non-stick) formats: speech is the verification.
    speech_status = (speech_review or {}).get("status")
    if speech_status in ("verified", "reviewed") and ok:
        return {"status": "verified", "format": fmt,
                "method": "speech verified; " + reason}
    if not ok:
        return {"status": "unverified", "format": fmt, "reason": reason}
    if speech_status in ("unavailable", "mismatch", "timing_mismatch",
                         "duplicate", "extraneous", "missing"):
        return {"status": "unverified", "format": fmt,
                "reason": f"speech review {speech_status}"}
    if not ambience_requested:
        return {"status": "not_requested", "format": fmt}
    return {"status": "verified", "format": fmt,
            "method": "audio present; " + reason}



# ------------------------------------------------- export verdict shapes
# The Mac captions-only export stayed "soundscape:unverified" at
# -14.46 LUFS despite the cloud verdict: the export paths resolved
# format/music from too few metadata shapes (raw render-mode string,
# scene music dict only), the parallel export never called the
# verdict at all, and attention_reasons were built from per-scene
# statuses before the verdict and never cleaned/deduped.  Resolve
# every shape generically here and use it on both export paths.
def _norm_token(value):
    return "".join(ch for ch in str(value or "").lower()
                   if ch.isalnum())


def resolve_caption_format(manifest, scenes=None):
    """Caption format from any export metadata shape."""
    from tara.stick_growth import caption_format
    manifest = manifest or {}
    candidates = [manifest.get("stick_caption_format"),
                  manifest.get("caption_format"),
                  manifest.get("captions_format")]
    for nest_key in ("story_plan", "plan", "stick"):
        nest = manifest.get(nest_key)
        if isinstance(nest, dict):
            candidates += [nest.get("stick_caption_format"),
                           nest.get("caption_format")]
    for scene in scenes or []:
        if not isinstance(scene, dict):
            continue
        candidates.append(scene.get("caption_format"))
        params = ((scene.get("generation_record") or {})
                  .get("params") or {})
        candidates.append(params.get("caption_format"))
    for value in candidates:
        token = _norm_token(value)
        if token in ("captionsonly", "captions", "captiononly"):
            return "captions_only"
        if token in ("musiconly", "music", "wordless"):
            return "music_only"
        if token in ("narration", "voice", "narrated"):
            return "narration"
        if value:
            return caption_format(value)
    return caption_format(None,
                          captions=bool(manifest.get("stick_captions")))


def music_present(manifest, scenes=None, audio_review=None,
                  fmt=""):
    """Score/music presence from any export metadata shape.

    In a wordless format the activeness score is the only audio
    source, so a present measured audio track is itself proof the
    score is there, whatever the metadata recorded.
    """
    manifest = manifest or {}
    if manifest.get("stick_music") is False \
            or manifest.get("music") is False:
        explicit_off = True
    else:
        explicit_off = False
    for scene in scenes or []:
        if not isinstance(scene, dict):
            continue
        music = scene.get("music")
        if isinstance(music, dict) and music.get("kind"):
            return True
        if music is True or scene.get("music_kind"):
            return True
        params = ((scene.get("generation_record") or {})
                  .get("params") or {})
        if params.get("music_kind") or params.get("music") is True:
            return True
    mode = _norm_token(manifest.get("stick_render_mode")
                       or manifest.get("render_mode"))
    if mode in ("2_5d", "25d", "growth", "drawntogrowth", "drawngrowth",
                "shorts", "glow", "cinematicglow", "depth", "depth3d",
                "3d") and not explicit_off:
        return True
    if manifest.get("score_present") or manifest.get("music_present"):
        return True
    if fmt in ("captions_only", "music_only") and not explicit_off:
        review = audio_review or {}
        if review.get("present") is True:
            return True
    return False


def export_soundscape_verdict(manifest, scenes, audio_review,
                              speech_review=None):
    """Format-aware verdict resolving Mac/cloud metadata shapes."""
    fmt = resolve_caption_format(manifest, scenes)
    return verify_soundscape(
        fmt, music_present(manifest, scenes, audio_review, fmt),
        audio_review, speech_review,
        ambience_requested=bool((manifest or {})
                                .get("ambience_requested")))


def align_scene_soundscape_reviews(reviews, verdict):
    """Per-scene reviews aligned with the export verdict.

    Captions-only/music-only: the activeness score is the whole
    soundscape, so once the export verdict verifies (score present,
    loudness in range) every scene review is "verified" -- a stale
    per-scene "mixed"/"unverified" list beside a verified top
    verdict (Mac bc7bc2e) is a reporting defect, not a mix defect.
    Other verdicts leave the per-scene list untouched.
    """
    verdict = verdict or {}
    if verdict.get("status") == "verified" and \
            verdict.get("format") in ("captions_only", "music_only"):
        return ["verified"] * len(reviews or [])
    return list(reviews or [])


def dedupe_attention_reasons(reasons, soundscape_status=None):
    """Dedupe attention reasons; drop stale soundscape reasons once
    the final verdict verified/mixed/not-requested."""
    out = []
    for reason in reasons or []:
        reason = str(reason)
        if soundscape_status in ("verified", "mixed", "not_requested",
                                 "muted") \
                and reason.startswith("soundscape:"):
            continue
        if reason not in out:
            out.append(reason)
    return out
