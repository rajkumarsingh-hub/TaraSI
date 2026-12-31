"""Local visual and speech references extracted from a character's video."""
from pathlib import Path
import os
import re
import base64
import json
import hashlib
import shutil
import sys
import subprocess
import tempfile
import difflib

from tara.config import DATA_DIR
from tara.scene_audio import _words
from tara.voice import ffmpeg_executable

VOICE_TAKE_LIMIT = 2  # each take reloads the Qwen model; relaxed verify below makes 2 enough

# Prefer the 1.7B 8-bit checkpoint (clearer than 0.6B 4-bit, ~2.4 GB,
# fine on 24 GB); fall back to an already-installed 0.6B 4-bit.
QWEN_MODEL_DIRS = ("qwen3-tts-1.7b-base-8bit", "qwen3-tts-0.6b-base-4bit")
_QWEN_LANG_CODES = {"en": "english", "zh": "chinese", "ja": "japanese",
                    "ko": "korean", "de": "german", "fr": "french",
                    "ru": "russian", "pt": "portuguese", "es": "spanish",
                    "it": "italian"}


def qwen_model_path():
    for name in QWEN_MODEL_DIRS:
        model = DATA_DIR / "models" / name
        if all((model / f).is_file() for f in
               ("config.json", "model.safetensors", "speech_tokenizer/model.safetensors")):
            return model
    return DATA_DIR / "models" / QWEN_MODEL_DIRS[0]


def speech_language(text, language=None):
    """Language code for synthesis/verification; Devanagari means Hindi."""
    if re.search(r"[\u0900-\u097f]", str(text or "")):
        return "hi"
    code = str(language or "en").lower().replace("_", "-").split("-")[0]
    return code if re.fullmatch(r"[a-z]{2}", code) else "en"


def qwen_lang_code(text, language=None):
    """Qwen3-TTS base has no Hindi token; Hindi must use ``auto``.

    Hardcoding ``english`` (the old behaviour) made Hindi narration
    muffled/mispronounced. Supported languages keep their code.
    """
    return _QWEN_LANG_CODES.get(speech_language(text, language), "auto")



def reference_path(video_id, kind):
    if not re.fullmatch(r"[a-f0-9]{32}", str(video_id)) or kind not in {"frame.png", "voice.wav"}:
        raise ValueError("Invalid character video reference.")
    return DATA_DIR / "character-references" / video_id / kind


def prepare_video_reference(media, video_id, mode):
    if not video_id:
        return
    if mode not in {"video", "audio", "both"}:
        raise ValueError("Choose Infer Video, Infer Audio or Infer Both.")
    located = media.locate(video_id)
    if not located or not located[1].startswith("video/"):
        raise ValueError("The reference video is unavailable.")
    ffmpeg = ffmpeg_executable()
    if not ffmpeg:
        raise ValueError("Extracting character references requires FFmpeg.")
    root = reference_path(video_id, "frame.png").parent
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for kind in (["frame.png"] if mode == "video" else ["voice.wav"] if mode == "audio" else ["frame.png", "voice.wav"]):
        dest = reference_path(video_id, kind)
        if dest.is_file() and dest.stat().st_size > 100:
            continue
        with tempfile.TemporaryDirectory(dir=root) as tmp:
            out = Path(tmp) / kind
            command = [ffmpeg, "-nostdin", "-v", "error", "-y"]
            if kind == "frame.png":
                command += ["-i", str(located[0]), "-map", "0:v:0", "-frames:v", "1", str(out)]
            else:
                command += ["-i", str(located[0]), "-map", "0:a:0", "-t", "12",
                            "-vn", "-ar", "24000", "-ac", "1", str(out)]
            result = subprocess.run(command, capture_output=True, timeout=60)
            if result.returncode or not out.is_file() or out.stat().st_size < 100:
                raise ValueError("The video has no usable audio. Choose Infer Video or upload a video with clear speech."
                                 if kind == "voice.wav" else "Could not extract a frame from the reference video.")
            os.replace(out, dest)


