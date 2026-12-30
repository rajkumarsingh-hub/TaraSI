"""Deterministic stick-figure animation: no LTX, no gallery character.

Tara draws rigged stick figures with Pillow vector shapes and encodes
with FFmpeg. Driven only by the brief/story plan and screen settings
(cast mode single/multiple, labels on/off, zoom). Narration timing is
measured outside (TTS) and passed in as per-scene durations/audio;
scene length derives from narration, lines never overlap.
"""
from __future__ import annotations

import math
import re
import subprocess
from dataclasses import dataclass, field

STICK_STYLE = "stick_figure"
CAST_MODES = {"single", "multiple"}
ACTIONS = {"stand", "walk", "run", "sit", "point", "wave", "carry",
           "hold", "jump", "think", "talk", "sleep"}
EXPRESSIONS = {"happy", "sad", "surprised", "neutral", "angry"}
PALETTE = [(30, 30, 30), (200, 40, 40), (30, 90, 200), (20, 150, 70),
           (230, 130, 20), (140, 60, 180), (0, 150, 160), (200, 60, 140)]
ACCESSORIES = ["cap", "bow", "scarf", "glasses", "hat", "band", "flower", "tie"]
LEAD_SECONDS = 0.3
BREATH_SECONDS = 0.6
MIN_SCENE_SECONDS = 2.5

STICK_STAGES = [
    ("planning", "Plan Story"), ("narration_script", "Narration Script"),
    ("voice", "Prepare Voice"), ("timing", "Measure Narration"),
    ("animations", "Render Stick Animation"), ("assembly", "Join Scenes"),
    ("sound", "Mix Audio"), ("quality", "Verify Video/Audio"),
    ("export", "Save to Library"), ("complete", "Video Ready"),
]


def is_stick_figure(manifest_or_style) -> bool:
    style = (manifest_or_style.get("visual_style")
             if isinstance(manifest_or_style, dict) else manifest_or_style)
    return style == STICK_STYLE


def cast_mode(value) -> str:
    return value if value in CAST_MODES else "single"


@dataclass
class Figure:
    name: str
    color: tuple = PALETTE[0]
    accessory: str = ""
    scale: float = 1.0


@dataclass
class Scene:
    narration: str = ""
    action: str = "stand"
    expression: str = "neutral"
    place: str = "village"
    prop: str = ""
    weather: str = ""
    figures: list = field(default_factory=list)  # indices into cast
    duration: float = 0.0  # measured narration seconds


def build_cast(mode, names=None, count=None):
    """Cast from settings/brief names. Single forces exactly one figure."""
    mode = cast_mode(mode)
    names = [str(n).strip() for n in (names or []) if str(n).strip()]
    if mode == "single":
        names = names[:1] or ["Hero"]
    else:
        wanted = count or max(2, len(names))
        names = (names + [f"Friend {i}" for i in range(1, wanted + 1)])[:wanted]
    return [Figure(name=n, color=PALETTE[i % len(PALETTE)],
                   accessory=ACCESSORIES[i % len(ACCESSORIES)] if i else "",
                   scale=1.0 if i == 0 else 0.92)
            for i, n in enumerate(names)]


_ACTION_WORDS = [
    ("run", r"\b(run|runs|running|race|chase)\b"), ("walk", r"\b(walk|walks|walking|goes|went|travel)\b"),
    ("sit", r"\b(sit|sits|sitting|sat|rest)\b"), ("point", r"\b(point|points|shows|look)\b"),
    ("wave", r"\b(wave|waves|hello|goodbye|greet)\b"), ("carry", r"\b(carry|carries|carrying|bring|brings)\b"),
    ("hold", r"\b(hold|holds|holding|umbrella)\b"), ("jump", r"\b(jump|jumps|hop|leap)\b"),
    ("think", r"\b(think|thinks|wonder|idea|plan)\b"), ("talk", r"\b(say|says|talk|talks|ask|asks|tell|tells)\b"),
    ("sleep", r"\b(sleep|sleeps|sleeping|night|dream)\b"),
]
_PLACE_WORDS = [
    ("temple", r"\b(temple|mosque|church|gurudwara|prayer)\b"),
    ("market", r"\b(market|shop|bazaar|store)\b"), ("school", r"\b(school|class|teacher)\b"),
    ("city", r"\b(city|street|traffic|building)\b"), ("river", r"\b(river|lake|pond|bridge)\b"),
    ("farm", r"\b(farm|field|crop|farmer)\b"), ("house", r"\b(house|home|room|kitchen|door)\b"),
    ("village", r"\b(village|tree|garden|park)\b"),
]
_PROP_WORDS = ["umbrella", "ball", "book", "bag", "basket", "lantern", "box", "kite", "pot", "stick"]


