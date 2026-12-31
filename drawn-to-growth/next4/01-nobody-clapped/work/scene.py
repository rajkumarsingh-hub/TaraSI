"""Story #1 — Nobody Clapped. Why Did He Stay? (captions + music, WORDLESS)
Discipline unseen: grey MOTIVATION snoozes, glowing-white DISCIPLINE runs
every dawn. One accent: gold (alarm / dawn / worn shoe / moral keyword).
Dark glow-silhouette stage, FIG_H 482, camera shot list, HUD after camera.
"""
import math
import numpy as np
from PIL import Image, ImageDraw
from engine import *

DUR = 36.0
FIG_H = 482
GY = 1490            # street ground
CAPTIONS = [  # (t_start, text, accent_word) — exact chunked captions
    (0.0, "Day one.", "one"),
    (2.3, "Both promised.", None),
    (4.5, "He ran loud.", "loud"),
    (7.0, "Day three: snooze.", "snooze"),
    (10.3, "No crowd.", None),
    (12.5, "No applause.", None),
    (14.7, "Rain came.", "Rain"),
    (17.3, "He showed up.", "showed"),
    (20.5, "Day thirty.", "thirty"),
    (23.0, "Nobody watching.", "Nobody"),
]
MORAL = "Nobody claps on day thirty. Keep going."
MORAL_T = 29.7
TAGLINE = "Tiny Stories. Big Motivation."

# day counter: (time it becomes this day, day)
DAY_TICKS = [(0.0, 1), (5.6, 2), (6.9, 3), (10.4, 7), (16.8, 14),
             (20.0, 21), (22.2, 30)]
def day_at(t):
    d = 1
    for tt, dd in DAY_TICKS:
        if t >= tt:
            d = dd
    return d

# ---- hero speed profile (m/s, story units) -> gait phase + ground scroll ----
def _speed_hero(t):
    if t < 2.3: return 0.0
    if t < 3.1: return lerp(0, 9.0, seg(t, 2.3, 3.1))
    if t < 6.8: return 9.0
    if t < 10.3: return 0.0
    if t < 11.0: return lerp(0, 8.6, seg(t, 10.3, 11.0))
    if t < 19.9: return 8.6 if t < 14.5 else 8.2     # rain: steady
    if t < 24.9: return 7.4                          # fog: slower, upright
    if t < 33.6: return 0.0
    if t < 34.6: return lerp(0, 9.5, seg(t, 33.6, 34.6))   # runs out
    return 9.5

def _speed_grey(t):
    if t < 2.3: return 0.0
    if t < 3.0: return lerp(0, 13.0, seg(t, 2.3, 3.0))     # loud sprint
    if t < 6.8: return 12.6
    return 0.0

NFR = int(DUR * FPS) + 1
def _integrate(speed_fn):
    d = np.zeros(NFR); ph = np.zeros(NFR); scroll = np.zeros(NFR)
    for i in range(1, NFR):
        t = i / FPS
        v = speed_fn(t - 0.5 / FPS)
        d[i] = d[i-1] + v / FPS
        ph[i] = ph[i-1] + (v / 7.6) / FPS
        scroll[i] = scroll[i-1] + 88.0 * v / FPS   # stance-foot ground speed
    return d, ph, scroll
D_HERO, PH_HERO, SCROLL = _integrate(_speed_hero)
D_GREY, PH_GREY, _ = _integrate(_speed_grey)

def at(arr, t):
    i = clamp(t * FPS, 0, NFR - 1)
    i0 = int(i); f = i - i0
    return float(arr[i0] * (1 - f) + arr[min(i0 + 1, NFR - 1)] * f)

EVENTS = [  # (time, sfx)
    (0.05, "alarm"), (1.55, "click"),          # hook alarm, snooze slam
    (6.95, "alarm"), (8.35, "click"),          # day 3 alarm, snooze
    (14.6, "rain"),                            # rain bed (5.4s)
    (29.7, "chime"), (30.1, "chirp"), (31.4, "chirp"),
    (35.25, "alarm_soft"),                     # loop back to hook
]
for _i in range(1, NFR):  # hero footfalls on strikes, splash in rain
    _t = _i / FPS
    if int(PH_HERO[_i] * 2) != int(PH_HERO[_i-1] * 2):
        if 2.6 < _t < 6.8 or 10.6 < _t < 14.5 or 19.9 < _t < 24.9 or _t > 33.9:
            EVENTS.append((_t, "step"))
        elif 14.5 < _t < 19.9:
            EVENTS.append((_t, "splash"))

# ---- poses ----
def blend(p1, p2, t):
    p = Pose()
    p.hip_h = lerp(p1.hip_h, p2.hip_h, t); p.hip_dx = lerp(p1.hip_dx, p2.hip_dx, t)
    p.lean = lerp(p1.lean, p2.lean, t); p.head_dx = lerp(p1.head_dx, p2.head_dx, t)
    p.head_dy = lerp(p1.head_dy, p2.head_dy, t); p.gaze = lerp(p1.gaze, p2.gaze, t)
    p.shoulder_dy = lerp(p1.shoulder_dy, p2.shoulder_dy, t)
    p.feet = [(lerp(p1.feet[i][0], p2.feet[i][0], t), lerp(p1.feet[i][1], p2.feet[i][1], t)) for i in range(2)]
    p.hands = [(lerp(p1.hands[i][0], p2.hands[i][0], t), lerp(p1.hands[i][1], p2.hands[i][1], t)) for i in range(2)]
    p.shoulder_dx = [lerp(p1.shoulder_dx[i], p2.shoulder_dx[i], t) for i in range(2)]
    p.shoulder_dy_i = [lerp(p1.shoulder_dy_i[i], p2.shoulder_dy_i[i], t) for i in range(2)]
    p.knee_bend = p2.knee_bend if t > 0.5 else p1.knee_bend
    p.elbow_bend = p2.elbow_bend if t > 0.5 else p1.elbow_bend
    return p

