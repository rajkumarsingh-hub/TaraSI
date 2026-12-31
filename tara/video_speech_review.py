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
    """Verify spoken/sung lines against the script, name-aware.

    Uses the same alignment as song verification: normalisation,
    homophones and proper-name mishearings (a name Whisper hears as a
    near-sounding English word, or merged into the next word) are
    tolerated, while a missing content word or a wrong/missing line is
    still a mismatch that blocks export. Exact-token matching here
    previously rejected a correctly sung line solely because the
    character's name was misheard, after the full render had finished.
    """
    plan = manifest.get("story_plan") or {}
    raw_cues = []
    if manifest.get("lip_synced_requested"):
        raw_cues.extend((cue, True) for cue in plan.get("dialogues") or [])
    if manifest.get("narration_requested"):
        raw_cues.extend((cue, False) for cue in plan.get("narration") or [])
    try:
        cues = sorted(
            [(dict(cue), visible) for cue, visible in raw_cues
             if str(cue.get("text") or "").strip()],
            key=lambda item: float(item[0]["time_seconds"]))
        words = []
        for segment in segments:
            start, length = float(segment["start"]), float(segment["duration"])
            if not math.isfinite(start + length) or start < 0 or length < 0 or start > duration:
                raise ValueError("Invalid speech timing")
            words.append({"text": str(segment["text"]), "start": start,
                          "duration": length})
        if not cues or not words:
            return {"status": "unavailable"}
        from tara.song_performance import align_lyrics_scored
        names = [profile.get("name") for profile
                 in manifest.get("character_profiles", [])
                 if isinstance(profile, dict)]
        result = align_lyrics_scored(cues, words, names)
        if result is None:
            return {"status": "unavailable"}
        detail = {"score": result["score"],
                  "line_scores": result["line_scores"],
                  "transcript": result["transcript"],
                  "unmatched": result["unmatched"]}
        if not result["accepted"]:
            missing = [str(cue["text"]) for (cue, _visible), line_score, unmatched
                       in zip(cues, result["line_scores"],
                              result["unmatched_lines"])
                       if unmatched or line_score < 0.60]
            return {"status": "mismatch", "missing_lines": missing, **detail}
        aligned = [{"planned": float(cue["time_seconds"]),
                    "start": begin, "end": end}
                   for (cue, _visible), (begin, end)
                   in zip(cues, result["intervals"])]
        if result["extra_before"] or result["extra_after"]:
            return {"status": "extraneous", "cues": aligned,
                    "keep_range": [max(0, result["first_word_at"] - 0.2),
                                   min(duration, result["last_word_end"] + 0.2)],
                    **detail}
        status = ("verified" if all(abs(cue["start"] - cue["planned"]) <= 0.75
                                     for cue in aligned)
                  else "timing_mismatch")
        return {"status": status, "cues": aligned, **detail}
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return {"status": "unavailable"}


@lru_cache(maxsize=4)
def _whisper_model(model_names):
    try:
        from faster_whisper import WhisperModel
        for model_name in model_names:
            root = DATA_DIR / "models" / model_name
            if not all((root / name).is_file() for name in ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")):
                continue
            try:
                return WhisperModel(str(root), device="cpu", compute_type="int8", cpu_threads=2,
                                    num_workers=1, local_files_only=True)
            except (OSError, RuntimeError, ValueError):
                continue
    except ImportError:
        return None
    return None


def _multilingual_model():
    """Multilingual Whisper for non-English verification (Hindi etc.).

    The English-only small.en model cannot verify Hindi speech: using
    it there rejects good takes and forced a muffled system-voice
    fallback. Install with scripts/fetch_speech_model.py --multilingual.
    """
    return _whisper_model(("whisper-small", "whisper-base"))


def speech_model(language="en"):
    code = str(language or "en").lower().split("-")[0]
    return _english_model() if code == "en" else _multilingual_model()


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
                words = _english_segments(wav, include_low_confidence=True)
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
