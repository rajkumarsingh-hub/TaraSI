"""Story #4 (next4) — Nothing Grew. Why Keep Watering? (captions+music, wordless)
Split soil cross-section: grey digs his seed up, glowing white hero waters.
One accent: green (shoot/flower/moral keyword) — only saturated colour.
Beats/captions/moral per task + first5-v2-stories.md #5. ~37s.
"""
import math
import numpy as np
from PIL import Image, ImageDraw
from engine import *

DUR = 37.0
GY = 1000                 # soil surface
SOIL_BOT = 1640
FIG_H = 482
SEED_G = (385, GY + 108)  # grey (digging) plot, left
SEED_H = (855, GY + 108)  # hero (watering) plot, right
GREEN = (64, 205, 110)
GREEN_TXT = (110, 235, 150)
GREEN_D = (34, 140, 78)
POSTER = False

CAPTIONS = [  # (t_start, text, accent_word)
    (0.0, "Two seeds.", "seeds"),
    (2.0, "Day one.", None),
    (4.0, "He dug his up...", "dug"),
    (6.5, '"Growing yet?"', "Growing"),
    (9.5, "Day seven. Nothing.", "Nothing"),
    (12.5, "He dug again.", "again"),
    (15.5, "The other just watered.", "watered"),
    (18.5, "Day fourteen. Still nothing.", "nothing"),
    (22.0, "They laughed at him.", "laughed"),
    (25.0, "But underground...", "underground"),
    (28.0, "something was happening.", "happening"),
]
MORAL = "Roots grow before results show."
MORAL_T = 33.0
TAGLINE = "Tiny Stories. Big Motivation."

# dig windows (grey) and pour windows (hero; last one is grey tableau)
DIGS = [(0.0, 3.6), (12.5, 14.0), (23.2, 24.6)]
POURS_H = [(2.2, 4.2), (7.5, 9.5), (10.6, 11.6), (15.8, 18.2),
           (19.0, 20.4), (23.0, 24.8), (25.8, 27.6)]
POUR_G_TABLEAU = (34.9, 36.6)

EVENTS = []
for (a, b) in DIGS:                      # shovel contact each stroke
    tt = a + 0.32
    while tt < b:
        EVENTS.append((tt, "dig")); tt += 0.9
for (a, b) in POURS_H + [POUR_G_TABLEAU]:
    EVENTS.append((a + 0.15, "pour"))
EVENTS += [(7.6, "pat"), (15.3, "pat"), (20.6, "laugh"), (21.3, "laugh"),
           (24.85, "crumble"), (28.62, "pop"), (31.7, "chime"),
           (33.1, "chime"), (34.6, "pat")]

def day_at(t):
    if t < 9.5: return 1
    if t < 12.5: return int(round(lerp(1, 7, seg(t, 9.5, 12.3))))
    if t < 17.4: return 7
    if t < 18.5: return int(round(lerp(7, 14, seg(t, 17.4, 18.4))))
    if t < 24.8: return 14
    if t < 25.9: return int(round(lerp(14, 21, seg(t, 24.8, 25.8))))
    return 21

def root_growth(t):
    g = 0.28 * seg(t, 10.0, 12.5)
    g += 0.30 * seg(t, 15.8, 18.5)
    g += 0.27 * seg(t, 19.0, 25.0)
    g += 0.15 * seg(t, 25.0, 28.4)
    return clamp(g)

# ---------------- pose helpers (template blend) ----------------
def blend(p1, p2, t):
    p = Pose()
    for k in ("hip_h", "hip_dx", "lean", "head_dx", "head_dy", "gaze", "shoulder_dy"):
        setattr(p, k, lerp(getattr(p1, k), getattr(p2, k), t))
    p.feet = [(lerp(p1.feet[i][0], p2.feet[i][0], t),
               lerp(p1.feet[i][1], p2.feet[i][1], t)) for i in range(2)]
    p.hands = [(lerp(p1.hands[i][0], p2.hands[i][0], t),
                lerp(p1.hands[i][1], p2.hands[i][1], t)) for i in range(2)]
    p.shoulder_dx = [lerp(p1.shoulder_dx[i], p2.shoulder_dx[i], t) for i in range(2)]
    p.shoulder_dy_i = [lerp(p1.shoulder_dy_i[i], p2.shoulder_dy_i[i], t) for i in range(2)]
    p.knee_bend = p2.knee_bend if t > 0.5 else p1.knee_bend
    p.elbow_bend = p2.elbow_bend if t > 0.5 else p1.elbow_bend
    return p

def P(hip_h=0.54, lean=0.03, shoulder_dy=0.26, feet=None, hands=None,
      gaze=1.0, head_dx=0.02, head_dy=0.0):
    p = Pose(); p.hip_h = hip_h; p.lean = lean; p.shoulder_dy = shoulder_dy
    p.gaze = gaze; p.head_dx = head_dx; p.head_dy = head_dy
    if feet: p.feet = feet
    if hands: p.hands = hands
    return p

STAND_FEET = [(-0.14, 0.54), (0.17, 0.54)]
KNEEL1_FEET = [(-0.24, 0.30), (0.20, 0.30)]   # back knee down, front foot planted
KNEEL2_FEET = [(-0.27, 0.29), (-0.18, 0.30)]  # both knees down, feet behind

def shoulder_world(x, gy, h, pose, facing=1):
    hip = (x + pose.hip_dx * h * facing, gy - pose.hip_h * h)
    return (hip[0] + pose.lean * h * facing, hip[1] - pose.shoulder_dy * h), hip

def hands_world(x, gy, h, pose, facing=1):
    sh, _ = shoulder_world(x, gy, h, pose, facing)
    return [(sh[0] + pose.hands[i][0] * h * facing,
             sh[1] + pose.hands[i][1] * h) for i in range(2)]

