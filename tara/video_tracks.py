"""Single-file MP4 track muxing and verification for Tara video exports."""

from __future__ import annotations

from tara.diagnostics import log_exception

import json
import mmap
import os
import shutil
import subprocess
import struct
import tempfile
import uuid
from fractions import Fraction
from pathlib import Path


class VideoTrackError(RuntimeError):
    """Raised when a selectable MP4 track cannot be created or verified."""


def conform_video_length(path: Path, frame_count: int, fps: int, run_command=None,
                         width: int | None = None, height: int | None = None) -> None:
    """Trim model padding or extend the last frame to the exact output frame budget."""
    if frame_count < 1 or fps < 1:
        raise VideoTrackError("Invalid output frame budget.")
    path = Path(path)
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        raise VideoTrackError("FFmpeg and FFprobe are required to align video length.")

    def inspect(file):
        result = subprocess.run([ffprobe, "-v", "error", "-show_entries",
            "stream=codec_type,nb_frames,avg_frame_rate,duration,width,height", "-of", "json", str(file)],
            capture_output=True, text=True, check=True, timeout=30)
        streams = json.loads(result.stdout)["streams"]
        video = next((row for row in streams if row.get("codec_type") == "video"), None)
        if not video:
            raise VideoTrackError("The rendered video has no video stream.")
        try:
            return int(video["nb_frames"]), Fraction(video["avg_frame_rate"]), float(video["duration"]), streams
        except (KeyError, ValueError, ZeroDivisionError):
            return 0, Fraction(0), 0.0, streams

    def execute(command):
        if run_command:
            run_command(command)
        else:
            subprocess.run(command, capture_output=True, text=True, check=True, timeout=3600)

    def geometry_matches(info):
        video = next((row for row in info[3] if row.get("codec_type") == "video"), {})
        return (width is None or video.get("width") == width) and (height is None or video.get("height") == height)

    def matches(info):
        count, rate, duration, _ = info
        return (count == frame_count and rate == fps and abs(duration - frame_count / fps) <= 0.5 / fps
                and geometry_matches(info))

    source = inspect(path)
    if matches(source):
        return
    duration = frame_count / fps
    staged = path.with_name(f".{path.stem}.{uuid.uuid4().hex}.length.mp4")
    base = [ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(path), "-map", "0:v:0", "-map", "0:a?"]
    try:
        # Prefer a stream copy when it produces an exact frame boundary.
        if source[0] >= frame_count and source[1] == fps and geometry_matches(source):
            try:
                execute([*base, "-c", "copy", "-t", f"{duration:.9f}", "-frames:v", str(frame_count), str(staged)])
                if matches(inspect(staged)):
                    os.replace(staged, path)
                    return
            except (OSError, subprocess.SubprocessError, VideoTrackError, ValueError):
                log_exception("video_tracks", "conform_video_length:stream_copy")
        staged.unlink(missing_ok=True)
        filters = f"fps={fps},tpad=stop_mode=clone:stop_duration={duration:.9f},trim=end_frame={frame_count},setpts=N/({fps}*TB)"
        if width and height and not geometry_matches(source):
            filters += (f",scale={width}:{height}:force_original_aspect_ratio=increase:force_divisible_by=2:flags=lanczos,"
                        f"crop={width}:{height},setsar=1")
            video = next((row for row in source[3] if row.get("codec_type") == "video"), {})
            if int(video.get("width") or width) < width or int(video.get("height") or height) < height:
                # Restore a little edge contrast after a memory fallback upscale.
                filters += ",unsharp=5:5:0.20:5:5:0"
        command = [*base, "-vf", filters, "-c:v", "libx264", "-preset", "veryfast", "-crf", "18"]
        if any(row.get("codec_type") == "audio" for row in source[3]):
            command.extend(["-af", f"apad,atrim=duration={duration:.9f}", "-c:a", "aac", "-b:a", "192k"])
        command.extend(["-t", f"{duration:.9f}", "-movflags", "+faststart", str(staged)])
        execute(command)
        if not matches(inspect(staged)):
            raise VideoTrackError("The video could not be aligned to the requested frame count.")
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def _disable_subtitle_track_by_default(path: Path) -> None:
    """Clear the MP4 track-enabled flag that the muxer sets for the first subtitle."""
    with path.open("r+b") as file, mmap.mmap(file.fileno(), 0) as data:
        def boxes(start: int, end: int):
            while start + 8 <= end:
                size, kind = struct.unpack_from(">I4s", data, start)
                header = 8
                if size == 1 and start + 16 <= end:
                    size = struct.unpack_from(">Q", data, start + 8)[0]
                    header = 16
                elif size == 0:
                    size = end - start
                if size < header or start + size > end:
                    raise VideoTrackError("Invalid MP4 box while setting subtitle defaults.")
                yield kind, start + header, start + size
                start += size

        for kind, start, end in boxes(0, len(data)):
            if kind != b"moov":
                continue
            for kind, start, end in boxes(start, end):
                if kind != b"trak":
                    continue
                header = None
                subtitle = False
                for kind, child, stop in boxes(start, end):
                    if kind == b"tkhd" and child + 4 <= stop:
                        header = child
                    elif kind == b"mdia":
                        for kind, payload, limit in boxes(child, stop):
                            if kind == b"hdlr" and payload + 12 <= limit:
                                subtitle = data[payload + 8:payload + 12] in (b"sbtl", b"subt", b"text")
                if subtitle and header is not None:
                    data[header + 3] = data[header + 3] & ~1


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
        log_exception("video_tracks", "probe_tracks:except:28")
        raise VideoTrackError(f"Unable to inspect MP4 tracks: {exc}") from exc
    return payload.get("streams", []) if isinstance(payload, dict) else []


