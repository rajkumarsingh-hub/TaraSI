"""Canonical SRT captions and migration of legacy WebVTT tracks."""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

_TIME = r"(\d{2,}):(\d{2}):(\d{2})[,.](\d{3})"
_TIMING = re.compile(rf"^({_TIME})\s*-->\s*({_TIME})(?:\s+.*)?$")


def _milliseconds(value: str) -> int:
    h, m, s, ms = re.split(r"[:,.]", value)
    if int(m) >= 60 or int(s) >= 60:
        raise ValueError("Subtitle minutes and seconds must be below 60.")
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms)


def validate_srt(content: str) -> str:
    """Normalize SRT or a previously saved WebVTT track to numbered SRT cues."""
    if not isinstance(content, str) or len(content) > 20_000:
        raise ValueError("Subtitles must be text up to 20,000 characters.")
    content = content.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").strip()
    if content.startswith("WEBVTT"):
        content = content.partition("\n")[2].strip()
    if not content:
        return ""
    cues = []
    for block in re.split(r"\n\s*\n", content):
        lines = block.splitlines()
        timing = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if timing is None or timing > 1 or (timing == 1 and not lines[0].strip().isdigit()):
            raise ValueError("Use numbered SRT cues with timestamp ranges.")
        match = _TIMING.fullmatch(lines[timing].strip())
        if not match:
            raise ValueError("Use SRT timing like 00:00:01,000 --> 00:00:03,000.")
        start, end = match.group(1), match.group(6)
        if _milliseconds(end) <= _milliseconds(start):
            raise ValueError("Each subtitle cue must end after its start time.")
        text = "\n".join(lines[timing + 1:]).strip()
        if not text:
            raise ValueError("Each subtitle cue needs text.")
        cues.append(f"{len(cues) + 1}\n{start.replace('.', ',')} --> {end.replace('.', ',')}\n{text}")
    return "\n\n".join(cues) + "\n"


def write_srt_sidecar(video: Path, content: str) -> str:
    """Write the SRT atomically beside its video. Empty tracks have no sidecar."""
    track = validate_srt(content)
    if not track:
        Path(video).with_suffix(".srt").unlink(missing_ok=True)
        return ""
    target = Path(video).with_suffix(".srt")
    fd, name = tempfile.mkstemp(prefix=".tara-subtitles-", suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as output:
            output.write(track)
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)
    return str(target)
