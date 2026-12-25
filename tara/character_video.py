"""Optional character walking and dialogue reference video."""
import math
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from tara.config import DATA_DIR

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


def synthesize_dialogue(text, character, folder, run, progress=None):
    from tara.character_voice import voice_modulation, modulation_filter
    character = character if isinstance(character, dict) else {"voice_name": character}
    if character.get("voice_reference_video_id"):
        from tara.character_references import synthesize_reference_voice
        wav = Path(folder) / "line.wav"
        synthesize_reference_voice(text, character["voice_reference_video_id"], wav, run,
                                   character.get("name"), progress=progress,
                                   character_profile=character)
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
    if progress:
        progress("Synthesizing speech with the saved character voice…", 0.2)
    run([say, "-v", voice, "-r", str(rate), "-f", str(source), "-o", str(spoken)])
    filters = modulation_filter(character)
    run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(spoken), "-af", filters,
         "-ar", "48000", "-ac", "1", str(wav)])
    import wave
    with wave.open(str(wav)) as audio:
        duration = audio.getnframes() / audio.getframerate()
    return wav, duration


def character_video_duration(text, character):
    # This is only a planning estimate. Voice synthesis belongs to the tracked
    # generation job so the UI can report each real voice preparation stage.
    words = len(str(text or "").split())
    duration = max(4, math.ceil(words / 2.5 + 1.5))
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


def _file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _approved_segment_cache(character_id, index):
    """Return the durable clip and metadata paths for a checked scene segment."""
    import re
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", str(character_id)):
        raise ValueError("A saved character profile is required to reuse approved scenes.")
    root = DATA_DIR / "approved-video-scenes" / str(character_id)
    return root / f"scene-{index + 1}.mp4", root / f"scene-{index + 1}.json"