def plan_scenes(brief, mode="single", names=None, count=None):
    """Generic scene plan: one scene per sentence/beat of the brief."""
    cast = build_cast(mode, names, count)
    beats = [b.strip() for b in re.split(r"(?<=[.!?])\s+|\n+", str(brief or "")) if b.strip()]
    if not beats:
        raise ValueError("A stick-figure story needs a brief with at least one scene.")
    scenes = []
    for i, beat in enumerate(beats[:12]):
        low = beat.lower()
        action = next((a for a, pat in _ACTION_WORDS if re.search(pat, low)), "stand")
        place = next((p for p, pat in _PLACE_WORDS if re.search(pat, low)), "village")
        prop = next((p for p in _PROP_WORDS if p in low), "")
        if prop == "umbrella" and action == "stand":
            action = "hold"
        expr = ("happy" if re.search(r"\b(happy|smile|joy|laugh|sun)\b", low)
                else "sad" if re.search(r"\b(sad|cry|lost|rain|dark)\b", low)
                else "surprised" if re.search(r"\b(suddenly|wow|surprise|magic)\b", low)
                else "neutral")
        weather = "rain" if "rain" in low else "sun" if re.search(r"\b(sun|sunny|morning)\b", low) else ""
        figures = [0] if cast_mode(mode) == "single" else list(range(len(cast)))
        scenes.append(Scene(narration=beat, action=action, expression=expr,
                            place=place, prop=prop, weather=weather, figures=figures))
    return cast, scenes


def scene_seconds(scene):
    return max(MIN_SCENE_SECONDS, LEAD_SECONDS + float(scene.duration or 0) + BREATH_SECONDS)