def tie_pose(bob=0.0):
    """Kneeling, tying front shoe: one knee down, hands at the laces."""
    p = Pose(); p.hip_h = 0.32; p.lean = 0.34; p.shoulder_dy = 0.20
    p.head_dx = 0.05; p.head_dy = 0.045; p.gaze = 0.85
    p.feet = [(-0.12, 0.32), (0.32, 0.32)]        # back knee down, front foot planted
    p.knee_bend = [-1, -1]
    # hands rel. shoulder: lean puts shoulder over front foot, hands drop to laces
    p.hands = [(0.00, 0.45 + bob), (0.11, 0.41 - bob)]
    p.elbow_bend = [1, 1]
    return p

def hero_run(t, speed_scale=1.0, lean=None):
    v = _speed_hero(t)
    p = gait_pose(at(PH_HERO, t), clamp(v / 11.5, 0.30, 1.05) * speed_scale, lean=lean)
    p.gaze = 1.0
    return p

def grey_run(t):
    v = _speed_grey(t)
    p = gait_pose(at(PH_GREY, t), clamp(v / 11.5, 0.4, 1.18))
    p.gaze = 0.9
    if t > 4.4:  # arms high, celebrating for nobody
        k = seg(t, 4.4, 5.0) * (1 - seg(t, 6.3, 6.8))
        up = gait_pose(at(PH_GREY, t), 1.15)
        up.hands = [(-0.30, -0.52), (0.34, -0.56)]
        up.elbow_bend = [-1, -1]; up.gaze = 0.7; up.head_dy = -0.02
        p = blend(p, up, k)
    return p

# ---- props / set ----
def draw_alarm(ctx, cx, cy, r, t, ringing=1.0, alpha=255):
    """Gold twin-bell alarm clock, huge. cy = face centre."""
    shake = math.sin(t * 55) * 5 * ringing
    cx += shake
    paste_glow(ctx, cx, cy, r * 1.9, GOLD, 0.30 * alpha / 255)
    # sound arcs
    if ringing > 0.05:
        for sgn in (-1, 1):
            for k in range(3):
                rr = r * (1.25 + 0.28 * k) + 8 * math.sin(t * 9 + k)
                a0 = -50 if sgn > 0 else 130
                ctx.d.arc([(cx-rr)*SS, (cy-rr)*SS, (cx+rr)*SS, (cy+rr)*SS],
                          start=a0, end=a0 + 80,
                          fill=GOLD_TXT + (int((150 - 42*k) * ringing * alpha/255),),
                          width=max(2, int(6*SS)))
    # bells
    for sgn in (-1, 1):
        bx, by = cx + sgn * r * 0.72, cy - r * 0.92
        ctx.line([(cx + sgn*r*0.42, cy - r*0.78), (bx, by)], fill=GOLD+(alpha,), width=r*0.09)
        ctx.d.pieslice([(bx-r*0.42)*SS, (by-r*0.42)*SS, (bx+r*0.42)*SS, (by+r*0.42)*SS],
                       start=180 if sgn < 0 else 270, end=270 if sgn < 0 else 360,
                       fill=GOLD+(alpha,))
        ctx.ellipse([bx-7, by-r*0.46, bx+7, by-r*0.46+14], fill=GOLD_TXT+(alpha,))
    # hammer
    hx = cx + math.sin(t * 55) * r * 0.16 * ringing
    ctx.line([(cx, cy-r*0.98), (hx, cy-r*1.22)], fill=GOLD+(alpha,), width=r*0.06)
    ctx.ellipse([hx-r*0.09, cy-r*1.31, hx+r*0.09, cy-r*1.13], fill=GOLD_TXT+(alpha,))
    # legs
    for sgn in (-1, 1):
        ctx.line([(cx+sgn*r*0.55, cy+r*0.82), (cx+sgn*r*0.78, cy+r*1.22)],
                  fill=GOLD+(alpha,), width=r*0.09)
    # body + face
    ctx.ellipse([cx-r, cy-r, cx+r, cy+r], fill=(16, 19, 30, alpha),
                outline=GOLD+(alpha,), width=r*0.10)
    ctx.ellipse([cx-r*0.84, cy-r*0.84, cx+r*0.84, cy+r*0.84],
                fill=(238, 240, 244, alpha))
    for k in range(12):  # hour ticks
        a = k * math.pi / 6
        r1, r2 = r*0.70, r*0.79
        ctx.line([(cx+math.sin(a)*r1, cy-math.cos(a)*r1),
                  (cx+math.sin(a)*r2, cy-math.cos(a)*r2)],
                 fill=(30, 34, 48, alpha), width=r*0.045 if k % 3 else r*0.07)
    # hands: 5:00 — the discipline hour
    ctx.line([(cx, cy), (cx + math.sin(5*math.pi/6)*r*0.52, cy - math.cos(5*math.pi/6)*r*0.52)],
             fill=(22, 26, 40, alpha), width=r*0.09)
    ctx.line([(cx, cy), (cx, cy - r*0.74)], fill=(22, 26, 40, alpha), width=r*0.06)
    ctx.ellipse([cx-r*0.08, cy-r*0.08, cx+r*0.08, cy+r*0.08], fill=GOLD+(alpha,))
    ctx.text((cx, cy + r*0.42), "5:00", r*0.30, (120, 84, 20, alpha), "ExtraBold")

