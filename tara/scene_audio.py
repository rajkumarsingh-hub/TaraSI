"""Conservative audio eligibility and verification for independent scene rendering."""

from __future__ import annotations

from tara.diagnostics import log_exception

import math
import subprocess
import tempfile
import unicodedata
from pathlib import Path

from tara.languages import LANGUAGES
from tara.video_tracks import score_video_audio
from tara.vocal_performance import performance_direction


def scene_audio_plan(project):
    manifest = project.get("manifest") or {}
    story = manifest.get("story_plan") or {}
    if manifest.get("lip_synced_requested"):
        return {"mode": "unsupported_lip_sync"}
    if story.get("dialogues"):
        return {"mode": "unsupported_dialogue"}
    narration = bool(manifest.get("narration_requested"))
    # Environmental sounds are rendered and mixed during export.
    if not narration:
        return {"mode": "none"}
    cues = story.get("narration") or []
    languages = [str(row.get("code") or "").lower() for row in manifest.get("video_languages", []) if isinstance(row, dict)]
    if narration:
        style, _ = performance_direction(manifest)
        if style in {"poetry", "rhyme", "chant", "song", "rap"}:
            # Speech transcription cannot verify musical performance.
            return {"mode": "unsupported_narration"}
        if len(set(languages)) > 1 or not cues:
            return {"mode": "unsupported_narration"}
        previous = -1.0
        for cue in cues:
            try:
                at = float(cue["time_seconds"])
                text = str(cue["text"]).strip()
            except (KeyError, TypeError, ValueError):
                log_exception("scene_audio", "scene_audio_plan:except:36")
                return {"mode": "unsupported_narration"}
            if not math.isfinite(at) or not previous < at < float(project["target_duration"]) or at < 0 or not text:
                return {"mode": "unsupported_narration"}
            previous = at
        code = languages[0] if languages else "en"
        language = LANGUAGES.get(code)
        if not language:
            return {"mode": "unsupported_narration"}
        return {"mode": "continuous_narration", "locale": language["locale"], "ambience": False}


def _words(text):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return " ".join("".join(c if c.isalnum() or unicodedata.category(c).startswith("M") else " "
                            for c in normalized).split())


def verify_continuous_audio(path, plan, cues, check_cancel=lambda: None):
    """Check technical audio and, for narration, compare the on-device transcript to the script."""
    check_cancel()
    score, details = score_video_audio(Path(path), True)
    result = {"technical_score": score, "technical_pass": score is not None and score >= 95,
              "narration_verified": False, "lip_sync_verified": False}
    if not result["technical_pass"] or plan.get("mode") != "continuous_narration":
        return result
    from tara.voice import Voice, ffmpeg_executable
    ffmpeg = ffmpeg_executable()
    if not ffmpeg:
        return result
    with tempfile.TemporaryDirectory(prefix="tara-narration-review-") as directory:
        wav = Path(directory) / "narration.wav"
        try:
            subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(path),
                            "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000", str(wav)],
                           capture_output=True, check=True, timeout=60)
            check_cancel()
            transcript = Voice("", 0).transcribe(wav, plan["locale"])
            check_cancel()
            expected = _words(" ".join(str(cue["text"]) for cue in cues))
            result["narration_verified"] = bool(expected and _words(transcript) == expected)
        except InterruptedError:
            log_exception("scene_audio", "verify_continuous_audio:except:78")
            raise
        except (OSError, ValueError, subprocess.SubprocessError):
            log_exception("scene_audio", "verify_continuous_audio:except:80")
            pass
    return result