def set_hands_world(pose, x, gy, h, targets, facing=1):
    sh, _ = shoulder_world(x, gy, h, pose, facing)
    pose.hands = [((tx - sh[0]) * facing / h, (ty - sh[1]) / h)
                  for (tx, ty) in targets]
    return pose

# blade keyframes per dig stroke (u, dx from seed, dy from surface)
_BLADE = [(0.0, 58, -86), (0.32, 12, 34), (0.52, -34, -16),
          (0.74, -72, -64), (1.0, 58, -86)]
def blade_at(t, a):
    u = ((t - a) / 0.9) % 1.0
    for (u0, x0, y0), (u1, x1, y1) in zip(_BLADE, _BLADE[1:]):
        if u0 <= u <= u1:
            k = seg(u, u0, u1)
            return (SEED_G[0] + lerp(x0, x1, k), GY + lerp(y0, y1, k)), u
    return (SEED_G[0] + 58, GY - 86), u

def dig_pose(t, a, x):
    """Kneeling dig: hands placed ON the shovel shaft, blade contacts soil."""
    blade, u = blade_at(t, a)
    bob = math.sin(u * 2 * math.pi)
    p = P(hip_h=0.30 + 0.012 * bob, lean=0.30 + 0.07 * math.sin(u * 2 * math.pi - 0.6),
          shoulder_dy=0.19, feet=KNEEL1_FEET, gaze=1.0, head_dx=0.05, head_dy=0.035)
    d = (-0.50, -0.86)  # shaft direction blade -> handle
    near = (blade[0] + d[0] * 150, blade[1] + d[1] * 150)
    far = (blade[0] + d[0] * 232, blade[1] + d[1] * 232)
    set_hands_world(p, x, GY, FIG_H, [far, near])
    return p, blade

def water_pose(t, pour_k, x):
    sway = 0.012 * math.sin(t * 1.7)
    p = P(hip_h=0.30, lean=0.24 + 0.08 * pour_k + sway, shoulder_dy=0.20,
          feet=KNEEL1_FEET, gaze=1.0, head_dx=0.05, head_dy=0.03)
    cup = (x + 198 + 22 * pour_k, GY - 168 - 14 * pour_k + 5 * math.sin(t * 2.3))
    set_hands_world(p, x, GY, FIG_H,
                    [(x + 104, GY - 104), (cup[0] - 24, cup[1] + 28)])
    return p, cup

