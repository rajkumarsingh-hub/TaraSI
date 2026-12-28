"""Timing alignment helpers for audio-conditioned character video.

The LTX a2v path conditions mouth motion on the supplied audio, so sync
quality depends on the audio and the rendered frames sharing one exact
timeline:

* speech must not start at t=0 (the first frames are anchored to a static
  portrait with a closed mouth, so immediate speech looks late);
* segment boundaries must not cut mid-word (each segment re-conditions on
  its audio slice, and a slice starting mid-phoneme resets mouth state);
* each segment's audio slice must start at exactly the frame the segment
  starts on, including the carry-overlap frames that are trimmed later;
* the video must end shortly after the last audible word. Rounding the
  duration up to a whole second, or honouring a longer planned duration,
  leaves seconds of silence at the end; conditioned on a speaking prompt,
  the model fills that silence with continued mouth movement even though
  the audio slice there is silent.
"""
from __future__ import annotations

import array
import math
import sys
import wave
from collections.abc import MutableMapping, Sequence
from pathlib import Path
from typing import Any

# Silence before the first word / after the last word, in seconds.
LEAD_IN_SECONDS = 0.35
TAIL_SECONDS = 0.45
# How far a segment boundary may move to find a speech pause.
BOUNDARY_SNAP_SECONDS = 0.6
# A segment shorter than this gives the model too little context.
MIN_SEGMENT_SECONDS = 1.2
_ENERGY_WINDOW_SECONDS = 0.02


# Hard cap on silence after the last audible word in the finished video.
MAX_TAIL_SECONDS = 0.5
# Pre-roll kept before the first audible sample when trimming TTS silence,
# so a soft consonant onset is never clipped.
SPEECH_PRE_ROLL_SECONDS = 0.03
# Timeline audio is always rendered at this rate (see character_video).
TIMELINE_SAMPLE_RATE = 48000


def aligned_duration(planned_seconds: float, speech_seconds: float,
                     fps: int = 25) -> float:
    """Frame-quantized duration: lead-in + speech + tail, nothing more.

    ``planned_seconds`` is only a pre-synthesis estimate. Honouring a
    longer plan (or rounding up to a whole second) appended up to seconds
    of silent tail in which the mouth kept moving after the voice ended,
    so the finished duration is derived from the measured speech alone
    and rounded up to the next frame boundary (tail stays <= 0.5s).
    """
    del planned_seconds  # estimate only; measured speech decides length
    needed = LEAD_IN_SECONDS + max(0.0, speech_seconds) + TAIL_SECONDS
    frames = math.ceil(needed * fps - 1e-9)
    return frames / fps


# Longest character clip rendered as one LTX segment. Culinary scenes
# already render 4s at 576p on <=32 GB Macs (ltx_speed.culinary_scene_seconds),
# and each extra segment costs a full LTX process/model load, so a clip
# that fits this budget must not be split just because the RAM tier's
# per-segment target for longer clips is shorter.
SINGLE_SEGMENT_MAX_SECONDS = 4.0


def character_segment_count(duration_seconds: float, memory_bytes: int) -> int:
    """Number of LTX segments for a character clip of ``duration_seconds``.

    Clips up to SINGLE_SEGMENT_MAX_SECONDS render in one segment (one
    model load, no boundary mouth/gait reset). Longer clips split by the
    RAM-tier target that keeps the video decoder in budget.
    """
    if not math.isfinite(duration_seconds) or duration_seconds <= 0:
        raise ValueError("Character video duration must be positive.")
    if duration_seconds <= SINGLE_SEGMENT_MAX_SECONDS:
        return 1
    gib = 1024 ** 3
    target = 4.0 if memory_bytes >= 32 * gib else 3.0 if memory_bytes >= 24 * gib else 2.0
    return max(1, min(8, math.ceil(duration_seconds / target)))


def apply_measured_duration(project: MutableMapping[str, Any],
                            measured_seconds: float | None) -> float:
    """Make the measured character duration authoritative on ``project``.

    The stored project is re-fetched from SQLite/Rust storage after the
    render, and ``get()`` returns a fresh dict, so a measured duration
    written only to an earlier copy is lost and the export conform step
    pads the trimmed clip back to the planned duration (cloned last
    frame + silent audio). Every re-fetched project must pass through
    here before conform/soundscape/export use its target_duration.
    """
    if measured_seconds is None:
        return float(project["target_duration"])
    if not math.isfinite(measured_seconds) or measured_seconds <= 0:
        raise ValueError("Measured character duration must be positive.")
    project["target_duration"] = float(measured_seconds)
    return float(measured_seconds)


