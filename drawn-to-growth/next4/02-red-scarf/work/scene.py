"""Story #2 (next4) — Who Returned the Red Scarf? MUSIC ONLY, near-textless.
Dark glow-silhouette winter stage; red scarf = only saturated colour.
Hero glowing white, small figure pale, passer-by grey. ~38s, 1080x1920@30.
Beats per first5-v2-stories.md #3. No narration, no captions; moral at end.
"""
import math
import numpy as np
from PIL import Image, ImageDraw
from engine import *
from engine import _seg_draw

DUR = 38.0
FIG_H = 482
SMALL_H = 300          # ~0.62x
TALL_H = 438           # grown
GREY_H = 472
GROUND = 1440
BENCH_X = 620          # bench centre; small sits here, hero later same spot
SEAT_Y = 1286   # seat height 154px ~ shin length: seated knees ~90deg, feet flat
SCARF = (216, 38, 44)  # THE accent
SCARF_D = (168, 26, 34)
SCARF_TXT = (238, 84, 88)
PALE = (196, 206, 222)     # small figure
LAMP = (255, 222, 170)

MORAL = "Kindness always finds its way back."
MORAL_T = 34.15
TAGLINE = "Tiny Stories. Big Motivation."

# ---------------- helpers ----------------
def track(t, keys):
    """Smoothstep interpolation through (t, value) keys."""
    if t <= keys[0][0]: return keys[0][1]
    if t >= keys[-1][0]: return keys[-1][1]
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if t0 <= t <= t1:
            return lerp(v0, v1, seg(t, t0, t1))
    return keys[-1][1]

def blend(p1, p2, t):
    p = Pose()
    for a in ("hip_h", "hip_dx", "lean", "head_dx", "head_dy", "gaze", "shoulder_dy", "alpha"):
        setattr(p, a, lerp(getattr(p1, a), getattr(p2, a), t))
    p.feet = [(lerp(p1.feet[i][0], p2.feet[i][0], t), lerp(p1.feet[i][1], p2.feet[i][1], t)) for i in range(2)]
    p.hands = [(lerp(p1.hands[i][0], p2.hands[i][0], t), lerp(p1.hands[i][1], p2.hands[i][1], t)) for i in range(2)]
    p.shoulder_dx = [lerp(p1.shoulder_dx[i], p2.shoulder_dx[i], t) for i in range(2)]
    p.shoulder_dy_i = [lerp(p1.shoulder_dy_i[i], p2.shoulder_dy_i[i], t) for i in range(2)]
    if getattr(p1, 'knees', None) and getattr(p2, 'knees', None):
        p.knees = [(lerp(p1.knees[i][0], p2.knees[i][0], t), lerp(p1.knees[i][1], p2.knees[i][1], t)) for i in range(2)]
    elif getattr(p2, 'knees', None) and t > 0.5:
        p.knees = p2.knees
    elif getattr(p1, 'knees', None) and t <= 0.5:
        p.knees = p1.knees
    p.knee_bend = p2.knee_bend if t > 0.5 else p1.knee_bend
    p.elbow_bend = p2.elbow_bend if t > 0.5 else p1.elbow_bend
    return p

def walk_pose(t, rate=0.55, speed=0.22, phase0=0.0):
    return gait_pose(t * rate + phase0, speed)

def crossed(p, amt=1.0):
    """Arms crossed hugging chest (coat pulled tight / cold)."""
    tgt = [(-0.04, 0.235), (0.155, 0.195)]
    p.hands = [(lerp(p.hands[i][0], tgt[i][0], amt), lerp(p.hands[i][1], tgt[i][1], amt)) for i in range(2)]
    p.elbow_bend = [1, 1]
    return p

def sit_pose(hands=None, lean=0.06, gaze=1.0, hip_h=0.405, head_dy=0.0):
    p = Pose(); p.hip_h = hip_h; p.lean = lean; p.gaze = gaze; p.head_dy = head_dy
    p.shoulder_dy = 0.255
    # hips on seat, thighs horizontal on seat, knees ~90deg, shins vertical,
    # feet flat under knees (far leg slightly tucked for depth)
    p.knees = [(0.235, 0.015), (0.285, 0.0)]
    p.feet = [(0.235, hip_h), (0.285, hip_h)]
    p.knee_bend = [-1, -1]
    p.hands = hands if hands else [(0.10, 0.30), (0.20, 0.29)]
    p.elbow_bend = [1, 1]
    return p

def shiver(t, amp):
    return math.sin(t * 39.0) * 2.4 * amp + math.sin(t * 27.0 + 1.3) * 1.4 * amp

def shiver_lines(ctx, x, y, amp, t):
    if amp <= 0.05: return
    for i, dy in enumerate((-70, -18, 36)):
        for sgn in (-1, 1):
            xx = x + sgn * (78 + 8 * math.sin(t * 31 + i))
            ctx.line([(xx, y + dy - 12), (xx + sgn * 5, y + dy), (xx, y + dy + 12)],
                     fill=(205, 220, 245, int(105 * amp)), width=3)

def breath(ctx, hx, hy, facing, t, rate=0.42, strength=1.0, phase=0.0):
    """Periodic breath puffs from in front of the face."""
    cyc = ((t * rate + phase) % 1.0)
    if cyc > 0.62: return
    k = cyc / 0.62
    for j in range(3):
        kk = clamp(k - j * 0.13)
        if kk <= 0: continue
        px = hx + facing * (34 + 88 * kk)
        py = hy + 14 - 26 * kk + j * 7
        r = 9 + 30 * kk
        a = int(74 * strength * (1 - kk) * seg(kk, 0, 0.18))
        if a > 3:
            ctx.ellipse([px - r, py - r * 0.72, px + r, py + r * 0.72],
                        fill=(222, 233, 248, a))