def draw_bed(ctx, x, gy, w, blanket_over_head=False, t=0.0, empty=False):
    """Bed silhouette: headboard left, blanket mound, sleeper head/arm."""
    top = gy - 150
    ctx.rect([x, top-190, x+34, gy], fill=(26, 31, 48, 255))          # headboard
    ctx.rect([x, top, x+w, gy-28], fill=(34, 40, 60, 255))            # mattress
    ctx.rect([x, gy-28, x+w, gy], fill=(20, 24, 40, 255))             # base
    for lx in (x+18, x+w-34):
        ctx.rect([lx, gy, lx+16, gy+34], fill=(16, 19, 32, 255))
    # pillow
    ctx.d.rounded_rectangle([(x+44)*SS, (top-42)*SS, (x+210)*SS, (top+16)*SS],
                            radius=int(26*SS), fill=(196, 204, 220, 255))
    if empty:  # made bed, hero already gone
        ctx.poly([(x+40, top+6), (x+w-16, top+6), (x+w-16, top+64), (x+40, top+64)],
                 fill=(52, 60, 84, 255))
        ctx.line([(x+40, top+64), (x+w-16, top+64)], fill=GOLD+(120,), width=4)
        return
    breathe = math.sin(t * 1.6) * 5
    if blanket_over_head:
        # full mound, head buried; Zzz drifts up
        ctx.poly([(x+36, top+10), (x+120, top-96+breathe), (x+330, top-104+breathe),
                  (x+w-30, top-38), (x+w-16, top+70), (x+36, top+70)],
                 fill=(58, 66, 92, 255))
        ctx.line([(x+120, top-92+breathe), (x+330, top-100+breathe)],
                 fill=(120, 130, 156, 160), width=5)
        for k in range(3):
            zz = (t * 0.35 + k / 3) % 1.0
            ctx.text((x+150 + zz*70, top-150 - zz*130), "Z",
                     34 + zz*44, (170, 182, 205, int(210*(1-zz))), "ExtraBold")
    else:
        # sleeper: grey head on pillow, blanket to chest, one arm out
        hx, hy = x + 128, top - 52
        ctx.poly([(x+190, top-58+breathe), (x+360, top-76+breathe),
                  (x+w-30, top-34), (x+w-16, top+70), (x+190, top+70)],
                 fill=(58, 66, 92, 255))
        ctx.ellipse([hx-52, hy-52, hx+52, hy+52], fill=GREY+(255,))
        ctx.d.pieslice([(hx-54)*SS, (hy-56)*SS, (hx+54)*SS, (hy+40)*SS],
                       start=180, end=360, fill=GREY_D+(255,))   # grey cap
        ctx.line([(hx+30, hy+34), (hx+96, hy+58)], fill=(12, 14, 22, 255), width=7)  # closed eye
        # arm reaching to snooze (extends toward nightstand at right of bed)
        reach = seg(t, 1.15, 1.55) if t < 3 else 0.0
        ax = lerp(hx+70, x+w+120, reach); ay = lerp(hy+70, top-120, reach)
        ctx.line([(hx+56, hy+66), ((hx+ax)/2, ay+40), (ax, ay)], fill=GREY+(255,), width=30)
        ctx.ellipse([ax-24, ay-24, ax+24, ay+24], fill=GREY+(255,))

def draw_shoe_pair_floor(ctx, cx, gy, s, worn=False, dusty=False, alpha=255):
    """Small pair of shoes on floor (bedroom / doorstep)."""
    for i, dx in enumerate((-52, 46)):
        x = cx + dx * s; y = gy - (6 if i else 0)
        col = GOLD if worn else (150, 156, 168)
        if worn:
            col = mix(GOLD, (120, 84, 30), 0.35)
        ctx.poly([(x-58*s, y), (x-56*s, y-30*s), (x-8*s, y-44*s), (x+34*s, y-26*s),
                  (x+62*s, y-12*s), (x+62*s, y)], fill=col+(alpha,))
        ctx.rect([x-58*s, y-7*s, x+62*s, y], fill=(240, 242, 246, alpha) if not worn
                 else (200, 190, 170, alpha))
        for k in range(3):
            ctx.line([(x-24*s+k*20*s, y-(38-k*5)*s), (x-6*s+k*20*s, y-(26-k*4)*s)],
                     fill=(24, 28, 42, alpha), width=max(2, 4*s))
        if dusty:
            rng = np.random.default_rng(4 + i)
            for _ in range(26):
                px = x + (rng.random()-0.5) * 120 * s
                py = y - rng.random() * 40 * s
                ctx.ellipse([px-2.5, py-2.5, px+2.5, py+2.5], fill=(205, 200, 185, 130))