# --- skeleton -----------------------------------------------------------
def skeleton(action, t, x, ground, size):
    """Joint positions for one figure. t in seconds (animation phase)."""
    if action not in ACTIONS:
        action = "stand"
    bob = jump = lean = 0.0
    swing = math.sin(t * 6.0)
    if action in ("walk", "carry", "hold"):
        bob = abs(math.sin(t * 6.0)) * size * 0.02
    elif action == "run":
        bob = abs(math.sin(t * 10.0)) * size * 0.04
        lean = size * 0.08
        swing = math.sin(t * 10.0)
    elif action == "jump":
        jump = abs(math.sin(t * 3.0)) * size * 0.22
    hip_y = ground - size * (0.42 if action == "sit" else 0.52) - bob - jump
    shoulder_y = hip_y - size * 0.30
    head_r = size * 0.13
    head = (x + lean, shoulder_y - head_r - size * 0.02)
    hip = (x, hip_y)
    shoulder = (x + lean * 0.7, shoulder_y)
    leg = size * 0.52
    if action == "sit":
        knees = [(x - size * 0.16, hip_y + size * 0.02), (x + size * 0.16, hip_y + size * 0.02)]
        feet = [(x - size * 0.16, ground), (x + size * 0.16, ground)]
    elif action in ("walk", "run", "carry", "hold"):
        amp = size * (0.20 if action == "run" else 0.14)
        feet = [(x + swing * amp, ground - max(0.0, swing) * size * 0.06 - jump),
                (x - swing * amp, ground - max(0.0, -swing) * size * 0.06 - jump)]
        knees = [((hip[0] + f[0]) / 2 + size * 0.03, (hip[1] + f[1]) / 2) for f in feet]
    elif action == "jump":
        feet = [(x - size * 0.14, ground - jump), (x + size * 0.14, ground - jump)]
        knees = [((hip[0] + f[0]) / 2, (hip[1] + f[1]) / 2) for f in feet]
    else:
        feet = [(x - size * 0.12, ground), (x + size * 0.12, ground)]
        knees = [((hip[0] + f[0]) / 2, (hip[1] + f[1]) / 2) for f in feet]
    arm = size * 0.34
    wave = math.sin(t * 8.0) * size * 0.06
    talk = math.sin(t * 7.0) * size * 0.04
    hands = {
        "stand": [(x - arm * 0.55, shoulder_y + arm * 0.85), (x + arm * 0.55, shoulder_y + arm * 0.85)],
        "walk": [(x - swing * size * 0.12, shoulder_y + arm * 0.85), (x + swing * size * 0.12, shoulder_y + arm * 0.85)],
        "run": [(x - swing * size * 0.16, shoulder_y + arm * 0.6), (x + swing * size * 0.16, shoulder_y + arm * 0.6)],
        "sit": [(x - size * 0.18, hip_y), (x + size * 0.18, hip_y)],
        "point": [(x - arm * 0.5, shoulder_y + arm * 0.85), (x + arm, shoulder_y - size * 0.05)],
        "wave": [(x - arm * 0.5, shoulder_y + arm * 0.85), (x + arm * 0.7 + wave, shoulder_y - arm * 0.9)],
        "carry": [(x - size * 0.10, shoulder_y + arm * 0.75), (x + size * 0.10, shoulder_y + arm * 0.75)],
        "hold": [(x - arm * 0.5, shoulder_y + arm * 0.85), (x + size * 0.14, shoulder_y + arm * 0.45)],
        "jump": [(x - arm * 0.8, shoulder_y - arm * 0.6), (x + arm * 0.8, shoulder_y - arm * 0.6)],
        "think": [(x - arm * 0.5, shoulder_y + arm * 0.85), (head[0] + head_r * 0.8, head[1] + head_r * 0.6)],
        "talk": [(x - arm * 0.6, shoulder_y + arm * 0.7 + talk), (x + arm * 0.6, shoulder_y + arm * 0.7 - talk)],
        "sleep": [(x - arm * 0.5, shoulder_y + arm * 0.85), (x + arm * 0.5, shoulder_y + arm * 0.85)],
    }[action]
    elbows = [((shoulder[0] + h[0]) / 2, (shoulder[1] + h[1]) / 2 + size * 0.02) for h in hands]
    return {"head": head, "head_r": head_r, "shoulder": shoulder, "hip": hip,
            "knees": knees, "feet": feet, "elbows": elbows, "hands": hands}


