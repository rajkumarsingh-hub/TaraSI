"""Drawn to Growth pipeline, ported generically into Tara stick generation.

The approved channel look (dark cinematic glow-silhouette stage, white
hero + grey cast with one colour token each, bean head, sprint/walk
gait with FK cheek-to-pocket arm action, camera shot list with
close-ups, parallax ground speed, counters/labels HUD, caption pill
with a gold accent word, activeness-matched procedural score) driven
only by the brief-derived scene plan and screen settings.  No story,
character, caption or timing from any channel video is hardcoded:
energy, camera, counters, captions and music all derive from the
scene's action/arc/narration and the manifest settings.

Design space is 1080x1920 (9:16 Shorts); frames render supersampled
and downscale to the requested output size.  English is the default
caption language; narration voice stays the installed deep-narrator
preset (reference clip local to the Mac, never bundled -- see
tara.voice_presets / tara.narration_reference).
"""
from __future__ import annotations

import math
import re

W, H = 1080, 1920
CAPTION_FORMATS = ("narration", "captions_only", "music_only")

INK = (6, 8, 14)
INK2 = (13, 18, 30)
WHITE = (250, 251, 253)
GREY = (198, 206, 220)  # rival must read clearly on the dark stage
GOLD = (244, 183, 64)
GOLD_TXT = (250, 199, 92)
MUTED = (158, 166, 182)
TEAL = (45, 196, 182)


def caption_format(value, captions=True):
    """Canonical caption format; unknown means narration."""
    value = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {"voice": "narration", "narrated": "narration",
               "captions": "captions_only", "text_only": "captions_only",
               "music": "music_only", "wordless": "music_only",
               "none": "music_only"}
    value = aliases.get(value, value)
    if value in CAPTION_FORMATS:
        return value
    return "narration" if captions else "music_only"


def format_has_voice(fmt):
    return caption_format(fmt) == "narration"


def format_has_captions(fmt):
    return caption_format(fmt) in ("narration", "captions_only")


def canonical_caption_settings(fmt, captions=True):
    """One source of truth: format decides captions, never a stale toggle.

    captions_only/narration always draw captions; music_only never does.
    Planner, manifest, timing and renderer must all use this pair so a
    plan can never say "captions off" while the renderer draws them
    (or vice versa).
    """
    canonical = caption_format(fmt, captions=bool(captions))
    return canonical, format_has_captions(canonical)


def clamp(v, a=0.0, b=1.0):
    return max(a, min(b, v))


def lerp(a, b, t):
    return a + (b - a) * t


def seg(t, a, b):
    x = clamp((t - a) / (b - a)) if b > a else (1.0 if t >= b else 0.0)
    return x * x * (3 - 2 * x)


def mix(c1, c2, t):
    return tuple(int(lerp(c1[i], c2[i], t)) for i in range(3))


# ---------------------------------------------------------------- energy
_ACTION_ENERGY = {"run": 0.95, "jump": 0.8, "walk": 0.55, "carry": 0.55,
                  "hold": 0.45, "wave": 0.45, "point": 0.4, "talk": 0.35,
                  "water": 0.35, "stand": 0.3, "think": 0.22, "sit": 0.15,
                  "sleep": 0.05}
_ARC_ENERGY = {"hook": 0.15, "setup": 0.0, "rising": 0.1, "climax": 0.2,
               "falling": -0.1, "resolution": -0.25, "moral": -0.35}
_HIGH_WORDS = re.compile(r"\b(race|run|fast|win|won|final|chase|hurry|"
                         r"hurried|rush|speed|again|rise|rose|comeback)\b", re.I)
_LOW_WORDS = re.compile(r"\b(sad|lost|tired|slow|fell|fall|stumble|wait|"
                        r"waited|quiet|calm|rest|alone|dark)\b", re.I)


def scene_energy(scene, index=0, count=1):
    """Activeness 0..1 from action + story arc + narration cues."""
    explicit = getattr(scene, "energy", None)
    if explicit is not None:
        return clamp(float(explicit))
    energy = _ACTION_ENERGY.get(getattr(scene, "action", "stand"), 0.3)
    energy += _ARC_ENERGY.get(getattr(scene, "arc_role", ""), 0.0)
    text = getattr(scene, "narration", "") or ""
    energy += 0.08 * len(_HIGH_WORDS.findall(text))
    energy -= 0.08 * len(_LOW_WORDS.findall(text))
    if count > 1 and index == 0:
        energy = max(energy, 0.35)          # hook: anticipation, not flat
    if count > 1 and index == count - 1:
        energy = min(energy, 0.3)           # closing tableau settles
    return clamp(energy, 0.05, 1.0)


def scene_theme(scene, index=0, count=1):
    """Music/visual theme: warm (resolution), tense, or drive."""
    if count > 1 and index == count - 1:
        return "warm"
    if getattr(scene, "arc_role", "") in ("resolution", "moral"):
        return "warm"
    if getattr(scene, "expression", "") in ("sad", "angry") or \
            _LOW_WORDS.search(getattr(scene, "narration", "") or ""):
        return "tense"
    return "drive"


def bpm_for_energy(energy):
    """156 BPM at full sprint activeness, heartbeat pace at rest."""
    return round(72 + 84 * clamp(energy))


# ------------------------------------------------------------------- rig
def ik(root, target, l1, l2, bend=1):
    dx, dy = target[0] - root[0], target[1] - root[1]
    dist = min(math.hypot(dx, dy), (l1 + l2) * 0.999) or 1e-6
    a = (l1 * l1 - l2 * l2 + dist * dist) / (2 * dist)
    h = math.sqrt(max(0.0, l1 * l1 - a * a))
    ux, uy = dx / math.hypot(dx, dy), dy / math.hypot(dx, dy)
    mid = (root[0] + ux * a - uy * h * bend, root[1] + uy * a + ux * h * bend)
    end = (root[0] + ux * dist, root[1] + uy * dist)
    return mid, end


class Pose:
    """Joint targets relative to hip, units of figure height h."""

    def __init__(self):
        self.hip_h = 0.54
        self.hip_dx = 0.0
        self.lean = 0.03
        self.head_dx = 0.02
        self.head_dy = 0.0
        self.shoulder_dy = 0.26
        self.gaze = 1.0
        self.feet = [(-0.10, 0.54), (0.12, 0.54)]
        self.hands = [(-0.16, 0.18), (0.18, 0.16)]
        self.shoulder_dx = [0.0, 0.0]      # counter-rotation offsets
        self.shoulder_dy_i = [0.0, 0.0]
        # bend=-1 joint forward (knee), bend=+1 joint back (elbow)
        self.knee_bend = [-1, -1]
        self.elbow_bend = [1, 1]
        self.alpha = 1.0


# Sprint swing keyframes (u, x/amp, lift/h); stance is linear backward
# travel at ground speed (no skating), flight when stance < 0.5.
_SWING_KEYS = [(0.0, -1.00, 0.015), (0.24, -0.74, 0.20), (0.42, -0.12, 0.295),
               (0.62, 0.46, 0.30), (0.84, 0.88, 0.175), (0.94, 1.03, 0.055),
               (1.0, 1.00, 0.0)]


def _foot_traj(u, amp, lift_scale, stance):
    u %= 1.0
    if u < stance:
        return amp * (1.0 - 2.0 * u / stance), 0.0
    k = (u - stance) / (1.0 - stance)
    for (u0, x0, l0), (u1, x1, l1) in zip(_SWING_KEYS, _SWING_KEYS[1:]):
        if u0 <= k <= u1:
            f = (k - u0) / (u1 - u0)
            f = f * f * (3 - 2 * f)
            return amp * lerp(x0, x1, f), lerp(l0, l1, f) * lift_scale
    return amp, 0.0


