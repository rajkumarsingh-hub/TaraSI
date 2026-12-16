"""Translate LTX phase markers into bounded, content-free timing samples."""

import re

_DONE = re.compile(r"^\[([^\]\r\n]{1,160})\] done in ([0-9]+(?:\.[0-9]+)?)s$")


def render_phase_sample(line: str):
    match = _DONE.match(line.strip())
    if not match:
        return None
    label, seconds = match.groups()
    if label.startswith(("Loading text encoder", "Loading transformer", "Loading decoders")):
        phase = "model_load"
    elif label == "Encoding prompt" or label == "Encoding NAG negative prompt":
        phase = "prompt_encoding"
    else:
        return None
    seconds = float(seconds)
    return (phase, seconds) if 0 <= seconds <= 86400 else None
