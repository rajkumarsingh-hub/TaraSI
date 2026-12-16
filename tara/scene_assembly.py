"""Frame-exact scene assembly with one continuous, separately supplied audio track."""

from __future__ import annotations

from tara.diagnostics import log_exception

import json
import math
import os
import subprocess
import uuid
from fractions import Fraction
from pathlib import Path

from tara.video_tracks import score_video_audio


def _probe(path, count_frames=False):
    command = ["ffprobe", "-v", "error"]
    if count_frames:
        command.append("-count_frames")
    command.extend(["-show_streams", "-show_format", "-of", "json", str(path)])
    result = subprocess.run(command, capture_output=True, text=True, check=True, timeout=180)
    return json.loads(result.stdout)


def assemble_scene_clips(scenes, output, frame_count, fps, width, height, *,
                         audio_required=False, audio_source=None, run_command=None):
    """Join ordered frame ranges. Scene audio is never spliced into the output."""
    if min(frame_count, fps, width, height) <= 0 or not scenes:
        raise ValueError("Invalid scene assembly dimensions or timeline.")
    output = Path(output)
    cursor, inputs = 0, []
    for scene in scenes:
        start, end = int(scene["start_frame"]), int(scene["end_frame_exclusive"])
        offset = int(scene.get("source_start_frame", 0))
        path = Path(scene["path"])
        if start != cursor or not start < end <= frame_count or offset < 0 or not path.is_file():
            raise ValueError("Scene ranges must cover the timeline exactly, in order.")
        video = next((s for s in _probe(path, True)["streams"] if s.get("codec_type") == "video"), None)
        if not video or int(video.get("width", 0)) != width or int(video.get("height", 0)) != height:
            raise ValueError("Scene dimensions do not match the frozen timeline.")
        try:
            rate = Fraction(video.get("r_frame_rate", "0/1"))
            average_rate = Fraction(video.get("avg_frame_rate", "0/1"))
            available = int(video.get("nb_read_frames") or 0)
        except (ValueError, ZeroDivisionError):
            log_exception("scene_assembly", "assemble_scene_clips:except:45")
            raise ValueError("Scene frame timing could not be verified.") from None
        if rate != Fraction(fps) or average_rate != Fraction(fps) or available < offset + end - start:
            raise ValueError("Scene frame rate or frame coverage is invalid.")
        inputs.append((path, offset, offset + end - start))
        cursor = end
    if cursor != frame_count:
        raise ValueError("Scene ranges do not reach the end of the timeline.")

    duration = frame_count / fps
    if audio_required and not audio_source:
        raise ValueError("A continuous audio source is required for this project.")
    if audio_source:
        audio_source = Path(audio_source)
        audio = next((s for s in _probe(audio_source)["streams"] if s.get("codec_type") == "audio"), None)
        if not audio:
            raise ValueError("The continuous audio source has no audio stream.")
        try:
            audio_duration = float(audio["duration"])
            audio_start = float(audio.get("start_time") or 0)
        except (KeyError, TypeError, ValueError):
            log_exception("scene_assembly", "assemble_scene_clips:except:65")
            raise ValueError("Continuous audio timing could not be verified.") from None
        if not all(map(math.isfinite, (audio_start, audio_duration))) or abs(audio_start) > 0.25 or abs(audio_duration - duration) > 0.25:
            raise ValueError("Continuous audio does not align with the scene timeline.")

    command = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    for path, _, _ in inputs:
        command.extend(["-i", str(path)])
    if audio_source:
        command.extend(["-i", str(audio_source)])
    filters, labels = [], []
    for index, (_, start, end) in enumerate(inputs):
        label = f"v{index}"
        filters.append(f"[{index}:v:0]trim=start_frame={start}:end_frame={end},"
                       f"setpts=N/({fps}*TB),setsar=1,format=yuv420p[{label}]")
        labels.append(f"[{label}]")
    filters.append("".join(labels) + f"concat=n={len(inputs)}:v=1:a=0,setpts=N/({fps}*TB)[outv]")
    command.extend(["-filter_complex", ";".join(filters), "-map", "[outv]"])
    if audio_source:
        command.extend(["-map", f"{len(inputs)}:a:0", "-af", f"apad,atrim=duration={duration:.9f}",
                        "-c:a", "aac", "-b:a", "192k"])
    else:
        command.append("-an")
    staged = output.with_name(f".{output.stem}.{uuid.uuid4().hex}.mp4")
    command.extend(["-r", str(fps), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                    "-movflags", "+faststart", str(staged)])
    try:
        if run_command:
            run_command(command)
        else:
            subprocess.run(command, capture_output=True, check=True, timeout=3600)
        streams = _probe(staged, True)["streams"]
        video = next((s for s in streams if s.get("codec_type") == "video"), None)
        if (not video or int(video.get("nb_read_frames") or 0) != frame_count
            or int(video.get("width", 0)) != width or int(video.get("height", 0)) != height
            or Fraction(video.get("avg_frame_rate", "0/1")) != Fraction(fps)):
            raise ValueError("Assembled video does not have the required frame count.")
        audio_score, audio_review = score_video_audio(staged, bool(audio_source))
        if audio_required and (audio_score is None or audio_score < 95):
            raise ValueError("Continuous audio failed presence, level or duration checks.")
        os.replace(staged, output)
        return {"frame_count": frame_count, "audio_score": audio_score, "audio_review": audio_review}
    finally:
        staged.unlink(missing_ok=True)