def character_export_frame_count(planned_seconds: float,
                                 measured_seconds: float | None,
                                 fps: int) -> int:
    """Exact export frame budget: measured speech wins over the plan.

    Regression guard for the 6.000s export of 3.1s of speech: conforming
    to the planned duration padded 2.5s of silence after the last word.
    """
    if fps <= 0:
        raise ValueError("Frame rate must be positive.")
    duration = apply_measured_duration(
        {"target_duration": planned_seconds}, measured_seconds)
    return max(1, round(duration * fps))


def speech_bounds(energies: Sequence[float],
                  window_seconds: float = _ENERGY_WINDOW_SECONDS) -> tuple[float, float] | None:
    """(start, end) seconds of audible speech, or None if none detected.

    TTS/reference-voice files often carry leading/trailing silence (and a
    quiet breath or reverb tail); using the raw file length as the speech
    end stretches the silent tail. The threshold is relative to the peak
    window so quiet voices still register, with an absolute floor so
    near-silence is not mistaken for speech.
    """
    if not energies or window_seconds <= 0:
        return None
    peak = max(energies)
    if peak <= 0:
        return None
    threshold = max(80.0, peak * 0.08)
    audible = [i for i, energy in enumerate(energies) if energy >= threshold]
    if not audible:
        return None
    return audible[0] * window_seconds, (audible[-1] + 1) * window_seconds


def speech_pad_filter(duration_seconds: float, trim_start_seconds: float = 0.0) -> str:
    """FFmpeg filter placing speech after the lead-in on the exact timeline.

    ``trim_start_seconds`` removes leading silence inside the synthesized
    file first, so the first word really lands at the lead-in instead of
    lead-in plus however much silence the synthesizer prepended. Speech
    past ``duration_seconds`` (trailing file silence) is cut, and the
    remainder is padded with silence to exactly the video duration.
    """
    delay_ms = round(LEAD_IN_SECONDS * 1000)
    trim = ""
    if trim_start_seconds > 0:
        trim = f"atrim=start={trim_start_seconds:.6f},asetpts=PTS-STARTPTS,"
    samples = round(duration_seconds * TIMELINE_SAMPLE_RATE)
    # asetpts after adelay is essential: without it the delay exists only
    # as timestamps, the WAV writer drops the gap, and speech lands at
    # t=0 while the duration still budgets the lead-in -- so the voice
    # ended a lead-in early and the silent tail grew by that much.
    return (f"{trim}adelay={delay_ms},asetpts=PTS-STARTPTS,"
            f"apad=whole_len={samples},atrim=end_sample={samples},"
            "asetpts=PTS-STARTPTS")


def segment_audio_filter(start_frame: int, overlap_frames: int, frames: int,
                         fps: int, context_seconds: float = 0.5,
                         sample_rate: int = TIMELINE_SAMPLE_RATE) -> str:
    """Sample-accurate audio slice for one segment.

    The slice starts ``overlap_frames`` before the segment so the trimmed
    carry frames and the kept frames share the muxed audio timeline. Extra
    context at the end feeds the audio VAE, which loses tokens at the end
    of its input window; LTX slices tokens to the requested frames. Past
    the end of the timeline (the final segment's tail) the slice is padded
    with true silence, so the tail is conditioned on silence, never on a
    repeated or wrapped speech slice. Cutting by sample keeps the slice
    aligned at frame rates whose frame interval is not a whole number of
    milliseconds (e.g. 24fps).
    """
    start_sample = round(max(0, start_frame - overlap_frames) / fps * sample_rate)
    length_samples = round((frames / fps + context_seconds) * sample_rate)
    end_sample = start_sample + length_samples
    return (f"atrim=start_sample={start_sample}:end_sample={end_sample},"
            f"asetpts=PTS-STARTPTS,apad=whole_len={length_samples}")