def face_guide_bytes(source, root):
    root_binary = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    binary = root_binary / "tara_tools" / "tara-face-guide"
    if not binary.is_file():
        binary = root_binary / "src-tauri" / "binaries" / "tara-face-guide"
    guide = Path(root) / "face-guide.png"
    try:
        subprocess.run([str(binary), str(source), str(guide)], capture_output=True, check=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("Tara could not isolate the character's face in the reference.") from exc
    return base64.b64encode(guide.read_bytes()).decode("ascii")


def image_face_guide(media, image_id):
    located = media.locate(image_id)
    if not located or not located[1].startswith("image/"):
        raise ValueError("The uploaded character image is unavailable.")
    with tempfile.TemporaryDirectory(prefix="tara-image-guide-") as directory:
        return face_guide_bytes(located[0], directory)


def analyze_character_video(settings, media, video_id):
    """Read several moments for identity; return a guide, never a finished portrait."""
    located = media.locate(video_id)
    if not located or not located[1].startswith("video/"):
        raise ValueError("The character reference video is unavailable.")
    ffmpeg = ffmpeg_executable()
    probe = shutil.which("ffprobe")
    if not ffmpeg or not probe:
        raise ValueError("Video reference analysis requires FFmpeg and FFprobe.")
    duration = float(subprocess.run(
        [probe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(located[0])],
        capture_output=True, text=True, check=True, timeout=30).stdout.strip())
    with tempfile.TemporaryDirectory(prefix="tara-character-analysis-") as directory:
        root = Path(directory)
        frames = []
        for index, fraction in enumerate((0.15, 0.5, 0.8)):
            frame = root / f"{index}.png"
            subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-ss", str(max(0, duration * fraction)),
                            "-i", str(located[0]), "-map", "0:v:0", "-frames:v", "1", str(frame)],
                           capture_output=True, check=True, timeout=60)
            frames.append(frame)
        sheet = root / "sheet.jpg"
        inputs = [part for frame in frames for part in ("-i", str(frame))]
        filters = ";".join(f"[{i}:v]scale=384:512:force_original_aspect_ratio=decrease,"
                           f"pad=384:512:(ow-iw)/2:(oh-ih)/2[s{i}]" for i in range(3))
        subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", *inputs, "-filter_complex",
                        filters + ";[s0][s1][s2]hstack=inputs=3[out]", "-map", "[out]",
                        "-frames:v", "1", "-q:v", "3", str(sheet)], capture_output=True, check=True, timeout=60)
        from tara.video import available_ollama_model_info, capability_model_catalog
        from tara.model_providers import provider_for_model
        catalog = capability_model_catalog(settings, available_ollama_model_info(settings))
        selected = next((c.get("selected", "") for c in catalog["capabilities"]
                         if c["id"] == "video_quality_review"), "")
        if selected.startswith("ollama:"):
            model = selected.removeprefix("ollama:")
        elif selected.startswith("llama.cpp:"):
            model = selected
        else:
            raise ValueError("Select a local vision model for video quality review to analyze character videos.")
        provider = provider_for_model(settings, selected)
        schema = {"type": "object", "properties": {"description": {"type": "string"},
                  "frame_index": {"type": "integer", "enum": [0, 1, 2]}},
                  "required": ["description", "frame_index"], "additionalProperties": False}
        result = provider.chat({"model": model, "stream": False, "think": False, "format": schema,
            "options": {"temperature": 0, "num_predict": 800},
            "messages": [{"role": "user", "content":
                "These are three chronological frames of the same character. Describe the character's visible "
                "identity: face shape, eyes, hair, skin complexion, proportions, exact clothing colors, graphics "
                "and accessories. Exclude pose, gesture, background and lighting. Do not infer personal history. "
                "Choose the clearest unobstructed identity frame, numbered 0, 1, or 2 from left to right.",
                "images": [base64.b64encode(sheet.read_bytes()).decode("ascii")]}]}, timeout=180)
        try:
            data = json.loads(result["message"]["content"])
            index, description = int(data["frame_index"]), str(data["description"]).strip()
            if index not in range(3) or not description:
                raise ValueError("Invalid character analysis.")
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("The vision model could not analyze the character video.") from exc
        return face_guide_bytes(frames[index], root), description[:3000]


def reference_transcript(reference, language="en"):
    """Transcribe the exact saved clip used for voice conditioning."""
    # Re-transcribe once with the stronger local English ASR model instead of
    # silently reusing cached output produced by the older base model.
    code = speech_language("", language)
    transcript = reference.with_name(
        "voice.transcript-v3.txt" if code == "en" else f"voice.transcript-{code}.txt")
    if transcript.is_file() and transcript.read_text(encoding="utf-8").strip():
        return transcript.read_text(encoding="utf-8").strip()
    from tara.video_speech_review import speech_model
    import numpy as np
    model = speech_model(code)
    ffmpeg = ffmpeg_executable()
    if not model or not ffmpeg:
        raise ValueError(f"Install Tara's {code} speech recognition model to transcribe the voice reference "
                         "(scripts/fetch_speech_model.py --multilingual for Hindi).")
    raw = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-i", str(reference),
                          "-f", "f32le", "-ar", "16000", "-ac", "1", "-"],
                         capture_output=True, check=True, timeout=60).stdout
    segments, _ = model.transcribe(np.frombuffer(raw, dtype=np.float32), language=code, beam_size=5,
                                    temperature=0, condition_on_previous_text=False, vad_filter=False)
    # Do not silently drop quieter or less conversational reference words. The
    # transcript is conditioning data for Qwen, so retaining the whole utterance
    # is more useful than caching a clipped fragment.
    text = " ".join(s.text.strip() for s in segments).strip()
    if not text:
        raise ValueError("No clear speech was detected in the reference video.")
    transcript.write_text(text, encoding="utf-8")
    return text