def verify_export_streams(path: Path, subtitles_requested: bool) -> None:
    """Reject unexpected streams in the actual finished MP4."""
    tracks = probe_tracks(path)
    kinds = [row.get("codec_type") for row in tracks]
    if (kinds.count("video") != 1 or kinds.count("audio") > 1
            or kinds.count("subtitle") > int(subtitles_requested)
            or any(kind not in {"video", "audio", "subtitle"} for kind in kinds)):
        raise VideoTrackError("The finished MP4 has unexpected tracks. The video was not exported.")


def verify_video_export(path: Path, subtitles_requested: bool, check_cancel=lambda: None,
                        allowed_apparel_text: tuple[str, ...] | list[str] = (),
                        policy: dict | None = None) -> dict:
    """Collect advisory checks without rejecting a rendered video."""
    from tara.video_text_check import inspect_video_text
    try:
        verify_export_streams(path, subtitles_requested)
        streams = {"status": "clear"}
    except (VideoTrackError, OSError, ValueError) as exc:
        streams = {"status": "attention", "reason": str(exc)[:300]}
    result = inspect_video_text(path, check_cancel, allowed_apparel_text,
                                policy=policy)
    result["stream_check"] = streams
    return result


def _measured_loudnorm_filter(ffmpeg: str, path: Path) -> str:
    """Two-pass loudnorm filter for ``path`` audio (-14 LUFS/-1.5 dBTP)."""
    from tara.audio_mix import (loudnorm_filter, loudnorm_measure_filter,
                                parse_loudnorm_measurement)
    measured = None
    try:
        probe = subprocess.run(
            [ffmpeg, "-nostdin", "-v", "info", "-i", str(path),
             "-map", "0:a:0", "-vn", "-af", loudnorm_measure_filter(),
             "-f", "null", os.devnull],
            capture_output=True, text=True, timeout=300)
        measured = parse_loudnorm_measurement(probe.stderr)
    except (OSError, subprocess.SubprocessError):
        measured = None
    return loudnorm_filter(measured)