# ---------------- scarf ----------------
def _ribbon(d, pts, width, color, alpha=255):
    """Wavy ribbon polygon along pts with fringe at the end."""
    left, right = [], []
    for i, (x, y) in enumerate(pts):
        if i < len(pts) - 1:
            dx, dy = pts[i + 1][0] - x, pts[i + 1][1] - y
        else:
            dx, dy = x - pts[i - 1][0], y - pts[i - 1][1]
        dl = math.hypot(dx, dy) or 1.0
        nx, ny = -dy / dl, dx / dl
        w = width / 2 * (1.0 - 0.25 * i / max(1, len(pts) - 1))
        left.append((x + nx * w, y + ny * w))
        right.append((x - nx * w, y - ny * w))
    poly = left + right[::-1]
    d.polygon([(x * SS, y * SS) for x, y in poly], fill=color + (alpha,))
    # fringe at tip
    ex, ey = pts[-1]; px, py = pts[-2]
    dx, dy = ex - px, ey - py; dl = math.hypot(dx, dy) or 1.0
    ux, uy = dx / dl, dy / dl; nx, ny = -uy, ux
    for s in (-0.8, -0.4, 0.0, 0.4, 0.8):
        bx, by = ex + nx * s * width * 0.42, ey + ny * s * width * 0.42
        d.line([(bx * SS, by * SS), ((bx + ux * 20) * SS, (by + uy * 20) * SS)],
               fill=color + (alpha,), width=max(2, int(4.5 * SS)))

def neck_band(d, nx, ny, h, facing, alpha=255, dy=0.0):
    """Wrap band hugging the neck (always in contact)."""
    w = h * 0.078; hh = h * 0.052
    pts = [(nx - w, ny - hh * 0.4 + dy), (nx + w * 0.92, ny - hh + dy),
           (nx + w, ny + hh * 0.55 + dy), (nx - w * 0.88, ny + hh + dy)]
    d.polygon([(x * SS, y * SS) for x, y in pts], fill=SCARF + (alpha,))
    d.line([(pts[3][0] * SS, pts[3][1] * SS), (pts[2][0] * SS, pts[2][1] * SS)],
           fill=SCARF_D + (alpha,), width=max(2, int(5 * SS)))

def scarf_worn(d, head, h, facing, t, tail=1.0, alpha=255, lift=0.0):
    """Band + fluttering tail behind the neck."""
    nx, ny = head[0] - facing * h * 0.012, head[1] + h * 0.128 - lift
    if tail > 0.03:
        L = h * 0.46 * tail
        pts = []
        for i in range(7):
            k = i / 6
            pts.append((nx - facing * (h * 0.04 + L * k),
                        ny + h * 0.045 + math.sin(t * 5.2 - k * 4.4) * 17 * k
                        + h * 0.16 * k * k - lift * k))
        _ribbon(d, pts, h * 0.078, SCARF, alpha)
    neck_band(d, nx, ny, h, facing, alpha)
    return nx, ny

def scarf_wrapped(d, head, h, facing, t, alpha=255, tail=1.0):
    """Two wraps + tail down the chest."""
    nx, ny = head[0] - facing * h * 0.012, head[1] + h * 0.128
    if tail > 0.03:
        pts = []
        for i in range(6):
            k = i / 5
            pts.append((nx + facing * h * 0.055 + math.sin(t * 3.4 + k * 3.0) * 7 * k,
                        ny + h * 0.05 + h * 0.25 * tail * k))
        _ribbon(d, pts, h * 0.082, SCARF, alpha)
    neck_band(d, nx, ny + h * 0.045, h, facing, alpha)
    neck_band(d, nx, ny - h * 0.012, h, facing, alpha)
    return nx, ny

# ---------------- set ----------------
def season(t):
    """0 winter -> 1 spring-ish -> 0 winter again (18.6-23.5)."""
    if t < 18.8: return 0.0
    if t < 20.6: return seg(t, 18.8, 20.6)
    if t < 21.7: return 1.0
    if t < 23.4: return 1.0 - seg(t, 21.7, 23.4)
    return 0.0

def backdrop(ctx, t, seas, par):
    # distant rooftops / fence silhouettes, slow parallax with camera cx
    off = -par * 0.06
    for i, (bx, bw, bh) in enumerate([(-80, 300, 250), (250, 240, 190), (720, 320, 275), (1010, 260, 205)]):
        x = bx + off
        ctx.rect([x, GROUND - 120 - bh, x + bw, GROUND - 120], fill=(15, 20, 34, 255))
        ctx.poly([(x - 14, GROUND - 120 - bh), (x + bw / 2, GROUND - 120 - bh - 72),
                  (x + bw + 14, GROUND - 120 - bh)], fill=(12, 16, 28, 255))
        for wy in range(2):
            for wx in range(3):
                if (i + wy + wx) % 2 == 0:
                    ctx.rect([x + 36 + wx * (bw - 80) / 2, GROUND - 120 - bh + 44 + wy * 78,
                              x + 58 + wx * (bw - 80) / 2, GROUND - 120 - bh + 72 + wy * 78],
                             fill=(255, 222, 170, int(52 * (1 - 0.5 * seas))))
    # fence line
    fo = -par * 0.14
    for k in range(-1, 12):
        x = fo + k * 104
        ctx.rect([x, GROUND - 168, x + 9, GROUND - 92], fill=(24, 31, 48, 255))
    ctx.rect([0, GROUND - 150, W, GROUND - 143], fill=(24, 31, 48, 255))
    ctx.rect([0, GROUND - 112, W, GROUND - 105], fill=(22, 29, 45, 255))
    # moon / pale sun disc, rises a touch in spring
    mx, my = 872 + off * 0.5, 330 - 60 * seas
    paste_glow(ctx, mx, my, 190, (205, 222, 248), 0.20 + 0.10 * seas)
    ctx.ellipse([mx - 44, my - 44, mx + 44, my + 44], fill=(226, 235, 248, 235))