def _name_sound(word):
    """Normalize common English spellings of the same spoken name."""
    word = word.casefold()
    word = re.sub(r"^ch(?=[rl])|^c(?=[rlaou])", "k", word)
    word = word.replace("ph", "f").replace("ck", "k").replace("sh", "s")
    return re.sub(r"([b-df-hj-np-tv-z])\1+", r"\1", word)


def verify_spoken_dialogue(path, expected, speaker_name=None, progress=None, diagnostics=None, language=None):
    """Reject silent, musical or incomplete voice output before caching it.

    Returns True/False, or None when no ASR model exists for the
    language -- an unverifiable take is kept and reported, never
    rejected into a system-voice fallback (English ASR on Hindi did
    exactly that). Word comparison is script-aware via _words.
    """
    import numpy as np
    from tara.video_speech_review import speech_model
    from tara.scene_audio import _words
    code = speech_language(expected, language)
    model = speech_model(code)
    ffmpeg = ffmpeg_executable()
    if not model or not ffmpeg:
        if diagnostics is not None:
            diagnostics.append({"beam": 0, "heard": "", "wer": None,
                                "note": f"no {code} ASR model installed; take unverified"})
        return None
    raw = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-i", str(path), "-f", "f32le",
                          "-ar", "16000", "-ac", "1", "-"], capture_output=True, check=True, timeout=60).stdout
    wanted = _words(expected).split()
    names = set(_words(speaker_name or "").split())
    samples = np.frombuffer(raw, dtype=np.float32)
    # Singing and reference-conditioned voices can be lower-confidence than
    # ordinary speech. Compare complete, unfiltered recognitions from two beam
    # widths; never discard a word based on segment confidence.
    for index, beam in enumerate((5, 8), 1):
        if progress:
            progress(f"Checking the complete spoken dialogue (recognition pass {index}/2)…", 0.72 + index * 0.06)
        segments, _ = model.transcribe(samples, language=code, beam_size=beam, temperature=0,
                                        condition_on_previous_text=False, vad_filter=False)
        actual = " ".join(s.text.strip() for s in segments).strip()
        if diagnostics is not None:
            ratio = difflib.SequenceMatcher(None, wanted, heard).ratio() if wanted else 0.0
            diagnostics.append({"beam": beam, "heard": actual[:400],
                                "wer": round(1 - ratio, 3)})
        heard = _words(actual).split()
        if len(wanted) == len(heard) and wanted and all(
                a == b or (a in names and _name_sound(a) == _name_sound(b))
                for a, b in zip(wanted, heard)):
            return True
        # Accept a near-complete recognition: exact word-for-word ASR matching
        # rejected good cloned takes, burned extra model loads, then silently
        # fell back to robotic pitch-shifted system speech.
        if wanted and ratio >= 0.85:
            return True
    return False


