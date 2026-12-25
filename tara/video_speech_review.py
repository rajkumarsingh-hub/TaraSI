"""Verify speech and caption timing with authorized on-device recognition only."""
import json
import math
import os
import subprocess
import tempfile
import wave
from functools import lru_cache
from pathlib import Path

from tara.config import DATA_DIR
from tara.scene_audio import _words


def evaluate_speech(manifest, segments, duration):
    plan = manifest.get("story_plan") or {}
    cues = []
    if manifest.get("lip_synced_requested"):
        cues.extend(plan.get("dialogues") or [])
    if manifest.get("narration_requested"):
        cues.extend(plan.get("narration") or [])
    try:
        cues = sorted((float(c["time_seconds"]), str(c["text"])) for c in cues if c.get("text"))
        words = []
        for segment in segments:
            start, length = float(segment["start"]), float(segment["duration"])
            if not math.isfinite(start + length) or start < 0 or length < 0 or start > duration:
                raise ValueError("Invalid speech timing")
            for word in _words(str(segment["text"])).split():
                words.append((word, start, min(duration, start + length)))
        expected = [word for _, text in cues for word in _words(text).split()]
        if not expected or not words:
            return {"status": "unavailable"}
        observed = [w[0] for w in words]
        keep_range = None
        repair_reason = None
        if observed != expected:
            matches = [i for i in range(len(observed) - len(expected) + 1)
                       if observed[i:i + len(expected)] == expected]
            if not matches:
                return {"status": "mismatch"}
            def distance(start):
                offset, total = start, 0
                for planned, text in cues:
                    total += abs(words[offset][1] - planned)
                    offset += len(_words(text).split())
                return total
            chosen = min(matches, key=distance)
            repair_reason = ("duplicate" if observed == expected * (len(observed) // len(expected))
                             and len(observed) % len(expected) == 0 else "extraneous")
            words = words[chosen:chosen + len(expected)]
            keep_range = [max(0, words[0][1] - 0.2), min(duration, words[-1][2] + 0.2)]
        aligned, offset = [], 0
        for planned, text in cues:
            size = len(_words(text).split())
            if not size:
                continue
            begin, end = words[offset][1], words[offset + size - 1][2]
            aligned.append({"planned": planned, "start": begin, "end": end})
            offset += size
        status = "verified" if all(abs(c["start"] - c["planned"]) <= 0.75 for c in aligned) else "timing_mismatch"
        return {"status": repair_reason or status, "cues": aligned, **({"keep_range": keep_range} if keep_range else {})}
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return {"status": "unavailable"}


@lru_cache(maxsize=1)
def _english_model():
    try:
        from faster_whisper import WhisperModel
        for model_name in ("whisper-small-en", "whisper-base-en"):
            root = DATA_DIR / "models" / model_name
            if not all((root / name).is_file() for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")):
                continue
            try:
                model = WhisperModel(str(root), device="cpu", compute_type="int8", cpu_threads=2,
                                     num_workers=1, local_files_only=True)
                return model
            except (OSError, RuntimeError, ValueError):
                continue
    except ImportError:
        return None
    return None


def _english_segments(wav, include_low_confidence=False):
    model = _english_model()
    if model is None:
        return None
    import numpy as np
    with wave.open(str(wav), "rb") as audio:
        if audio.getframerate() != 16000 or audio.getnchannels() != 1 or audio.getsampwidth() != 2:
            return None
        samples = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2").astype("float32") / 32768
    segments, _ = model.transcribe(samples, language="en", word_timestamps=True, beam_size=5,
                                   temperature=0, condition_on_previous_text=False, vad_filter=False)
    words = []
    for segment in segments:
        # Singing has lower speech confidence than conversation. Keep every
        # Whisper word for exact song verification; the lyric equality check
        # rejects hallucinations and additions instead of silently dropping
        # uncertain but correctly sung words here.
        if not include_low_confidence and (segment.no_speech_prob > 0.6 or segment.avg_logprob < -1):
            continue
        words.extend({"text": word.word, "start": word.start, "duration": word.end - word.start}
                     for word in segment.words or [])
    return words


def review_video_speech(path, manifest, duration):
    if not (manifest.get("lip_synced_requested") or manifest.get("narration_requested")):
        return {"status": "not_requested"}
    try:
        from tara.voice import Voice, ffmpeg_executable
        ffmpeg = ffmpeg_executable()
        if not ffmpeg:
            return {"status": "unavailable"}
        languages = manifest.get("video_languages") or []
        locale = "en-US"
        if languages:
            from tara.languages import LANGUAGES
            locale = (LANGUAGES.get(str(languages[0].get("code", "")).lower()) or {}).get("locale", locale)
        with tempfile.TemporaryDirectory(prefix="tara-speech-review-") as directory:
            root = Path(directory)
            wav, result = root / "audio.wav", root / "segments.json"
            subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(path), "-map", "0:a:0",
                            "-vn", "-ac", "1", "-ar", "16000", str(wav)], capture_output=True, check=True, timeout=60)
            if locale.lower().startswith("en"):
                words = _english_segments(wav)
                if words is not None:
                    return evaluate_speech(manifest, words, duration)
            binary = Voice("", 0)._ensure_transcriber()
            if not binary:
                return {"status": "unavailable"}
            subprocess.run(["open", "-W", "-n", str(binary.parents[2]), "--args", str(wav), str(result), locale,
                            "--segments-authorized"], capture_output=True, check=True, timeout=40)
            data = json.loads(result.read_text())
            return evaluate_speech(manifest, data.get("segments", []), duration)
    except (OSError, ValueError, RuntimeError, ImportError, wave.Error, subprocess.SubprocessError, KeyError, TypeError):
        return {"status": "unavailable"}