def segment_speech_direction(start_seconds: float, end_seconds: float,
                             speech_start: float, speech_end: float) -> str:
    """Mouth direction for one segment, based on where speech falls in it.

    Every segment used to share one "speaks in sync" prompt, so the final
    segment was directed to keep speaking through its silent tail. The
    direction now matches the segment's actual audio: silent lead-in,
    speaking, speech ending partway through, or fully silent tail.
    """
    visible = ("Keep the face large, front-facing and unobstructed so the "
               "mouth is clearly visible. ")
    if end_seconds <= speech_start or start_seconds >= speech_end:
        return (visible + "The character is silent in this part: mouth "
                "closed, lips and jaw completely still, no talking, no "
                "lip movement at all, while the walking continues.")
    parts = [visible]
    if start_seconds < speech_start:
        parts.append("The character is silent at first with the mouth "
                     "closed and still, and begins moving the lips only "
                     "when the voice in the audio starts. ")
    parts.append("The character speaks in sync with the provided audio: "
                 "lips and jaw move precisely with each syllable of the "
                 "voice and the mouth closes during pauses in the speech. ")
    if end_seconds > speech_end:
        parts.append("The voice finishes partway through this part: after "
                     "the final word the mouth closes and stays closed, "
                     "lips and jaw completely still with no further "
                     "talking or lip movement during the silence that "
                     "follows, while the walking continues.")
    return "".join(parts).strip()


def window_energies(wav_path: str | Path,
                    window_seconds: float = _ENERGY_WINDOW_SECONDS) -> tuple[list[float], float]:
    """RMS energy per short window of a 16-bit PCM wav; [] if unreadable."""
    try:
        with wave.open(str(wav_path), "rb") as audio:
            rate, channels, width = (audio.getframerate(), audio.getnchannels(),
                                     audio.getsampwidth())
            raw = audio.readframes(audio.getnframes())
    except (OSError, wave.Error):
        return [], window_seconds
    if width != 2 or rate <= 0:
        return [], window_seconds
    pcm = array.array("h")
    pcm.frombytes(raw[: len(raw) - (len(raw) % 2)])
    if sys.byteorder != "little":
        pcm.byteswap()
    step = max(1, round(rate * window_seconds * max(1, channels)))
    energies = []
    for index in range(0, len(pcm), step):
        chunk = pcm[index:index + step]
        energies.append(math.sqrt(sum(x * x for x in chunk) / len(chunk)) if chunk else 0.0)
    return energies, step / (rate * max(1, channels))


def snap_boundaries_to_pauses(boundaries, fps: int, energies,
                              window_seconds: float = _ENERGY_WINDOW_SECONDS):
    """Move interior segment boundaries to the quietest nearby moment.

    ``boundaries`` is a list of (start_frame, end_frame) covering the whole
    timeline. Boundaries move at most BOUNDARY_SNAP_SECONDS, segments stay
    at least MIN_SEGMENT_SECONDS long, and the outer edges never move.
    With no energy data the boundaries are returned unchanged.
    """
    boundaries = [(int(start), int(end)) for start, end in boundaries]
    if len(boundaries) < 2 or not energies or fps <= 0:
        return boundaries
    total = boundaries[-1][1]
    min_frames = max(1, round(MIN_SEGMENT_SECONDS * fps))
    snap_frames = round(BOUNDARY_SNAP_SECONDS * fps)
    cuts = [end for _, end in boundaries[:-1]]
    snapped = []
    previous = 0
    for position, cut in enumerate(cuts):
        remaining = len(cuts) - position
        low = max(previous + min_frames, cut - snap_frames)
        high = min(total - remaining * min_frames, cut + snap_frames)
        best = cut
        if low <= high:
            def quietness(frame):
                index = min(len(energies) - 1,
                            max(0, int(frame / fps / window_seconds)))
                # Average a small neighbourhood so a single silent sample
                # inside a word does not win over a real pause.
                neighbourhood = energies[max(0, index - 2):index + 3]
                return sum(neighbourhood) / len(neighbourhood)
            best = min(range(low, high + 1), key=lambda frame: (quietness(frame), abs(frame - cut)))
        snapped.append(best)
        previous = best
    edges = [0, *snapped, total]
    return [(edges[i], edges[i + 1]) for i in range(len(edges) - 1)]