def ground(ctx, t, seas):
    snow_col = mix((168, 182, 205), (96, 108, 128), seas)
    ctx.rect([0, GROUND, W, H], fill=mix((20, 26, 42), (30, 36, 50), seas) + (255,))
    # snow field with soft drifts (fades back in spring)
    a = int(235 * (1 - 0.55 * seas))
    ctx.poly([(0, GROUND + 6), (220, GROUND - 8), (520, GROUND + 4), (820, GROUND - 10),
              (W, GROUND + 2), (W, GROUND + 130), (0, GROUND + 130)], fill=snow_col + (a,))
    ctx.rect([0, GROUND + 128, W, H], fill=mix((52, 64, 88), (40, 48, 64), seas) + (255,))
    # sparkle / texture
    rng = np.random.default_rng(9)
    for i in range(70):
        x, y = rng.random() * W, GROUND + 12 + rng.random() * 190
        tw = 0.5 + 0.5 * math.sin(t * 2.4 + i * 2.7)
        ctx.ellipse([x - 2, y - 1, x + 2, y + 1],
                    fill=(240, 246, 255, int((40 + 90 * tw) * (1 - 0.6 * seas))))
    # path sheen under bench
    paste_glow(ctx, BENCH_X, GROUND + 60, 430, (190, 208, 235), 0.13)

def tree(ctx, t, seas):
    tx, ty = 938, GROUND + 4
    col = (26, 32, 48, 255)
    branches = []
    def branch(x, y, ang, ln, w, depth):
        x2, y2 = x + math.cos(ang) * ln, y + math.sin(ang) * ln
        ctx.line([(x, y), (x2, y2)], fill=col, width=w)
        branches.append((x2, y2, depth))
        if depth <= 0: return
        branch(x2, y2, ang - 0.42, ln * 0.72, max(2, w * 0.66), depth - 1)
        branch(x2, y2, ang + 0.36, ln * 0.74, max(2, w * 0.66), depth - 1)
        if depth > 2:
            branch(x2, y2, ang - 0.05, ln * 0.62, max(2, w * 0.55), depth - 1)
    branch(tx, ty, -math.pi / 2 + 0.06, 300, 30, 4)
    # snow resting on branch ends (winter) / pale first leaves (spring)
    rng = np.random.default_rng(4)
    for (x, y, depth) in branches:
        if depth <= 2:
            if seas < 0.85:
                ctx.ellipse([x - 10, y - 6, x + 10, y + 1],
                            fill=(214, 226, 242, int(150 * (1 - seas))))
            if seas > 0.12:
                for j in range(3):
                    lx = x + (rng.random() - 0.5) * 56
                    ly = y + (rng.random() - 0.5) * 44
                    r = 6 + rng.random() * 7
                    # desaturated grey-green: red stays the only saturated colour
                    ctx.ellipse([lx - r, ly - r * 0.7, lx + r, ly + r * 0.7],
                                fill=(126, 148, 132, int(215 * seas)))
    # fallen leaves drifting in late spring
    if 0.4 < seas:
        for i in range(14):
            k = ((t * 0.14 + i * 0.173) % 1.0)
            x = tx - 40 - k * 330 + math.sin(t * 1.8 + i * 3) * 30
            y = 760 + k * 640
            ctx.ellipse([x - 7, y - 4, x + 7, y + 4],
                        fill=(126, 148, 132, int(170 * seas * (1 - k * 0.4))))

def lamp(ctx, t, seas):
    lx = 168
    ctx.rect([lx - 7, 742, lx + 7, GROUND + 4], fill=(30, 38, 56, 255))
    ctx.poly([(lx - 46, 742), (lx + 46, 742), (lx + 26, 700), (lx - 26, 700)],
             fill=(34, 43, 62, 255))
    flick = 0.92 + 0.08 * math.sin(t * 13.0) * math.sin(t * 3.7)
    paste_glow(ctx, lx, 768, 300, LAMP, (0.34 - 0.14 * seas) * flick)
    ctx.ellipse([lx - 24, 744, lx + 24, 792], fill=(255, 238, 205, 255))
    # pool of light on snow
    ctx.ellipse([lx - 215, GROUND - 16, lx + 215, GROUND + 52],
                fill=(255, 226, 180, int(30 * flick * (1 - 0.5 * seas))))