def grey_state(t):
    """returns pose, x, facing, props dict"""
    pr = {}
    if t < 3.6:
        p, blade = dig_pose(t, 0.0, 215); pr["shovel"] = blade
        return p, 215, 1, pr
    hold = P(hip_h=0.30, lean=0.17, shoulder_dy=0.22, feet=KNEEL1_FEET,
             hands=[(0.04, 0.27), (0.26, 0.10)], head_dx=0.07, head_dy=0.045)
    if t < 4.3:
        p, blade = dig_pose(3.55, 0.0, 215); pr["shovel"] = blade
        return blend(p, hold, seg(t, 3.6, 4.3)), 215, 1, pr
    if t < 5.7:  # squint at seed, head creeps closer
        hold.head_dx += 0.03 * seg(t, 4.3, 5.2)
        hold.hands[1] = (0.26 - 0.02 * seg(t, 4.3, 5.2), 0.10)
        pr["held_seed"] = 1.0
        return hold, 215, 1, pr
    shrug = P(hip_h=0.54, lean=-0.02, shoulder_dy=0.25,
              feet=[(-0.18, 0.54), (0.20, 0.54)],
              hands=[(-0.30, -0.13), (0.28, -0.10)], head_dy=-0.01)
    shrug.shoulder_dy_i = [-0.035, -0.035]
    if t < 7.0:
        pr["held_seed"] = 1.0
        return blend(hold, shrug, pulse(t, 5.7, 6.15, 6.55, 7.0)), 215, 1, pr
    plant = P(hip_h=0.29, lean=0.36, shoulder_dy=0.16, feet=KNEEL2_FEET,
              hands=[(0.10, 0.27), (0.19, 0.27)], head_dx=0.05, head_dy=0.04)
    if t < 8.3:  # rebury + pat
        pat = plant
        if t > 7.7:
            pat = blend(plant, P(hip_h=0.30, lean=0.26, shoulder_dy=0.19,
                                 feet=KNEEL2_FEET,
                                 hands=[(0.06, 0.25),
                                        (0.17, 0.24 + 0.045 * abs(math.sin((t - 7.7) * 11)))]),
                        seg(t, 7.7, 7.95))
        pr["held_seed"] = 1 - seg(t, 7.15, 7.65)
        return blend(shrug, pat, seg(t, 7.0, 7.45)), 215, 1, pr
    impatient = P(lean=0.01, feet=STAND_FEET,
                  hands=[(0.13, 0.10), (-0.05, 0.16)], head_dy=0.01)  # arms folded-ish
    impatient.hands[1] = (-0.05, 0.16 + 0.012 * math.sin(t * 6.0))    # finger tap
    impatient.feet = [(-0.14, 0.54), (0.17, 0.54 - 0.02 * abs(math.sin(t * 5.2)))]  # foot tap
    if t < 12.5:
        return blend(plant, impatient, seg(t, 8.3, 8.9)), lerp(215, 252, seg(t, 8.3, 8.9)), 1, pr
    if t < 14.0:
        p, blade = dig_pose(t, 12.5, 215); pr["shovel"] = blade
        return blend(impatient, p, seg(t, 12.5, 12.85)), lerp(252, 215, seg(t, 12.5, 12.85)), 1, pr
    if t < 15.0:  # holds smaller, drier seed; shakes head
        hold.head_dx = 0.05 + 0.025 * math.sin((t - 14.0) * 7.0)
        pr["held_seed"] = 0.72
        p0, _ = dig_pose(13.95, 12.5, 215)
        return blend(p0, hold, seg(t, 14.0, 14.45)), 215, 1, pr
    if t < 15.9:
        pr["held_seed"] = 0.72 * (1 - seg(t, 15.15, 15.6))
        return blend(hold, plant, seg(t, 15.0, 15.45)), 215, 1, pr
    if t < 20.3:
        return blend(plant, impatient, seg(t, 15.9, 16.5)), lerp(215, 262, seg(t, 15.9, 16.5)), 1, pr
    laugh = P(lean=-0.05, feet=[(-0.19, 0.54), (0.20, 0.54)],
              hands=[(0.03, 0.25), (0.34, 0.07)], head_dx=0.0)
    if t < 23.2:  # point + laugh: body shake, head bob, arm jabs
        k = seg(t, 20.3, 20.75) * (1 - seg(t, 22.85, 23.2))
        laugh.hip_h = 0.54 - 0.018 * abs(math.sin(t * 7.5)) * k
        laugh.head_dy = -0.035 * abs(math.sin(t * 7.5 + 0.6)) * k
        laugh.lean = -0.05 - 0.05 * k + 0.02 * math.sin(t * 7.5) * k
        laugh.hands[1] = (0.34, 0.07 + 0.03 * math.sin(t * 7.5) * k)
        pr["laugh"] = k
        return blend(impatient, laugh, seg(t, 20.3, 20.75)), lerp(262, 300, seg(t, 20.3, 20.75)), 1, pr
    if t < 24.6:
        p, blade = dig_pose(t, 23.2, 215); pr["shovel"] = blade
        return blend(laugh, p, seg(t, 23.2, 23.6)), lerp(300, 215, seg(t, 23.2, 23.6)), 1, pr
    slump = P(hip_h=0.30, lean=0.20, shoulder_dy=0.21, feet=KNEEL1_FEET,
              hands=[(0.02, 0.28), (0.19, -0.02)], head_dx=0.03, head_dy=0.07)
    if t < 25.7:  # seed crumbles in his hand
        pr["held_seed"] = 0.55 * (1 - seg(t, 24.85, 25.35))
        pr["crumble"] = seg(t, 24.85, 25.5)
        p0, _ = dig_pose(24.55, 23.2, 215)
        return blend(p0, slump, seg(t, 24.6, 25.05)), 215, 1, pr
    sit = P(hip_h=0.17, lean=0.12, feet=[(0.43, 0.17), (0.37, 0.17)],
            hands=[(-0.21, 0.15), (0.10, 0.16)], head_dy=0.06, gaze=0.5)
    if t < 31.9:  # sits by empty hole; lifts head at the shoot
        lift = seg(t, 28.9, 30.2)
        sit.head_dy = lerp(0.06, -0.015, lift); sit.lean = lerp(0.12, 0.05, lift)
        sit.gaze = lerp(0.5, 1.0, lift)
        return blend(slump, sit, seg(t, 25.7, 26.5)), lerp(215, 248, seg(t, 25.7, 26.5)), 1, pr
    if t < 34.9:  # rises, plants a new seed
        pr["held_seed"] = seg(t, 32.2, 32.7) * (1 - seg(t, 34.05, 34.55))
        p = blend(sit, plant, seg(t, 31.9, 32.9))
        return p, lerp(248, 215, seg(t, 31.9, 32.9)), 1, pr
    # tableau: waters his new seed
    pk = pulse(t, 34.9, 35.25, 36.35, 36.75)
    wp, cup = water_pose(t, pk, 215)
    pr["cup"] = cup; pr["pour"] = pk; pr["cup_target"] = SEED_G
    return blend(plant, wp, seg(t, 34.9, 35.3)), 215, 1, pr

def hero_state(t):
    pr = {}
    pour_k = 0.0
    for (a, b) in POURS_H:
        pour_k = max(pour_k, pulse(t, a, a + 0.35, b - 0.35, b))
    if t < 28.4:
        wp, cup = water_pose(t, pour_k, 648)
        calm = P(hip_h=0.30, lean=0.10, shoulder_dy=0.23, feet=KNEEL1_FEET,
                 hands=[(0.10, 0.24), (0.15, 0.25)], head_dx=0.04, head_dy=0.025)
        # cup in hand while pouring / just before; clasped calm otherwise
        near_pour = 0.0
        for (a, b) in POURS_H:
            near_pour = max(near_pour, pulse(t, a - 0.7, a - 0.25, b + 0.25, b + 0.8))
        if t < 2.2:
            near_pour = max(near_pour, seg(t, 0.0, 0.6))
        p = blend(calm, wp, clamp(near_pour))
        if near_pour > 0.25:
            pr["cup"] = cup; pr["pour"] = pour_k; pr["cup_target"] = SEED_H
        if 22.0 < t < 23.0:  # laughed at: head dips, then calm again
            p.head_dy += 0.045 * pulse(t, 22.0, 22.45, 22.7, 23.05)
        return p, 648, 1, pr
    wonder = P(hip_h=0.30, lean=0.20, shoulder_dy=0.21, feet=KNEEL1_FEET,
               hands=[(0.08, 0.20), (0.17, 0.10)], head_dx=0.06, head_dy=-0.01)
    if t < 33.0:
        wp, _ = water_pose(t, 0.0, 648)
        p = blend(wp, wonder, seg(t, 28.4, 29.2))
        p.hands[1] = (0.17, 0.10 - 0.05 * seg(t, 31.6, 32.6))  # reaches toward flower
        return p, 648, 1, pr
    kneel_flower = P(hip_h=0.30, lean=0.16, shoulder_dy=0.22, feet=KNEEL1_FEET,
                     hands=[(0.06, 0.26), (0.20, 0.02)], head_dx=0.06, head_dy=-0.005)
    return blend(wonder, kneel_flower, seg(t, 33.0, 33.8)), 648, 1, pr