def aligned_subtitles(manifest, review, duration):
    """Time the requested words to their recognized speech, when they match."""
    if review.get("status") not in {"verified", "timing_mismatch"}:
        return ""
    plan = manifest.get("story_plan") or {}
    cues = list(plan.get("dialogues") or []) if manifest.get("lip_synced_requested") else []
    if manifest.get("narration_requested"):
        cues.extend(plan.get("narration") or [])
    cues = sorted(cues, key=lambda c: float(c["time_seconds"]))
    times = review.get("cues") or []
    if len(cues) != len(times):
        return ""
    def stamp(seconds):
        ms = max(0, round(seconds * 1000))
        h, ms = divmod(ms, 3600000)
        m, ms = divmod(ms, 60000)
        s, ms = divmod(ms, 1000)
        return f"{h:02}:{m:02}:{s:02},{ms:03}"
    blocks = []
    for index, (cue, timing) in enumerate(zip(cues, times)):
        start = timing["start"]
        limit = times[index + 1]["start"] if index + 1 < len(times) else duration
        end = min(limit, max(timing["end"], start + 0.3))
        if end <= start:
            return ""
        speaker = str(cue.get("speaker") or "").strip()
        text = (speaker + ": " if speaker else "") + str(cue["text"]).strip()
        blocks.append(f"{index + 1}\n{stamp(start)} --> {stamp(end)}\n{text}")
    from tara.subtitles import validate_srt
    return validate_srt("\n\n".join(blocks))


def repair_duplicate_speech(path, manifest, duration, review):
    """Remove speech outside a matched script when no ambient audio was requested."""
    if review.get("status") not in {"duplicate", "extraneous"} or manifest.get("ambience_requested"):
        return review
    from tara.voice import ffmpeg_executable
    ffmpeg = ffmpeg_executable()
    if not ffmpeg:
        return review
    path = Path(path)
    staged = path.with_name("." + path.stem + ".speech-review.mp4")
    try:
        start, end = review["keep_range"]
        subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(path), "-map", "0:v:0", "-map", "0:a:0",
                        "-c:v", "copy", "-af", f"volume=0:enable='not(between(t,{start:.3f},{end:.3f}))'",
                        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(staged)],
                       capture_output=True, check=True, timeout=90)
        checked = review_video_speech(staged, manifest, duration)
        if checked["status"] in {"verified", "timing_mismatch"}:
            os.replace(staged, path)
            return {**checked, "removed_speech": review["status"]}
        return review
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return review
    finally:
        staged.unlink(missing_ok=True)
