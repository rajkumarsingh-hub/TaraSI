"""Read output format requests from a brief without confusing recipe timings with video length."""

import re


def brief_video_format(text: str) -> dict:
    result = {}
    ratio = re.search(r"\b(9\s*:\s*16|16\s*:\s*9)\b", text, re.I)
    if ratio:
        result["aspect_ratio"] = re.sub(r"\s+", "", ratio.group(1))
    elif re.search(r"\b(?:portrait|vertical)\s+(?:video|format|reel)\b", text, re.I):
        result["aspect_ratio"] = "9:16"
    elif re.search(r"\b(?:landscape|horizontal)\s+(?:video|format)\b", text, re.I):
        result["aspect_ratio"] = "16:9"
    number = r"(\d+(?:\.\d+)?)"
    unit = r"(seconds?|secs?|s|minutes?|mins?|m)\b"
    patterns = [
        rf"\b(?:video\s+)?(?:duration|length)\s*(?:[:=]|of|is|should\s+be)?\s*{number}\s*(?:[- ]?{unit})?",
        rf"\b{number}\s*[- ]?{unit}\s*(?:long\s+)?(?:video|clip|reel|duration)\b",
        rf"\b(?:video|clip|reel)\s+(?:of|lasting|for)\s+{number}\s*[- ]?{unit}",
    ]
    if "aspect_ratio" in result:
        patterns.append(rf"(?:\band\s+|[,;]\s*){number}\s*[- ]?{unit}(?=\s*(?:$|[.,;\n]))")
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            amount = float(match.group(1))
            suffix = match.group(2) if match.lastindex and match.lastindex >= 2 else None
            result["target_duration"] = amount * (60 if suffix and suffix.lower().startswith("m") else 1)
            break
    return result


def validate_video_format(aspect: str, duration: float) -> None:
    limit = 60 if aspect == "9:16" else 600
    if aspect not in {"9:16", "16:9"} or not 1 <= duration <= limit:
        raise ValueError(f"For {aspect}, choose a duration between 1 and {limit} seconds.")
