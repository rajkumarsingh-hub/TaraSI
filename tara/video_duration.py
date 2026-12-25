"""Choose a starting duration from the brief before story planning."""
import math
import re

from tara.video_format import brief_video_format


def rhyme_lines(text):
    if not re.search(r"\b(?:nursery rhyme|rhyme|rhymes)\b", text, re.I) or re.search(r"\b(?:song|singing|chorus)\b", text, re.I):
        return []
    blocks = re.findall(r'[“"]([^“”"]+)[”"]', text, re.S)
    return max(([line.strip(' ,.!?') for line in block.splitlines() if line.strip(' ,.!?')]
                for block in blocks), key=len, default=[]) if blocks else []


def automatic_bounds(text, estimate):
    """Keep detailed descriptions from turning into unnecessarily long videos."""
    if "target_duration" in brief_video_format(text):
        return estimate, estimate
    if len(rhyme_lines(text)) >= 2:
        return max(1, math.ceil(estimate * .85)), math.ceil(estimate * 1.15)
    return None  # The planner uses actual story beats, not the length of the description.


def planned_duration_limit(plan):
    shots = plan.get("shots") or []
    cues = list(plan.get("dialogues") or []) + list(plan.get("narration") or [])
    for shot in shots:
        cues.extend(shot.get("dialogue") or [])
    words = sum(len(str(c.get("text") or "").split()) for c in cues if isinstance(c, dict))
    # Speech can overlap visual action. Allow time for a distinct action in each shot.
    return max(8, len(shots) * 6 + 2, math.ceil(words / 2 + len(cues) * .4 + 2))


def estimate_duration(text, aspect="16:9"):
    text = str(text or "")
    limit = 60 if aspect == "9:16" else 600
    explicit = brief_video_format(text).get("target_duration")
    if explicit is not None:
        if not 1 <= explicit <= limit:
            raise ValueError(f"The requested duration must be between 1 and {limit} seconds.")
        return math.ceil(explicit)
    lines = rhyme_lines(text)
    if len(lines) >= 2:
        words = sum(len(line.split()) for line in lines)
        return min(limit, math.ceil(max(len(lines) * 3, words / 2) + 4))
    ends = re.findall(r"(?im)^\s*\d+(?:\.\d+)?\s*[-–—]\s*(\d+(?:\.\d+)?)s\b", text)
    if ends:
        return min(limit, max(1, math.ceil(max(map(float, ends)))))
    output = re.search(r"(?im)^\s*OUTPUT:\s*(\d+(?:\.\d+)?)s\b", text)
    if output:
        return min(limit, max(1, math.ceil(float(output.group(1)))))
    quotes = re.findall(r'["“]([^"”\n]+)["”]', text)
    speech = sum(len(re.findall(r"\S+", line)) for line in quotes) / 2.3 + len(quotes) * .35
    scenes = len(re.findall(r"(?im)^\s*(?:scene|shot)\s+\d+\b", text))
    # Descriptive detail controls the shots; it does not add screen time.
    visual = max(10, scenes * 4)
    return min(limit, max(1, math.ceil(max(visual, speech + 2))))