def bedroom(ctx, t, day3=False):
    # wall + floor
    ctx.rect([0, 1180, W, H], fill=(15, 18, 30, 255))
    ctx.rect([0, 1174, W, 1182], fill=(64, 74, 100, 200))
    for fx in range(-40, W+80, 150):  # floor boards
        ctx.line([(fx, 1182), (fx-90, H)], fill=(30, 36, 56, 120), width=3)
    # window right: dawn breaking (gold) vs still-dark on day 3 left side
    wx, wy, ww, wh = 700, 470, 300, 430
    paste_glow(ctx, wx+ww/2, wy+wh*0.72, 330, GOLD, 0.34)
    ctx.rect([wx, wy, wx+ww, wy+wh], fill=(58, 44, 34, 255))
    ctx.rect([wx+14, wy+14, wx+ww-14, wy+wh-14], fill=(112, 76, 44, 255))
    paste_glow(ctx, wx+ww/2, wy+wh-60, 190, (255, 196, 96), 0.55)
    ctx.ellipse([wx+ww/2-52, wy+wh-112, wx+ww/2+52, wy+wh-8], fill=(255, 214, 130, 255))
    ctx.rect([wx+ww/2-7, wy, wx+ww/2+7, wy+wh], fill=(30, 34, 50, 255))
    ctx.rect([wx, wy+wh/2-7, wx+ww, wy+wh/2+7], fill=(30, 34, 50, 255))
    ctx.rect([wx-16, wy-16, wx+ww+16, wy], fill=(40, 47, 70, 255))
    # light shaft onto floor
    ctx.poly([(wx+30, wy+wh), (wx+ww-30, wy+wh), (wx+ww+90, 1500), (wx-190, 1500)],
             fill=(255, 196, 96, 26))
    # picture frame + wall clock silhouette left
    ctx.rect([86, 520, 286, 700], fill=(20, 25, 42, 255), outline=(70, 80, 106, 255), width=5)
    ctx.poly([(106, 680), (170, 580), (220, 640), (250, 600), (268, 680)],
             fill=(44, 54, 80, 255))
    ctx.ellipse([196, 548, 232, 584], fill=GOLD+(170,))
    # rug
    ctx.ellipse([180, 1330, 940, 1560], fill=(26, 31, 52, 255))
    ctx.ellipse([240, 1362, 880, 1528], outline=(84, 70, 44, 160), width=4)
    # grey bed left, hero bed right (made/empty on day 3)
    draw_bed(ctx, 40, 1180, 470, blanket_over_head=day3, t=t)
    if day3:
        draw_bed(ctx, 640, 1180, 400, empty=True, t=t)
    # nightstand centre with the alarm
    ctx.rect([516, 1006, 656, 1180], fill=(30, 36, 56, 255))
    ctx.rect([500, 986, 672, 1012], fill=(44, 52, 78, 255))
    ctx.ellipse([578, 1078, 594, 1094], fill=GOLD+(200,))
    ring = 1.0
    if not day3:
        ring = 1 - seg(t, 1.55, 1.8)
    else:
        ring = pulse(t, 6.9, 7.1, 8.35, 8.6)
    draw_alarm(ctx, 586, 872, 118, t, ringing=ring)
    if day3:
        # dusty clean shoes by grey bed; hero's spot empty
        draw_shoe_pair_floor(ctx, 300, 1276, 1.15, dusty=True)
        ctx.text((300, 1336), "DUSTY", 34, MUTED+(220,), "Bold", spacing=6)
    else:
        draw_shoe_pair_floor(ctx, 300, 1276, 1.15, dusty=False)

_rng = np.random.default_rng(23)
STARS = [(_rng.random(), _rng.random()*0.34, 0.6+_rng.random()*1.6) for _ in range(80)]

def street(ctx, t, mode="dawn"):
    """Dawn street: parallax houses/lamps, road scroll = stance-foot speed.
    mode: dawn | empty (dark window) | rain | fog | tableau"""
    scroll = at(SCROLL, t)
    warm = {"dawn": 0.55, "empty": 0.35, "rain": 0.12, "fog": 0.2, "tableau": 1.0}[mode]
    # stars + dawn sun glow low right
    for (sx, sy, r) in STARS:
        a = int(80*(1-warm)*(0.5+0.5*math.sin(t*1.2+sx*40)))
        if a > 4:
            ctx.ellipse([sx*W-r, sy*H-r, sx*W+r, sy*H+r], fill=(210, 225, 255, a))
    paste_glow(ctx, 880, GY-90, 470, (255, 178, 84), 0.16 + 0.30*warm)
    paste_glow(ctx, 540, GY-240, 540, (255, 170, 90), 0.10 + 0.16*warm)
    for k in range(6):  # dawn cloud bands, slow drift
        cx = ((k*330 + t*7*(k % 3 + 1)) % (W+520)) - 260
        cy = 430 + (k % 3)*118
        ctx.ellipse([cx-230, cy-26, cx+230, cy+26], fill=(120, 110, 140, int(26+30*warm)))
        ctx.ellipse([cx-150, cy-40, cx+170, cy+18], fill=(150, 128, 140, int(18+24*warm)))
    if mode == "tableau":
        ctx.ellipse([796, GY-196, 964, GY-28], fill=(255, 206, 116, 235))
        paste_glow(ctx, 880, GY-112, 300, GOLD, 0.5)
    # far skyline (slow parallax)
    off = -(scroll*0.10 % 430)
    for i in range(-1, 4):
        bx = off + i*430
        for j, (bw, bh) in enumerate([(120, 520), (96, 640), (140, 440)]):
            x = bx + j*148
            ctx.rect([x, GY-210-bh, x+bw, GY-210], fill=(12, 16, 28, 255))
            for wy in range(int(GY-190-bh), int(GY-250), 52):
                if (j*5+wy) % 4 == 0:
                    ctx.rect([x+18, wy, x+34, wy+20], fill=(244, 183, 64, int(40+50*warm)))
    # near houses (mid parallax) with roofs, windows, one dark window story
    off2 = -(scroll*0.42 % 560)
    for i in range(-1, 4):
        bx = off2 + i*560
        hw, hh = 400, 470 + (i % 2)*80
        base = GY - 130
        ctx.rect([bx+30, base-hh, bx+30+hw, base], fill=(19, 24, 40, 255))
        ctx.poly([(bx+8, base-hh), (bx+52+hw, base-hh), (bx+30+hw/2, base-hh-128)],
                 fill=(13, 17, 30, 255))
        ctx.rect([bx+30+hw-92, base-hh-96, bx+30+hw-56, base-hh-30], fill=(15, 19, 34, 255))
        for r_ in range(2):
            for c_ in range(3):
                wx = bx + 78 + c_*118; wy = base - hh + 62 + r_*132
                lit = ((i*3 + r_*2 + c_) % 3 == 0)
                if mode == "empty" and i == 1 and r_ == 0 and c_ == 1:
                    lit = False
                    ctx.rect([wx-6, wy-6, wx+58, wy+82], outline=(120, 130, 156, 200), width=3)
                ctx.rect([wx, wy, wx+52, wy+76],
                         fill=(255, 196, 96, int(150*warm+30)) if lit else (26, 32, 52, 255))
        # door
        ctx.rect([bx+196, base-148, bx+262, base], fill=(24, 30, 50, 255))
        ctx.ellipse([bx+246, base-80, bx+256, base-70], fill=GOLD+(160,))
    if mode == "empty":
        # grey asleep behind the dark window: Zzz over that house
        ctx.text((360, GY-620), "Z z z", 50, (170, 182, 205, 200), "ExtraBold")
    # street lamps (near parallax, gold pools)
    off3 = -(scroll*0.78 % 760)
    for i in range(-1, 3):
        lx = off3 + i*760 + 300
        ctx.rect([lx-5, GY-470, lx+5, GY-96], fill=(36, 43, 64, 255))
        ctx.line([(lx, GY-470), (lx+64, GY-470)], fill=(36, 43, 64, 255), width=9)
        paste_glow(ctx, lx+72, GY-452, 120, GOLD, 0.34)
        ctx.ellipse([lx+56, GY-468, lx+88, GY-436], fill=(255, 220, 150, 255))
        ctx.poly([(lx+72, GY-440), (lx-90, GY-90), (lx+240, GY-90)],
                 fill=(255, 196, 96, 13))
    # pavement + road
    ctx.rect([0, GY-130, W, GY], fill=(17, 21, 36, 255))
    ctx.rect([0, GY, W, H], fill=(10, 13, 23, 255))
    ctx.rect([0, GY, W, GY+4], fill=GOLD+(150,))
    base = -(scroll % 210)
    for k in range(-1, 7):
        x = base + k*210
        ctx.rect([x, GY+64, x+82, GY+72], fill=(150, 162, 188, 80))
        ctx.rect([x+104, GY+150, x+186, GY+157], fill=(150, 162, 188, 42))
    sp = -(scroll % 113)
    for k in range(-1, 11):
        x = sp + k*113
        for j, (dx, dy, ln) in enumerate(((14, 26, 26), (56, 104, 34), (84, 196, 30))):
            ctx.line([(x+dx, GY+dy), (x+dx+ln, GY+dy)], fill=(150, 164, 190, 24+9*j), width=2)
    # foreground posts sweeping past (fast parallax)
    fp = -((scroll*1.85) % 820)
    for k in range(-1, 3):
        x = fp + k*820
        ctx.rect([x, GY+120, x+15, GY+250], fill=(6, 8, 15, 200))
        ctx.rect([x, GY+120, x+15, GY+134], fill=GOLD+(130,))
    if mode == "rain":
        # puddles with lamp reflections
        for px, pw in ((180, 300), (620, 380), (60, 200)):
            ctx.ellipse([px, GY+92, px+pw, GY+128], fill=(52, 68, 98, 120))
            ctx.ellipse([px+pw*0.3, GY+100, px+pw*0.72, GY+118], fill=(255, 200, 110, 60))
    if mode == "fog":
        for k in range(5):
            fy = GY - 560 + k*150
            fx = ((t*22*(k+1)*0.4 + k*340) % (W+700)) - 350
            ctx.ellipse([fx-420, fy-58, fx+420, fy+58], fill=(168, 178, 198, 42))
            ctx.ellipse([fx-300, fy-40, fx+520, fy+44], fill=(168, 178, 198, 32))