def bench(ctx, front=True):
    col = (38, 47, 68, 255); col_d = (26, 33, 50, 255)
    x0, x1 = BENCH_X - 268, BENCH_X + 268
    if not front:   # backrest slats (behind sitters)
        for i, yy in enumerate((SEAT_Y - 158, SEAT_Y - 106, SEAT_Y - 54)):
            ctx.rect([x0, yy, x1, yy + 30], fill=col if i % 2 == 0 else col_d)
            ctx.rect([x0, yy, x1, yy + 7], fill=(214, 226, 242, 190))  # snow on slat
        for xx in (x0 + 16, x1 - 30):
            ctx.rect([xx, SEAT_Y - 172, xx + 14, SEAT_Y + 6], fill=col_d)
        return
    # seat slats + legs + armrests: drawn BEFORE all figures, so seat sits
    # UNDER thighs/buttocks and bench legs behind shins; standing figures
    # are fully in front of the bench (no slat crosses torso/legs)
    ctx.rect([x0 - 8, SEAT_Y, x1 + 8, SEAT_Y + 26], fill=col)
    ctx.rect([x0 - 8, SEAT_Y, x1 + 8, SEAT_Y + 8], fill=(220, 231, 245, 205))
    for xx in (x0 + 26, x1 - 44):
        ctx.rect([xx, SEAT_Y + 26, xx + 18, GROUND + 2], fill=col_d)
        ctx.rect([xx - 8, GROUND - 6, xx + 26, GROUND + 4], fill=col_d)
    for xx in (x0 - 4, x1 - 12):
        ctx.rect([xx, SEAT_Y - 92, xx + 16, SEAT_Y + 4], fill=col_d)
        ctx.rect([xx - 16, SEAT_Y - 104, xx + 34, SEAT_Y - 88], fill=col)
        ctx.rect([xx - 16, SEAT_Y - 104, xx + 34, SEAT_Y - 97], fill=(220, 231, 245, 190))

def cup(ctx, x, y, t, steam=1.0, alpha=255):
    ctx.poly([(x - 21, y - 16), (x + 21, y - 16), (x + 16, y + 18), (x - 16, y + 18)],
             fill=(228, 233, 240, alpha))
    ctx.rect([x - 21, y - 16, x + 21, y - 9], fill=(120, 96, 78, alpha))  # muted drink
    ctx.d.arc([(x + 14) * SS, (y - 10) * SS, (x + 38) * SS, (y + 12) * SS],
              start=270, end=90, fill=(228, 233, 240, alpha), width=int(6 * SS))
    if steam > 0:
        for j, dx in enumerate((-8, 8)):
            pts = [(x + dx + math.sin(t * 3.2 + j * 2.1 + k * 1.6) * 6,
                    y - 22 - k * 13) for k in range(4)]
            ctx.line(pts, fill=(230, 240, 252, int(120 * steam)), width=4)

def smile(d, head, h, facing, amt=1.0):
    if amt <= 0.03: return
    r = h / 9.1
    ex, ey = head[0] + facing * r * 0.52, head[1] + r * 0.05
    mx, my = head[0] + facing * r * 0.42, head[1] + r * 0.42
    d.arc([(mx - r * 0.34) * SS, (my - r * 0.30) * SS, (mx + r * 0.34) * SS, (my + r * 0.34) * SS],
          start=15, end=125, fill=(12, 14, 22, int(255 * amt)), width=max(2, int(h * 0.014 * SS)))

def coat(d, x, gy, h, pose, facing):
    """Grey coat pulled tight: trapezoid over torso + crossed arm lines."""
    hip = (x + pose.hip_dx * h * facing, gy - pose.hip_h * h)
    sh = (hip[0] + pose.lean * h * facing, hip[1] - pose.shoulder_dy * h)
    w_top, w_bot = h * 0.064, h * 0.090
    pts = [(sh[0] - w_top, sh[1] - h * 0.02), (sh[0] + w_top, sh[1] - h * 0.02),
           (hip[0] + w_bot, hip[1] + h * 0.145), (hip[0] - w_bot, hip[1] + h * 0.145)]
    d.polygon([(px * SS, py * SS) for px, py in pts], fill=(104, 112, 128, 255))
    d.line([(sh[0] * SS, sh[1] * SS), (hip[0] * SS, (hip[1] + h * 0.145) * SS)],
           fill=(78, 86, 102, 255), width=max(2, int(5 * SS)))
    # crossed forearms over the coat
    for (hx, hy), col in zip(pose.hands, [(120, 128, 144, 255), GREY + (255,)]):
        hand = (sh[0] + hx * h * facing, sh[1] + hy * h)
        elbow = (sh[0] - facing * h * 0.10, sh[1] + h * 0.24)
        _seg_draw(d, elbow, hand, h * 0.055, h * 0.045, col)

# ---------------- timeline positions ----------------
def hero_x(t):
    return track(t, [(0, -140), (2.0, -90), (4.4, 265), (6.8, 345), (9.2, 448),
                     (15.8, 448), (18.6, 1210), (23.4, -110), (25.9, 505),
                     (26.7, 578), (38, 578)])
def grey_x(t):
    return track(t, [(0, -260), (4.3, -190), (6.9, 1220), (33.7, -150),
                     (35.0, 290), (36.2, 690), (37.4, 1040), (38.1, 1260)])
def small_x(t):
    return track(t, [(0, BENCH_X), (14.7, BENCH_X), (15.15, 700), (16.3, 1230), (38, 1230)])
def tall_x(t):
    return track(t, [(0, 1230), (28.9, 880), (29.6, 812), (32.6, 818), (33.5, 822), (38, 822)])

EVENTS = []
# soft snow steps while walking/running (audio sync)
for (t0, t1, rate) in [(2.1, 4.3, 1.1), (4.5, 6.7, 1.35), (6.9, 9.1, 1.05),
                       (15.1, 16.2, 2.1), (16.0, 18.4, 1.1), (23.6, 25.8, 0.95),
                       (34.0, 37.8, 1.05)]:
    tt = t0
    while tt < t1:
        EVENTS.append((round(tt, 2), "step")); tt += 1.0 / rate
EVENTS += [(0.2, "wind"), (9.6, "scarf"), (13.9, "chime_soft"),
           (29.75, "chime"), (32.15, "cup"), (34.55, "cup_clink"), (34.2, "chime_soft")]

