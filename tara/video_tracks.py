"""Single-file MP4 track muxing and verification for Tara video exports."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import uuid
from pathlib import Path


class VideoTrackError(RuntimeError):
    """Raised when a selectable MP4 track cannot be created or verified."""


def probe_tracks(path: Path) -> list[dict]:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise VideoTrackError("FFprobe is required to verify the final video tracks.")
    try:
        result = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "stream=index,codec_type,codec_name:format=duration", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=30, check=True,
        )
        payload = json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        raise VideoTrackError(f"Unable to inspect MP4 tracks: {exc}") from exc
    return payload.get("streams", []) if isinstance(payload, dict) else []


def ensure_selectable_tracks(video_path: Path, webvtt: str) -> dict:
    """Atomically mux video, source audio (or silence), and WebVTT into one MP4."""
    video_path = Path(video_path)
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not video_path.is_file():
        raise VideoTrackError("FFmpeg and a rendered video are required to create the single-file export.")
    initial = probe_tracks(video_path)
    if not any(row.get("codec_type") == "video" for row in initial):
        raise VideoTrackError("The rendered candidate has no video track.")
    duration_probe = subprocess.run(
        [shutil.which("ffprobe") or "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(video_path)],
        capture_output=True, text=True, timeout=30, check=True,
    )
    duration = float(json.loads(duration_probe.stdout).get("format", {}).get("duration") or 0)
    if duration <= 0:
        raise VideoTrackError("The rendered candidate has no measurable duration.")
    audio_available = any(row.get("codec_type") == "audio" for row in initial)
    temp_root = Path(tempfile.mkdtemp(prefix="tara-mp4-tracks-", dir=str(video_path.parent)))
    staged = video_path.with_name(f".{video_path.stem}.{uuid.uuid4().hex}.tracks.mp4")
    try:
        vtt_path = temp_root / "captions.vtt"
        subtitle = webvtt.strip()
        if not subtitle.startswith("WEBVTT"):
            raise VideoTrackError("A valid WebVTT track is required for every Tara video export.")
        # A visually empty cue keeps a selectable subtitle stream when no dialogue exists.
        if "-->" not in subtitle:
            subtitle += "\n\n00:00:00.000 --> 00:00:00.001\n\u200b\n"
        vtt_path.write_text(subtitle + "\n", encoding="utf-8")
        command = [ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(video_path)]
        if not audio_available:
            command.extend(["-f", "lavfi", "-t", f"{duration:.6f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])
        command.extend(["-i", str(vtt_path), "-map", "0:v:0"])
        command.extend(["-map", "0:a:0" if audio_available else "1:a:0"])
        command.extend(["-map", "1:s:0" if audio_available else "2:s:0"])
        command.extend([
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-c:s", "mov_text",
            "-metadata:s:s:0", "language=eng", "-disposition:s:0", "default",
            "-t", f"{duration:.6f}", "-movflags", "+faststart", str(staged),
        ])
        subprocess.run(command, capture_output=True, text=True, timeout=180, check=True)
        final_tracks = probe_tracks(staged)
        kinds = {row.get("codec_type") for row in final_tracks}
        missing = {"video", "audio", "subtitle"} - kinds
        if missing:
            raise VideoTrackError("The final MP4 is missing required selectable track(s): " + ", ".join(sorted(missing)))
        os.replace(staged, video_path)
        # Remove the legacy sidecar produced by pre-embedded Tara releases.
        video_path.with_suffix(".vtt").unlink(missing_ok=True)
        return {"tracks": final_tracks, "audio_source": "rendered" if audio_available else "silent_fallback", "duration_seconds": duration}
    except VideoTrackError:
        raise
    except (OSError, ValueError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        raise VideoTrackError(f"Unable to create the single-file MP4 tracks: {exc}") from exc
    finally:
        staged.unlink(missing_ok=True)
        shutil.rmtree(temp_root, ignore_errors=True)