def draw_shoe_large(ctx, cx, gy, s, worn=False, label="", label_col=None):
    """Reversal close-up shoe, drawn large. s = scale (1 ≈ 560px long)."""
    # contact shadow + glow for worn
    ctx.ellipse([cx-300*s, gy-16*s, cx+310*s, gy+26*s], fill=(0, 0, 0, 130))
    if worn:
        paste_glow(ctx, cx, gy-150*s, 380*s, GOLD, 0.30)
    upper = mix(GOLD, (122, 84, 28), 0.30) if worn else (150, 156, 168)
    upper_d = mix(upper, (10, 12, 20), 0.35)
    # sole: thick+clean vs worn thin
    sole_h = (16 if worn else 34) * s
    ctx.poly([(cx-272*s, gy-sole_h), (cx+286*s, gy-sole_h-8*s),
              (cx+292*s, gy), (cx-262*s, gy)], fill=(232, 234, 238, 255) if not worn
             else (196, 184, 160, 255))
    if worn:  # sole worn through at toe + heel
        ctx.ellipse([cx+196*s, gy-14*s, cx+292*s, gy+2*s], fill=(96, 70, 40, 255))
        ctx.ellipse([cx-268*s, gy-12*s, cx-176*s, gy+2*s], fill=(96, 70, 40, 255))
    # upper body
    ctx.poly([(cx-268*s, gy-sole_h), (cx-258*s, gy-196*s), (cx-196*s, gy-238*s),
              (cx-84*s, gy-206*s), (cx+30*s, gy-168*s), (cx+170*s, gy-118*s),
              (cx+268*s, gy-66*s), (cx+290*s, gy-sole_h-6*s)],
             fill=upper+(255,))
    # heel counter + toe cap
    ctx.poly([(cx-268*s, gy-sole_h), (cx-258*s, gy-196*s), (cx-196*s, gy-238*s),
              (cx-150*s, gy-190*s), (cx-156*s, gy-sole_h)], fill=upper_d+(255,))
    ctx.poly([(cx+170*s, gy-118*s), (cx+268*s, gy-66*s), (cx+290*s, gy-sole_h-6*s),
              (cx+150*s, gy-sole_h)], fill=upper_d+(200,))
    # ankle opening
    ctx.ellipse([cx-232*s, gy-252*s, cx-92*s, gy-196*s], fill=(14, 17, 28, 255))
    ctx.ellipse([cx-232*s, gy-252*s, cx-92*s, gy-196*s], outline=upper_d+(255,), width=max(2, int(8*s)))
    # tongue + laces
    ctx.poly([(cx-96*s, gy-232*s), (cx-30*s, gy-196*s), (cx+96*s, gy-128*s),
              (cx+30*s, gy-104*s), (cx-70*s, gy-168*s)], fill=upper_d+(255,))
    for k in range(5):
        lx = cx + (-72 + k*42)*s; ly = gy - (196 - k*19)*s
        ctx.line([(lx-26*s, ly+16*s), (lx+30*s, ly-14*s)],
                 fill=(244, 246, 250, 255) if not worn else (214, 202, 178, 255),
                 width=max(3, int(11*s)))
        ctx.ellipse([lx-30*s, ly+10*s, lx-16*s, ly+24*s], fill=(30, 34, 50, 255))
        ctx.ellipse([lx+24*s, ly-20*s, lx+38*s, ly-6*s], fill=(30, 34, 50, 255))
    if worn:
        # toe patch + scuffs + frayed lace
        ctx.d.rounded_rectangle([(cx+150*s)*SS, (gy-104*s)*SS, (cx+238*s)*SS, (gy-44*s)*SS],
                                radius=int(14*s*SS), fill=(86, 60, 34, 255),
                                outline=(240, 220, 180, 220), width=max(2, int(3*s*SS)))
        rng = np.random.default_rng(9)
        for _ in range(30):
            px = cx + (rng.random()-0.45)*500*s; py = gy - rng.random()*170*s - 20*s
            ctx.line([(px, py), (px+18*s, py+4*s)], fill=(60, 44, 24, 150), width=max(2, int(3*s)))
        ctx.line([(cx+96*s, gy-132*s), (cx+150*s, gy-84*s)],
                 fill=(214, 202, 178, 255), width=max(3, int(8*s)))
    else:
        # clean shine + dust film on top
        ctx.line([(cx-210*s, gy-210*s), (cx-40*s, gy-172*s)], fill=(255, 255, 255, 120), width=max(3, int(10*s)))
        rng = np.random.default_rng(6)
        for _ in range(70):
            px = cx + (rng.random()-0.5)*520*s; py = gy - 60*s - rng.random()*170*s
            ctx.ellipse([px-3, py-3, px+3, py+3], fill=(210, 204, 188, 120))
    if label:
        ctx.text((cx, gy + 74*s), label, 46*s, (label_col or MUTED)+(255,), "ExtraBold", spacing=5)

