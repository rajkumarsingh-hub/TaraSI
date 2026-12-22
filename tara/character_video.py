"""Optional character walking and dialogue reference video."""
import math
import subprocess
import tempfile
from pathlib import Path

from tara.voice import say_executable, ffmpeg_executable

DEFAULT_DIALOGUE = ("Hi friends, hope you are doing well! Please let me know how can I help you in creating "
                    "your animated videos using AI. I will be happy to play the role.")
DEFAULT_GUIDANCE = ("Already mid-stride at the first frame, walk continuously at a steady natural pace without stopping, "
                    "full body visible, facing slightly toward the camera. "
                    "Keep the same face, skin complexion, outfit and proportions throughout. Dialogue: " + DEFAULT_DIALOGUE)

# The audio VAE loses a few tokens at the end of its input window. Read extra
# context before encoding; LTX then slices the tokens to the requested frames.
_A2V_WITH_AUDIO_CONTEXT = """
from ltx_pipelines_mlx import a2vid_distilled
original = a2vid_distilled.encode_source_audio
def encode_with_context(*args, **kwargs):
    if kwargs.get('max_duration') is not None:
        kwargs['max_duration'] += 0.5
    return original(*args, **kwargs)
a2vid_distilled.encode_source_audio = encode_with_context
from ltx_pipelines_mlx.cli import main
main()
"""


def dialogue_from_guidance(guidance):
    import re
    match = re.search(r"\b(?:dialogue|spoken line)\s*:\s*(.+)", str(guidance or ""), re.I | re.S)
    return (match.group(1).strip().strip('"“”') if match else DEFAULT_DIALOGUE)[:2000]


def synthesize_dialogue(text, character, folder, run):
    from tara.character_voice import voice_modulation, modulation_filter
    character = character if isinstance(character, dict) else {"voice_name": character}
    if character.get("voice_reference_video_id"):
        from tara.character_references import synthesize_reference_voice
        wav = Path(folder) / "line.wav"
        synthesize_reference_voice(text, character["voice_reference_video_id"], wav, run)
        import wave
        with wave.open(str(wav)) as audio:
            return wav, audio.getnframes() / audio.getframerate()
    voice = character.get("voice_name")
    _, rate = voice_modulation(character)
    say, ffmpeg = say_executable(), ffmpeg_executable()
    if not say or not ffmpeg or not voice:
        raise ValueError("Character video requires an installed macOS voice and FFmpeg.")
    folder = Path(folder)
    source, spoken, wav = folder / "line.txt", folder / "line.aiff", folder / "line.wav"
    source.write_text(text, encoding="utf-8")
    run([say, "-v", voice, "-r", str(rate), "-f", str(source), "-o", str(spoken)])
    filters = modulation_filter(character)
    run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(spoken), "-af", filters,
         "-ar", "48000", "-ac", "1", str(wav)])
    import wave
    with wave.open(str(wav)) as audio:
        duration = audio.getnframes() / audio.getframerate()
    return wav, duration


def character_video_duration(text, character):
    with tempfile.TemporaryDirectory(prefix="tara-character-voice-") as directory:
        def run(command):
            result = subprocess.run(command, capture_output=True, text=True, timeout=300)
            if result.returncode:
                raise ValueError(result.stderr.strip()[-400:] or "Could not synthesize the saved character voice.")
        _, seconds = synthesize_dialogue(text, character, directory, run)
    duration = max(4, math.ceil(seconds + 0.75))
    if duration > 30:
        raise ValueError("Shorten the video dialogue to fit a 30 second character reference video.")
    return duration


def character_voice_preview(character):
    """Return the same saved voice and dialogue used by the character video."""
    import base64
    from tara.voice import installed_macos_voices
    voice = str(character.get("voice_name") or "")
    if not character.get("voice_reference_video_id") and (not voice or not any(item["id"] == voice for item in installed_macos_voices())):
        raise ValueError("The saved character voice is unavailable. Choose an installed voice in Edit Configuration.")
    text = dialogue_from_guidance(character.get("video_guidance") or character.get("image_guidance"))
    with tempfile.TemporaryDirectory(prefix="tara-character-preview-") as directory:
        def run(command):
            result = subprocess.run(command, capture_output=True, text=True, timeout=300)
            if result.returncode:
                raise ValueError(result.stderr.strip()[-400:] or "Could not synthesize the character voice.")
        wav, _ = synthesize_dialogue(text, character, directory, run)
        return {"audio_base64": base64.b64encode(wav.read_bytes()).decode("ascii"),
                "mime_type": "audio/wav", "dialogue": text}