# ---------------- camera shot list ----------------
# (t, scale, cx, cy) framing change every ~2-2.5s, close-ups on the beats
SHOTS = [
    (0.0, 1.95, 615, 1120), (2.0, 1.88, 605, 1120),    # hook CU: shivering small
    (2.7, 1.14, 540, 1090), (4.4, 1.16, 545, 1090),    # wide: hero enters, scarf
    (5.1, 1.34, 560, 1105), (6.9, 1.36, 575, 1105),    # grey walks past
    (7.6, 1.52, 545, 1100), (9.2, 1.58, 550, 1095),    # hero stops, approaches
    (9.9, 1.86, 545, 1085), (12.4, 1.90, 550, 1080),   # unwind + wrap CU
    (13.1, 1.62, 600, 1095), (14.9, 1.58, 625, 1100),  # shiver stops, smile
    (15.6, 1.30, 630, 1100), (17.2, 1.28, 695, 1105),  # small runs off, hero cold
    (18.1, 1.14, 545, 1085), (19.6, 1.16, 545, 1085),  # hero exits, empty bench
    (20.3, 1.42, 720, 1010), (21.9, 1.46, 735, 1005),  # seasons: tree CU, first leaf
    (22.6, 1.16, 540, 1085), (23.9, 1.18, 540, 1085),  # snow again, wide
    (24.6, 1.44, 520, 1100), (26.2, 1.50, 545, 1100),  # older hero returns, sits
    (26.9, 1.84, 600, 1090), (29.0, 1.88, 605, 1085),  # CU: alone, colder
    (29.7, 1.95, 620, 1075), (31.4, 1.92, 630, 1075),  # reversal CU: scarf settles
    (32.1, 1.34, 640, 1095), (33.6, 1.30, 640, 1100),  # pull back: taller + cups
    (34.3, 1.36, 640, 1095), (38.0, 1.40, 640, 1105),  # tableau + moral
]
def camera(t):
    if t <= SHOTS[0][0]: return SHOTS[0][1], SHOTS[0][2], SHOTS[0][3]
    if t >= SHOTS[-1][0]: return SHOTS[-1][1], SHOTS[-1][2], SHOTS[-1][3]
    for (t0, s0, x0, y0), (t1, s1, x1, y1) in zip(SHOTS, SHOTS[1:]):
        if t0 <= t <= t1:
            k = seg(t, t0, t1)
            return lerp(s0, s1, k), lerp(x0, x1, k), lerp(y0, y1, k)

# ---------------- HUD (after camera; moral only) ----------------
from PIL import ImageDraw as _ID, ImageFont as _IF
_hfonts = {}
def _hf(size, weight="ExtraBold"):
    k = (size, weight)
    if k not in _hfonts:
        _hfonts[k] = _IF.truetype(FONT_DIR + f"NotoSans-Condensed{weight}.ttf", size)
    return _hfonts[k]
def _ht(d, xy, s, size, fill, anchor="mm", spacing=0, weight="ExtraBold"):
    f = _hf(size, weight)
    if spacing:
        ws = [d.textlength(ch, font=f) for ch in s]
        tot = sum(ws) + spacing * (len(s) - 1); x = xy[0] - tot / 2
        for ch, w in zip(s, ws):
            d.text((x + 2, xy[1] + 2), ch, font=f, fill=(0, 0, 0, 190), anchor="lm")
            d.text((x, xy[1]), ch, font=f, fill=fill, anchor="lm"); x += w + spacing
        return tot
    d.text((xy[0] + 2, xy[1] + 2), s, font=f, fill=(0, 0, 0, 190), anchor=anchor)
    d.text(xy, s, font=f, fill=fill, anchor=anchor)
    return d.textlength(s, font=f)

def hud(img, t):
    if t < MORAL_T: return img
    d = _ID.Draw(img, "RGBA")
    for i in range(60):
        d.rectangle([0, i * 10, W, i * 10 + 10], fill=(3, 5, 10, int(168 * (1 - i / 60))))
    lines = ["Kindness always", "finds its way back."]
    shown = int((t - MORAL_T) / 0.26) + 1; idx = 0; y = 292
    for line in lines:
        ws = line.split(); f = _hf(94)
        widths = [d.textlength(w + " ", font=f) for w in ws]
        total = sum(widths) - d.textlength(" ", font=f); x = 540 - total / 2
        for w, ww in zip(ws, widths):
            if idx < shown:
                a = seg(t, MORAL_T + idx * 0.26, MORAL_T + idx * 0.26 + 0.3)
                col = SCARF_TXT if w == "Kindness" else (250, 252, 254)
                _ht(d, (x, y), w, 94, col + (int(255 * a),), anchor="lm")
            x += ww; idx += 1
        y += 114
    if t > 36.15:
        a = seg(t, 36.15, 36.7)
        _ht(d, (540, 574), TAGLINE.upper(), 42, (214, 224, 240, int(255 * a)), spacing=8, weight="Bold")
        _ht(d, (540, 630), "DRAWN TO GROWTH", 34, MUTED + (int(235 * a),), spacing=10, weight="Bold")
    return img