# ---- HUD overlay (drawn AFTER camera, always readable/safe) ----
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
        tot = sum(ws) + spacing*(len(s)-1); x = xy[0]-tot/2
        for ch, w in zip(s, ws):
            d.text((x+2, xy[1]+2), ch, font=f, fill=(0, 0, 0, 190), anchor="lm")
            d.text((x, xy[1]), ch, font=f, fill=fill, anchor="lm"); x += w+spacing
        return tot
    d.text((xy[0]+2, xy[1]+2), s, font=f, fill=(0, 0, 0, 190), anchor=anchor)
    d.text(xy, s, font=f, fill=fill, anchor=anchor)
    return d.textlength(s, font=f)

def hud(img, t):
    d = _ID.Draw(img, "RGBA")
    if t < 29.2:  # DAY counter big top + DISCIPLINE vs MOTIVATION legend
        for i in range(44):
            d.rectangle([0, i*10, W, i*10+10], fill=(3, 5, 10, int(155*(1-i/44))))
        day = day_at(t)
        # tick pop when day changes
        pop = 1.0
        for tt, dd in DAY_TICKS:
            if 0 <= t-tt < 0.45:
                pop = 1.0 + 0.16*math.sin((t-tt)/0.45*math.pi)
        _ht(d, (540, 54), "DAY", 40, MUTED+(255,), spacing=22, weight="Bold")
        _ht(d, (540, 150), str(day), int(128*pop), GOLD_TXT+(255,))
        # legend pills
        for cx, s, col, dot in ((212, "MOTIVATION", (196, 202, 214), GREY),
                                (868, "DISCIPLINE", (250, 252, 254), GOLD)):
            w = _hf(38).getlength(s) + 74
            d.rounded_rectangle([cx-w/2, 226, cx+w/2, 286], radius=30,
                                fill=(8, 11, 20, 215), outline=col+(200,), width=3)
            d.ellipse([cx-w/2+18, 243, cx-w/2+44, 269], fill=dot+(255,))
            _ht(d, (cx+16, 257), s, 38, col+(255,), spacing=2)
        # caption pill bottom
        for i in range(26):
            d.rectangle([0, H-260+i*10, W, H-250+i*10], fill=(3, 5, 10, int(125*i/26)))
        cur = None
        for (ts, text, acc) in CAPTIONS:
            if t >= ts:
                cur = (ts, text, acc)
        if cur and t < 26.6:
            ts, text, acc = cur; a = seg(t, ts, ts+0.22); size = 72
            words = text.split(); f = _hf(size)
            widths = [d.textlength(w+" ", font=f) for w in words]
            total = sum(widths) - d.textlength(" ", font=f)
            y = 1708 + (1-a)*16
            d.rounded_rectangle([540-total/2-36, y-54, 540+total/2+36, y+54], radius=27,
                                fill=(4, 6, 12, int(175*a)))
            x = 540 - total/2
            for w, ww in zip(words, widths):
                col = GOLD_TXT if acc and w.strip(".,:").lower() == acc.lower() else (248, 250, 253)
                _ht(d, (x, y), w, size, col+(int(255*a),), anchor="lm")
                x += ww
    if t >= MORAL_T:  # moral tableau HUD, word by word
        for i in range(58):
            d.rectangle([0, i*10, W, i*10+10], fill=(3, 5, 10, int(170*(1-i/58))))
        lines = ["Nobody claps on", "day thirty.", "Keep going."]
        shown = int((t-MORAL_T)/0.26)+1; idx = 0; y = 268
        for line in lines:
            ws = line.split(); f = _hf(96)
            widths = [d.textlength(w+" ", font=f) for w in ws]
            total = sum(widths) - d.textlength(" ", font=f); x = 540-total/2
            for w, ww in zip(ws, widths):
                if idx < shown:
                    a = seg(t, MORAL_T+idx*0.26, MORAL_T+idx*0.26+0.3)
                    col = GOLD_TXT if w.strip(".") in ("thirty", "going") else (250, 252, 254)
                    _ht(d, (x, y), w, 96, col+(int(255*a),), anchor="lm")
                x += ww; idx += 1
            y += 114
        if t > 32.9:
            a = seg(t, 32.9, 33.5)
            _ht(d, (540, 640), TAGLINE.upper(), 42, (214, 224, 240, int(255*a)), spacing=8, weight="Bold")
            _ht(d, (540, 698), "DRAWN TO GROWTH", 34, MUTED+(int(235*a),), spacing=10, weight="Bold")
    return img