# ---------------- roots (precomputed branching) ----------------
def _roots():
    """Segments with cumulative distance from seed: reveal is a contiguous
    draw-on (tips extend), never dotted/disconnected."""
    rng = np.random.default_rng(23)
    segs = []  # (p1, p2, width, dist_start, dist_end)
    def branch(x, y, ang, length, width, depth, dist0):
        steps = max(4, int(length / 30))
        px, py = x, y
        for i in range(steps):
            ang += rng.normal(0, 0.17)
            # gravity: steer gently downward, keep inside hero plot
            ang += (math.pi / 2 - ang) * 0.06
            nx = px + math.cos(ang) * (length / steps)
            ny = py + abs(math.sin(ang)) * (length / steps) * 0.94 + 4
            nx = clamp(nx, SEED_H[0] - 255, SEED_H[0] + 195)
            ny = min(ny, SOIL_BOT - 34)
            d0 = dist0 + length * i / steps
            segs.append(((px, py), (nx, ny), width * (1 - 0.5 * i / steps),
                         d0, d0 + length / steps))
            if depth < 3 and i in (1, steps // 2, steps - 2) and rng.random() < 0.9:
                side = 1 if rng.random() > 0.5 else -1
                branch(nx, ny, ang + side * rng.uniform(0.5, 0.85),
                       length * rng.uniform(0.40, 0.58), width * 0.60,
                       depth + 1, d0 + length / steps)
            px, py = nx, ny
    branch(SEED_H[0], SEED_H[1] + 16, math.pi / 2 + 0.10, 415, 9.0, 0, 0.0)
    branch(SEED_H[0] - 8, SEED_H[1] + 10, math.pi / 2 + 0.68, 275, 6.5, 0, 55.0)
    branch(SEED_H[0] + 8, SEED_H[1] + 10, math.pi / 2 - 0.66, 268, 6.5, 0, 55.0)
    branch(SEED_H[0] - 4, SEED_H[1] + 12, math.pi / 2 + 1.05, 215, 5.0, 1, 95.0)
    branch(SEED_H[0] + 4, SEED_H[1] + 12, math.pi / 2 - 1.02, 205, 5.0, 1, 95.0)
    return segs
ROOT_SEGS = _roots()
ROOT_MAXD = max(s[4] for s in ROOT_SEGS)

def draw_roots(ctx, t):
    g = root_growth(t)
    if g <= 0.01:
        return
    reach = g * ROOT_MAXD
    paste_glow(ctx, SEED_H[0], SEED_H[1] + 190, 330, (220, 245, 225), 0.16 * g)
    for (p1, p2, w, d0, d1) in ROOT_SEGS:
        if reach <= d0:
            continue
        k = clamp((reach - d0) / max(1.0, d1 - d0))
        end = (lerp(p1[0], p2[0], k), lerp(p1[1], p2[1], k))
        ctx.line([p1, end], fill=(238, 244, 238, 232), width=max(1.8, w))
        if k >= 1 and w < 4.5:  # root hairs on fine branches
            ctx.line([end, (end[0] + 8, end[1] + 12)], fill=(225, 235, 225, 80), width=1.6)
            ctx.line([end, (end[0] - 7, end[1] + 11)], fill=(225, 235, 225, 60), width=1.6)
        elif k < 1:  # glowing growing tip
            ctx.ellipse([end[0]-4.5, end[1]-4.5, end[0]+4.5, end[1]+4.5],
                        fill=(248, 253, 248, 235))

# ---------------- set ----------------
_rng = np.random.default_rng(11)
STARS = [(_rng.random(), _rng.random() * 0.26, 0.6 + _rng.random() * 1.5)
         for _ in range(80)]
SPECK = [(_rng.random(), _rng.random(), _rng.random()) for _ in range(340)]
GRASS = [(_rng.random(), 0.6 + _rng.random()) for _ in range(90)]

def backdrop(ctx, t):
    jump = max(pulse(t, 9.5, 10.0, 12.0, 12.5), pulse(t, 17.4, 17.8, 18.1, 18.5),
               pulse(t, 24.8, 25.2, 25.5, 25.9))
    for (sx, sy, r) in STARS:
        a = int(80 * (1 - 0.7 * jump) * (0.5 + 0.5 * math.sin(t * 1.2 + sx * 40)))
        if a > 4:
            ctx.ellipse([sx*W-r, sy*H-r, sx*W+r, sy*H+r], fill=(210, 225, 255, a))
    # sun arc during day jumps (pale, unsaturated); resting pale sun otherwise
    if jump > 0.03:
        for i in range(13):
            aa = math.pi * (1 - i / 12)
            x, y = 540 + 400 * math.cos(aa), 470 - 330 * math.sin(aa)
            ctx.ellipse([x-3, y-3, x+3, y+3], fill=(225, 232, 240, int(70 * jump)))
        ph = (t * 0.55) % 1.0
        aa = math.pi * (1 - ph)
        sx, sy = 540 + 400 * math.cos(aa), 470 - 330 * math.sin(aa)
        paste_glow(ctx, sx, sy, 120, (235, 240, 245), 0.35 * jump)
        ctx.ellipse([sx-26, sy-26, sx+26, sy+26], fill=(240, 244, 248, int(235 * jump)))
    else:
        paste_glow(ctx, 905, 215, 150, (220, 232, 245), 0.20)
        ctx.ellipse([905-30, 215-30, 905+30, 215+30], fill=(232, 238, 246, 205))
    # distant hills + fence (parallax layers vs camera)
    ctx.poly([(0, GY), (0, 880), (210, 812), (430, 872), (650, 800),
              (880, 866), (1080, 824), (1080, GY)], fill=(14, 19, 32, 255))
    ctx.poly([(0, GY), (0, 928), (300, 884), (560, 930), (820, 886),
              (1080, 922), (1080, GY)], fill=(18, 24, 40, 255))
    for fx in range(36, 1080, 118):
        if abs(fx - 540) < 40:
            continue
        ctx.rect([fx, GY - 96, fx + 9, GY], fill=(26, 33, 52, 255))
    ctx.rect([0, GY - 82, W, GY - 74], fill=(26, 33, 52, 200))
    ctx.rect([0, GY - 44, W, GY - 37], fill=(26, 33, 52, 160))
    # spotlight pools over the two plots
    paste_glow(ctx, 300, 760, 420, (200, 218, 245), 0.16)
    paste_glow(ctx, 780, 760, 460, (215, 235, 225), 0.22)

def soil(ctx, t):
    bands = [(GY, GY + 120, (49, 43, 40)), (GY + 120, GY + 300, (41, 36, 34)),
             (GY + 300, GY + 470, (35, 30, 31)), (GY + 470, SOIL_BOT, (27, 24, 27))]
    for (y0, y1, c) in bands:
        ctx.rect([0, y0, W, y1], fill=c + (255,))
    # hero-side moisture darkening grows with roots
    g = root_growth(t)
    if g > 0:
        paste_glow(ctx, SEED_H[0], SEED_H[1] + 130, 300, (16, 22, 20), 0.45 * g)
    for (rx, ry, rs) in SPECK:
        x, y = rx * W, GY + 14 + ry * (SOIL_BOT - GY - 30)
        r = 1.5 + rs * 3.4
        c = (88, 76, 66) if rs > 0.6 else (66, 58, 52)
        ctx.ellipse([x-r, y-r*0.7, x+r, y+r*0.7], fill=c + (150,))
    # clean cut edges: surface line + centre divider + bottom edge
    ctx.rect([0, GY - 3, W, GY + 3], fill=(150, 138, 122, 255))
    ctx.rect([537, GY, 543, SOIL_BOT], fill=(120, 110, 98, 255))
    ctx.rect([0, SOIL_BOT, W, SOIL_BOT + 4], fill=(90, 82, 74, 255))
    ctx.rect([0, SOIL_BOT + 4, W, H], fill=(5, 7, 12, 255))
    # plot labels on the cut face
    for (lx, s) in ((270, "DIGGING"), (810, "WATERING")):
        ctx.rect([lx - 118, GY + 26, lx + 118, GY + 82], fill=(10, 13, 22, 215),
                 outline=(130, 140, 158, 200), width=2)
        ctx.text((lx, GY + 55), s, 40, (228, 234, 244, 255), "ExtraBold", spacing=5)
    # grey plot: dug hole + cracks grow with each dig; mound of dug soil
    digs_done = sum(1 for (a, b) in DIGS if t > a + 0.4)
    if digs_done:
        hw = 46 + 22 * digs_done
        ctx.ellipse([SEED_G[0]-hw, GY-8, SEED_G[0]+hw, GY+30], fill=(18, 15, 14, 255))
        ctx.ellipse([SEED_G[0]-hw-58, GY-26, SEED_G[0]-hw+34, GY+4], fill=(62, 52, 46, 255))
        ctx.ellipse([SEED_G[0]+hw-30, GY-20, SEED_G[0]+hw+52, GY+4], fill=(58, 49, 44, 255))
        for i in range(digs_done * 3):
            cx0 = SEED_G[0] - 120 + i * 42
            ctx.line([(cx0, GY + 60 + (i % 3) * 36),
                      (cx0 + 26, GY + 92 + (i % 3) * 36),
                      (cx0 + 12, GY + 128 + (i % 3) * 30)],
                     fill=(16, 14, 13, 190), width=3)
    # hero plot: neat mound; cracks only at shoot pop
    ctx.ellipse([SEED_H[0]-72, GY-20, SEED_H[0]+72, GY+8], fill=(60, 51, 45, 255))
    if t > 28.55:
        for dx in (-46, -18, 20, 48):
            ctx.line([(SEED_H[0], GY - 6), (SEED_H[0] + dx, GY + 16)],
                     fill=(14, 12, 11, 220), width=4)
    # grass tufts (grey, unsaturated) along surface, sparse on hero plot
    for (rx, s) in GRASS:
        x = rx * W
        if abs(x - SEED_H[0]) < 90 or abs(x - SEED_G[0]) < 110:
            continue
        for k in (-1, 0, 1):
            ctx.line([(x, GY), (x + k * 9 * s, GY - (22 + 14 * s))],
                     fill=(96, 108, 100, 170), width=3)

def draw_seed(ctx, x, y, scale=1.0, dry=0.0, angle=0.5):
    r = 21 * scale
    c = mix((216, 198, 168), (128, 118, 106), dry)
    pts = []
    for i in range(18):
        a = i / 18 * 2 * math.pi
        rr = r * (1 - 0.28 * max(0.0, math.cos(a)))  # teardrop
        px, py = math.cos(a) * rr * 0.78, math.sin(a) * rr
        pts.append((x + px * math.cos(angle) - py * math.sin(angle),
                    y + px * math.sin(angle) + py * math.cos(angle)))
    ctx.poly(pts, fill=c + (255,), outline=(40, 34, 28, 255), width=2)
    ctx.line([(x - r * 0.3, y - r * 0.55), (x + r * 0.1, y + r * 0.5)],
             fill=(90, 76, 58, 200), width=3)

def draw_shovel(ctx, blade, t):
    d = (-0.50, -0.86)
    handle = (blade[0] + d[0] * 305, blade[1] + d[1] * 305)
    ctx.line([blade, handle], fill=(168, 150, 128, 255), width=13)
    ctx.line([blade, handle], fill=(120, 104, 86, 255), width=5)
    # D-handle
    hx, hy = handle
    ctx.line([(hx, hy), (hx - 34, hy - 30), (hx + 6, hy - 52), (hx + 30, hy - 18), (hx, hy)],
             fill=(150, 158, 170, 255), width=9)
    # blade: spade shape at soil contact point
    bx, by = blade
    ctx.poly([(bx - 30, by - 44), (bx + 34, by - 30), (bx + 16, by + 34),
              (bx - 6, by + 52), (bx - 30, by + 18)],
             fill=(172, 180, 192, 255), outline=(70, 78, 92, 255), width=3)
    ctx.poly([(bx - 30, by - 44), (bx + 34, by - 30), (bx + 20, by + 6),
              (bx - 22, by - 4)], fill=(205, 212, 222, 255))
    # soil clump on blade while scooping (u in scoop phase)
    for (a, b) in DIGS:
        if a <= t <= b:
            _, u = blade_at(t, a)
            if 0.36 < u < 0.78:
                ctx.ellipse([bx-30, by-52, bx+30, by-14], fill=(66, 55, 47, 255))
                ctx.ellipse([bx-16, by-64, bx+20, by-30], fill=(76, 64, 54, 255))
            if u >= 0.74:  # clumps falling off
                for i in range(6):
                    fx = bx - 20 + i * 13
                    fy = by + (u - 0.74) * 260 + (i % 3) * 16
                    ctx.ellipse([fx-6, fy-5, fx+6, fy+5], fill=(70, 59, 50, 230))

def draw_cup(ctx, cup, pour_k, target, t):
    cx, cy = cup
    tilt = 0.9 * pour_k
    # cup body (pale grey), tilted when pouring
    pts = []
    for (px, py) in ((-34, -26), (34, -26), (26, 30), (-26, 30)):
        pts.append((cx + px * math.cos(tilt) - py * math.sin(tilt),
                    cy + px * math.sin(tilt) + py * math.cos(tilt)))
    ctx.poly(pts, fill=(205, 212, 222, 255), outline=(90, 100, 116, 255), width=3)
    lip = (cx + 34 * math.cos(tilt) + 26 * math.sin(tilt),
           cy + 34 * math.sin(tilt) - 26 * math.cos(tilt))
    if pour_k > 0.08:
        # droplet arc lip -> soil above seed, splash rings
        tx, ty = target[0], GY - 6
        for i in range(26):
            ph = (i / 26 + t * 1.9) % 1.0
            x = lerp(lip[0], tx, ph) + math.sin(ph * 9 + i) * 5
            y = lerp(lip[1], ty, ph * ph * 0.55 + ph * 0.45) - math.sin(ph * math.pi) * 26
            r = 3.2 + 2.4 * ph
            ctx.ellipse([x-r, y-r*1.35, x+r, y+r*1.35],
                        fill=(205, 232, 245, int(235 * pour_k)))
        for i in range(3):
            rr = 14 + ((t * 2.2 + i / 3) % 1.0) * 44
            ctx.ellipse([tx-rr, GY-8-rr*0.22, tx+rr, GY-8+rr*0.22],
                        outline=(205, 232, 245, int(150 * pour_k)), width=3)
        # percolation dots down to the roots
        for i in range(8):
            ph = (i / 8 + t * 0.7) % 1.0
            x = tx + math.sin(i * 2.4) * 34 * ph
            y = GY + 16 + ph * 150
            ctx.ellipse([x-3, y-4, x+3, y+4], fill=(190, 225, 240, int(130 * pour_k * (1-ph))))

def draw_shoot(ctx, t):
    k = seg(t, 28.6, 30.3)
    if k <= 0:
        return
    sway = math.sin(t * 1.6) * 7 * k
    top = (SEED_H[0] + sway, GY - 218 * k)
    mid = (SEED_H[0] - 14 * k, GY - 110 * k)
    paste_glow(ctx, top[0], top[1] + 40, 240, GREEN, 0.30 * k)
    ctx.line([(SEED_H[0], GY - 4), mid, top], fill=GREEN_D + (255,), width=13)
    ctx.line([(SEED_H[0], GY - 4), mid, top], fill=GREEN + (255,), width=7)
    # soil clumps popped at emergence
    if t < 29.6:
        dt = t - 28.6
        for i, dx in enumerate((-70, -34, 30, 66)):
            x = SEED_H[0] + dx * (0.4 + dt)
            y = GY - 10 - 90 * dt + 190 * dt * dt + (i % 2) * 12
            ctx.ellipse([x-9, y-7, x+9, y+7], fill=(72, 60, 51, 235))
    # two leaves unfurl
    lk = seg(t, 29.5, 30.9)
    if lk > 0:
        for sgn in (-1, 1):
            base = (lerp(mid[0], top[0], 0.55), lerp(mid[1], top[1], 0.55))
            tip = (base[0] + sgn * 118 * lk, base[1] - 52 * lk + 16 * math.sin(t*1.6+sgn))
            ctrl = (base[0] + sgn * 62 * lk, base[1] - 66 * lk)
            pts = []
            for i in range(13):
                u = i / 12
                x = (1-u)**2*base[0] + 2*(1-u)*u*ctrl[0] + u*u*tip[0]
                y = (1-u)**2*base[1] + 2*(1-u)*u*ctrl[1] + u*u*tip[1]
                pts.append((x, y))
            ctx.line(pts, fill=GREEN + (255,), width=int(4 + 15 * lk))
            ctx.line(pts, fill=(140, 240, 170, 255), width=max(2, int(5 * lk)))
    # bud -> flower (green family only)
    bk = seg(t, 30.7, 31.7)
    if bk > 0:
        fx, fy = top
        open_k = seg(t, 31.6, 32.9)
        if open_k < 1:
            r = 20 + 16 * bk
            ctx.ellipse([fx-r*0.75, fy-r, fx+r*0.75, fy+r*0.8],
                        fill=mix(GREEN_D, GREEN, bk) + (255,))
            ctx.line([(fx, fy - r), (fx + 8, fy - r - 20 * bk)],
                     fill=GREEN + (255,), width=6)
        if open_k > 0:
            for i in range(6):
                a = i / 6 * 2 * math.pi + 0.4 + 0.05 * math.sin(t * 1.6)
                dist = 44 * open_k
                px, py = fx + math.cos(a) * dist, fy + math.sin(a) * dist * 0.92
                r = 17 + 25 * open_k
                ctx.ellipse([px-r, py-r*0.82, px+r, py+r*0.82],
                            fill=mix(GREEN, (196, 248, 205), 0.55) + (255,),
                            outline=GREEN_D + (255,), width=3)
            ctx.ellipse([fx-21, fy-21, fx+21, fy+21], fill=(240, 252, 220, 255),
                        outline=GREEN_D + (255,), width=3)
            if t > 32.6:  # pollen sparkles
                rng = np.random.default_rng(5)
                for i in range(22):
                    bx, by = rng.random(), rng.random()
                    x = fx - 150 + bx * 300 + math.sin(t * 1.3 + i) * 14
                    y = fy - 130 + ((by * 260 + t * 22) % 280)
                    a = int(90 + 110 * abs(math.sin(t * 2 + i)))
                    ctx.ellipse([x-3, y-3, x+3, y+3], fill=(190, 248, 200, a))

# ---------------- HUD (after camera) ----------------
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
            d.text((x+2, xy[1]+2), ch, font=f, fill=(0, 0, 0, 190), anchor="lm")
            d.text((x, xy[1]), ch, font=f, fill=fill, anchor="lm"); x += w + spacing
        return tot
    d.text((xy[0]+2, xy[1]+2), s, font=f, fill=(0, 0, 0, 190), anchor=anchor)
    d.text(xy, s, font=f, fill=fill, anchor=anchor)
    return d.textlength(s, font=f)

def hud(img, t):
    d = _ID.Draw(img, "RGBA")
    for i in range(40):
        d.rectangle([0, i*10, W, i*10+10], fill=(3, 5, 10, int(140 * (1 - i/40))))
    # DAY counter pill
    day = day_at(t)
    s = f"DAY {day}"
    w = _hf(58).getlength(s) + 72
    col = GREEN_TXT if t >= 28.6 else (244, 248, 252)
    d.rounded_rectangle([540-w/2, 44, 540+w/2, 132], radius=44,
                        fill=(8, 11, 20, 225), outline=col + (230,), width=3)
    _ht(d, (540, 90), s, 58, col + (255,), spacing=4)
    if t < MORAL_T:
        for i in range(26):
            d.rectangle([0, H-260+i*10, W, H-250+i*10], fill=(3, 5, 10, int(120*i/26)))
        cur = None
        for (ts, text, acc) in CAPTIONS:
            if t >= ts:
                cur = (ts, text, acc)
        if cur:
            ts, text, acc = cur
            a = seg(t, ts, ts + 0.22); size = 66
            words = text.split(); f = _hf(size)
            widths = [d.textlength(wd + " ", font=f) for wd in words]
            total = sum(widths) - d.textlength(" ", font=f)
            y = 1708 + (1 - a) * 16
            d.rounded_rectangle([540-total/2-34, y-52, 540+total/2+34, y+52],
                                radius=26, fill=(4, 6, 12, int(175 * a)))
            x = 540 - total/2
            for wd, ww in zip(words, widths):
                is_acc = acc and wd.strip('.,"').lower() == acc.lower()
                # accent stays desaturated until the green reveal
                c = GREEN_TXT if (is_acc and t >= 28.6) else \
                    ((196, 214, 200) if is_acc else (248, 250, 253))
                _ht(d, (x, y), wd, size, c + (int(255 * a),), anchor="lm")
                x += ww
    else:
        lines = ["Roots grow before", "results show."]
        shown = int((t - MORAL_T) / 0.26) + 1; idx = 0; y = 238
        for line in lines:
            ws = line.split(); f = _hf(90)
            widths = [d.textlength(wd + " ", font=f) for wd in ws]
            total = sum(widths) - d.textlength(" ", font=f); x = 540 - total/2
            for wd, ww in zip(ws, widths):
                if idx < shown:
                    a = seg(t, MORAL_T + idx * 0.26, MORAL_T + idx * 0.26 + 0.3)
                    c = GREEN_TXT if wd.strip(".") in ("Roots", "results") else (250, 252, 254)
                    _ht(d, (x, y), wd, 90, c + (int(255 * a),), anchor="lm")
                x += ww; idx += 1
            y += 108
        if t > 34.55:
            a = seg(t, 34.55, 35.1)
            _ht(d, (540, 438), TAGLINE.upper(), 42, (214, 224, 240, int(255 * a)),
                spacing=8, weight="Bold")
            _ht(d, (540, 492), "DRAWN TO GROWTH", 34, MUTED + (int(235 * a),),
                spacing=10, weight="Bold")
    return img

# ---------------- camera ----------------
SHOTS = [  # (t, scale, cx, cy) — reframing every ~2-2.5s incl underground push-ins
    (0.0, 1.15, 540, 1050), (2.2, 1.26, 620, 1020),
    (4.4, 1.85, 330, 760), (6.6, 1.34, 560, 1000),
    (9.0, 1.42, 700, 1150), (11.2, 1.78, 835, 1230),
    (12.8, 1.68, 340, 905), (15.2, 1.30, 600, 1050),
    (16.8, 1.62, 790, 1140), (18.8, 1.20, 540, 1030),
    (20.8, 1.78, 385, 725), (22.8, 1.34, 600, 1020),
    (24.0, 1.72, 345, 920), (25.2, 1.32, 480, 1020),
    (26.6, 1.85, 820, 1245),
    (28.2, 1.90, 850, 955), (30.0, 1.95, 855, 905),
    (31.6, 1.78, 790, 885), (33.2, 1.13, 540, 1040),
    (35.6, 1.17, 540, 1050), (37.0, 1.17, 540, 1050),
]
def camera(t):
    if t <= SHOTS[0][0]:
        _, sc, cx, cy = SHOTS[0]; return sc, cx, cy
    if t >= SHOTS[-1][0]:
        _, sc, cx, cy = SHOTS[-1]; return sc, cx, cy
    for (t0, s0, x0, y0), (t1, s1, x1, y1) in zip(SHOTS, SHOTS[1:]):
        if t0 <= t <= t1:
            k = seg(t, t0, t1)
            return lerp(s0, s1, k), lerp(x0, x1, k), lerp(y0, y1, k)

def frame(t):
    warm = seg(t, 27.5, 32.5)
    jump = max(pulse(t, 9.5, 10.0, 12.0, 12.5), pulse(t, 17.4, 17.8, 18.1, 18.5),
               pulse(t, 24.8, 25.2, 25.5, 25.9))
    sky_top = mix(mix((5, 7, 14), (22, 30, 48), jump), (10, 20, 24), warm)
    sky_bot = mix(mix((12, 17, 30), (52, 60, 78), jump), (30, 48, 42), warm)
    ctx = Ctx(sky_top, sky_bot)
    backdrop(ctx, t)
    soil(ctx, t)
    draw_roots(ctx, t)
    # seeds underground (grey seed hidden while held / after crumble)
    gp, gx, gf, gpr = grey_state(t)
    hp, hx, hf_, hpr = hero_state(t)
    held = gpr.get("held_seed", 0.0)
    if t < 24.85 and held < 0.6:
        dry = 0.25 if t > 12.5 else 0.0
        sc = 0.78 if t > 12.5 else 1.0
        draw_seed(ctx, SEED_G[0], SEED_G[1], sc, dry)
        if t > 8.3:  # dry stub root, shrinking
            ctx.line([(SEED_G[0], SEED_G[1] + 18), (SEED_G[0] + 10, SEED_G[1] + 52)],
                     fill=(170, 160, 145, 160), width=4)
    if t >= 34.55:  # grey's new seed + first root curl
        draw_seed(ctx, SEED_G[0], SEED_G[1], 1.0, 0.0)
        rk = seg(t, 35.6, 37.0)
        if rk > 0:
            pts = [(SEED_G[0], SEED_G[1] + 18),
                   (SEED_G[0] + 16 * rk, SEED_G[1] + 18 + 40 * rk),
                   (SEED_G[0] + 2 * rk, SEED_G[1] + 18 + 78 * rk)]
            ctx.line(pts, fill=(238, 244, 238, 220), width=5)
    draw_seed(ctx, SEED_H[0], SEED_H[1], 1.05, 0.0)
    # figures: grey (dim) then hero (glowing white)
    layer, ld = figure_layer()
    draw_figure(ld, gx, GY, FIG_H, GREY, gp, facing=gf,
                token=(86, 92, 106), shoe=(86, 92, 106))
    composite_figure(ctx, layer, GY, glow=0.20, reflect=0.0,
                     shadow_x=[(gx, 118)])
    layer, ld = figure_layer()
    draw_figure(ld, hx, GY, FIG_H, WHITE, hp, facing=hf_,
                token=(228, 234, 242), token_kind="band", shoe=(228, 234, 242))
    composite_figure(ctx, layer, GY, glow=0.62, reflect=0.0,
                     shadow_x=[(hx, 112)])
    # props over figures (hands contact shaft / cup / seed)
    if "shovel" in gpr:
        draw_shovel(ctx, gpr["shovel"], t)
    if held > 0.03:
        hw = hands_world(gx, GY, FIG_H, gp, gf)[1]
        # seed travels soil<->hand during transitions via held fraction
        sx = lerp(SEED_G[0], hw[0] + 8, clamp(held))
        sy = lerp(SEED_G[1], hw[1] - 26, clamp(held))
        dry = 0.45 if t > 14.0 else (0.2 if t > 6.0 else 0.0)
        draw_seed(ctx, sx, sy, max(0.4, held) if t > 32 else (0.72 if 14.0 < t < 16 else 1.0), dry)
    if gpr.get("crumble", 0) > 0:
        hw = hands_world(gx, GY, FIG_H, gp, gf)[1]
        rng = np.random.default_rng(9)
        for i in range(16):
            dt = clamp(gpr["crumble"]) * (0.5 + rng.random() * 0.5)
            x = hw[0] + 8 + (rng.random() - 0.5) * 70 * dt
            y = hw[1] - 26 + 340 * dt * dt
            r = 2 + rng.random() * 5
            ctx.ellipse([x-r, y-r, x+r, y+r], fill=(150, 138, 120, int(235 * (1 - dt * 0.6))))
    for pr in (hpr, gpr):
        if "cup" in pr:
            draw_cup(ctx, pr["cup"], pr.get("pour", 0.0), pr["cup_target"], t)
    draw_shoot(ctx, t)
    particles(ctx, t, "dust", 42, (0, 380, W, 1700), seed=5,
              color=(225, 238, 225) if t > 28.6 else (200, 215, 240), speed=0.55)
    sc, cx, cy = camera(t)
    img = ctx.finish(cam_scale=sc, cam_cx=cx, cam_cy=cy, vignette=0.52)
    return img if POSTER else hud(img, t)

if __name__ == "__main__":
    for tt in (0, 5, 11, 17, 21, 26, 30, 35):
        print(tt, "day", day_at(tt), "roots", round(root_growth(tt), 2),
              "cam", [round(v, 2) for v in camera(tt)])