# ---------------- frame ----------------
def frame(t, hud_on=True):
    seas = season(t)
    warm = seg(t, 29.4, 34.5)                      # emotional warmth at return
    sky_top = mix(mix((6, 9, 18), (26, 38, 60), seas), (14, 14, 30), warm * 0.5)
    sky_bot = mix(mix((16, 24, 42), (66, 86, 112), seas), (52, 38, 40), warm * 0.55)
    ctx = Ctx(sky_top, sky_bot)
    cam_s, cam_cx, cam_cy = camera(t)
    par = cam_cx - 540
    if warm > 0:
        paste_glow(ctx, BENCH_X, 1180, 720, (255, 205, 150), 0.20 * warm)
    # stars (winter night)
    rng = np.random.default_rng(21)
    for i in range(80):
        x, y, r = rng.random() * W, rng.random() * 620, 0.8 + rng.random() * 1.7
        a = int(95 * (1 - seas) * (0.5 + 0.5 * math.sin(t * 1.4 + i * 2.3)))
        if a > 4:
            ctx.ellipse([x - r, y - r, x + r, y + r], fill=(212, 226, 250, a))
    backdrop(ctx, t, seas, par)
    ground(ctx, t, seas)
    tree(ctx, t, seas)
    lamp(ctx, t, seas)
    snow_amt = (1 - seas) * (1 - 0.35 * warm)
    if snow_amt > 0.04:
        particles(ctx, t, "snow", int(95 * snow_amt), (0, 0, W, H), seed=3,
                  color=(232, 240, 252), speed=0.85)

    hx, gx, sx, tx_ = hero_x(t), grey_x(t), small_x(t), tall_x(t)

    bench(ctx, front=False)
    bench(ctx, front=True)   # seat/legs/armrests UNDER sitters, behind standers
    # seat contact shadow/compression under seated hips
    for _sx, _on in ((BENCH_X, t < 14.6), (578, t > 26.2), (822, t > 33.0)):
        if _on:
            ctx.ellipse([_sx - 86, SEAT_Y - 4, _sx + 96, SEAT_Y + 16],
                        fill=(10, 14, 24, 110))
    # ---- grey passer-by in tableau: in front of bench, behind seated pair ----
    if t >= 33.6 and gx > -160:
        p = crossed(walk_pose(t, 0.52, 0.20, 0.3)); p.gaze = 1.0; p.lean += 0.05
        layer, ld = figure_layer()
        draw_figure(ld, gx + shiver(t, 0.5), 1362, 372, (104, 112, 128), p, facing=1)
        coat(ld, gx, 1362, 372, p, 1)
        composite_figure(ctx, layer, 1362, glow=0.05, reflect=0.10, shadow_x=[(gx, 80)])


    # ---- taller figure (reversal): fully in front of bench ----
    tall_head = None; tall_hands = None
    if t >= 28.9:
        sit_k = seg(t, 32.7, 33.5)
        stand = walk_pose(t, 0.5, 0.18, 0.15) if t < 29.7 else stand_pose(
            lean=0.10, hands=[(0.42, 0.06), (0.36, 0.16)], feet=[(-0.14, 0.54), (0.16, 0.54)])
        if 29.7 <= t < 31.6:      # placing the scarf, hands at hero's neck
            stand.hands = [(0.34, -0.02), (0.30, 0.10)]; stand.lean = 0.14
        elif 31.6 <= t < 32.7:    # picks up cups, offers one
            k = seg(t, 31.6, 32.2)
            stand.hands = [(lerp(0.34, 0.26, k), lerp(-0.02, 0.30, k)),
                           (lerp(0.30, 0.14, k), lerp(0.10, 0.32, k))]
            k2 = seg(t, 32.2, 32.7)
            stand.hands = [(lerp(stand.hands[0][0], 0.36, k2), lerp(stand.hands[0][1], 0.04, k2)),
                           stand.hands[1]]
        stand.gaze = 1.0
        seated = sit_pose(hands=[(0.12, 0.26), (0.28, 0.03)], lean=0.05, gaze=-0.7, hip_h=0.352)
        p = blend(stand, seated, sit_k)
        gy = GROUND
        layer, ld = figure_layer()
        tall_head, _, joints = draw_figure(ld, tx_, gy, TALL_H, PALE, p, facing=-1)
        tall_hands = [joints[("arm", 0)][1], joints[("arm", 1)][1]]
        if t >= 33.5:
            smile(ld, tall_head, TALL_H, -1, seg(t, 33.5, 34.2))
        composite_figure(ctx, layer, GROUND, glow=0.34, reflect=0.20,
                         shadow_x=[(tx_, 95)] if sit_k < 0.5 else None)

    # ---- small figure (first half) ----
    small_head = None
    if t < 16.4:
        shiv = (1 - seg(t, 13.2, 14.0)) if t > 9 else 1.0
        if t < 14.6:
            p = sit_pose(hands=[(0.16, 0.20), (0.05, 0.24)], lean=0.13, gaze=0.5,
                         hip_h=0.42, head_dy=0.035)
            p = crossed(p, 0.85)
            gy = SEAT_Y + 0.42 * SMALL_H
            stand_k = seg(t, 14.15, 14.6)
            if stand_k > 0:
                sp = stand_pose(lean=0.03, hands=[(-0.15, 0.18), (0.17, 0.16)],
                                feet=[(-0.12, 0.54), (0.15, 0.54)])
                p = blend(p, sp, stand_k); gy = lerp(gy, GROUND, stand_k)
        else:
            p = gait_pose(t * 1.05, 0.62); p.gaze = 1.0; gy = GROUND
            shiv = 0.0
        xx = sx + shiver(t, shiv)
        layer, ld = figure_layer()
        small_head, _, _ = draw_figure(ld, xx, gy, SMALL_H, PALE, p, facing=1)
        wrap_k = seg(t, 10.6, 13.0)
        if wrap_k > 0 and t < 14.55:
            scarf_wrapped(ld, small_head, SMALL_H, 1, t, alpha=int(255 * wrap_k))
        elif t >= 14.55:
            scarf_worn(ld, small_head, SMALL_H, 1, t, tail=0.95)
        if t > 13.4:
            smile(ld, small_head, SMALL_H, 1, seg(t, 13.4, 14.1))
        composite_figure(ctx, layer, GROUND, glow=0.30, reflect=0.18,
                         shadow_x=[(sx, 78)] if t > 14.4 else None)
        shiver_lines(ctx, sx, SEAT_Y - 120, shiv * (1 - seg(t, 14.1, 14.6)), t)
        if t < 14.2:
            breath(ctx, small_head[0], small_head[1], 1, t, strength=0.9, phase=0.2)

    # ---- hero ----
    hero_head = None; hero_hands = None
    hero_visible = hx > -170 and hx < 1250 and not (18.8 < t < 23.35)
    if hero_visible:
        older = seg(t, 23.4, 24.0)
        if t < 9.2:
            p = walk_pose(t, 0.55, 0.22)
            p.gaze = lerp(1.0, 0.55, seg(t, 4.4, 6.0))
            stop = seg(t, 6.8, 9.2)          # slows to a standstill watching
            p = blend(p, stand_pose(lean=0.04, hands=[(-0.15, 0.19), (0.17, 0.17)],
                                    feet=[(-0.13, 0.54), (0.16, 0.54)]), stop)
            p.gaze = lerp(p.gaze, 0.8, stop)
            gy = GROUND; shiv = 0.25
        elif t < 15.8:
            # unwind + wrap: hands rise to own neck, then reach to small
            reach = seg(t, 9.9, 11.0); wrap = seg(t, 11.0, 13.2)
            hands = [(lerp(-0.15, 0.10, reach), lerp(0.19, -0.10, reach)),
                     (lerp(0.17, 0.22, reach), lerp(0.17, -0.06, reach))]
            hands = [(lerp(hands[0][0], 0.33, wrap), lerp(hands[0][1], 0.03, wrap)),
                     (lerp(hands[1][0], 0.37, wrap), lerp(hands[1][1], 0.13, wrap))]
            settle = seg(t, 13.15, 13.95)
            hands = [(lerp(hands[0][0], -0.14, settle), lerp(hands[0][1], 0.20, settle)),
                     (lerp(hands[1][0], 0.16, settle), lerp(hands[1][1], 0.18, settle))]
            p = stand_pose(lean=lerp(0.04, 0.13, wrap) * (1 - settle * 0.6),
                           hands=hands, feet=[(-0.13, 0.54), (0.16, 0.54)])
            p.gaze = 0.85; p.head_dy = 0.02 * wrap
            gy = GROUND; shiv = 0.2 + 0.8 * seg(t, 13.4, 15.2)
        elif t < 18.8:
            p = crossed(walk_pose(t, 0.55, 0.20, 0.2)); p.lean += 0.06; p.gaze = 0.7
            gy = GROUND; shiv = 1.0
        elif t < 26.7:
            p = walk_pose(t, 0.46, 0.16, 0.1)
            p.lean += 0.085; p.head_dy = 0.045; p.shoulder_dy = 0.235; p.hip_h -= 0.018
            p = crossed(p, 0.9); p.gaze = 0.45
            sit_k = seg(t, 25.9, 26.7)
            if sit_k > 0:
                sp = sit_pose(hands=[(0.14, 0.22), (0.04, 0.26)], lean=0.15,
                              gaze=0.35, head_dy=0.05, hip_h=0.319)
                sp = crossed(sp, 0.9)
                p = blend(p, sp, sit_k)
            gy = GROUND; shiv = 1.0
        else:
            # seated; scarf arrives, hands uncross, takes cup, toast
            uncross = seg(t, 29.9, 30.9)
            p = sit_pose(hands=[(0.14, 0.22), (0.04, 0.26)], lean=0.15,
                         gaze=0.35, head_dy=0.05, hip_h=0.319)
            p = crossed(p, 0.9 * (1 - uncross))
            p.lean = lerp(0.15, 0.06, seg(t, 30.2, 31.4))
            p.head_dy = lerp(0.05, 0.0, seg(t, 30.2, 31.4))
            p.gaze = lerp(0.35, 0.9, seg(t, 30.2, 31.6))
            take = seg(t, 32.3, 33.0)
            toast = seg(t, 33.9, 34.55)
            hands = [(lerp(p.hands[0][0], 0.10, take), lerp(p.hands[0][1], 0.28, take)),
                     (lerp(p.hands[1][0], 0.34, take), lerp(p.hands[1][1], 0.06, take))]
            hands[1] = (lerp(hands[1][0], 0.31, toast), lerp(hands[1][1], 0.0, toast))
            p.hands = hands
            gy = GROUND
            shiv = 1.0 - seg(t, 29.9, 31.2)
        xx = hx + shiver(t, shiv * (0.55 if t < 15.8 else 1.0))
        layer, ld = figure_layer()
        hero_head, _, joints = draw_figure(ld, xx, gy, FIG_H, WHITE, p, facing=1)
        hero_hands = [joints[("arm", 0)][1], joints[("arm", 1)][1]]
        # hero scarf states
        if t < 15.8:
            tail = 1.0 - seg(t, 9.9, 12.6)          # unwinds away
            band_a = int(255 * (1 - seg(t, 11.4, 13.0)))
            if band_a > 4:
                scarf_worn(ld, hero_head, FIG_H, 1, t, tail=tail, alpha=band_a)
        elif t >= 29.2:
            settle = seg(t, 29.35, 30.6)
            lift = (1 - settle) * 150
            scarf_worn(ld, hero_head, FIG_H, 1, t,
                       tail=0.85 * settle * (1 - 0.62 * seg(t, 33.4, 34.2)),
                       alpha=int(255 * seg(t, 29.35, 29.9)), lift=lift)
            if t > 33.5:
                smile(ld, hero_head, FIG_H, 1, seg(t, 33.8, 34.5))
        composite_figure(ctx, layer, GROUND, glow=0.62, reflect=0.30,
                         shadow_x=[(hx, 105)] if gy >= GROUND - 2 else None)
        if t >= 15.8:
            shiver_lines(ctx, hx, gy - FIG_H * 0.62, shiv, t)
            breath(ctx, hero_head[0], hero_head[1], 1, t, strength=0.95, phase=0.55)
        # ribbon in transit hero -> small while wrapping
        if 10.4 < t < 13.4 and small_head is not None:
            k = seg(t, 10.4, 12.2)
            a = (hero_head[0] + 30, hero_head[1] + 52)
            b = (small_head[0] - 6, small_head[1] + 44)
            pts = []
            for i in range(9):
                u = i / 8 * k
                pts.append((lerp(a[0], b[0], u),
                            lerp(a[1], b[1], u) - math.sin(u * math.pi) * 30
                            + math.sin(t * 4.5 + u * 6) * 8))
            layer2, ld2 = figure_layer()
            _ribbon(ld2, pts, 25, SCARF, int(255 * (1 - seg(t, 12.8, 13.4))))
            composite_figure(ctx, layer2, GROUND, glow=0.45, reflect=0.0, shadow=False)

    # ---- grey passer-by (first pass, foreground) ----
    if t < 7.4 and gx > -180:
        p = crossed(walk_pose(t, 0.62, 0.27, 0.3)); p.gaze = 1.0; p.lean += 0.055
        p.head_dy = 0.03
        layer, ld = figure_layer()
        gh, _, _ = draw_figure(ld, gx + shiver(t, 0.45), GROUND, GREY_H, GREY, p, facing=1)
        coat(ld, gx, GROUND, GREY_H, p, 1)
        composite_figure(ctx, layer, GROUND, glow=0.14, reflect=0.20, shadow_x=[(gx, 100)])
        breath(ctx, gh[0], gh[1], 1, t, strength=0.55, phase=0.1)

    # ---- shared scarf between hero and taller (tableau) ----
    if t >= 33.4 and hero_head is not None and tall_head is not None:
        k = seg(t, 33.4, 34.2)
        a = (hero_head[0] + 8, hero_head[1] + FIG_H * 0.135)
        b = (tall_head[0] - 8, tall_head[1] + TALL_H * 0.135)
        pts = [(lerp(a[0], b[0], u / 8),
                lerp(a[1], b[1], u / 8) + math.sin(u / 8 * math.pi) * 74
                + math.sin(t * 2.6 + u) * 3) for u in range(9)]
        layer, ld = figure_layer()
        _ribbon(ld, pts, 27, SCARF, int(255 * k))
        neck_band(ld, b[0], b[1], TALL_H, -1, int(255 * k))
        composite_figure(ctx, layer, GROUND, glow=0.40, reflect=0.0, shadow=False)

    # ---- cups: on bench -> taller hands -> hero hand / toast ----
    if t >= 28.9:
        bench_cups = [(838, SEAT_Y - 20), (884, SEAT_Y - 20)]
        pick = seg(t, 31.7, 32.25)
        if tall_hands is not None:
            c1 = (lerp(bench_cups[0][0], tall_hands[0][0], pick),
                  lerp(bench_cups[0][1], tall_hands[0][1] - 6, pick))
            c2 = (lerp(bench_cups[1][0], tall_hands[1][0], pick),
                  lerp(bench_cups[1][1], tall_hands[1][1] - 6, pick))
            give = seg(t, 32.35, 33.0)
            if hero_hands is not None and give > 0:
                c1 = (lerp(c1[0], hero_hands[1][0] + 8, give),
                      lerp(c1[1], hero_hands[1][1] - 8, give))
            cup(ctx, c2[0], c2[1], t, steam=0.9)
            cup(ctx, c1[0], c1[1], t, steam=0.9)
        # warm sparkle at toast
        if 34.5 < t < 35.6:
            particles(ctx, t, "spark", 26, (560, 980, 860, 1250), seed=8,
                      color=(255, 226, 180), speed=1.0)

    # foreground snow (bigger, faster = parallax) + dust motes in lamp light
    if snow_amt > 0.04:
        particles(ctx, t, "snow", int(34 * snow_amt), (0, 0, W, H), seed=17,
                  color=(240, 246, 255), speed=1.7)
    particles(ctx, t, "dust", 30, (0, 480, W, 1760), seed=5,
              color=(255, 232, 200) if warm > 0.4 else (205, 220, 245), speed=0.5)

    img = ctx.finish(cam_scale=cam_s, cam_cx=cam_cx, cam_cy=cam_cy, vignette=0.52)
    return hud(img, t) if hud_on else img

if __name__ == "__main__":
    print("dur", DUR, "events", len(EVENTS))
    for tt in (0, 3, 5.5, 8, 11.5, 14.5, 17, 20.5, 25, 28, 30.5, 33, 36):
        print(tt, "hero", round(hero_x(tt)), "grey", round(grey_x(tt)),
              "small", round(small_x(tt)), "tall", round(tall_x(tt)),
              "season", round(season(tt), 2), "cam", [round(v, 2) for v in camera(tt)])