# ---- camera shot list: framing change every ~2-2.5s, hard cuts at scenes ----
# (t0, t1, scale0, scale1, cx0, cx1, cy0, cy1)
SHOTS = [
    (0.0, 2.3, 1.30, 1.12, 530, 540, 920, 1020),     # alarm huge -> bedroom reveal
    (2.3, 4.5, 1.16, 1.24, 540, 520, 1120, 1130),    # both run dawn street
    (4.5, 6.9, 1.40, 1.46, 610, 630, 1130, 1120),    # grey arms-high CU
    (6.9, 10.3, 1.16, 1.46, 540, 370, 1020, 1000),   # day3 bedroom -> blanket CU
    (10.3, 12.5, 1.18, 1.30, 500, 470, 1130, 1130),  # hero alone, dark window
    (12.5, 14.6, 1.62, 1.70, 470, 470, 1140, 1140),  # hero face/stride CU
    (14.6, 17.3, 1.22, 1.34, 500, 480, 1130, 1140),  # rain wide
    (17.3, 19.9, 1.66, 1.74, 480, 480, 1200, 1210),  # rain shoes/splash CU
    (19.9, 22.4, 1.20, 1.30, 510, 490, 1120, 1120),  # fog wide, day ticks
    (22.4, 24.9, 1.58, 1.66, 490, 490, 1130, 1130),  # fog hero CU, breath
    (24.9, 27.0, 1.08, 1.20, 540, 540, 800, 820),  # two shoe pairs
    (27.0, 29.2, 1.28, 1.58, 640, 730, 880, 860),  # push into worn shoe
    (29.2, 31.6, 1.24, 1.36, 500, 500, 1150, 1160),  # tableau tie shoe
    (31.6, 33.6, 1.30, 1.38, 500, 510, 1120, 1120),  # stands, looks at camera
    (33.6, 36.0, 1.22, 1.34, 540, 560, 1120, 1080),  # runs out, alarm loop
]
def camera(t):
    for (t0, t1, s0, s1, x0, x1, y0, y1) in SHOTS:
        if t0 <= t < t1 or (t >= SHOTS[-1][1] and t1 == SHOTS[-1][1]):
            k = seg(t, t0, t1)
            return lerp(s0, s1, k), lerp(x0, x1, k), lerp(y0, y1, k)
    _, _, s1, _, x1, _, y1 = SHOTS[-1][0], 0, SHOTS[-1][3], 0, SHOTS[-1][5], 0, SHOTS[-1][7]
    return s1, x1, y1

def _figure(ctx, x, gy, h, color, pose, token, shoe, glow=0.55, facing=1):
    layer, ld = figure_layer()
    draw_figure(ld, x, gy, h, color, pose, facing=facing, token=token,
                token_kind="band" if token == GOLD else "cap", shoe=shoe)
    composite_figure(ctx, layer, gy, glow=glow, reflect=0.30, shadow_x=[(x, 112)])