def finalize_fast_video(video_path: Path, audio_requested: bool = True) -> dict:
    """Keep requested streams, removing unwanted audio and subtitles without reencoding."""
    video_path = Path(video_path)
    tracks = probe_tracks(video_path)
    if not any(row.get("codec_type") == "video" for row in tracks):
        raise VideoTrackError("The rendered candidate has no video track.")
    has_audio = any(row.get("codec_type") == "audio" for row in tracks)
    if has_audio and audio_requested or any(
            row.get("codec_type") == "subtitle" or
            (not audio_requested and row.get("codec_type") == "audio")
            for row in tracks):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise VideoTrackError("FFmpeg is required to remove subtitle tracks.")
        staged = video_path.with_name(f".{video_path.stem}.{uuid.uuid4().hex}.fast.mp4")
        try:
            command = [ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(video_path), "-map", "0:v"]
            if audio_requested:
                command.extend(["-map", "0:a?"])
            if audio_requested and has_audio:
                # Fast mode still normalizes loudness: hot narration
                # (-0.9 dB peak) must not ship near clipping.
                command.extend(["-c:v", "copy", "-af",
                                _measured_loudnorm_filter(ffmpeg, video_path),
                                "-c:a", "aac", "-b:a", "192k"])
            else:
                command.extend(["-c", "copy"])
            command.extend(["-sn", "-movflags", "+faststart", str(staged)])
            subprocess.run(command,
                           capture_output=True, text=True, timeout=180, check=True)
            tracks = probe_tracks(staged)
            if not any(row.get("codec_type") == "video" for row in tracks):
                raise VideoTrackError("The final MP4 has no video track.")
            os.replace(staged, video_path)
        finally:
            staged.unlink(missing_ok=True)
    return {"tracks": tracks, "audio_source": "rendered" if any(
        row.get("codec_type") == "audio" for row in tracks) else "absent", "subtitle_source": "omitted"}