# --- drawing ------------------------------------------------------------
def _background(draw, w, h, place, weather, t):
    sky = (210, 235, 250) if weather != "rain" else (180, 195, 210)
    draw.rectangle([0, 0, w, h], fill=sky)
    ground = h * 0.82
    draw.rectangle([0, ground, w, h], fill=(170, 215, 150))
    if weather == "sun":
        draw.ellipse([w * 0.80, h * 0.05, w * 0.94, h * 0.05 + w * 0.14], fill=(255, 210, 60))
    if weather == "rain":  # outdoors only, above ground line
        for i in range(40):
            rx = (i * 97 + int(t * 300)) % w
            ry = (i * 61 + int(t * 500)) % int(ground)
            draw.line([rx, ry, rx - 6, ry + 18], fill=(90, 140, 220), width=3)
    def house(x, y, s, wall=(250, 240, 210), roof=(200, 90, 60)):
        draw.rectangle([x, y - s, x + s * 1.4, y], fill=wall, outline=(90, 70, 50), width=4)
        draw.polygon([(x - s * 0.1, y - s), (x + s * 0.7, y - s * 1.7), (x + s * 1.5, y - s)], fill=roof)
        draw.rectangle([x + s * 0.55, y - s * 0.55, x + s * 0.85, y], fill=(120, 80, 50))
        draw.rectangle([x + s * 0.12, y - s * 0.8, x + s * 0.4, y - s * 0.5], fill=(170, 220, 250))
    def tree(x, y, s):
        draw.rectangle([x - s * 0.06, y - s * 0.7, x + s * 0.06, y], fill=(120, 85, 50))
        draw.ellipse([x - s * 0.45, y - s * 1.6, x + s * 0.45, y - s * 0.6], fill=(70, 170, 80))
    if place in ("village", "house", "farm"):
        house(w * 0.06, ground, w * 0.16)
        house(w * 0.68, ground, w * 0.16)
        tree(w * 0.52, ground, w * 0.16)
    elif place == "city":
        for i, bh in enumerate((0.45, 0.62, 0.38, 0.55)):
            x = w * (0.04 + i * 0.24)
            draw.rectangle([x, ground - h * bh, x + w * 0.18, ground], fill=(200, 205, 220), outline=(110, 115, 140), width=3)
            for r in range(3):
                for c in range(2):
                    draw.rectangle([x + w * (0.03 + c * 0.08), ground - h * bh + h * (0.05 + r * 0.12),
                                    x + w * (0.08 + c * 0.08), ground - h * bh + h * (0.12 + r * 0.12)], fill=(250, 230, 150))
    elif place == "temple":
        draw.rectangle([w * 0.30, ground - h * 0.30, w * 0.70, ground], fill=(250, 245, 230), outline=(160, 130, 80), width=4)
        draw.polygon([(w * 0.38, ground - h * 0.30), (w * 0.50, ground - h * 0.58), (w * 0.62, ground - h * 0.30)], fill=(230, 180, 90))
        draw.rectangle([w * 0.46, ground - h * 0.18, w * 0.54, ground], fill=(120, 80, 50))
        tree(w * 0.14, ground, w * 0.15); tree(w * 0.86, ground, w * 0.15)
    elif place in ("market", "school"):
        house(w * 0.10, ground, w * 0.22, wall=(255, 235, 200))
        draw.polygon([(w * 0.08, ground - h * 0.22), (w * 0.52, ground - h * 0.22),
                      (w * 0.46, ground - h * 0.30), (w * 0.14, ground - h * 0.30)], fill=(220, 80, 80))
        tree(w * 0.82, ground, w * 0.16)
    elif place == "river":
        draw.rectangle([0, ground - h * 0.06, w, h], fill=(110, 190, 240))
        draw.rectangle([0, ground - h * 0.10, w, ground - h * 0.05], fill=(170, 130, 90))
        tree(w * 0.12, ground - h * 0.10, w * 0.14)
    else:
        tree(w * 0.15, ground, w * 0.16); tree(w * 0.85, ground, w * 0.16)
    return ground


def _prop(draw, prop, hand, size, t):
    x, y = hand
    if prop == "umbrella":
        top = y - size * 0.62
        draw.line([x, y, x, top], fill=(60, 60, 60), width=6)
        draw.pieslice([x - size * 0.42, top - size * 0.20, x + size * 0.42, top + size * 0.22],
                      180, 360, fill=(220, 50, 50))
    elif prop == "ball":
        r = size * 0.11
        draw.ellipse([x - r, y - r, x + r, y + r], fill=(230, 60, 60), outline=(120, 30, 30), width=3)
    elif prop in ("book", "box", "bag", "basket", "pot"):
        s = size * 0.16
        draw.rectangle([x - s, y - s * 0.4, x + s, y + s], fill=(240, 190, 90), outline=(140, 100, 40), width=4)
    elif prop == "lantern":
        draw.rectangle([x - size * 0.07, y, x + size * 0.07, y + size * 0.18], fill=(255, 220, 120), outline=(140, 100, 40), width=3)
    elif prop == "kite":
        kx, ky = x + size * 0.35, y - size * 0.55 + math.sin(t * 2) * 8
        draw.polygon([(kx, ky - 40), (kx + 32, ky), (kx, ky + 48), (kx - 32, ky)], fill=(240, 120, 40))
        draw.line([x, y, kx, ky], fill=(80, 80, 80), width=2)
    elif prop == "stick":
        draw.line([x, y, x + size * 0.1, y + size * 0.4], fill=(120, 85, 50), width=6)