def gait_pose(phase, speed=1.0, arm_amp=1.0, stride=1.0, walk=False):
    """Sprint (stance .38, flight) or walk (stance .62, double support).

    Arms are forward kinematics from the shoulder: upper arm swings in
    the sagittal plane, elbow held ~90 degrees (81 front / 109 back),
    hand travels cheek-to-pocket; shoulders counter-rotate against
    the pelvis, phase-locked opposite the same-side leg.
    """
    p = Pose()
    s = clamp(speed, 0, 1.3)
    stance = 0.62 if walk else 0.38
    p.lean = (0.014 + 0.014 * s if walk else 0.026 + 0.030 * s) \
        + 0.014 * s * math.sin(phase * 2 * math.pi)
    p.shoulder_dy = 0.26 + 0.010 * s * math.sin(phase * 2 * math.pi)
    p.hip_h = (0.545 if walk else 0.532) - 0.008 * (1 - s) \
        - (0.006 if walk else 0.015) * s * math.cos(phase * 4 * math.pi)
    p.hip_dx = 0.006 * math.sin(phase * 2 * math.pi)
    p.head_dx = 0.022 + 0.016 * s
    p.head_dy = -0.004 * math.cos(phase * 4 * math.pi)
    amp = ((0.11 + 0.07 * s) if walk else (0.155 + 0.115 * s)) * stride
    lift_scale = (0.22 + 0.25 * s) if walk else (0.45 + 0.55 * s)
    upper, fore = 0.175, 0.165
    alpha_amp = math.radians((16 + 10 * s) if walk else (27 + 17 * s)) \
        * clamp(arm_amp, 0, 1.2)
    alpha_mid = math.radians(-6 if walk else -10)
    for i in range(2):
        u = (phase + i * 0.5) % 1.0
        fx, lift = _foot_traj(u, amp, lift_scale, stance)
        p.feet[i] = (fx, p.hip_h - lift)
        w = math.tanh(1.35 * -math.cos(u * 2 * math.pi)) / math.tanh(1.35)
        alpha = alpha_mid + alpha_amp * w
        elbow_ang = math.radians(95 - 14 * w)
        ex, ey = upper * math.sin(alpha), upper * math.cos(alpha)
        beta = alpha + (math.pi - elbow_ang)
        hx = ex + fore * math.sin(beta)
        hy = ey + fore * math.cos(beta)
        rot = 0.024 * (0.35 + 0.65 * s) * clamp(arm_amp, 0, 1.2)
        p.shoulder_dx[i] = (0.014 if i else -0.014) + rot * w
        p.shoulder_dy_i[i] = 0.008 * w
        p.hands[i] = (p.shoulder_dx[i] + hx, p.shoulder_dy_i[i] + hy)
    return p


def elbow_angle_deg(pose, i=1):
    """Interior elbow angle implied by a pose's hand target (degrees)."""
    sx, sy = pose.shoulder_dx[i], pose.shoulder_dy_i[i]
    hx, hy = pose.hands[i]
    d = min(math.hypot(hx - sx, hy - sy), 0.34 * 0.999)
    cosang = (0.175 ** 2 + 0.165 ** 2 - d ** 2) / (2 * 0.175 * 0.165)
    return math.degrees(math.acos(clamp(cosang, -1, 1)))


def action_pose(action, t, energy=0.5):
    """Generic pose per scene action at scene-local time t."""
    if action == "run":
        return gait_pose(t * (1.15 + 0.75 * energy), speed=0.55 + 0.6 * energy)
    if action in ("walk", "carry", "hold"):
        p = gait_pose(t * (0.62 + 0.3 * energy), speed=0.4 + 0.4 * energy,
                      arm_amp=0.25 if action != "walk" else 0.8, walk=True)
        if action == "carry":
            p.hands = [(0.13, 0.17), (0.17, 0.15)]
        if action == "hold":
            p.hands = [(0.10, 0.10), (0.16, 0.02)]
        return p
    p = Pose()
    sway = math.sin(t * 1.6) * 0.006
    p.hip_dx = sway
    p.hands = [(-0.15, 0.24), (0.16, 0.23)]  # relaxed at sides
    p.feet = [(-0.09, 0.54), (0.11, 0.54)]
    if action == "sit":
        p.hip_h = 0.30
        p.feet = [(0.16, 0.30), (0.24, 0.30)]
        p.hands = [(-0.05, 0.16), (0.14, 0.15)]
        p.lean = 0.05
    elif action == "jump":
        cyc = (t * 0.8) % 1.0
        air = math.sin(math.pi * clamp(cyc / 0.7)) if cyc < 0.7 else 0.0
        p.hip_h = 0.54 + 0.16 * air
        p.feet = [(-0.08, 0.54), (0.10, 0.52)]
        p.hands = [(-0.20, -0.10 - 0.08 * air), (0.22, -0.12 - 0.08 * air)]
    elif action == "wave":
        p.hands = [(-0.16, 0.18),
                   (0.20 + 0.05 * math.sin(t * 7), -0.24)]
    elif action == "point":
        p.hands = [(-0.16, 0.18), (0.30, -0.02)]
        p.gaze = 1.0
    elif action == "think":
        p.hands = [(-0.10, 0.20), (0.10, -0.10)]
        p.head_dy = 0.012
        p.lean = 0.06
    elif action == "talk":
        p.hands = [(-0.14, 0.14 + 0.03 * math.sin(t * 3.1)),
                   (0.18, 0.12 + 0.03 * math.sin(t * 3.1 + 1.7))]
    elif action == "sleep":
        p.hip_h = 0.34
        p.lean = 0.22
        p.head_dy = 0.05
        p.feet = [(0.18, 0.34), (0.26, 0.34)]
        p.hands = [(0.02, 0.18), (0.12, 0.16)]
    elif action == "water":
        p.lean = 0.10
        p.hands = [(0.16, 0.16), (0.24, 0.10 + 0.02 * math.sin(t * 2.2))]
    return p


# ---------------------------------------------------------------- canvas
class _Ctx:
    """One frame in 1080x1920 design coords, supersampled by ss."""

    def __init__(self, ss, sky_top=INK, sky_bot=INK2):
        from PIL import Image, ImageDraw
        self.ss = ss
        self.cw, self.ch = int(W * ss), int(H * ss)
        self.img = _gradient(self.cw, self.ch, sky_top, sky_bot)
        self.d = ImageDraw.Draw(self.img, "RGBA")

    def pt(self, p):
        return (p[0] * self.ss, p[1] * self.ss)

    def line(self, pts, fill, width):
        self.d.line([self.pt(p) for p in pts], fill=fill,
                    width=max(1, int(width * self.ss)), joint="curve")

    def ellipse(self, box, fill=None, outline=None, width=1):
        self.d.ellipse([v * self.ss for v in box], fill=fill,
                       outline=outline, width=max(1, int(width * self.ss)))

    def rect(self, box, fill=None, outline=None, width=1):
        self.d.rectangle([v * self.ss for v in box], fill=fill,
                         outline=outline, width=max(1, int(width * self.ss)))

    def poly(self, pts, fill=None, outline=None, width=1):
        self.d.polygon([self.pt(p) for p in pts], fill=fill,
                       outline=outline, width=max(1, int(width * self.ss)))

    def text(self, xy, s, size, fill, anchor="mm", spacing=0):
        font = _font(int(size * self.ss), s)
        x, y = xy[0] * self.ss, xy[1] * self.ss
        if spacing:
            widths = [self.d.textlength(ch, font=font) for ch in s]
            total = sum(widths) + spacing * self.ss * max(0, len(s) - 1)
            cx = x - total / 2
            for ch, wch in zip(s, widths):
                self.d.text((cx + 2 * self.ss, y + 2 * self.ss), ch,
                            font=font, fill=(0, 0, 0, 190), anchor="lm")
                self.d.text((cx, y), ch, font=font, fill=fill, anchor="lm")
                cx += wch + spacing * self.ss
            return total / self.ss
        self.d.text((x + 2 * self.ss, y + 2 * self.ss), s, font=font,
                    fill=(0, 0, 0, 190), anchor=anchor)
        self.d.text((x, y), s, font=font, fill=fill, anchor=anchor)
        return self.d.textlength(s, font=font) / self.ss

    def text_w(self, s, size):
        return self.d.textlength(s, font=_font(int(size * self.ss), s)) / self.ss

    def finish(self, width, height, cam_scale=1.0, cam_cx=540, cam_cy=960):
        from PIL import Image
        img = self.img
        if cam_scale != 1.0:
            cw, ch = self.cw / cam_scale, self.ch / cam_scale
            cx, cy = cam_cx * self.ss, cam_cy * self.ss
            x0 = clamp(cx - cw / 2, 0, self.cw - cw)
            y0 = clamp(cy - ch / 2, 0, self.ch - ch)
            img = img.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch)))
        img = img.resize((width, height), Image.LANCZOS)
        return Image.composite(Image.new("RGB", (width, height), (0, 0, 0)),
                               img, _vignette(width, height))


