"""Parse explicit timed scenes and lyric lines from user-authored video prompts."""
from __future__ import annotations

import re


_SCENE_HEADER = re.compile(r"(?im)^\s*SCENE\s+(\d+)\s*(?:[—–-]\s*([^\n]+))?\s*$")
_GLOBAL_TIME = re.compile(r"(?im)^\s*GLOBAL\s+TIME\s*:\s*(\d+(?:\.\d+)?)\s*[–—-]\s*(\d+(?:\.\d+)?)\s*(?:seconds?|sec)?\s*$")
_LYRICS = re.compile(r"(?ims)^\s*LYRICS?\s*:\s*(.*?)(?=^\s*(?:VISUAL\s+ACTION|CAMERA|ENDING\s+STATE|VOICE\s+AND\s+MUSIC|CONTINUITY\s+REQUIREMENTS|NEGATIVE\s+PROMPT|PARALLEL\s+GENERATION)\s*:|\Z)")
_LYRIC_LINE = re.compile(
    r"(?ms)^\s*(\d+(?:\.\d+)?)\s*[–—-]\s*(\d+(?:\.\d+)?)\s*:\s*\n?\s*[\"“]([^\"”\n]+)[\"”]"
)


def parse_prompt_scenes(prompt: str, duration: float, fps: int, default_speaker: str = "Character"):
    """Return scenes with global frame bounds and lyrics with absolute cue times.

    Prompts without explicit SCENE/GLOBAL TIME blocks return empty collections so
    existing free-form prompt handling remains in effect.
    """
    text = str(prompt or "")
    matches = list(_SCENE_HEADER.finditer(text))
    if not matches:
        return [], []
    prefix = text[:matches[0].start()].strip()
    total = max(1, round(float(duration) * int(fps)))
    scenes, cues = [], []
    cursor = 0
    for index, header in enumerate(matches):
        block_end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        body = text[header.end():block_end].strip()
        bounds = _GLOBAL_TIME.search(body)
        if bounds:
            start_s, end_s = float(bounds.group(1)), float(bounds.group(2))
            start, end = round(start_s * fps), round(end_s * fps)
        else:
            start, end = round(total * index / len(matches)), round(total * (index + 1) / len(matches))
            start_s, end_s = start / fps, end / fps
        if not (0 <= start < end <= total) or (scenes and start != scenes[-1]["end"]):
            return [], []
        title = (header.group(2) or f"Scene {header.group(1)}").strip()
        shot = {"scene_id": f"scene-{header.group(1)}", "scene_title": title,
                "action": (prefix + "\n\n" if prefix else "") + body,
                "location": "", "environment": ""}
        scenes.append({"start": start, "end": end, "shot": shot, "part": 0, "parts": 1})
        lyrics = _LYRICS.search(body)
        if lyrics:
            for line in _LYRIC_LINE.finditer(lyrics.group(1)):
                local_start, local_end = float(line.group(1)), float(line.group(2))
                if 0 <= local_start < local_end <= end_s - start_s + 0.05:
                    cues.append({"time_seconds": start_s + local_start,
                                 "speaker": default_speaker, "text": line.group(3).strip()})
        cursor = end
    if scenes[0]["start"] != 0 or scenes[-1]["end"] != total:
        return [], []
    return scenes, cues