def render_character_video(project, model, output, run, progress, duration_ready=None,
                           cancel_check=None, job_id=None):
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
    character_ids = manifest.get("character_ids") or []
    character_id = character_ids[0] if character_ids else character.get("id")
    if not character_id:
        character_id = project["id"]
    cache_root = DATA_DIR / "approved-video-scenes" / str(character_id)
    identity_data = {"profile": character, "reference_sha256": _file_sha256(refs[0])}
    identity_fingerprint = hashlib.sha256(
        json.dumps(identity_data, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()
    identity_file = cache_root / "character-identity.json"
    try:
        saved_identity = json.loads(identity_file.read_text(encoding="utf-8")) if identity_file.is_file() else {}
    except (OSError, ValueError):
        saved_identity = {}
    if cache_root.exists() and saved_identity.get("fingerprint") != identity_fingerprint:
        shutil.rmtree(cache_root)
    cache_root.mkdir(parents=True, exist_ok=True)
    staged_identity = identity_file.with_suffix(".json.tmp")
    staged_identity.write_text(json.dumps({"fingerprint": identity_fingerprint}, indent=2), encoding="utf-8")
    os.replace(staged_identity, identity_file)
    ffmpeg = ffmpeg_executable()
    if not ffmpeg:
        raise ValueError("Character video requires FFmpeg.")
    fps = int(project["frame_rate"])
    duration = float(project["target_duration"])
    width, height = video_dimensions(project)
    with tempfile.TemporaryDirectory(prefix="tara-character-video-", dir=Path(output).parent) as directory:
        root = Path(directory)
        progress("Prepare character image for animation…", 0.005)
        # Stage the saved portrait before speech synthesis so character setup is
        # visible as its own pipeline step and ready when animation begins.
        canvas = root / "studio-anchor.png"
        run([ffmpeg, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
             f"color=c=0xB9A99D:s={width}x{height}", "-i", str(refs[0]), "-filter_complex",
             f"[1:v]scale={int(width * .78)}:{int(height * .78)}:force_original_aspect_ratio=decrease[fg];"
             "[0:v][fg]overlay=(W-w)/2:(H-h)/2", "-frames:v", "1", str(canvas)])
        progress("Prepare character's voice…", 0.02)
        speech, seconds = synthesize_dialogue(
            manifest["character_video_dialogue"], character, root, run,
            lambda message, fraction: progress(message, min(0.12, max(0.01, fraction * 0.12)))
        )
        duration = max(duration, math.ceil(seconds + 0.75))
        if duration > 30:
            raise ValueError("Shorten the video dialogue to fit a 30 second character reference video.")
        project["target_duration"] = duration
        if duration_ready:
            duration_ready(duration)
        progress(f"Character voice ready ({seconds:.1f}s). Preparing animation audio…", 0.14)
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
        # Keep character animation legible as one task with eight named sub-stages.
        segment_count = min(8, total)
        boundaries = [(index * total // segment_count, (index + 1) * total // segment_count)
                      for index in range(segment_count)]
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
        from tara.scene_speech import visual_only_prompt
        from tara.video import with_clean_frame_directive
        prompt = with_clean_frame_directive(visual_only_prompt(prompt, manifest))
        previous_clip = None
        previous_count = 0
        progress("Load video model…", 0.14)
        for index, (start, end) in enumerate(boundaries):
            count = end - start
            # Carry a short overlap and two poses from the previous clip. A single
            # standing anchor at every boundary restarts the gait on each segment.
            overlap = min(5, previous_count) if previous_clip else 0
            length = (count + overlap) / fps
            frames = video_frame_count(length, fps)
            progress(f"Animate scenes · Animation stage {index + 1} of {segment_count}",
                     0.14 + 0.82 * start / total)
            part_audio, raw, clip = root / f"audio-{index}.wav", root / f"raw-{index}.mp4", root / f"clip-{index}.mp4"
            run([ffmpeg, "-nostdin", "-v", "error", "-y", "-ss", str((start - overlap) / fps), "-i", str(audio),
                 "-af", "apad", "-t", str(frames / fps + 0.5), str(part_audio)])
            cache_clip, cache_metadata = _approved_segment_cache(character_id, index)
            cache_key_data = {
                "version": 1,
                "model_id": model.get("id"),
                "model_path": model.get("model_path"),
                "prompt": prompt,
                "start_frame": start,
                "end_frame": end,
                "fps": fps,
                "width": width,
                "height": height,
                "frames": frames,
                "audio_sha256": _file_sha256(part_audio),
                "anchor_sha256": _file_sha256(canvas),
                "previous_clip_sha256": _file_sha256(previous_clip) if previous_clip else "",
            }
            cache_key = hashlib.sha256(json.dumps(cache_key_data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
            try:
                saved = json.loads(cache_metadata.read_text(encoding="utf-8")) if cache_metadata.is_file() else {}
            except (OSError, ValueError):
                saved = {}
            reused = cache_clip.is_file() and saved.get("fingerprint") == cache_key and saved.get("text_check") == "clear"
            if not reused:
                # Earlier app versions kept approved clips under the project id. Search
                # their metadata by full input fingerprint so only an exact visual/audio
                # match can be promoted into this character's reusable cache.
                cache_parent = DATA_DIR / "approved-video-scenes"
                for candidate_meta in cache_parent.glob(f"*/scene-{index + 1}.json"):
                    candidate_clip = candidate_meta.with_suffix(".mp4")
                    if candidate_clip == cache_clip or not candidate_clip.is_file():
                        continue
                    try:
                        candidate = json.loads(candidate_meta.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        continue
                    if candidate.get("fingerprint") == cache_key and candidate.get("text_check") == "clear":
                        shutil.copy2(candidate_clip, cache_clip)
                        promoted = cache_metadata.with_suffix(".json.tmp")
                        promoted.write_text(json.dumps({"fingerprint": cache_key, "text_check": "clear",
                                                        "identity_fingerprint": identity_fingerprint}, indent=2),
                                            encoding="utf-8")
                        os.replace(promoted, cache_metadata)
                        saved = candidate
                        reused = True
                        break
            if reused:
                shutil.copy2(cache_clip, clip)
                progress(f"Reuse approved animation scene {index + 1} of {segment_count}",
                         0.14 + 0.82 * end / total)
            else:
                runtime_python = Path(model["runtime_path"]).with_name("python")
                command = [str(runtime_python), "-c", _A2V_WITH_AUDIO_CONTEXT, "a2v", "--model", model["model_path"], "--low-ram",
                           "--negative-prompt",
                           "subtitles, captions, on-screen text, lettering, signs, labels, logos, watermarks, "
                           "title cards, lower thirds, text strips, pseudo-writing, text-like marks",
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
                from tara.video_text_check import (VideoTextCheckError, inspect_video_text,
                                                   requested_apparel_text, save_video_text_evidence)
                text_check = inspect_video_text(clip, cancel_check or (lambda: None),
                                                requested_apparel_text(manifest))
                if text_check.get("status") == "unavailable":
                    raise VideoTextCheckError(
                        f"Tara could not inspect character animation segment {index + 1} for visible text. "
                        "Generation stopped before rendering later segments.")
                if text_check.get("status") == "text_detected":
                    evidence = save_video_text_evidence(clip, text_check, project["id"], job_id or "")
                    detail = f" Detector: {text_check.get('reason', 'unknown')}"
                    if text_check.get("text"):
                        detail += f"; recognized {text_check['text']!r} at confidence {text_check.get('confidence', 'unknown')}."
                    seconds = start / fps + float(text_check.get("seconds") or 0)
                    raise VideoTextCheckError(
                        f"Visible text detected near {seconds:.1f}s in character animation segment {index + 1}. "
                        f"Generation stopped before later segments.{detail} "
                        + (f"Frame and detector evidence: {evidence}." if evidence else ""))
                cache_clip.parent.mkdir(parents=True, exist_ok=True)
                staged_clip = cache_clip.with_suffix(".mp4.tmp")
                shutil.copy2(clip, staged_clip)
                os.replace(staged_clip, cache_clip)
                staged_metadata = cache_metadata.with_suffix(".json.tmp")
                staged_metadata.write_text(json.dumps({"fingerprint": cache_key, "text_check": "clear",
                                                       "identity_fingerprint": identity_fingerprint}, indent=2),
                                           encoding="utf-8")
                os.replace(staged_metadata, cache_metadata)
            clips.append(clip)
            previous_clip, previous_count = clip, count
        progress("Assemble video…", 0.96)
        listing = root / "clips.txt"
        listing.write_text("".join(f"file '{clip.name}'\n" for clip in clips))
        assembled = root / "assembled.mp4"
        run([ffmpeg, "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "1", "-i", str(listing),
             "-map", "0:v:0", "-an", "-c:v", "copy", "-movflags", "+faststart", str(assembled)])
        progress("Synchronize voice…", 0.98)
        run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(assembled), "-i", str(audio),
             "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
             "-t", str(duration), "-movflags", "+faststart", str(output)])
        progress("Character video ready for review…", 1)