def _figure(draw, fig, action, expression, t, x, ground, size, label=False):
    j = skeleton(action, t, x, ground, size)
    col, lw = fig.color, max(5, int(size * 0.035))
    for knee, foot in zip(j["knees"], j["feet"]):
        draw.line([j["hip"], knee, foot], fill=col, width=lw, joint="curve")
    draw.line([j["hip"], j["shoulder"]], fill=col, width=lw)
    for elbow, hand in zip(j["elbows"], j["hands"]):
        draw.line([j["shoulder"], elbow, hand], fill=col, width=lw, joint="curve")
    hx, hy, r = j["head"][0], j["head"][1], j["head_r"]
    draw.ellipse([hx - r, hy - r, hx + r, hy + r], fill=(255, 248, 235), outline=col, width=lw)
    for ex in (-0.38, 0.38):
        draw.ellipse([hx + ex * r - 4, hy - r * 0.25 - 4, hx + ex * r + 4, hy - r * 0.25 + 4], fill=col)
    if expression == "happy":
        draw.arc([hx - r * 0.45, hy - r * 0.1, hx + r * 0.45, hy + r * 0.65], 15, 165, fill=col, width=4)
    elif expression == "sad":
        draw.arc([hx - r * 0.45, hy + r * 0.25, hx + r * 0.45, hy + r * 0.95], 195, 345, fill=col, width=4)
    elif expression == "surprised":
        draw.ellipse([hx - r * 0.18, hy + r * 0.25, hx + r * 0.18, hy + r * 0.62], outline=col, width=4)
    elif expression == "angry":
        draw.line([hx - r * 0.6, hy - r * 0.55, hx - r * 0.15, hy - r * 0.35], fill=col, width=4)
        draw.line([hx + r * 0.6, hy - r * 0.55, hx + r * 0.15, hy - r * 0.35], fill=col, width=4)
        draw.line([hx - r * 0.3, hy + r * 0.45, hx + r * 0.3, hy + r * 0.45], fill=col, width=4)
    else:
        draw.line([hx - r * 0.3, hy + r * 0.4, hx + r * 0.3, hy + r * 0.4], fill=col, width=4)
    acc = fig.accessory
    if acc in ("cap", "hat"):
        draw.pieslice([hx - r, hy - r * 1.15, hx + r, hy + r * 0.2], 180, 360, fill=col)
        draw.line([hx, hy - r * 0.55, hx + r * 1.35, hy - r * 0.55], fill=col, width=6)
    elif acc == "bow":
        draw.polygon([(hx + r * 0.4, hy - r), (hx + r * 1.1, hy - r * 1.35), (hx + r * 1.1, hy - r * 0.65)], fill=col)
        draw.polygon([(hx + r * 0.4, hy - r), (hx - r * 0.2, hy - r * 1.35), (hx - r * 0.2, hy - r * 0.65)], fill=col)
    elif acc == "glasses":
        for ex in (-0.38, 0.38):
            draw.ellipse([hx + ex * r - r * 0.3, hy - r * 0.55, hx + ex * r + r * 0.3, hy + r * 0.05], outline=col, width=3)
    elif acc in ("scarf", "tie", "band", "flower"):
        draw.ellipse([hx - r * 0.55, j["shoulder"][1] - 8, hx + r * 0.55, j["shoulder"][1] + 14], fill=col)
    if label:
        draw.text((x, ground + 12), fig.name, fill=col, anchor="ma")
    return j


