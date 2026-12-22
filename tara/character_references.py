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

from tara.config import DATA_DIR
from tara.voice import ffmpeg_executable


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
        from tara.model_providers import LlamaCppProvider, OllamaProvider
        catalog = capability_model_catalog(settings, available_ollama_model_info(settings))
        selected = next((c.get("selected", "") for c in catalog["capabilities"]
                         if c["id"] == "video_quality_review"), "")
        if selected.startswith("ollama:"):
            model, provider = selected.removeprefix("ollama:"), OllamaProvider(settings.ollama_host)
        elif selected.startswith("llama.cpp:"):
            model = selected
            provider = LlamaCppProvider(settings.data.get("llama_cpp_host") or "http://127.0.0.1:11435", model)
        else:
            raise ValueError("Select a local vision model for video quality review to analyze character videos.")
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


def reference_transcript(reference):
    """Transcribe the exact saved clip used for voice conditioning."""
    transcript = reference.with_suffix(".txt")
    if transcript.is_file() and transcript.read_text(encoding="utf-8").strip():
        return transcript.read_text(encoding="utf-8").strip()
    from tara.video_speech_review import _english_model
    import numpy as np
    model = _english_model()
    ffmpeg = ffmpeg_executable()
    if not model or not ffmpeg:
        raise ValueError("Install Tara's English speech recognition model to transcribe the voice reference.")
    raw = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-i", str(reference),
                          "-f", "f32le", "-ar", "16000", "-ac", "1", "-"],
                         capture_output=True, check=True, timeout=60).stdout
    segments, _ = model.transcribe(np.frombuffer(raw, dtype=np.float32), language="en", beam_size=3,
                                    condition_on_previous_text=False)
    text = " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.6 and s.avg_logprob > -1).strip()
    if not text:
        raise ValueError("No clear speech was detected in the reference video.")
    transcript.write_text(text, encoding="utf-8")
    return text


def verify_spoken_dialogue(path, expected):
    """Reject silent, musical or incomplete voice output before caching it."""
    import difflib
    import numpy as np
    from tara.video_speech_review import _english_model
    from tara.scene_audio import _words
    model = _english_model()
    ffmpeg = ffmpeg_executable()
    if not model or not ffmpeg:
        raise ValueError("Install Tara's English speech recognition model to verify the character voice.")
    raw = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-i", str(path), "-f", "f32le",
                          "-ar", "16000", "-ac", "1", "-"], capture_output=True, check=True, timeout=60).stdout
    segments, _ = model.transcribe(np.frombuffer(raw, dtype=np.float32), language="en", beam_size=3,
                                    condition_on_previous_text=False)
    actual = " ".join(s.text.strip() for s in segments if s.no_speech_prob < 0.6 and s.avg_logprob > -1)
    return difflib.SequenceMatcher(None, _words(expected).split(), _words(actual).split()).ratio() >= 0.85


def synthesize_reference_voice(text, video_id, output, run):
    """Generate new speech conditioned on the saved speaker recording."""
    reference = reference_path(video_id, "voice.wav")
    model = DATA_DIR / "models" / "qwen3-tts-0.6b-base-4bit"
    binary = DATA_DIR / "runtime" / "character-voice" / "bin" / "python"
    if not reference.is_file():
        from tara.media_library import MediaLibrary
        media = MediaLibrary(DATA_DIR / "media-library")
        try:
            prepare_video_reference(media, video_id, "audio")
        finally:
            media.close()
    if not binary.is_file() or not all((model / file).is_file() for file in
            ("config.json", "model.safetensors", "speech_tokenizer/model.safetensors")):
        raise ValueError("Install the local Qwen3 voice runtime and model with scripts/install_character_voice_macos.sh.")
    # Reuse the exact synthesized dialogue for preview and video, even across launches.
    transcript = reference_transcript(reference)
    digest = hashlib.sha256(reference.read_bytes() + b"qwen3-0.6b-verified-v2" + transcript.encode("utf-8")
                            + text.encode("utf-8")).hexdigest()
    cache = reference.parent / "speech"
    cache.mkdir(exist_ok=True, mode=0o700)
    saved = cache / (digest + ".wav")
    if saved.is_file() and saved.stat().st_size > 100:
        shutil.copyfile(saved, output)
        return
    with tempfile.TemporaryDirectory(dir=cache) as directory:
        generated = Path(directory) / "speech.wav"
        text_file = Path(directory) / "dialogue.txt"
        text_file.write_text(text, encoding="utf-8")
        root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
        script = root / "scripts" / "character_voice_mlx.py"
        command = [str(binary), str(script), "--model", str(model), "--reference", str(reference),
                   "--transcript", transcript, "--text-file", str(text_file), "--output", str(generated)]
        for seed in (42, 43, 44):
            generated.unlink(missing_ok=True)
            run(command + ["--seed", str(seed)])
            if generated.is_file() and generated.stat().st_size > 100 and verify_spoken_dialogue(generated, text):
                break
        else:
            raise ValueError("The reference voice did not speak the complete dialogue clearly. Try again or use a clearer reference.")
        os.replace(generated, saved)
    shutil.copyfile(saved, output)