def ensure_selectable_tracks(video_path: Path, srt: str | None = None, audio_requested: bool | None = None) -> dict:
    """Atomically mux video and audio, adding a selectable subtitle track when requested."""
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
    include_audio = audio_requested is not False
    temp_root = Path(tempfile.mkdtemp(prefix="tara-mp4-tracks-", dir=str(video_path.parent)))
    staged = video_path.with_name(f".{video_path.stem}.{uuid.uuid4().hex}.tracks.mp4")
    try:
        from tara.subtitles import validate_srt
        try:
            subtitle = validate_srt(srt) if srt else ""
        except ValueError as exc:
            raise VideoTrackError(str(exc)) from exc
        include_subtitles = bool(subtitle)
        if include_subtitles:
            srt_path = temp_root / "captions.srt"
            srt_path.write_text(subtitle, encoding="utf-8")
        command = [ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(video_path)]
        if include_audio and not audio_available:
            command.extend(["-f", "lavfi", "-t", f"{duration:.6f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000"])
        if include_subtitles:
            command.extend(["-i", str(srt_path)])
        command.extend(["-map", "0:v:0"])
        if include_audio:
            command.extend(["-map", "0:a:0" if audio_available else "1:a:0"])
        if include_subtitles:
            subtitle_input = 2 if include_audio and not audio_available else 1
            command.extend(["-map", f"{subtitle_input}:s:0"])
        command.extend(["-c:v", "copy"])
        if include_audio:
            # Two-pass loudnorm to -14 LUFS with a -1.5 dB true-peak
            # ceiling (limiter-backed) so narration never ships hot.
            audio_filter = (_measured_loudnorm_filter(ffmpeg, video_path)
                            if audio_available else
                            "loudnorm=I=-14:TP=-1.5:LRA=11,alimiter=limit=0.841:level=false:latency=1")
            command.extend(["-af", audio_filter, "-c:a", "aac", "-b:a", "192k"])
        if include_subtitles:
            # MP4 uses timed text for selectable SRT cues; video pixels are copied.
            command.extend(["-c:s", "mov_text", "-metadata:s:s:0", "language=eng", "-disposition:s:0", "0"])
        command.extend(["-t", f"{duration:.6f}", "-movflags", "+faststart", str(staged)])
        subprocess.run(command, capture_output=True, text=True, timeout=180, check=True)
        if include_subtitles:
            _disable_subtitle_track_by_default(staged)
        final_tracks = probe_tracks(staged)
        kinds = {row.get("codec_type") for row in final_tracks}
        required = {"video"} | ({"audio"} if include_audio else set()) | ({"subtitle"} if include_subtitles else set())
        missing = required - kinds
        if missing:
            raise VideoTrackError("The final MP4 is missing required selectable track(s): " + ", ".join(sorted(missing)))
        os.replace(staged, video_path)
        # Remove the legacy sidecar produced by pre-embedded Tara releases.
        video_path.with_suffix(".vtt").unlink(missing_ok=True)
        return {"tracks": final_tracks, "audio_source": ("rendered" if audio_available else "silent_fallback") if include_audio else "omitted", "subtitle_source": "embedded" if include_subtitles else "omitted", "duration_seconds": duration}
    except VideoTrackError:
        log_exception("video_tracks", "ensure_selectable_tracks:except:85")
        raise
    except (OSError, ValueError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        log_exception("video_tracks", "ensure_selectable_tracks:except:87")
        raise VideoTrackError(f"Unable to create the single-file MP4 tracks: {exc}") from exc
    finally:
        staged.unlink(missing_ok=True)
        shutil.rmtree(temp_root, ignore_errors=True)


def score_video_audio(path: Path, requested: bool) -> tuple[int | None, dict]:
    """Score audio presence, audibility, clipping, and duration alignment."""
    if not requested:
        return None, {"status": "not_requested", "method": "No audio was requested."}
    import re
    ffprobe, ffmpeg = shutil.which("ffprobe"), shutil.which("ffmpeg")
    if not ffprobe or not ffmpeg:
        return None, {"status": "unavailable", "method": "FFprobe/FFmpeg audio analysis is unavailable."}
    try:
        probe = subprocess.run([ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], capture_output=True, text=True, timeout=30, check=True)
        metadata = json.loads(probe.stdout)
        video_duration = float(metadata.get("format", {}).get("duration") or 0)
        audio_stream = next((stream for stream in metadata.get("streams", []) if stream.get("codec_type") == "audio"), None)
        if audio_stream is None:
            return 0, {"status": "missing", "present": False,
                       "method": "Requested audio stream was not present in the exported video."}
        audio_duration = float(audio_stream.get("duration") or video_duration)
        analysis = subprocess.run([ffmpeg, "-nostdin", "-v", "info", "-i", str(path), "-map", "0:a:0", "-vn", "-af", "volumedetect", "-f", "null", os.devnull], capture_output=True, text=True, timeout=60)
        mean_match = re.search(r"mean_volume:\s*(-?\d+(?:\.\d+)?) dB", analysis.stderr)
        peak_match = re.search(r"max_volume:\s*(-?\d+(?:\.\d+)?) dB", analysis.stderr)
        mean = float(mean_match.group(1)) if mean_match else -60.0
        peak = float(peak_match.group(1)) if peak_match else -60.0
        delta = abs(video_duration - audio_duration)
        score = 100
        if mean < -45: score -= min(70, round((-45 - mean) * 2))
        if peak < -50: score -= 20
        if peak >= 0: score -= 15
        if delta > 0.25: score -= min(30, round(delta * 10))
        return max(0, min(100, score)), {"status": "reviewed", "present": True,
                "method": "Audio presence, loudness, peak clipping, and duration alignment; speech meaning is not transcribed.",
                "mean_volume_db": mean, "peak_volume_db": peak, "duration_delta_seconds": round(delta, 3)}
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        log_exception("video_tracks", "score_video_audio:except:122")
        return None, {"status": "unavailable", "method": f"Audio analysis failed: {str(exc)[:300]}"}