def render_character_video(project, model, output, run, progress):
    """Drive short consecutive LTX clips with one continuous recording of the saved voice."""
    from tara.video import video_dimensions, video_frame_count
    from tara.video_styles import style_direction
    from tara.voice import ffmpeg_executable
    manifest = project["manifest"]
    profiles = manifest.get("character_profiles") or []
    refs = manifest.get("reference_image_paths") or []
    if not profiles or not refs:
        raise ValueError("Generate a character portrait before generating its video.")
    character = profiles[0]
    ffmpeg = ffmpeg_executable()
    if not ffmpeg:
        raise ValueError("Character video requires FFmpeg.")
    fps = int(project["frame_rate"])
    duration = float(project["target_duration"])
    width, height = video_dimensions(project)
    with tempfile.TemporaryDirectory(prefix="tara-character-video-", dir=Path(output).parent) as directory:
        root = Path(directory)
        progress("Preparing the saved character voice…", 0)
        speech, seconds = synthesize_dialogue(manifest["character_video_dialogue"], character, root, run)
        if seconds > duration:
            raise ValueError("The saved voice now exceeds the planned duration. Generate the video again.")
        audio = root / "full.wav"
        run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(speech),
             "-af", f"apad,atrim=duration={duration}", "-ar", "48000", "-ac", "1", str(audio)])
        total = round(duration * fps)
        # Shorter segments keep the video decoder within the Metal memory
        # budget on Macs with 24 GB or less of unified memory.
        try:
            memory = int(subprocess.check_output(["/usr/sbin/sysctl", "-n", "hw.memsize"],
                                                 text=True, timeout=5).strip())
        except (OSError, ValueError, subprocess.SubprocessError):
            memory = 0
        chunk_frames = max(1, (2 if memory and memory <= 24 * 1024**3 else 4) * fps)
        # Place the transparent portrait inside a wider studio frame so the
        # model has room for the walking motion and the entire body stays visible.
        canvas = root / "studio-anchor.png"
        run([ffmpeg, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
             f"color=c=0xB9A99D:s={width}x{height}", "-i", str(refs[0]), "-filter_complex",
             f"[1:v]scale={int(width * .78)}:{int(height * .78)}:force_original_aspect_ratio=decrease[fg];"
             "[0:v][fg]overlay=(W-w)/2:(H-h)/2", "-frames:v", "1", str(canvas)])
        clips = []
        prompt = (style_direction(manifest.get("visual_style")) + " Full body visible. The character is already "
                  "walking mid-stride in the first frame and keeps walking in place at a steady natural pace "
                  "for the entire shot. Continuous alternating footfalls, heel lifts, weight transfers and "
                  "opposing arm swings. Each step flows into the next without pausing, starting over, "
                  "standing still, or coming to a stop. The motion is ongoing at both ends of the shot. "
                  "Locked wide full-body camera, no zoom, no crop: keep the head and "
                  "both shoes visible with generous space above and below throughout. The character "
                  "speaks in sync with the provided audio. Plain warm studio backdrop. Maintain "
                  "the same face, skin complexion, clothing and proportions. No added captions. "
                  + str(character.get("description") or "")[:1800])
        if character.get("skin_tone_hex"):
            prompt += " Preserve the base skin complexion " + str(character["skin_tone_hex"]) + "."
        import re
        guidance = re.split(r"\b(?:dialogue|spoken line)\s*:", str(character.get("video_guidance") or ""),
                            maxsplit=1, flags=re.I)[0].strip()
        if guidance:
            prompt += " Additional movement direction: " + guidance[:1200]
        previous_clip = None
        previous_count = 0
        for index, start in enumerate(range(0, total, chunk_frames)):
            count = min(chunk_frames, total - start)
            # Carry a short overlap and two poses from the previous clip. A single
            # standing anchor at every boundary restarts the gait on each segment.
            overlap = min(5, previous_count) if previous_clip else 0
            length = (count + overlap) / fps
            frames = video_frame_count(length, fps)
            progress(f"Animating walking segment {index + 1}…", start / total)
            part_audio, raw, clip = root / f"audio-{index}.wav", root / f"raw-{index}.mp4", root / f"clip-{index}.mp4"
            run([ffmpeg, "-nostdin", "-v", "error", "-y", "-ss", str((start - overlap) / fps), "-i", str(audio),
                 "-af", "apad", "-t", str(frames / fps + 0.5), str(part_audio)])
            runtime_python = Path(model["runtime_path"]).with_name("python")
            command = [str(runtime_python), "-c", _A2V_WITH_AUDIO_CONTEXT, "a2v", "--model", model["model_path"], "--distilled", "--low-ram",
                       "--height", str(height), "--width", str(width), "--frames", str(frames),
                       "--frame-rate", str(fps), "--output", str(raw)]
            if previous_clip:
                first, last = root / f"carry-start-{index}.png", root / f"carry-end-{index}.png"
                for frame, destination in ((previous_count - overlap, first), (previous_count - 1, last)):
                    run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(previous_clip),
                         "-vf", f"select=eq(n\\,{frame})", "-frames:v", "1", str(destination)])
                command.extend(["--image", str(first), "0", "1.0", "replace"])
                if overlap > 1:
                    command.extend(["--image", str(last), str(overlap - 1), "0.85", "guide"])
            else:
                # Guide identity without pinning the first frame to the static portrait.
                command.extend(["--image", str(canvas), "-1", "0.65", "guide"])
            command.extend(["--prompt", prompt, "--audio", str(part_audio)])
            run(command)
            filters = ["-vf", f"trim=start_frame={overlap},setpts=PTS-STARTPTS"] if overlap else []
            run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(raw), *filters, "-frames:v", str(count),
                 "-r", str(fps), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                 "-pix_fmt", "yuv420p", str(clip)])
            clips.append(clip)
            previous_clip, previous_count = clip, count
        progress("Assembling the walking video and saved voice…", 1)
        listing = root / "clips.txt"
        listing.write_text("".join(f"file '{clip.name}'\n" for clip in clips))
        run([ffmpeg, "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "1", "-i", str(listing),
             "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
             "-t", str(duration), "-movflags", "+faststart", str(output)])
