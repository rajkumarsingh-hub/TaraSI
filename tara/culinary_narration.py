"""Create a timed, intelligible culinary voice-over using installed macOS voices."""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import json
from urllib.parse import urlparse


def local_voice(manifest):
    say = shutil.which("say")
    if not say:
        raise RuntimeError("Culinary speech requires macOS speech.")
    languages = manifest.get("video_languages") or []
    code = str(languages[0].get("code", "en") if languages else "en").lower().split("-")[0]
    voices = subprocess.run([say, "-v", "?"], capture_output=True, text=True, check=True, timeout=15).stdout
    voice = next((m.group(1).strip() for line in voices.splitlines()
                  if (m := re.match(r"^(.+?)\s+([a-z]{2})_[A-Z]{2}\s+#", line)) and m.group(2) == code), None)
    if not voice:
        raise RuntimeError(f"Install a macOS speech voice for language '{code}'.")
    return say, voice, code


def hindi_for_speech(text, settings):
    """Produce Devanagari speech from Hindi, Roman Hindi, or English dialogue."""
    if not text or re.search(r"[\u0900-\u097f]", text):
        return text
    from tara.model_providers import provider_for_model

    model = str(settings.model or "")
    if model.startswith("llama.cpp:"):
        pass  # The llama.cpp provider enforces a loopback endpoint.
    elif model.startswith(("hf.co/", "http://", "https://")) or urlparse(settings.ollama_host).hostname not in {
        "localhost", "127.0.0.1", "::1"
    }:
        raise ValueError("Hindi speech conversion requires a local text model.")

    schema = {"type": "object", "properties": {"text": {"type": "string"}},
              "required": ["text"], "additionalProperties": False}
    instruction = (
        "Prepare this dialogue for a Hindi speaker. If it is English, translate its meaning into natural Hindi. "
        "If it is Roman Hindi, transliterate the Hindi into Devanagari, preserving the words and order. "
        "Write names and necessary English loanwords phonetically in Devanagari. "
        "Return only a JSON object with a text string in Devanagari. Do not add commentary."
    )
    last_error = None
    for attempt in range(2):
        payload = {"model": model.removeprefix("ollama:"), "stream": False, "think": False, "format": schema,
                   "keep_alive": 0, "options": {"temperature": 0, "num_predict": 768},
                   "messages": [{"role": "system", "content": instruction +
                       (" The answer must contain Hindi Devanagari characters." if attempt else "")},
                       {"role": "user", "content": text}]}
        try:
            response = provider_for_model(settings).chat(payload, timeout=180)
            content = str(response.get("message", {}).get("content") or "").strip()
            if content.startswith("\x60\x60\x60"):
                content = re.sub(r"^\x60\x60\x60(?:json)?\s*|\s*\x60\x60\x60$", "", content)
            converted = json.loads(content).get("text", "")
            if isinstance(converted, str) and re.search(r"[\u0900-\u097f]", converted):
                return converted.strip()
            last_error = ValueError("The model did not return Devanagari.")
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            last_error = exc
    raise ValueError("Could not prepare Hindi speech. Select an available local text model or enter the dialogue in Devanagari.") from last_error


def make_scene_voice(text, manifest, duration, destination, run_command, settings):
    """Produce the audio that LTX A2V follows for a single scene."""
    say, voice, code = local_voice(manifest)
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise RuntimeError("Culinary speech requires FFmpeg.")
    if code == "hi":
        text = hindi_for_speech(text, settings)
    destination = Path(destination)
    if not text:
        run_command([ffmpeg, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                     "anullsrc=r=48000:cl=mono", "-t", f"{duration:.6f}", str(destination)])
        return ""
    with tempfile.TemporaryDirectory(prefix="tara-voice-", dir=destination.parent) as directory:
        root = Path(directory)
        source, spoken = root / "line.txt", root / "line.aiff"
        source.write_text(text, encoding="utf-8")
        run_command([say, "-v", voice, "-r", "160", "-f", str(source), "-o", str(spoken)])
        seconds = float(subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                                        "-of", "default=nw=1:nk=1", str(spoken)],
                                       capture_output=True, text=True, check=True, timeout=15).stdout.strip())
        speed = max(1.0, seconds / max(0.01, duration - 0.15))
        if speed > 1.35:
            raise ValueError("A spoken line is too long for its scene. Shorten it or increase the scene duration.")
        run_command([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(spoken),
                     "-af", f"atempo={speed:.6f},apad,atrim=duration={duration:.6f}",
                     "-ar", "48000", "-ac", "1", str(destination)])
    return text


def mix_culinary_narration(video, manifest, duration, run_command, settings):
    from tara.audio_mix import narration_volume, volume_filter
    narration_gain = narration_volume(manifest)
    cues = (manifest.get("story_plan") or {}).get("narration") or []
    if not cues:
        raise ValueError("Culinary narration needs dialogue in the recipe scenes.")
    say, voice, code = local_voice(manifest)
    ffmpeg = shutil.which("ffmpeg")
    ffprobe = shutil.which("ffprobe")
    if not say or not ffmpeg or not ffprobe:
        raise RuntimeError("Culinary narration requires macOS speech and FFmpeg.")
    cues = sorted(cues, key=lambda cue: float(cue["time_seconds"]))
    with tempfile.TemporaryDirectory(prefix="tara-narration-", dir=Path(video).parent) as directory:
        root = Path(directory)
        audio_files, filters = [], []
        for index, cue in enumerate(cues):
            start = float(cue["time_seconds"])
            end = float(cues[index + 1]["time_seconds"]) if index + 1 < len(cues) else duration
            if not 0 <= start < end <= duration:
                raise ValueError("Narration cues must fit within the video.")
            text_file, audio_file = root / f"{index}.txt", root / f"{index}.aiff"
            line = str(cue["text"])
            if code == "hi":
                line = hindi_for_speech(line, settings)
            text_file.write_text(line, encoding="utf-8")
            run_command([say, "-v", voice, "-r", "160", "-f", str(text_file), "-o", str(audio_file)])
            seconds = float(subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration",
                                            "-of", "default=nw=1:nk=1", str(audio_file)],
                                           capture_output=True, text=True, check=True, timeout=15).stdout.strip())
            available = end - start - 0.12
            speed = max(1.0, seconds / available) if available > 0 else 100
            if speed > 1.35:
                raise ValueError("A narration line is too long for its scene. Shorten it or increase the duration.")
            audio_files.append(audio_file)
            filters.append(f"[{index + 1}:a]aresample=48000,atempo={speed:.6f},"
                           f"{volume_filter(narration_gain)},adelay={round(start * 1000)}:all=1[a{index}]")
        labels = "".join(f"[a{i}]" for i in range(len(audio_files)))
        filters.append(f"{labels}amix=inputs={len(audio_files)}:normalize=0,"
                       f"apad,atrim=duration={duration:.6f},alimiter=limit=0.95:latency=1[mix]")
        staged = root / "narrated.mp4"
        command = [ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(video)]
        for audio_file in audio_files:
            command.extend(["-i", str(audio_file)])
        command.extend(["-filter_complex", ";".join(filters), "-map", "0:v:0", "-map", "[mix]",
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(staged)])
        run_command(command)
        staged.replace(video)
    return {"status": "synthesized", "voice": voice, "cue_count": len(cues)}