def frame(t):
    # scene sky warmth
    if t < 2.3 or 6.9 <= t < 10.3:
        sky = ((6, 8, 15), (14, 18, 32))
    elif 14.6 <= t < 19.9:
        sky = ((8, 11, 20), (22, 28, 44))       # rain grey-blue
    elif 19.9 <= t < 24.9:
        sky = ((13, 16, 26), (34, 38, 52))      # fog grey dawn
    elif t >= 29.2:
        k = seg(t, 29.2, 33.0)
        sky = (mix((10, 13, 26), (22, 24, 44), k), mix((30, 30, 44), (86, 58, 40), k))
    else:
        sky = ((8, 11, 22), (36, 34, 48))       # dawn street
    ctx = Ctx(sky[0], sky[1])

    if t < 2.3 or 6.9 <= t < 10.3:
        # ---- bedroom ----
        day3 = t >= 6.9
        bedroom(ctx, t, day3=day3)
        if not day3:
            # hero already tying shoe by window light
            bob = math.sin(t*7)*0.012
            _figure(ctx, 676, 1288, FIG_H*0.98, WHITE, tie_pose(bob), GOLD, GOLD, glow=0.62)
            paste_glow(ctx, 676, 1080, 300, GOLD, 0.16)
        else:
            # hero gone: faint gold shoe prints to the door
            for k in range(4):
                px = 700 + k*86; py = 1306 - k*8
                ctx.ellipse([px-20, py-7, px+20, py+7], fill=GOLD+(70-k*12,))
        particles(ctx, t, "dust", 30, (0, 420, W, 1500), seed=5, speed=0.5)
    elif t < 6.9:
        # ---- dawn street, both run ----
        street(ctx, t, "dawn")
        x_h = 430
        gap = clamp((at(D_GREY, t) - at(D_HERO, t)) * 24, -60, 228)
        x_g = x_h + 150 + gap
        # speed lines
        for (xx0, vv) in ((x_h, _speed_hero(t)), (x_g, _speed_grey(t))):
            if vv > 6:
                rng = np.random.default_rng(int(t*FPS) + int(xx0))
                for i in range(6):
                    yy = GY - 60 - rng.random()*380
                    ln = (46 + rng.random()*130) * (vv/12.0)
                    xx = xx0 - 100 - rng.random()*260
                    ctx.line([(xx, yy), (xx-ln, yy)], fill=(200, 222, 238, 34), width=3)
        _figure(ctx, x_g, GY, FIG_H, GREY, grey_run(t), GREY_D, GREY, glow=0.20)
        _figure(ctx, x_h, GY, FIG_H, WHITE, hero_run(t), GOLD, GOLD, glow=0.62)
        particles(ctx, t, "dust", 36, (0, 460, W, 1700), seed=5, speed=0.8)
    elif t < 24.9:
        # ---- hero alone: empty / rain / fog ----
        mode = "empty" if t < 14.6 else ("rain" if t < 19.9 else "fog")
        street(ctx, t, mode)
        x_h = 470
        lean = 0.028 if mode == "fog" else None   # slower, upright in fog
        _figure(ctx, x_h, GY, FIG_H, WHITE, hero_run(t, lean=lean), GOLD, GOLD,
                glow=0.58 if mode != "fog" else 0.66)
        if mode == "rain":
            particles(ctx, t, "rain", 150, (0, 300, W, GY+160), seed=8,
                      color=(178, 198, 226), speed=1.0)
            # splashes at feet
            rng = np.random.default_rng(int(t*FPS))
            for i in range(14):
                px = x_h - 190 + rng.random()*420; py = GY + 8 + rng.random()*46
                ctx.ellipse([px-16, py-4, px+16, py+4], outline=(190, 208, 232, 130), width=2)
        elif mode == "fog":
            # breath puffs
            for k in range(3):
                ph = (t*0.55 + k/3) % 1.0
                bx = x_h + 66 + ph*90; by = GY - FIG_H*0.86 + ph*16
                r = 10 + ph*26
                ctx.ellipse([bx-r, by-r*0.7, bx+r, by+r*0.7],
                            fill=(220, 228, 240, int(90*(1-ph))))
            particles(ctx, t, "dust", 26, (0, 500, W, 1600), seed=7,
                      color=(200, 208, 224), speed=0.4)
        else:
            particles(ctx, t, "dust", 34, (0, 460, W, 1700), seed=5, speed=0.7)
    elif t < 29.2:
        # ---- reversal: two shoe pairs ----
        paste_glow(ctx, 760, 1240, 560, GOLD, 0.20)
        ctx.rect([0, 1180, W, H], fill=(11, 14, 24, 255))
        ctx.rect([0, 1180, W, 1185], fill=GOLD+(140,))
        # door silhouettes behind each pair
        for dx, col in ((92, (20, 25, 42)), (612, (26, 28, 44))):
            ctx.rect([dx, 520, dx+376, 1180], fill=col+(255,))
            ctx.rect([dx+22, 556, dx+354, 920], outline=(64, 74, 100, 200), width=4)
            ctx.ellipse([dx+322, 960, dx+342, 980], fill=GOLD+(170,))
            ctx.rect([dx+22, 946, dx+354, 1150], outline=(52, 62, 88, 180), width=4)
        ctx.rect([634, 1172, 966, 1180], fill=GOLD+(110,))  # dawn light under hero door
        draw_shoe_large(ctx, 272, 1176, 0.80, worn=False, label="CLEAN. DUSTY.", label_col=MUTED)
        draw_shoe_large(ctx, 808, 1176, 0.80, worn=True, label="WORN THIN.", label_col=GOLD_TXT)
        particles(ctx, t, "dust", 40, (0, 460, W, 1600), seed=5,
                  color=(250, 214, 150), speed=0.5)
    else:
        # ---- moral tableau: tie worn shoe, stand, run out, alarm loop ----
        street(ctx, t, "tableau")
        if t < 31.6:
            bob = math.sin(t*6.5)*0.012*(1-seg(t, 30.9, 31.6))
            pose = blend(tie_pose(bob), stand_pose(
                lean=0.03, hands=[(-0.15, 0.20), (0.17, 0.20)],
                feet=[(-0.14, 0.54), (0.17, 0.54)]), seg(t, 31.0, 31.6))
            pose.gaze = lerp(0.85, 0.0, seg(t, 31.2, 31.6))  # looks at camera
            x_h = 500
        elif t < 33.6:
            pose = stand_pose(lean=0.02 + 0.008*math.sin(t*1.8),
                              hands=[(-0.15, 0.20), (0.17, 0.20)],
                              feet=[(-0.14, 0.54), (0.17, 0.54)])
            pose.gaze = lerp(0.0, 1.0, seg(t, 32.9, 33.6))
            pose.head_dy = 0.006*math.sin(t*1.8)
            x_h = 500
        else:
            pose = hero_run(t)
            x_h = 500 + (at(D_HERO, t) - at(D_HERO, 33.6)) * 95
        _figure(ctx, x_h, GY, FIG_H*1.06, WHITE, pose, GOLD, GOLD, glow=0.66)
        # worn shoe pair left behind? no — he wears them; gold dust in dawn
        particles(ctx, t, "dust", 48, (0, 480, W, 1720), seed=5,
                  color=(250, 214, 150), speed=0.55)
        if t > 34.9:  # loop: alarm rises foreground, tomorrow 5:00
            k = seg(t, 34.9, 35.7)
            cy = lerp(1980, 1560, k)
            ctx.rect([0, 1420, W, H], fill=(4, 6, 12, int(120*k)))
            draw_alarm(ctx, 540, cy, 150, t, ringing=k, alpha=int(255*k))

    cam_s, cam_cx, cam_cy = camera(t)
    return hud(ctx.finish(cam_scale=cam_s, cam_cx=cam_cx, cam_cy=cam_cy,
                          vignette=0.52), t)

if __name__ == "__main__":
    for tt in (0, 2.3, 4.5, 6.9, 10.3, 14.6, 19.9, 24.9, 29.2, 33.6, 36):
        print(tt, "day", day_at(tt), "hero", round(at(D_HERO, tt), 1),
              "grey", round(at(D_GREY, tt), 1))