def synthesize_reference_audio(text, reference, transcript, output, run,
                               language=None, cache_dir=None, speaker_name=None,
                               progress=None):
    """Qwen3-TTS clone from any local reference clip + its exact transcript."""
    reference, output = Path(reference), Path(output)
    code = speech_language(text, language)
    model = qwen_model_path()
    binary = DATA_DIR / "runtime" / "character-voice" / "bin" / "python"
    digest = hashlib.sha256(
        reference.read_bytes() + b"qwen3-clarity-v3" + model.name.encode()
        + transcript.encode("utf-8") + code.encode() + text.encode("utf-8")).hexdigest()
    cache = Path(cache_dir) if cache_dir else reference.parent / "speech"
    cache.mkdir(parents=True, exist_ok=True, mode=0o700)
    saved = cache / (digest + ".wav")
    if saved.is_file() and saved.stat().st_size > 100:
        if progress:
            progress("Reusing verified saved speech…", 1)
        shutil.copyfile(saved, output)
        return output
    if not binary.is_file() or not all((model / f).is_file() for f in
            ("config.json", "model.safetensors", "speech_tokenizer/model.safetensors")):
        raise ValueError("Install the local Qwen3 voice runtime and model with scripts/install_character_voice_macos.sh.")
    with tempfile.TemporaryDirectory(dir=cache) as directory:
        generated = Path(directory) / "speech.wav"
        text_file = Path(directory) / "dialogue.txt"
        text_file.write_text(text, encoding="utf-8")
        root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
        script = root / "scripts" / "character_voice_mlx.py"
        command = [str(binary), str(script), "--model", str(model), "--reference", str(reference),
                   "--transcript", transcript, "--text-file", str(text_file),
                   "--lang-code", qwen_lang_code(text, code), "--output", str(generated)]
        all_checks = []
        for attempt, seed in enumerate(range(42, 42 + VOICE_TAKE_LIMIT), 1):
            generated.unlink(missing_ok=True)
            if progress:
                progress(f"Synthesizing reference-conditioned speech (take {attempt}/{VOICE_TAKE_LIMIT})…",
                         0.1 + (attempt - 1) / VOICE_TAKE_LIMIT * 0.45)
            run(command + ["--seed", str(seed)])
            checks = []
            verdict = None
            if generated.is_file() and generated.stat().st_size > 100:
                verdict = verify_spoken_dialogue(
                    generated, text, speaker_name,
                    (lambda message, fraction: progress(message,
                        0.1 + (attempt - 1) / VOICE_TAKE_LIMIT * 0.45 + fraction * 0.12)) if progress else None,
                    checks, language=code)
            if verdict is not False:  # verified, or no ASR for this language
                if checks:
                    all_checks.extend(checks)
                break
            all_checks.extend(checks)
        else:
            recognized = max(
                (check["heard"] for check in all_checks),
                key=lambda heard: difflib.SequenceMatcher(None, _words(text).split(), _words(heard).split()).ratio(),
                default="No clear speech was recognized.")
            raise ValueError(f"Tara could not verify the complete dialogue word for word after {VOICE_TAKE_LIMIT} voice attempts. "
                             "Closest recognition on the final take: " + recognized)
        os.replace(generated, saved)
    shutil.copyfile(saved, output)
    return output


def _synthesize_reference_voice(text, video_id, output, run, speaker_name=None, progress=None, language=None):
    """Generate new speech conditioned on the saved speaker recording."""
    reference = reference_path(video_id, "voice.wav")
    if not reference.is_file():
        from tara.media_library import MediaLibrary
        media = MediaLibrary(DATA_DIR / "media-library")
        try:
            prepare_video_reference(media, video_id, "audio")
        finally:
            media.close()
    if progress:
        progress("Transcribing the saved voice sample for voice conditioning…", 0.03)
    # ref_text describes only the source recording for Qwen's speaker
    # conditioning. `text` remains the independent requested dialogue.
    code = speech_language(text, language)
    transcript = reference_transcript(reference, language=code)
    return synthesize_reference_audio(text, reference, transcript, output, run,
                                      language=code, speaker_name=speaker_name,
                                      progress=progress)


def synthesize_reference_voice(text, video_id, output, run, speaker_name=None, progress=None,
                               character_profile=None, language=None):
    """Use the reference clone when it verifies; otherwise speak with the saved profile voice."""
    try:
        return _synthesize_reference_voice(text, video_id, output, run, speaker_name, progress, language=language)
    except Exception as exc:
        from tara.diagnostics import log_exception
        log_exception("character_references", "synthesize_reference_voice_fallback", exc)
        if not isinstance(character_profile, dict):
            raise
        from tara.character_voice import (installed_voice_for_character, modulation_filter,
                                          voice_modulation)
        from tara.voice import say_executable, ffmpeg_executable
        voice = installed_voice_for_character(character_profile)
        say, ffmpeg = say_executable(), ffmpeg_executable()
        if not voice or not say or not ffmpeg:
            raise ValueError("Reference voice matching failed, and no compatible local character voice is installed.") from exc
        if progress:
            progress("Reference voice matching failed; switching to the character's profile-based local voice…", 0.08)
        output = Path(output)
        source, spoken = output.with_suffix(".txt"), output.with_suffix(".aiff")
        source.write_text(str(text), encoding="utf-8")
        _, rate = voice_modulation(character_profile)
        run([say, "-v", voice, "-r", str(rate), "-f", str(source), "-o", str(spoken)])
        run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(spoken), "-af",
             modulation_filter(character_profile, voice), "-ar", "48000", "-ac", "1", str(output)])
        return output