_cache = {}


def _gradient(cw, ch, top, bot):
    key = ("grad", cw, ch, top, bot)
    if key not in _cache:
        from PIL import Image
        strip = Image.new("RGB", (1, ch))
        strip.putdata([mix(top, bot, y / max(1, ch - 1)) for y in range(ch)])
        _cache[key] = strip.resize((cw, ch))
    return _cache[key].copy()


def _vignette(cw, ch):
    key = ("vig", cw, ch)
    if key not in _cache:
        from PIL import Image, ImageDraw, ImageFilter
        mask = Image.new("L", (cw, ch), 0)
        d = ImageDraw.Draw(mask)
        d.ellipse([-cw * 0.22, -ch * 0.16, cw * 1.22, ch * 1.16], fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(cw * 0.16))
        _cache[key] = mask.point(lambda v: int((255 - v) * 0.55))
    return _cache[key]


def _font(size, text=""):
    key = ("font", size, any("\u0900" <= c <= "\u097f" for c in text))
    if key not in _cache:
        from tara.stick_cinematic import caption_font
        _cache[key] = caption_font(size, text or "Ag")[0]
    return _cache[key]


def _glow(ctx, cx, cy, r, color, alpha):
    from PIL import Image, ImageDraw, ImageFilter
    s = max(8, int(r * 2 * ctx.ss))
    key = ("glow", s, color, round(alpha, 2))
    if key not in _cache:
        layer = Image.new("RGBA", (s, s), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        d.ellipse([s * 0.18, s * 0.18, s * 0.82, s * 0.82],
                  fill=color + (int(255 * alpha),))
        _cache[key] = layer.filter(ImageFilter.GaussianBlur(s * 0.16))
    g = _cache[key]
    ctx.img.paste(g, (int((cx - r) * ctx.ss), int((cy - r) * ctx.ss)), g)
    ctx.d = ImageDraw.Draw(ctx.img, "RGBA")


def _seg_draw(ctx, p1, p2, w1, w2, color):
    mx, my = (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2
    ctx.line([p1, (mx, my)], color, w1)
    ctx.line([(mx, my), p2], color, w2)
    for p, w in ((p1, w1), ((mx, my), (w1 + w2) / 2), (p2, w2)):
        r = w / 2
        ctx.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=color)


def draw_figure(ctx, x, gy, h, color, pose, facing=1, token=None,
                token_kind="cap", shoe=None):
    """Bean-head glow figure. Returns (head, hip, joints) design coords."""
    ss = ctx.ss
    hip = (x + pose.hip_dx * h * facing, gy - pose.hip_h * h)
    shoulder = (hip[0] + pose.lean * h * facing, hip[1] - pose.shoulder_dy * h)
    head_r = h / 9.1
    head = (shoulder[0] + (pose.head_dx * h + 0.015 * h) * facing,
            shoulder[1] - 0.055 * h - head_r * 1.12 + pose.head_dy * h)
    col = color + (int(255 * pose.alpha),)
    torso_w, limb_w, shin_w = h * 0.092, h * 0.063, h * 0.047
    thigh = shin = 0.285 * h
    upper, fore = 0.175 * h, 0.165 * h
    far = mix(color, (10, 12, 20), 0.40) + (col[3],)
    joints = {}
    for i in (0, 1):
        foot = (hip[0] + pose.feet[i][0] * h * facing, hip[1] + pose.feet[i][1] * h)
        joints[("leg", i)] = ik(hip, foot, thigh, shin,
                                bend=pose.knee_bend[i] * facing)
    shoulders = [(shoulder[0] + pose.shoulder_dx[i] * h * facing,
                  shoulder[1] + pose.shoulder_dy_i[i] * h) for i in (0, 1)]
    for i in (0, 1):
        hand = (shoulder[0] + pose.hands[i][0] * h * facing,
                shoulder[1] + pose.hands[i][1] * h)
        joints[("arm", i)] = ik(shoulders[i], hand, upper, fore,
                                bend=pose.elbow_bend[i] * facing)
    arm_w = [(limb_w * 0.88, limb_w * 0.74), (limb_w * 1.08, limb_w * 0.92)]
    for kind, i, c in (("arm", 0, far), ("leg", 0, far)):
        mid, end = joints[(kind, i)]
        root = shoulders[i] if kind == "arm" else hip
        w1, w2 = arm_w[i] if kind == "arm" else (limb_w, limb_w * 0.85)
        _seg_draw(ctx, root, mid, w1, w2, c)
        _seg_draw(ctx, mid, end, w2, shin_w if kind == "leg" else w2 * 0.82, c)
    _seg_draw(ctx, hip, shoulder, torso_w, torso_w * 0.92, col)
    _seg_draw(ctx, shoulders[0], shoulders[1], torso_w * 0.80, torso_w * 0.80, col)
    for kind, i in (("leg", 1), ("arm", 1)):
        mid, end = joints[(kind, i)]
        root = shoulders[i] if kind == "arm" else hip
        w1, w2 = arm_w[i] if kind == "arm" else (limb_w, limb_w * 0.85)
        if kind == "arm":   # dark under-stroke separates arm from torso
            edge = (16, 20, 32, col[3])
            _seg_draw(ctx, root, mid, w1 + h * 0.016, w2 + h * 0.016, edge)
            _seg_draw(ctx, mid, end, w2 + h * 0.016, w2 * 0.82 + h * 0.016, edge)
        _seg_draw(ctx, root, mid, w1, w2, col)
        _seg_draw(ctx, mid, end, w2, shin_w if kind == "leg" else w2 * 0.82, col)
    for i in (0, 1):
        (exx, eyy), (hx, hy) = joints[("arm", i)]
        dl = math.hypot(hx - exx, hy - eyy) or 1.0
        ux, uy = (hx - exx) / dl, (hy - eyy) / dl
        la, lb = h * (0.046 if i else 0.040), h * (0.034 if i else 0.029)
        cx, cy = hx + ux * la * 0.35, hy + uy * la * 0.35
        pts = [(cx + ux * math.cos(k / 14 * 2 * math.pi) * la
                - uy * math.sin(k / 14 * 2 * math.pi) * lb,
                cy + uy * math.cos(k / 14 * 2 * math.pi) * la
                + ux * math.sin(k / 14 * 2 * math.pi) * lb) for k in range(14)]
        ctx.poly(pts, fill=col if i else far)
        fx, fy = joints[("leg", i)][1]
        sc = (shoe + (col[3],)) if shoe else (col if i else far)
        ctx.poly([(fx - 0.030 * h * facing, fy - 0.010 * h),
                  (fx + 0.062 * h * facing, fy - 0.010 * h),
                  (fx + 0.070 * h * facing, fy + 0.013 * h),
                  (fx - 0.030 * h * facing, fy + 0.013 * h)], fill=sc)
    _seg_draw(ctx, shoulder, (head[0], head[1] + head_r * 0.6),
              h * 0.05, h * 0.045, col)
    # Bean head: taller than wide, shadow crescent on the far side.
    ctx.ellipse([head[0] - head_r, head[1] - head_r * 1.12,
                 head[0] + head_r, head[1] + head_r * 1.12], fill=col)
    crescent = [(head[0] + head_r * math.cos(math.radians(a)),
                 head[1] + head_r * 1.12 * math.sin(math.radians(a)))
                for a in range(-70, 71, 14)]
    crescent += [(head[0] + head_r * 0.45, head[1] + head_r * 0.7),
                 (head[0] + head_r * 0.35, head[1]),
                 (head[0] + head_r * 0.45, head[1] - head_r * 0.7)]
    ctx.poly(crescent, fill=mix(color, (10, 12, 20), 0.18) + (col[3],))
    if token:
        tc = token + (col[3],)
        if token_kind == "band":
            ctx.d.arc([(head[0] - head_r) * ss, (head[1] - head_r * 1.12) * ss,
                       (head[0] + head_r) * ss, (head[1] + head_r * 1.12) * ss],
                      start=195, end=345, fill=tc,
                      width=max(2, int(h * 0.028 * ss)))
        elif token_kind == "scarf":
            ctx.ellipse([head[0] - head_r * 0.9, head[1] + head_r * 0.75,
                         head[0] + head_r * 0.9, head[1] + head_r * 1.25],
                        fill=tc)
            ctx.poly([(head[0] - head_r * 0.6, head[1] + head_r),
                      (head[0] - head_r * 2.1, head[1] + head_r * 1.7),
                      (head[0] - head_r * 0.4, head[1] + head_r * 1.6)],
                     fill=tc)
        else:  # cap, brim toward gaze: where they look is the story
            gz = pose.gaze * facing
            ctx.d.pieslice([(head[0] - head_r * 1.02) * ss,
                            (head[1] - head_r * 1.18) * ss,
                            (head[0] + head_r * 1.02) * ss,
                            (head[1] + head_r * 0.8) * ss],
                           start=180, end=360, fill=tc)
            brim_y = head[1] - head_r * 0.22
            ctx.poly([(head[0], brim_y - head_r * 0.16),
                      (head[0] + gz * head_r * 1.85, brim_y + head_r * 0.05),
                      (head[0] + gz * head_r * 1.8, brim_y + head_r * 0.34),
                      (head[0], brim_y + head_r * 0.30)], fill=tc)
    ex = head[0] + pose.gaze * facing * head_r * 0.52
    ey = head[1] + head_r * 0.05
    r = max(2.2, h * 0.011)
    ctx.ellipse([ex - r, ey - r, ex + r, ey + r], fill=(12, 14, 22, col[3]))
    return head, hip, joints


def _composite(ctx, layer_img, gy, shadow_x):
    """Glow + floor reflection + contact shadow under a figure layer."""
    from PIL import Image, ImageDraw, ImageFilter
    for sx, sw in shadow_x:
        ctx.ellipse([sx - sw, gy - 5, sx + sw, gy + 10], fill=(0, 0, 0, 105))
    bbox = layer_img.getbbox()
    if bbox is None:
        return
    ss = ctx.ss
    pad = int(90 * ss)
    x0, y0 = max(0, bbox[0] - pad), max(0, bbox[1] - pad)
    x1 = min(ctx.cw, bbox[2] + pad)
    y1 = min(ctx.ch, bbox[3] + pad)
    crop = layer_img.crop((x0, y0, x1, y1))
    gy_px = int(gy * ss)
    top = max(y0, gy_px - int(340 * ss))
    if gy_px > top:
        band = layer_img.crop((x0, top, x1, gy_px)).transpose(
            Image.FLIP_TOP_BOTTOM)
        band = band.resize((max(8, band.width // 2), max(8, band.height // 2)),
                           Image.BILINEAR).filter(
            ImageFilter.GaussianBlur(3 * ss)).resize(band.size, Image.BILINEAR)
        alpha = band.split()[3].point(lambda v: int(v * 0.30))
        # fade with depth via a vertical gradient mask
        fade = Image.linear_gradient("L").resize((band.width, band.height))
        fade = fade.point(lambda v: int((255 - v) / 255 * 255))
        from PIL import ImageChops
        band.putalpha(ImageChops.multiply(alpha, fade))
        ctx.img.paste(band, (x0, gy_px + int(4 * ss)), band)
    small = crop.resize((max(8, crop.width // 3), max(8, crop.height // 3)),
                        Image.BILINEAR)
    for blur, k in ((3, 0.55), (9, 0.25)):
        g = small.filter(ImageFilter.GaussianBlur(blur * ss))
        g.putalpha(g.split()[3].point(lambda v, k=k: int(v * k)))
        g = g.resize(crop.size, Image.BILINEAR)
        ctx.img.paste(g, (x0, y0), g)
    ctx.img.paste(crop, (x0, y0), crop)
    ctx.d = ImageDraw.Draw(ctx.img, "RGBA")


# ------------------------------------------------------------- backdrop
def _backdrop(ctx, scene, t, cam_d, warm, energy):
    """Parallax silhouette layers by place; ground lane with speed dashes."""
    place = getattr(scene, "place", "village")
    horizon = 1180
    if warm > 0:
        _glow(ctx, 540, 1250, 780, (244, 170, 80), 0.26 * warm)
    # far layer (parallax 0.15): skyline / hills / trees
    far_col = mix((16, 22, 38), (52, 40, 44), warm) + (255,)
    off = -(cam_d * 0.15) % 360
    for i in range(-1, 5):
        x = off + i * 360
        if place in ("city", "market", "school"):
            bh = 300 + (i * 137) % 260
            ctx.rect([x + 30, horizon - bh, x + 210, horizon], fill=far_col)
            for wy in range(int(horizon - bh + 40), horizon - 40, 64):
                for wx in range(int(x + 55), int(x + 190), 48):
                    if (wx * 7 + wy * 13) % 5:
                        ctx.rect([wx, wy, wx + 16, wy + 22],
                                 fill=(244, 200, 110, 90))
        elif place in ("river", "farm"):
            ctx.poly([(x - 60, horizon), (x + 180, horizon - 190),
                      (x + 420, horizon)], fill=far_col)
        else:
            ctx.ellipse([x + 90, horizon - 330, x + 270, horizon - 150],
                        fill=far_col)
            ctx.rect([x + 168, horizon - 190, x + 192, horizon], fill=far_col)
    # mid layer (parallax 0.45)
    mid_col = mix((11, 15, 27), (38, 30, 36), warm) + (255,)
    off = -(cam_d * 0.45) % 520
    for i in range(-1, 4):
        x = off + i * 520
        if place in ("house", "village", "temple"):
            ctx.rect([x + 60, horizon - 190, x + 340, horizon], fill=mid_col)
            ctx.poly([(x + 30, horizon - 190), (x + 200, horizon - 310),
                      (x + 370, horizon - 190)], fill=mid_col)
            ctx.rect([x + 170, horizon - 120, x + 230, horizon],
                     fill=(244, 200, 110, 120))
        elif place in ("city", "market", "school"):
            ctx.rect([x + 80, horizon - 260, x + 300, horizon], fill=mid_col)
        else:
            ctx.ellipse([x + 120, horizon - 300, x + 320, horizon - 110],
                        fill=mid_col)
            ctx.rect([x + 208, horizon - 150, x + 232, horizon], fill=mid_col)
    # ground + lane
    ctx.rect([0, horizon, W, H], fill=mix((9, 12, 21), (30, 24, 28), warm) + (255,))
    ctx.rect([0, horizon, W, horizon + 4], fill=(70, 82, 110, 160))
    # speed dashes: ground travels at gait ground speed (no skating)
    dash_off = -(cam_d % 240)
    speed_alpha = int(60 + 140 * energy)
    for lane_y, dash_w in ((1420, 90), (1620, 130)):
        for i in range(-1, 7):
            x = dash_off + i * 240
            ctx.rect([x, lane_y, x + dash_w, lane_y + 7],
                     fill=(120, 140, 175, speed_alpha))
    # spotlight pool under the action
    _glow(ctx, 540, 1400, 560, (190, 215, 255), 0.10 + 0.08 * energy)
    # weather particles
    weather = getattr(scene, "weather", "")
    if weather in ("rain", "sun") or getattr(scene, "time_of_day", "") == "night":
        kind = "rain" if weather == "rain" else "dust"
        _particles(ctx, t, kind, n=42 if kind == "rain" else 30)


def _particles(ctx, t, kind, n=36, seed=3):
    import random
    rng = random.Random(seed)
    for i in range(n):
        bx, by = rng.random(), rng.random()
        if kind == "rain":
            x = ((bx - t * 0.10) % 1.0) * W
            y = ((by + t * 0.55) % 1.0) * H
            ctx.line([(x, y), (x - 7, y + 30)], (200, 215, 240, 90), 2)
        else:
            x = ((bx - t * 0.045) % 1.0) * W
            y = by * H + math.sin(t * 0.7 + i) * 8
            r = 1.2 + rng.random() * 2.4
            ctx.ellipse([x - r, y - r, x + r, y + r],
                        fill=(200, 215, 240, int(26 + 40 * rng.random())))


# ---------------------------------------------------------------- camera
def shot_list(duration, figures=1, energy=0.5):
    """Camera shots for a scene: framing change every ~2.3s.

    Returns [(t_start, scale, focus_index_or_-1)] alternating wide and
    close-up, opening close on the hook and pushing in at high energy.
    """
    duration = max(0.5, float(duration or 0.5))
    n = max(1, round(duration / 2.3))
    shots = []
    multi = figures >= 2
    for i in range(n):
        t0 = duration * i / n
        if i == 0:
            # Opening must establish BOTH figures in a multi-cast scene;
            # a tight hero close-up hides the rival entirely.
            scale, focus = (1.05, -1) if multi else (1.38, 0)
        elif i % 2 == 1:
            scale, focus = (1.0, -1) if multi else (1.14, -1)  # wide/both
        else:
            scale = (1.42 + 0.10 * clamp(energy)) if multi else \
                1.82 + 0.18 * clamp(energy)
            focus = (i // 2) % max(1, figures)         # close-up, rotate cast
        if i == n - 1 and energy > 0.7:
            scale, focus = (1.28, -1) if multi else (1.9, 0)  # finish: both visible
        shots.append((round(t0, 3), round(scale, 3), focus))
    return shots


def camera_at(shots, t, focus_x):
    """Interpolated (scale, cx, cy); focus_x maps index/-1 to design x."""
    if not shots:
        return 1.14, 540, 1025
    if t <= shots[0][0]:
        _, scale, focus = shots[0]
        return scale, focus_x(focus), 1120 if scale > 1.3 else 1025
    for (t0, s0, f0), (t1, s1, f1) in zip(shots, shots[1:]):
        if t0 <= t <= t1:
            # hold each shot, move in its last 0.7s (cut-like reframing)
            k = seg(t, max(t0, t1 - 0.7), t1)
            scale = lerp(s0, s1, k)
            cx = lerp(focus_x(f0), focus_x(f1), k)
            cy = lerp(1120 if s0 > 1.3 else 1025,
                      1120 if s1 > 1.3 else 1025, k)
            return scale, cx, cy
    _, scale, focus = shots[-1]
    return scale, focus_x(focus), 1120 if scale > 1.3 else 1025


# ------------------------------------------------------------------- HUD
_STOP = {"the", "a", "an", "and", "of", "to", "in", "on", "is", "was",
         "he", "she", "it", "his", "her", "they", "with", "for", "at"}


def accent_word(text):
    words = [w.strip(".,!?\"'") for w in str(text or "").split()]
    content = [w for w in words if w.lower() not in _STOP and len(w) > 2]
    return max(content, key=len).lower() if content else ""


def caption_chunk(text, progress):
    """Words visible at progress (karaoke-style reveal, max ~7 shown)."""
    words = str(text or "").split()
    if not words:
        return ""
    shown = max(1, min(len(words), int(progress * len(words)) + 1))
    return " ".join(words[max(0, shown - 7):shown])


def counter_value(scene, t, index=0):
    """Generic HUD counter: distance for locomotion, step otherwise."""
    action = getattr(scene, "action", "stand")
    start = float(getattr(scene, "counter_start", 0) or 0)
    if action == "run":
        return start + t * 7.5, "M"
    if action in ("walk", "carry", "hold"):
        return start + t * 1.6, "M"
    return float(index + 1), "STEP"


def caption_lines(ctx, chunk, max_w=920):
    """Fit caption text inside the pill: shrink, then wrap to 2 lines.

    Returns (lines, size).  Every line measures <= max_w design units,
    so the pill (line + padding) can never clip at the frame edges,
    however long the planner's line is.
    """
    words = str(chunk or "").split()
    if not words:
        return [], 64
    for size in range(64, 39, -4):
        if ctx.text_w(chunk, size) <= max_w:
            return [chunk], size
    for size in range(56, 35, -4):
        lines, line = [], ""
        for w in words:
            trial = (line + " " + w).strip()
            if line and ctx.text_w(trial, size) > max_w:
                lines.append(line)
                line = w
            else:
                line = trial
        if line:
            lines.append(line)
        if len(lines) <= 2 and all(ctx.text_w(l, size) <= max_w
                                   for l in lines):
            return lines, size
    # Last resort: keep the last words that fit on two lines.
    size = 36
    kept = words[-8:]
    mid = (len(kept) + 1) // 2
    return [" ".join(kept[:mid]), " ".join(kept[mid:])], size


def _hud(ctx, cast, scene, t, progress, index, count, fmt, tableau):
    if tableau:
        text = (getattr(scene, "narration", "") or "").strip()
        if text and format_has_captions(fmt):
            words = text.split()
            shown = int(t / 0.24) + 1
            accent = accent_word(text)
            # wrap to <=4 words/line, word-by-word reveal, gold accent
            lines = [" ".join(words[i:i + 4]) for i in range(0, len(words), 4)]
            size = 84
            while size > 40 and any(ctx.text_w(l, size) > 940
                                    for l in lines[:3]):
                size -= 6
            y = 300
            idx = 0
            for line in lines[:3]:
                line_words = line.split()
                widths = [ctx.text_w(w + " ", size) for w in line_words]
                x = 540 - (sum(widths) - ctx.text_w(" ", size)) / 2
                for w, ww in zip(line_words, widths):
                    if idx < shown:
                        col = GOLD_TXT if w.strip(".,").lower() == accent \
                            else WHITE
                        ctx.text((x, y), w, size, col + (255,), anchor="lm")
                    x += ww
                    idx += 1
                y += int(size * 1.24)
        return
    # top scrim
    for i in range(40):
        ctx.rect([0, i * 10, W, i * 10 + 10],
                 fill=(3, 5, 10, int(150 * (1 - i / 40))))
    idxs = scene.figures or [0]
    value, unit = counter_value(scene, t, index)
    if len(idxs) >= 2:
        names = [cast[i % len(cast)].name.upper()[:14] for i in idxs[:2]]
        ctx.text((540, 52), "DISTANCE" if unit == "M" else "PROGRESS",
                 34, MUTED + (255,), spacing=16)
        # rival counter lags/leads by energy gap: derived, not scripted
        gap = (scene_energy(scene, index, count) - 0.5) * t * 4
        vals = [value, max(0.0, value - gap)]
        cols = [WHITE, (232, 220, 220)]
        for n, (name, val) in enumerate(zip(names, vals)):
            cx = 272 if n == 0 else 808
            ctx.text((cx, 104), name, 45,
                     (GOLD_TXT if n == 0 else (214, 92, 84)) + (255,),
                     spacing=2)
            ctx.text((cx, 182), f"{int(val)} {unit}" if unit == "M"
                     else f"{int(val)}", 100, cols[n] + (255,))
        ctx.line([(540, 80), (540, 222)], (100, 114, 142, 170), 2)
        if unit == "M" and t > 1.0:
            diff = vals[0] - vals[1]
            label = (f"{names[0]} +{abs(diff):.0f} M" if diff > 0.5 else
                     f"{names[1]} +{abs(diff):.0f} M" if diff < -0.5
                     else "LEVEL")
            col = GOLD_TXT if diff >= -0.5 else (214, 92, 84)
            w = ctx.text_w(label, 44) + 56
            ctx.d.rounded_rectangle(
                [(540 - w / 2) * ctx.ss, 240 * ctx.ss,
                 (540 + w / 2) * ctx.ss, 304 * ctx.ss],
                radius=32 * ctx.ss, fill=(8, 11, 20, 220),
                outline=col + (220,), width=max(1, int(3 * ctx.ss)))
            ctx.text((540, 273), label, 44, col + (255,), spacing=2)
    else:
        name = cast[idxs[0] % len(cast)].name.upper()[:18]
        ctx.text((540, 58), name, 44, GOLD_TXT + (255,), spacing=6)
        ctx.text((540, 150), f"{int(value)} {unit}" if unit == "M"
                 else f"STEP {int(value)} / {count}", 92, WHITE + (255,))
    # caption pill (never in music-only)
    if format_has_captions(fmt) and getattr(scene, "narration", ""):
        chunk = caption_chunk(scene.narration, progress)
        if chunk:
            accent = accent_word(scene.narration)
            lines, size = caption_lines(ctx, chunk, max_w=920)
            line_h = int(size * 1.28)
            pill_h = line_h * len(lines) + 36
            total = max(ctx.text_w(l, size) for l in lines)
            y = 1768 - pill_h / 2          # pill bottom inside safe area
            x0 = max(24, 540 - total / 2 - 34)
            x1 = min(W - 24, 540 + total / 2 + 34)
            ctx.d.rounded_rectangle(
                [x0 * ctx.ss, (y - pill_h / 2) * ctx.ss,
                 x1 * ctx.ss, (y + pill_h / 2) * ctx.ss],
                radius=26 * ctx.ss, fill=(4, 6, 12, 185),
                outline=(244, 183, 64, 90), width=max(1, int(2 * ctx.ss)))
            ly = y - line_h * (len(lines) - 1) / 2
            for line in lines:
                words = line.split()
                widths = [ctx.text_w(w + " ", size) for w in words]
                x = 540 - (sum(widths) - ctx.text_w(" ", size)) / 2
                for w, ww in zip(words, widths):
                    col = GOLD_TXT if w.strip(".,!?").lower() == accent \
                        else WHITE
                    ctx.text((x, ly), w, size, col + (255,), anchor="lm")
                    x += ww
                ly += line_h


# ---------------------------------------------------------------- render
_TOKEN_KINDS = {"cap": "cap", "band": "band", "scarf": "scarf",
                "hat": "cap", "bow": "band", "glasses": "band",
                "flower": "band", "tie": "scarf"}


def render_growth_frame(cast, scene, t, width=576, height=1024,
                        labels=False, zoom=1.0, progress=0.0, palette=None,
                        previous_direction=None):
    """One Drawn-to-Growth-style frame from a generic scene plan."""
    from PIL import Image, ImageDraw
    index = int(getattr(scene, "scene_index", 0) or 0)
    count = int(getattr(scene, "scene_count", 1) or 1)
    energy = scene_energy(scene, index, count)
    theme = scene_theme(scene, index, count)
    fmt = caption_format(getattr(scene, "caption_format", None),
                         captions=bool(getattr(scene, "captions", False)))
    duration = max(0.5, float(getattr(scene, "duration", 0) or 4.0) + 0.9)
    tableau = count > 1 and index == count - 1 and theme == "warm"
    warm = seg(progress, 0.15, 0.9) if theme == "warm" else 0.0
    ss = clamp(width / W * 1.3, 0.5, 1.25)
    sky_top = mix(INK, (16, 18, 34), warm)
    sky_bot = mix(INK2, (58, 42, 38), warm)
    ctx = _Ctx(ss, sky_top, sky_bot)
    direction = -1 if getattr(scene, "direction", 1) < 0 else 1
    action = scene.action or "stand"
    # ground travel matched to gait cadence/stride (parallax speed)
    if action == "run":
        cam_d = t * (520 + 420 * energy) * direction
    elif action in ("walk", "carry", "hold"):
        cam_d = t * 190 * direction
    else:
        cam_d = t * 26 * direction
    _backdrop(ctx, scene, t, cam_d, warm, energy)
    idxs = scene.figures or [0]
    gy = 1480 if len(idxs) == 1 else 1420
    fig_h = 560 if len(idxs) == 1 else 500
    positions = {}
    layer = Image.new("RGBA", (ctx.cw, ctx.ch), (0, 0, 0, 0))
    lctx = _Ctx.__new__(_Ctx)
    lctx.ss, lctx.cw, lctx.ch = ss, ctx.cw, ctx.ch
    lctx.img = layer
    lctx.d = ImageDraw.Draw(layer, "RGBA")
    shadows = []
    for n, fi in enumerate(idxs):
        fig = cast[fi % len(cast)]
        x = 540 if len(idxs) == 1 else 345 + 390 * n / max(1, len(idxs) - 1)
        # locomotion: hero holds frame, rival drifts by energy gap
        if len(idxs) >= 2 and action in ("run", "walk", "carry", "hold"):
            x += (0 if n == 0 else (0.5 - energy) * 160) * direction
        positions[fi] = x
        pose = action_pose(action, t + n * 0.37, energy if n == 0
                           else clamp(energy * 0.82))
        if getattr(scene, "expression", "") == "sad":
            pose.gaze = -1.0 if action == "run" else 0.3
            pose.head_dy += 0.015
        color = WHITE if n == 0 else GREY
        token = tuple(fig.color) if n == 0 else mix(tuple(fig.color),
                                                    (90, 90, 100), 0.35)
        draw_figure(lctx, x, gy + (28 if n else 0), fig_h * fig.scale,
                    color, pose, facing=direction, token=token,
                    token_kind=_TOKEN_KINDS.get(fig.accessory, "cap"),
                    shoe=TEAL if n == 0 else None)
        shadows.append((x, fig_h * 0.30))
        if getattr(scene, "prop", "") and n == 0:
            _prop(ctx, scene.prop, x + direction * fig_h * 0.22,
                  gy - fig_h * 0.42, fig_h, t)
    _composite(ctx, layer, gy + 28, shadows)
    shots = shot_list(duration, len(idxs), energy)

    def focus_x(focus):
        if focus < 0 or not positions:
            return 540
        return list(positions.values())[min(focus, len(positions) - 1)] + 36

    scale, cx, cy = camera_at(shots, t, focus_x)
    if tableau:
        scale, cx, cy = 1.2, 540, 1040
    img = ctx.finish(width, height, cam_scale=scale * max(0.8, zoom),
                     cam_cx=cx, cam_cy=cy)
    # HUD after camera move: always readable / in safe area
    if getattr(scene, "hud", True):
        hud_ctx = _Ctx.__new__(_Ctx)
        hud_ctx.ss = width / W
        hud_ctx.cw, hud_ctx.ch = width, height
        hud_ctx.img = img.convert("RGB")
        hud_ctx.d = ImageDraw.Draw(hud_ctx.img, "RGBA")
        _hud(hud_ctx, cast, scene, t, progress, index, count, fmt, tableau)
        img = hud_ctx.img
    return img


def _prop(ctx, prop, x, y, h, t):
    """Simple token prop in the hero's hand (generic, story-derived)."""
    gold = GOLD + (255,)
    if prop == "umbrella":
        ctx.line([(x, y + h * 0.18), (x, y - h * 0.30)], (200, 205, 220, 255), 7)
        ctx.d.pieslice([(x - h * 0.30) * ctx.ss, (y - h * 0.52) * ctx.ss,
                        (x + h * 0.30) * ctx.ss, (y - h * 0.08) * ctx.ss],
                       start=180, end=360, fill=(198, 52, 48, 255))
    elif prop in ("lamp", "lantern"):
        _glow(ctx, x, y, h * 0.30, (244, 183, 64), 0.35)
        ctx.ellipse([x - h * 0.05, y - h * 0.07, x + h * 0.05, y + h * 0.07],
                    fill=gold)
    elif prop == "ball":
        ctx.ellipse([x - h * 0.09, y - h * 0.09, x + h * 0.09, y + h * 0.09],
                    fill=(198, 52, 48, 255))
    elif prop == "book":
        ctx.rect([x - h * 0.09, y - h * 0.12, x + h * 0.09, y + h * 0.02],
                 fill=(45, 196, 182, 255))
    elif prop in ("basket", "bag", "box", "pot", "watering_can"):
        ctx.poly([(x - h * 0.11, y - h * 0.04), (x + h * 0.11, y - h * 0.04),
                  (x + h * 0.08, y + h * 0.12), (x - h * 0.08, y + h * 0.12)],
                 fill=(176, 116, 62, 255))
    elif prop == "kite":
        kx, ky = x + h * 0.3, y - h * 0.55 + math.sin(t * 2) * 14
        ctx.line([(x, y), (kx, ky)], (220, 226, 240, 200), 3)
        ctx.poly([(kx, ky - h * 0.14), (kx + h * 0.10, ky),
                  (kx, ky + h * 0.18), (kx - h * 0.10, ky)], fill=gold)
    elif prop == "stick":
        ctx.line([(x, y - h * 0.05), (x + h * 0.06, y + h * 0.42)],
                 (176, 140, 90, 255), 9)


def render_poster(cast, scene, title, tagline="", width=1080, height=1920):
    """9:16 poster/thumbnail: big hero, title with gold accent word."""
    from PIL import Image, ImageDraw
    index = int(getattr(scene, "scene_index", 0) or 0)
    count = int(getattr(scene, "scene_count", 1) or 1)
    energy = max(0.55, scene_energy(scene, index, count))
    ctx = _Ctx(1.0, mix(INK, (16, 18, 34), 0.4), mix(INK2, (58, 42, 38), 0.5))
    _backdrop(ctx, scene, 1.2, 300, 0.45, energy)
    layer = Image.new("RGBA", (ctx.cw, ctx.ch), (0, 0, 0, 0))
    lctx = _Ctx.__new__(_Ctx)
    lctx.ss, lctx.cw, lctx.ch = 1.0, ctx.cw, ctx.ch
    lctx.img = layer
    lctx.d = ImageDraw.Draw(layer, "RGBA")
    fig = cast[0]
    pose = action_pose(scene.action or "run", 0.42, energy)
    draw_figure(lctx, 540, 1520, 760, WHITE, pose, facing=1,
                token=tuple(fig.color),
                token_kind=_TOKEN_KINDS.get(fig.accessory, "cap"), shoe=TEAL)
    _composite(ctx, layer, 1520, [(540, 230)])
    title = str(title or "Tiny Stories. Big Motivation.").strip()
    accent = accent_word(title)
    words = title.upper().split()
    lines, line = [], ""
    for w in words:
        if line and ctx.text_w(line + " " + w, 118) > 940:
            lines.append(line)
            line = w
        else:
            line = (line + " " + w).strip()
    if line:
        lines.append(line)
    y = 240
    for line in lines[:4]:
        line_words = line.split()
        widths = [ctx.text_w(w + " ", 118) for w in line_words]
        x = 540 - (sum(widths) - ctx.text_w(" ", 118)) / 2
        for w, ww in zip(line_words, widths):
            col = GOLD_TXT if w.strip(".,!?").lower() == accent else WHITE
            ctx.text((x, y), w, 118, col + (255,), anchor="lm")
            x += ww
        y += 136
    if tagline:
        ctx.text((540, 1760), str(tagline).upper(), 44,
                 (214, 224, 240, 255), spacing=8)
    return ctx.finish(width, height)


# ------------------------------------------------------------------ score
def score_plan(segments, prev_energy=None):
    """Activeness arc -> per-segment music direction (testable, pure).

    segments: [{duration, energy, theme}].  A sharp energy drop is a
    falter (stutter + dissonant dip + half-time drag); a sharp rise is
    a comeback (riser + full-tempo return); low energy is heartbeat;
    a warm final segment resolves on piano/pad.
    """
    plan = []
    prev = prev_energy
    for i, segm in enumerate(segments):
        energy = clamp(float(segm.get("energy", 0.5)))
        theme = segm.get("theme", "drive")
        if theme == "warm" and i == len(segments) - 1:
            kind = "warm_tableau"
        elif prev is not None and energy < prev - 0.3:
            kind = "falter"
        elif prev is not None and energy > prev + 0.3 and energy > 0.65:
            kind = "comeback"
        elif energy < 0.28:
            kind = "heartbeat"
        elif energy < 0.55:
            kind = "tentative"
        else:
            kind = "driving"
        plan.append({"duration": max(0.3, float(segm.get("duration", 3.0))),
                     "energy": energy, "theme": theme, "kind": kind,
                     "bpm": bpm_for_energy(energy)})
        prev = energy
    return plan


def render_score(path, segments, sample_rate=48000, prev_energy=None):
    """Procedural score matched to scene activeness/theme. No samples."""
    import wave
    import numpy as np
    plan = score_plan(segments, prev_energy=prev_energy)
    total = sum(p["duration"] for p in plan)
    sr = sample_rate
    out = np.zeros((int(total * sr) + sr // 2, 2))
    rng = np.random.default_rng(20270101)

    def add(y, at, pan=0.0):
        i = int(at * sr)
        j = min(len(out), i + len(y))
        if j <= i or i < 0:
            return
        segm = y[:j - i]
        out[i:j, 0] += segm * math.sqrt(max(0.0, (1 - pan) / 2)) * math.sqrt(2)
        out[i:j, 1] += segm * math.sqrt(max(0.0, (1 + pan) / 2)) * math.sqrt(2)

    def tone(freq, dur, vol=0.2, kind="piano"):
        n = max(1, int(dur * sr))
        t = np.arange(n) / sr
        if kind == "pad":
            y = np.sin(2 * np.pi * freq * t) \
                + 0.35 * np.sin(2 * np.pi * freq * 1.004 * t) \
                + 0.18 * np.sin(4 * np.pi * freq * t)
            env = np.minimum(1, t / 0.45) \
                * np.minimum(1, np.maximum(0, dur - t) / 0.45)
        elif kind == "bass":
            y = np.sin(2 * np.pi * freq * t) \
                + 0.32 * np.sin(4 * np.pi * freq * t)
            env = np.minimum(1, t / 0.012) * np.exp(-t * 2.6)
        else:
            y = np.sin(2 * np.pi * freq * t) \
                + 0.42 * np.sin(4 * np.pi * freq * t) \
                + 0.16 * np.sin(6 * np.pi * freq * t)
            env = np.minimum(1, t / 0.01) * np.exp(-t * 2.4)
        return y * env * vol

    def kick(vol=0.5):
        n = int(0.22 * sr)
        t = np.arange(n) / sr
        f = 145 * np.exp(-t * 26) + 48
        return np.sin(np.cumsum(2 * np.pi * f / sr)) * np.exp(-t * 13) * vol

    def noise_hit(dur, vol, decay):
        n = int(dur * sr)
        t = np.arange(n) / sr
        noise = np.convolve(rng.standard_normal(n), np.ones(5) / 5,
                            mode="same")
        return noise * np.exp(-t * decay) * vol

    def heartbeat(vol=0.42):
        y = np.zeros(int(0.42 * sr))
        for off, v in ((0, 1.0), (0.17, 0.62)):
            n = int(0.16 * sr)
            t = np.arange(n) / sr
            f = 68 * np.exp(-t * 18) + 42
            i = int(off * sr)
            y[i:i + n] += np.sin(np.cumsum(2 * np.pi * f / sr)) \
                * np.exp(-t * 16) * v
        return y * vol

    # Dm Bb F C -- race/warm progression; frustrated variant swaps in A.
    chords = [(73.42, [293.66, 349.23, 440.0]),
              (58.27, [293.66, 349.23, 466.16]),
              (87.31, [349.23, 440.0, 523.25]),
              (130.81, [329.63, 392.0, 523.25])]

    def driving_bar(t0, bpm, root, chord, inten, thin=False, syncopate=False):
        beat = 60.0 / bpm
        bar = beat * 4
        for cn in chord:
            add(tone(cn / 2, bar, 0.045 * (0.4 + 0.6 * inten), "pad"),
                t0, pan=-0.15)
        for b in range(4):
            bt = t0 + b * beat
            add(kick(0.46 * inten), bt)
            if b in (1, 3):
                add(noise_hit(0.16, 0.30 * inten, 24), bt, pan=0.08)
            steps = 4 if inten > 0.75 and not thin else 2
            for s in range(steps):
                add(noise_hit(0.045, 0.055 * inten
                              * (1.0 if s % 2 == 0 else 0.65), 95),
                    bt + s * beat / steps, pan=0.25 if s % 2 else -0.25)
        for s8 in range(8):
            if thin and s8 % 2 == 1:
                continue
            bt = t0 + s8 * beat / 2 \
                + (beat * 0.18 if syncopate and s8 % 2 == 1 else 0)
            add(tone(root, beat * 0.44, 0.20 * inten, "bass"), bt)
        pat = [0, 1, 2, 1, 2, 1, 0, 1, 0, 1, 2, 1, 2, 1, 2, 1]
        for s16, ci in enumerate(pat):
            if thin and s16 % 2 == 1:
                continue
            bt = t0 + s16 * beat / 4 \
                + (beat * 0.12 if syncopate and s16 % 4 == 2 else 0)
            add(tone(chord[ci] * (2 if s16 in (6, 14) else 1), beat * 1.3,
                     0.075 * (0.35 + 0.65 * inten)),
                bt, pan=-0.3 if s16 % 2 == 0 else 0.3)

    cursor = 0.0
    for i, p in enumerate(plan):
        dur, kind, energy = p["duration"], p["kind"], p["energy"]
        end = cursor + dur
        if kind == "heartbeat":
            root, chord = chords[i % 4]
            for cn in chord:
                add(tone(cn / 2, dur, 0.04, "pad"), cursor, pan=-0.1)
            t = cursor + 0.06
            while t < end - 0.4:
                add(heartbeat(0.40), t)
                add(tone(chord[2] * 2, 0.7, 0.05), t + 0.1, pan=0.2)
                t += 1.05
        elif kind == "falter":
            for j, off in enumerate((0.0, 0.23, 0.40)):
                if cursor + off < end:
                    add(kick(0.40 - 0.09 * j), cursor + off)
            for j, freq in enumerate((440.0, 415.3, 392.0, 370.0)):
                add(tone(freq, 0.55, 0.085), cursor + 0.05 + j * 0.19,
                    pan=0.25 - 0.15 * j)
            add(tone(155.56, min(1.4, dur), 0.10, "pad"), cursor + 0.8,
                pan=-0.15)
            add(tone(146.83, min(1.4, dur), 0.09, "pad"), cursor + 0.8,
                pan=0.15)
            t = cursor + 0.95
            while t < end - 0.2:      # half-time drag while activeness falls
                add(kick(0.32), t)
                t += 0.77
        elif kind == "warm_tableau":
            t = cursor
            bar_i = 0
            while t < end - 0.3:
                root, chord = chords[bar_i % 4]
                bar = min(2.4, end - t)
                for cn in chord:
                    add(tone(cn / 2, bar, 0.05, "pad"), t, pan=-0.12)
                for j, cn in enumerate(chord):
                    add(tone(cn * 2, 1.1, 0.055), t + j * 0.42,
                        pan=-0.2 + 0.2 * j)
                add(tone(root * 2, bar, 0.06, "bass"), t)
                t += bar
                bar_i += 1
        else:
            bpm = 156.0 if kind in ("driving", "comeback") and energy > 0.85 \
                else float(p["bpm"])
            if kind == "comeback":
                # riser + snare roll into the full-tempo return
                riser_t = max(cursor, end - min(dur, 1.6))
                for j in range(14):
                    add(noise_hit(0.09, 0.05 + 0.012 * j, 40),
                        riser_t + j * 0.07)
                for j, freq in enumerate((293.66, 349.23, 440.0, 587.33)):
                    add(tone(freq * 2, 0.5, 0.06), riser_t + j * 0.18,
                        pan=0.12)
            bar = 60.0 / bpm * 4
            t, bar_i = cursor, 0
            inten = 0.92 if kind in ("driving", "comeback") else 0.55
            while t < end - 0.1:
                root, chord = chords[bar_i % 4]
                driving_bar(t, bpm, root, chord, inten=inten,
                            thin=(kind == "tentative"),
                            syncopate=(p["theme"] == "tense"
                                       and kind == "tentative"))
                t += bar
                bar_i += 1
        cursor = end
    out = out[:int(total * sr)]
    peak = float(np.max(np.abs(out))) if out.size else 0.0
    if peak > 0.92:
        out *= 0.92 / peak
    # gentle fade in/out so segment joins never click
    fade = min(int(0.03 * sr), len(out) // 2)
    if fade > 0:
        ramp = np.linspace(0, 1, fade)[:, None]
        out[:fade] *= ramp
        out[-fade:] *= ramp[::-1]
    pcm = (np.clip(out, -1, 1) * 32767).astype("<i2")
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(sr)
        wav.writeframes(pcm.tobytes())
    return {"path": str(path), "duration": total, "plan": plan,
            "peak": round(peak, 3)}


def mix_score(narration_wav, score_wav, out_wav, score_gain=0.32):
    """Duck the score under narration (or pass score alone if no voice).

    Both inputs are 48kHz stereo 16-bit WAV (the stick pipeline's
    narration slice format).  Returns the output path.
    """
    import wave
    import numpy as np

    def read(path):
        with wave.open(str(path), "rb") as wav:
            frames = wav.readframes(wav.getnframes())
            channels, rate = wav.getnchannels(), wav.getframerate()
        data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768
        if channels == 1:
            data = np.repeat(data[:, None], 2, axis=1)
        else:
            data = data.reshape(-1, channels)[:, :2]
        return data, rate

    score, rate = read(score_wav)
    if narration_wav:
        voice, _ = read(narration_wav)
        n = max(len(voice), len(score))
        mixed = np.zeros((n, 2), dtype=np.float32)
        mixed[:len(voice)] += voice
        # sidechain-style duck: score dips where voice is present
        env = np.zeros(n, dtype=np.float32)
        env[:len(voice)] = np.max(np.abs(voice), axis=1)
        window = max(1, rate // 20)
        kernel = np.ones(window, dtype=np.float32) / window
        env = np.convolve(env, kernel, mode="same")
        duck = 1.0 - 0.65 * np.clip(env * 3.0, 0, 1)
        mixed[:len(score)] += score * (score_gain * duck[:len(score)])[:, None]
    else:
        mixed = score * 0.9
    peak = float(np.max(np.abs(mixed))) if mixed.size else 0.0
    if peak > 0.95:
        mixed *= 0.95 / peak
    pcm = (np.clip(mixed, -1, 1) * 32767).astype("<i2")
    with wave.open(str(out_wav), "wb") as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm.tobytes())
    return str(out_wav)