def render_frame(cast, scene, t, width=576, height=1024, labels=False, zoom=1.0):
    """One RGB frame. Zoom crops centrally (camera move), figures stay in."""
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (width, height), (255, 255, 255))
    draw = ImageDraw.Draw(img)
    ground = _background(draw, width, height, scene.place, scene.weather, t)
    idx = scene.figures or [0]
    size = height * 0.34
    for n, fi in enumerate(idx):
        fig = cast[fi % len(cast)]
        x = width * (0.5 if len(idx) == 1 else 0.22 + 0.56 * n / max(1, len(idx) - 1))
        if scene.action in ("walk", "run"):
            span = width * 0.36
            x = width * 0.32 + span * ((t * 0.12) % 1.0) + (n * width * 0.18)
            x = min(x, width * 0.85)
        j = _figure(draw, fig, scene.action, scene.expression, t + n * 0.7,
                    x, ground, size * fig.scale, label=labels)
        if scene.prop and n == 0:  # exactly one prop, held by first figure
            hand = j["hands"][1] if scene.action in ("hold", "point") else \
                ((j["hands"][0][0] + j["hands"][1][0]) / 2,
                 (j["hands"][0][1] + j["hands"][1][1]) / 2)
            _prop(draw, scene.prop, hand, size, t)
    if zoom and abs(zoom - 1.0) > 0.001:
        cw, ch = int(width / zoom), int(height / zoom)
        left, top = (width - cw) // 2, int((height - ch) * 0.42)
        img = img.crop((left, top, left + cw, top + ch)).resize((width, height))
    return img


def render_video(cast, scenes, output, width=576, height=1024, fps=24,
                 labels=False, narration_audio=None):
    """Encode scenes + narration audio (list of wav paths or None).

    Without narration files, a silent track keeps A/V structure; the
    caller supplies measured TTS audio in production. Crossfade is a
    0.35s alpha blend baked into frames at scene boundaries.
    """
    if not scenes:
        raise ValueError("No scenes to render.")
    durations = [scene_seconds(s) for s in scenes]
    total = sum(durations)
    cmd = ["ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{width}x{height}", "-r", str(fps), "-i", "-"]
    audio_inputs = []
    if narration_audio:
        for path in narration_audio:
            if path:
                cmd += ["-i", str(path)]
                audio_inputs.append(len(audio_inputs) + 1)
    cmd += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
    silence_idx = 1 + len(audio_inputs)
    if audio_inputs:
        parts, labels_out = [], []
        for n, (idx, dur) in enumerate(zip(audio_inputs, durations)):
            start = sum(durations[:n]) + LEAD_SECONDS
            parts.append(f"[{idx}:a]adelay={int(start*1000)}|{int(start*1000)},"
                         f"atrim=0:{total:.3f}[a{n}]")
            labels_out.append(f"[a{n}]")
        filt = ";".join(parts) + ";" + "".join(labels_out) + \
            f"[{silence_idx}:a]amix=inputs={len(labels_out)+1}:duration=first:normalize=0[aout]"
        cmd += ["-filter_complex", filt, "-map", "0:v", "-map", "[aout]"]
    else:
        cmd += ["-map", "0:v", "-map", f"{silence_idx}:a"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(fps),
            "-c:a", "aac", "-shortest", str(output)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        fade = 0.35
        for si, (scene, dur) in enumerate(zip(scenes, durations)):
            frames = int(round(dur * fps))
            for f in range(frames):
                t = f / fps
                zoom = 1.0 + 0.10 * (t / dur if si % 2 == 0 else 1 - t / dur)
                img = render_frame(cast, scene, t, width, height, labels, zoom)
                if si + 1 < len(scenes) and t > dur - fade:
                    nxt = render_frame(cast, scenes[si + 1], 0, width, height, labels, 1.10)
                    from PIL import Image
                    img = Image.blend(img, nxt, (t - (dur - fade)) / fade)
                proc.stdin.write(img.tobytes())
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait() != 0:
            raise RuntimeError(f"FFmpeg stick render failed: {err[-500:]}")
    except BrokenPipeError:
        raise RuntimeError("FFmpeg stick render failed (broken pipe).")
    return {"output": str(output), "duration": total, "scenes": len(scenes),
            "cast": [f.name for f in cast], "method": "deterministic_vector_no_ltx"}
