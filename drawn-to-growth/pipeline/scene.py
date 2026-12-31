"""Story #2 — Why Did Looking Sideways Slow Him? (captions + music, wordless)
Two stacked lanes, distance counters, one accent (gold ribbon/moral).
Beats/captions/moral exactly per first5-v2-stories.md #2.
"""
import math
import numpy as np
from PIL import Image, ImageDraw
from engine import *

DUR = 34.0
FINISH = 300.0
LANE1_Y = 960   # watcher (top)
LANE2_Y = 1560   # forward (bottom)
FIG_H = 482          # v3: larger in frame (camera scale adds more)
PX_M = 13.2
CENTER_X = 505

CAPTIONS = [  # (t_start, text, accent_word)
    (0.0, "Same start.", None),
    (2.0, "Same road.", None),
    (4.0, "He ran fast...", "fast"),
    (6.5, "then looked sideways.", "sideways"),
    (9.5, "One look. One stumble.", "stumble"),
    (13.0, "He copied the other stride.", "copied"),
    (16.5, "And lost his own.", "lost"),
    (20.0, "Now he watched...", "watched"),
    (22.5, "instead of running.", "running"),
    (26.0, "Eyes forward wins.", "forward"),
]
MORAL = "Your race ends when you watch theirs."
MORAL_T = 30.6
TAGLINE = "Tiny Stories. Big Motivation."

# ---- speed profiles -> distances / gait phase (integrated once) ----
def _speed_red(t):
    if t < 1.0: return 0.0
    if t < 1.7: return lerp(0, 14.6, seg(t, 1.0, 1.7))          # surge ahead
    if t < 4.4: return 14.6
    if t < 6.4: return lerp(14.6, 11.2, seg(t, 4.4, 6.4))      # looking back
    if t < 7.3: return 11.2
    if t < 8.7: return lerp(11.2, 3.6, seg(t, 7.3, 7.9)) if t < 7.9 else lerp(3.6, 8.5, seg(t, 7.9, 8.7))  # stumble
    if t < 12.8: return lerp(8.5, 11.6, seg(t, 8.7, 10.5))
    if t < 16.6: return lerp(11.6, 10.2, seg(t, 12.8, 14.0))   # copying stride
    if t < 17.3: return lerp(10.2, 6.0, seg(t, 16.6, 17.3))
    if t < 18.9: return lerp(6.0, 1.6, seg(t, 17.3, 17.9)) if t < 17.9 else lerp(1.6, 7.5, seg(t, 17.9, 18.9))  # knee drop
    if t < 20.4: return lerp(7.5, 10.4, seg(t, 18.9, 20.4))
    if t < 23.1: return lerp(10.4, 8.2, seg(t, 20.4, 22.0))    # watching, drifting
    if t < 24.2: return lerp(8.2, 2.8, seg(t, 23.1, 23.5)) if t < 23.5 else lerp(2.8, 6.2, seg(t, 23.5, 24.2))  # cone
    if t < 27.6: return 6.2                                     # limping, staring
    if t < 29.4: return lerp(6.2, 0.0, seg(t, 27.6, 29.2))     # gives up, sits
    return 0.0

def _speed_teal(t):
    if t < 1.0: return 0.0
    if t < 1.8: return lerp(0, 11.4, seg(t, 1.0, 1.8))
    if t < 25.8: return 11.4
    if t < 27.8: return lerp(11.4, 12.6, seg(t, 25.8, 27.0))   # finishing surge
    if t < 29.3: return lerp(12.6, 0.0, seg(t, 27.9, 29.3))    # through ribbon, stops
    return 0.0

NFR = int(DUR * FPS) + 1
def _integrate(speed_fn):
    d = np.zeros(NFR); ph = np.zeros(NFR)
    for i in range(1, NFR):
        t = i / FPS
        v = speed_fn(t - 0.5 / FPS)
        d[i] = d[i-1] + v / FPS
        ph[i] = ph[i-1] + (v / 7.6) / FPS    # cycle length 7.6 m -> ~1.5 Hz
    return d, ph
D_RED, PH_RED = _integrate(_speed_red)
D_TEAL, PH_TEAL = _integrate(_speed_teal)
def _dash(speed_fn):
    off = np.zeros(NFR)
    for i in range(1, NFR):
        off[i] = off[i-1] + 72.0 * speed_fn(i/FPS - 0.5/FPS) / FPS
    return off
DASH_RED, DASH_TEAL = _dash(_speed_red), _dash(_speed_teal)
CAM = np.zeros(NFR)
for i in range(NFR):
    w_t = 0.5 + 0.22 * min(1.0, max(0.0, (i/FPS - 24.0) / 4.0))
    target = D_RED[i]*(1-w_t) + D_TEAL[i]*w_t
    CAM[i] = target if i == 0 else CAM[i-1] + (target - CAM[i-1]) * 0.045
# keep camera from drifting back at the end tableau
CAM = np.maximum.accumulate(CAM)
# ease back toward midpoint after ribbon so Watcher re-enters before the cut
for i in range(NFR):
    t = i / FPS
    if t > 28.4:
        mid = (D_RED[i] + D_TEAL[i]) / 2
        k = min(1.0, (t - 28.4) / 1.0)
        CAM[i] = CAM[i] * (1 - 0.55 * k) + mid * (0.55 * k)

def at(arr, t):
    i = clamp(t * FPS, 0, NFR - 1)
    i0 = int(i); f = i - i0
    return float(arr[i0] * (1 - f) + arr[min(i0 + 1, NFR - 1)] * f)

EVENTS = [  # (time, sfx) — audio sync
    (0.98, "whistle"), (7.45, "stumble"), (7.8, "thud"), (17.55, "thud"),
    (23.25, "cone"), (27.82, "ribbon"), (27.9, "cheer"), (30.6, "chime"),
]
# soft footfalls synced to hero strikes (phase crossing 0 / 0.5)
for _i in range(1, NFR):
    _t = _i / FPS
    if 1.2 < _t < 27.8 and int(PH_TEAL[_i] * 2) != int(PH_TEAL[_i-1] * 2):
        EVENTS.append((_t, "step"))

# ---- pose helpers ----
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

def crouch_pose(gaze):
    p = Pose(); p.hip_h = 0.37; p.lean = 0.30; p.shoulder_dy = 0.07
    p.head_dx = 0.04; p.head_dy = -0.02; p.gaze = gaze
    p.feet = [(-0.34, 0.37), (0.02, 0.37)]
    p.hands = [(0.13, 0.40), (0.07, 0.43)]   # fingertips near ground
    p.elbow_bend = [1, 1]
    return p

def stumble_pose(t, phase):
    p = gait_pose(phase, 0.45)
    w = (t - 7.3) * 9.0
    p.lean = 0.02 + 0.16 * math.sin(w * 0.7)
    p.hip_h = 0.44 + 0.02 * math.sin(w)
    p.hands = [(math.cos(w) * 0.30, -0.18 + math.sin(w) * 0.26),
               (math.cos(w + math.pi) * 0.30, -0.18 + math.sin(w + math.pi) * 0.26)]
    p.elbow_bend = [1, -1]; p.gaze = -1
    p.feet = [(-0.30, 0.44), (0.26, 0.36)]
    return p

def knee_pose():
    p = Pose(); p.hip_h = 0.30; p.lean = 0.16; p.head_dx = 0.02; p.gaze = -0.6
    p.feet = [(-0.06, 0.30), (0.30, 0.30)]       # one knee down, one foot planted
    p.knee_bend = [-1, -1]
    p.hands = [(0.34, 0.26), (-0.10, 0.10)]      # hand braced on ground
    p.elbow_bend = [1, -1]
    return p

def sit_pose(gaze=0.4):
    p = Pose(); p.hip_h = 0.17; p.lean = 0.10; p.head_dy = 0.03; p.gaze = gaze
    p.feet = [(0.42, 0.17), (0.36, 0.17)]        # legs stretched forward, seated
    p.knee_bend = [-1, -1]
    p.hands = [(-0.22, 0.15), (0.05, 0.16)]      # hands planted behind/beside
    p.elbow_bend = [1, 1]
    return p

def watcher_pose(t):
    ph = at(PH_RED, t); v = _speed_red(t)
    run = gait_pose(ph, clamp(v / 12.5, 0.25, 1.15))
    # gaze story: back at start, forward briefly, then keeps looking back
    gaze = 1.0
    gaze = lerp(-1.0, 1.0, seg(t, 1.15, 1.7)) if t < 4.2 else gaze
    if 4.2 <= t < 12.8: gaze = lerp(1.0, -1.0, seg(t, 4.2, 4.8)) if t < 9.8 else lerp(-1.0, 1.0, seg(t, 9.8, 10.6))
    if 12.8 <= t < 19.6: gaze = lerp(1.0, -1.0, seg(t, 12.8, 13.5))
    if 19.6 <= t < 27.6: gaze = -1.0 if t > 20.6 else lerp(-1.0, 1.0, seg(t, 19.6, 20.2)) * -1 * -1
    if t >= 27.6: gaze = lerp(-1.0, 0.3, seg(t, 28.2, 29.4))
    run.gaze = gaze
    run.head_dx += -0.035 * max(0.0, -gaze)      # head turns back
    if t < 1.35:
        return blend(crouch_pose(-1.0), run, seg(t, 1.0, 1.35))
    if 6.85 <= t < 7.3:  # anticipation: toe catches, body pitches, arms start to windmill
        k = seg(t, 6.85, 7.3)
        run.lean += 0.05 * k; run.hip_h -= 0.018 * k
        run.head_dx += 0.03 * k
        run.hands = [(lerp(run.hands[0][0], -0.34, k), lerp(run.hands[0][1], -0.30, k)),
                     (lerp(run.hands[1][0], 0.36, k), lerp(run.hands[1][1], -0.36, k))]
        return run
    if 7.3 <= t < 8.8:
        k = pulse(t, 7.3, 7.55, 8.35, 8.8)
        sp = stumble_pose(t, ph)
        sp.hip_h -= 0.03 * pulse(t, 7.55, 7.8, 8.0, 8.4)  # squash on landing
        return blend(run, sp, k)
    if 13.0 <= t < 16.8:
        # copying: exaggerated long stride, arms stiff, synced wrong
        cp = gait_pose(at(PH_TEAL, t) + 0.5, 1.05, stride=1.28, arm_amp=0.35)
        cp.gaze = -1.0; cp.lean = 0.055
        return blend(run, cp, pulse(t, 13.0, 13.7, 16.2, 16.8))
    if 17.2 <= t < 19.2:
        return blend(run, knee_pose(), pulse(t, 17.2, 17.65, 18.55, 19.2))
    if 23.1 <= t < 24.3:                          # cone hop
        hp = gait_pose(ph, 0.5); hp.hip_h += 0.10 * math.sin(seg(t, 23.1, 24.0) * math.pi)
        hp.lean = 0.02; hp.gaze = -1.0
        hp.hands = [(-0.30, -0.28), (0.32, -0.34)]
        return blend(run, hp, pulse(t, 23.1, 23.35, 23.95, 24.3))
    if t >= 28.3:
        return blend(run, sit_pose(), seg(t, 28.3, 29.3))
    return run

def forward_pose(t):
    ph = at(PH_TEAL, t); v = _speed_teal(t)
    run = gait_pose(ph, clamp(v / 12.5, 0.3, 1.12))
    run.gaze = 1.0
    if t < 1.35:
        return blend(crouch_pose(1.0), run, seg(t, 1.0, 1.35))
    if 27.85 <= t < 29.6:                         # ribbon break: arms up, then settle
        up = stand_pose(lean=0.04, hands=[(-0.26, -0.52), (0.30, -0.55)],
                        feet=[(-0.16, 0.54), (0.22, 0.46)])
        up.gaze = 1.0
        return blend(run, up, pulse(t, 27.85, 28.25, 29.0, 29.6))
    return run

# ---- set dressing ----
_rng = np.random.default_rng(11)
CROWD = [(_rng.random(), _rng.random(), 0.5 + _rng.random()) for _ in range(260)]
STARS = [(_rng.random(), _rng.random() * 0.30, 0.6 + _rng.random() * 1.6) for _ in range(90)]

def backdrop(ctx, t, cam_d, warm):
    # stars fade as dawn warmth rises
    for (sx, sy, r) in STARS:
        a = int(90 * (1 - warm) * (0.5 + 0.5 * math.sin(t * 1.3 + sx * 40)))
        if a > 4:
            ctx.ellipse([sx*W-r, sy*H-r, sx*W+r, sy*H+r], fill=(210, 225, 255, a))
    # distant skyline silhouette (slow parallax)
    off = -(cam_d * 3.4) % 360
    for i in range(-1, 5):
        bx = off + i * 360
        for j, (bw, bh) in enumerate([(90, 150), (70, 210), (110, 120), (64, 180)]):
            x = bx + j * 92
            ctx.rect([x, 560 - bh, x + bw, 560], fill=(13, 17, 29, 255))
            for wy in range(int(560-bh)+24, 540, 34):
                if (j * 7 + wy) % 3 == 0:
                    ctx.rect([x+14, wy, x+24, wy+12], fill=(244, 183, 64, 46))
    # crowd: layered head+shoulder silhouettes, 3 depth rows, slight motion;
    # jumps after the ribbon break. Parallax faster than skyline.
    cheer = seg(t, 27.85, 28.4) * (1 - seg(t, 29.4, 30.2))
    for row, (dy, r0, alpha, par) in enumerate((
            (-505, 7.0, 55, 0.006), (-468, 9.0, 80, 0.009), (-428, 11.5, 115, 0.013))):
        for (cxr, cyr, s) in CROWD[row::3]:
            x = ((cxr - cam_d * par) % 1.0) * W
            y = LANE1_Y + dy + cyr * 26
            r = r0 * (0.75 + 0.4 * s)
            bob = math.sin(t * (2.2 + 5.0 * cheer) + cxr * 60) * (2.0 + 7.0 * cheer)
            col = (20 + row * 5, 26 + row * 6, 44 + row * 8, alpha)
            ctx.ellipse([x-r*1.25, y+r*0.55+bob, x+r*1.25, y+r*2.3+bob], fill=col)  # shoulders
            ctx.ellipse([x-r, y-r+bob, x+r, y+r+bob], fill=col)                     # head
            if cxr > 0.93:  # phone light
                ctx.ellipse([x+8, y-16+bob, x+13, y-9+bob], fill=(220, 232, 255, 170))
    ctx.rect([0, LANE1_Y-392, W, LANE1_Y-388], fill=(40, 50, 76, 170))  # rail

def floodlights(ctx, t):
    for lane_y in (LANE1_Y, LANE2_Y):
        for fx in (120, 960):
            # cone
            ctx.poly([(fx-26, lane_y-560), (fx+26, lane_y-560),
                      (fx+330*(1 if fx < 540 else -1), lane_y+6),
                      (fx-330*(1 if fx < 540 else -1), lane_y+6)],
                     fill=(190, 215, 255, 8))
            if lane_y == LANE1_Y:
                paste_glow(ctx, fx, lane_y-566, 90, (200, 224, 255), 0.30)
                ctx.rect([fx-30, lane_y-580, fx+30, lane_y-552], fill=(52, 62, 86, 255))
                for i in range(3):
                    ctx.ellipse([fx-22+i*17, lane_y-574, fx-10+i*17, lane_y-560],
                                fill=(235, 244, 255, 235))

def track(ctx, t, cam_d, lane_y, accent_line, minimal=False, dash_off=0.0):
    # ground plane + sheen
    ctx.rect([0, lane_y, W, lane_y+150], fill=(11, 14, 24, 255))
    ctx.rect([0, lane_y, W, lane_y+3], fill=accent_line+(190,))
    # lane dashes scroll at stance-foot ground speed (no skating/dragging)
    base = -(dash_off % 190)
    for k in range(-1, 8):
        x = base + k * 190
        ctx.rect([x, lane_y+36, x+64, lane_y+41], fill=(130, 144, 170, 78))
        ctx.rect([x+95, lane_y+88, x+159, lane_y+93], fill=(130, 144, 170, 40))
    # track texture: speckles + scuffs scrolling at ground speed (speed feel)
    sp = -(dash_off % 97)
    for k in range(-1, 13):
        x = sp + k * 97
        for j, (dx, dy, ln) in enumerate(((12, 18, 22), (48, 62, 30), (76, 118, 26), (30, 134, 18))):
            ctx.line([(x+dx, lane_y+dy), (x+dx+ln, lane_y+dy)],
                     fill=(150, 164, 190, 26 + 10 * j), width=2)
    # foreground marker posts sweeping past (fast parallax, bottom of lane)
    fp = -((dash_off * 1.9) % 720)
    for k in range(-1, 3):
        x = fp + k * 720
        ctx.rect([x, lane_y+96, x+13, lane_y+196], fill=(7, 9, 16, 190))
        ctx.rect([x, lane_y+96, x+13, lane_y+108], fill=accent_line+(120,))
    # distance boards every 50 m
    for m in (range(50, 351, 50) if not minimal else []):
        x = CENTER_X + (m - cam_d) * PX_M
        if -90 < x < W + 90:
            ctx.rect([x-3, lane_y-64, x+3, lane_y], fill=(70, 80, 104, 255))
            ctx.rect([x-34, lane_y-118, x+34, lane_y-62], fill=(18, 24, 40, 255),
                     outline=(96, 110, 140, 255), width=2)
            ctx.text((x, lane_y-90), str(m), 40, (205, 216, 236, 255), "Bold")
    # cones in watcher lane (fixed world positions)
    if lane_y == LANE1_Y and not minimal:
        for cm, hit_t in ((96, None), (186, None), (225.5, 23.25)):
            x = CENTER_X + (cm - cam_d) * PX_M
            if not (-60 < x < W + 60):
                continue
            tip = seg(t, hit_t, hit_t + 0.45) if hit_t else 0.0
            if tip < 0.5:
                ctx.poly([(x-17, lane_y), (x+17, lane_y), (x+5, lane_y-46), (x-5, lane_y-46)],
                         fill=(206, 96, 44, 255))
                ctx.rect([x-11, lane_y-28, x+11, lane_y-19], fill=(240, 240, 244, 255))
            else:  # knocked over, rolling
                rx = x + (t - hit_t) * 130
                rot = (t - hit_t) * 6
                ctx.poly([(rx-24, lane_y-4), (rx+24, lane_y-4), (rx+6, lane_y-22), (rx-8, lane_y-20)],
                         fill=(206, 96, 44, 255))
                ctx.rect([rx-12, lane_y-16, rx+10, lane_y-9], fill=(240, 240, 244, 255))

def finish_line(ctx, t, cam_d):
    x = CENTER_X + (FINISH - cam_d) * PX_M
    if x < -160 or x > W + 160:
        return
    for lane_y in (LANE1_Y, LANE2_Y):
        # checkered ground strip
        for i in range(6):
            for j in range(2):
                c = (225, 230, 240, 200) if (i + j) % 2 == 0 else (20, 24, 38, 220)
                ctx.rect([x-14+j*14, lane_y+4+i*13, x+j*14, lane_y+17+i*13], fill=c)
    # gold ribbon across forward lane + posts (breaks at 27.82)
    gy = LANE2_Y
    for px in (x-6, x+150):
        ctx.rect([px-5, gy-330, px+5, gy], fill=(84, 94, 120, 255))
        paste_glow(ctx, px, gy-336, 42, GOLD, 0.35)
        ctx.ellipse([px-9, gy-345, px+9, gy-327], fill=GOLD+(255,))
    brk = seg(t, 27.82, 28.15)
    ry = gy - 268
    if brk <= 0:
        sag = 7 * math.sin(t * 3.1)
        ctx.poly([(x-6, ry), (x+72, ry+10+sag), (x+150, ry), (x+150, ry+17),
                  (x+72, ry+27+sag), (x-6, ry+17)], fill=GOLD+(255,))
        ctx.text((x+72, ry-42), "FINISH", 40, GOLD_TXT+(255,), "ExtraBold", spacing=6, shadow=2)
    else:
        # two halves flutter away
        for sgn, x0 in ((-1, x-6), (1, x+150)):
            fx = x0 + sgn * brk * 34
            fy = ry + brk * brk * 150
            ctx.poly([(x0, ry), (fx+sgn*40, fy+18*math.sin(t*14+sgn)),
                      (fx+sgn*36, fy+30), (x0, ry+17)], fill=GOLD+(255,))

def dust_burst(ctx, x, gy, t0, t, color=(190, 200, 220), n=16, power=1.0):
    dt = t - t0
    if dt < 0 or dt > 0.85:
        return
    rng = np.random.default_rng(int(t0 * 100))
    for i in range(n):
        ang = rng.random() * math.pi
        spd = (60 + rng.random() * 190) * power
        px = x + math.cos(ang) * spd * dt * (1 if rng.random() > 0.5 else -1)
        py = gy - abs(math.sin(ang)) * spd * dt + 260 * dt * dt
        r = 2 + rng.random() * 5 * (1 - dt)
        a = int(150 * (1 - dt / 0.85))
        ctx.ellipse([px-r, py-r, px+r, py+r], fill=color+(a,))

# ---- HUD overlay (drawn AFTER camera move, always readable/safe) ----
from PIL import ImageDraw as _ID, ImageFont as _IF
_hfonts = {}
def _hf(size, weight="ExtraBold"):
    k=(size,weight)
    if k not in _hfonts:
        _hfonts[k]=_IF.truetype(FONT_DIR+f"NotoSans-Condensed{weight}.ttf", size)
    return _hfonts[k]
def _ht(d, xy, s, size, fill, anchor="mm", spacing=0, weight="ExtraBold"):
    f=_hf(size,weight)
    if spacing:
        ws=[d.textlength(ch,font=f) for ch in s]
        tot=sum(ws)+spacing*(len(s)-1); x=xy[0]-tot/2
        for ch,w in zip(s,ws):
            d.text((x+2,xy[1]+2),ch,font=f,fill=(0,0,0,190),anchor="lm")
            d.text((x,xy[1]),ch,font=f,fill=fill,anchor="lm"); x+=w+spacing
        return tot
    d.text((xy[0]+2,xy[1]+2),s,font=f,fill=(0,0,0,190),anchor=anchor)
    d.text(xy,s,font=f,fill=fill,anchor=anchor)
    return d.textlength(s,font=f)

def hud(img, t):
    d=_ID.Draw(img,"RGBA")
    if t < 29.4:  # race HUD: counters + gap pill + caption, bigger/bolder
        d_r, d_t = at(D_RED,t), at(D_TEAL,t)
        # top scrim for legibility over close-ups
        for i in range(46):
            d.rectangle([0,i*10,W,i*10+10],fill=(3,5,10,int(150*(1-i/46))))
        _ht(d,(540,52),"DISTANCE",34,MUTED+(255,),spacing=16,weight="Bold")
        _ht(d,(272,104),"WATCHING OTHERS",45,RED_TXT+(255,),spacing=2)
        _ht(d,(272,182),f"{int(d_r)} M",100,(232,220,220,255))
        _ht(d,(808,104),"EYES FORWARD",45,(244,250,252,255),spacing=2)
        _ht(d,(808,182),f"{int(d_t)} M",100,GOLD_TXT+(255,))
        d.line([(540,80),(540,222)],fill=(100,114,142,170),width=2)
        gap=d_t-d_r
        if t>2.2:
            if gap<-0.5: s,col=f"WATCHER +{abs(gap):.0f} M",RED_TXT
            elif gap>0.5: s,col=f"FORWARD +{gap:.0f} M",GOLD_TXT
            else: s,col="LEVEL",(244,248,252)
            w=_hf(46).getlength(s)+56
            d.rounded_rectangle([540-w/2,240,540+w/2,304],radius=32,
                                fill=(8,11,20,220),outline=col+(220,),width=3)
            _ht(d,(540,273),s,44,col+(255,),spacing=2)
        for i in range(26):
            d.rectangle([0,H-260+i*10,W,H-250+i*10],fill=(3,5,10,int(120*i/26)))
        cur=None
        for (ts,text,acc) in CAPTIONS:
            if t>=ts: cur=(ts,text,acc)
        if cur:
            ts,text,acc=cur; a=seg(t,ts,ts+0.22); size=70
            words=text.split(); f=_hf(size)
            widths=[d.textlength(w+" ",font=f) for w in words]
            total=sum(widths)-d.textlength(" ",font=f)
            # caption pill
            y=1708+(1-a)*16
            d.rounded_rectangle([540-total/2-34,y-52,540+total/2+34,y+52],radius=26,
                                fill=(4,6,12,int(168*a)))
            x=540-total/2
            for w,ww in zip(words,widths):
                col=GOLD_TXT if acc and w.strip(".,").lower()==acc else (248,250,253)
                _ht(d,(x,y),w,size,col+(int(255*a),),anchor="lm")
                x+=ww
    if t>=MORAL_T:  # moral tableau HUD
        for i in range(60):
            d.rectangle([0,i*10,W,i*10+10],fill=(3,5,10,int(165*(1-i/60))))
        lines=["Your race ends","when you watch theirs."]
        shown=int((t-MORAL_T)/0.24)+1; idx=0; y=300
        for line in lines:
            ws=line.split(); f=_hf(92)
            widths=[d.textlength(w+" ",font=f) for w in ws]
            total=sum(widths)-d.textlength(" ",font=f); x=540-total/2
            for w,ww in zip(ws,widths):
                if idx<shown:
                    a=seg(t,MORAL_T+idx*0.24,MORAL_T+idx*0.24+0.3)
                    col=GOLD_TXT if w.strip(".")=="watch" else (250,252,254)
                    _ht(d,(x,y),w,92,col+(int(255*a),),anchor="lm")
                x+=ww; idx+=1
            y+=112
        if t>32.35:
            a=seg(t,32.35,32.9)
            _ht(d,(540,580),TAGLINE.upper(),42,(214,224,240,int(255*a)),spacing=8,weight="Bold")
            _ht(d,(540,636),"DRAWN TO GROWTH",34,MUTED+(int(235*a),),spacing=10,weight="Bold")
    return img

# ---- camera shot list (v3): framing change every ~2-2.5s ----
# (t, scale, cy, focus) focus: mid / red / teal
SHOTS = [
    (0.0, 1.38, 1120, "mid"), (1.6, 1.38, 1120, "mid"),   # hook crouch, close
    (2.2, 1.14, 1025, "mid"), (3.9, 1.15, 1025, "mid"),   # launch wide
    (4.7, 1.90, 690, "red"),  (6.5, 1.90, 690, "red"),    # sideways look CU
    (7.4, 2.00, 700, "red"),  (9.4, 1.96, 695, "red"),    # stumble CU
    (10.3, 1.14, 1025, "mid"), (12.7, 1.14, 1025, "mid"),  # recovery wide
    (13.5, 1.82, 695, "red"), (16.6, 1.82, 695, "red"),   # copying stride
    (17.4, 2.00, 715, "red"), (19.4, 1.96, 710, "red"),   # knee drop CU
    (20.2, 1.16, 1030, "mid"), (22.5, 1.16, 1030, "mid"), # watching both
    (23.2, 1.90, 695, "red"), (24.6, 1.86, 695, "red"),   # cone CU
    (25.4, 1.45, 1210, "teal"), (27.0, 1.80, 1265, "teal"),  # finish push-in
    (27.9, 2.00, 1275, "teal"), (29.0, 1.85, 1255, "teal"),  # ribbon + celebrate
    (29.5, 1.20, 1040, "mid"),
]
def camera(t, x_r, x_t):
    if t <= SHOTS[0][0]:
        _, sc, cy, fo = SHOTS[0]
    elif t >= SHOTS[-1][0]:
        _, sc, cy, fo = SHOTS[-1]
    else:
        for (t0,s0,c0,f0),(t1,s1,c1,f1) in zip(SHOTS, SHOTS[1:]):
            if t0 <= t <= t1:
                k = seg(t, t0, t1)
                sc, cy = lerp(s0,s1,k), lerp(c0,c1,k)
                fo = f1 if k > 0.5 else f0
                # blend focus x smoothly across the move
                fx0 = {"mid":540,"red":x_r+36,"teal":x_t+36}[f0]
                fx1 = {"mid":540,"red":x_r+36,"teal":x_t+36}[f1]
                return sc, lerp(fx0,fx1,k), cy
    cx = {"mid":540,"red":x_r+36,"teal":x_t+36}[fo]
    return sc, cx, cy


def frame(t):
    warm = seg(t, 26.5, 31.5)          # night grind -> sunrise payoff
    sky_top = mix((5, 7, 14), (16, 18, 34), warm)
    sky_bot = mix((12, 17, 30), (58, 42, 38), warm)
    ctx = Ctx(sky_top, sky_bot)
    cam_d = at(CAM, t)
    tableau = seg(t, 29.55, 30.15)     # cut/dip into single-stage tableau
    if warm > 0:
        paste_glow(ctx, 540, 1250, 780, (244, 170, 80), 0.26 * warm)
    backdrop(ctx, t, cam_d, warm)
    floodlights(ctx, t)
    # lanes
    track(ctx, t, cam_d, LANE1_Y, (150, 70, 66), minimal=tableau>0.5, dash_off=at(DASH_RED, t))
    # divider band with edge light
    for (cxr, cyr, s_) in CROWD[::2]:  # dim crowd heads in divider band
        x = ((cxr - cam_d*0.004 + 0.37) % 1.0) * W
        y = LANE1_Y + 168 + cyr*26
        r = 6.5*s_
        ctx.ellipse([x-r, y-r, x+r, y+r], fill=(22, 28, 44, 110))
    ctx.rect([0, LANE1_Y+150, W, LANE1_Y+153], fill=(70, 82, 110, 160))
    track(ctx, t, cam_d, LANE2_Y, (52, 140, 134), minimal=tableau>0.5, dash_off=at(DASH_TEAL, t))
    if tableau < 0.5:
        finish_line(ctx, t, cam_d)

    d_r, d_t = at(D_RED, t), at(D_TEAL, t)
    x_r = CENTER_X + (d_r - cam_d) * PX_M
    x_t = CENTER_X + (d_t - cam_d) * PX_M

    # --- tableau staging (t>=29.55): both on forward ground, hand up ---
    if tableau > 0:
        # dim top lane
        ctx.rect([0, 380, W, LANE1_Y+155], fill=(3, 4, 8, int(215*tableau)))
        # watcher seated on lane2 ground, forward walks back to him
        wx = lerp(x_r, 380, tableau)
        fx = lerp(x_t, 720, seg(t, 29.7, 31.0))
        # watcher: seated -> reaches -> rises with help
        wp = sit_pose(gaze=0.8)
        reach = seg(t, 30.9, 31.6)
        wp.hands = [(-0.22, 0.15), (lerp(0.05, 0.52, reach), lerp(0.16, -0.34, reach))]
        wp.lean = lerp(0.10, 0.20, reach)
        rise = seg(t, 31.7, 32.7)
        stand = stand_pose(lean=0.03, hands=[(-0.14, 0.20), (0.16, 0.20)],
                           feet=[(-0.13, 0.54), (0.16, 0.54)])
        stand.gaze = 0.7
        crouch_mid = stand_pose(lean=0.22, hands=[(0.30, 0.30), (-0.10, 0.24)],
                                feet=[(-0.18, 0.42), (0.22, 0.42)], hip_h=0.42)
        crouch_mid.gaze = 0.8
        wp = blend(wp, crouch_mid, seg(t, 31.7, 32.2))
        wp = blend(wp, stand, seg(t, 32.2, 32.8))
        wx = lerp(wx, 425, rise)
        # forward: turned back (facing -1), walks, extends hand, then stands beside
        walk = gait_pose(t * 0.85, 0.42)
        walk.gaze = 1.0
        offer = stand_pose(lean=0.12, hands=[(0.44, 0.02), (-0.16, 0.18)],
                           feet=[(0.20, 0.54), (-0.20, 0.54)])
        offer.gaze = 1.0
        fp = blend(walk, offer, seg(t, 30.7, 31.3))
        together = stand_pose(lean=0.02, hands=[(0.16, 0.20), (-0.14, 0.20)],
                              feet=[(-0.13, 0.54), (0.15, 0.54)])
        together.gaze = 0.55
        fp = blend(fp, together, seg(t, 32.5, 33.1))
        fx = lerp(fx, 682, seg(t, 32.5, 33.1))
        facing_f = -1 if t < 32.6 else 1
        if 32.6 <= t < 33.1:
            fp.gaze = lerp(1.0, 0.55, seg(t, 32.6, 33.1))
        layer, ld = figure_layer()
        draw_figure(ld, wx, LANE2_Y, FIG_H*1.14, GREY, wp, facing=1, token=RED, shoe=RED)
        composite_figure(ctx, layer, LANE2_Y, glow=0.22, reflect=0.26,
                         shadow_x=[(wx, 120)])
        layer, ld = figure_layer()
        draw_figure(ld, fx, LANE2_Y, FIG_H*1.14, WHITE, fp, facing=facing_f,
                    token=TEAL, shoe=TEAL)
        composite_figure(ctx, layer, LANE2_Y, glow=0.60, reflect=0.32,
                         shadow_x=[(fx, 110)])
        particles(ctx, t, "dust", 46, (0, 500, W, 1750), seed=5,
                  color=(250, 214, 150), speed=0.6)
        # dip-to-black at cut point
        dip = pulse(t, 29.5, 29.72, 29.78, 30.05)
        if dip > 0:
            ctx.rect([0, 0, W, H], fill=(0, 0, 0, int(235*dip)))
        cam_s = lerp(1.14, 1.30, seg(t, 30.2, 33.8))
        return hud(ctx.finish(cam_scale=cam_s, cam_cx=545, cam_cy=1260,
                              vignette=0.5), t)

    # --- race staging ---
    # speed lines behind both runners, length/alpha scaled by speed
    v_t = _speed_teal(t); v_r = _speed_red(t)
    for (xx0, gy, vv) in ((x_t, LANE2_Y, v_t), (x_r, LANE1_Y, v_r)):
        if vv > 6:
            rng = np.random.default_rng(int(t * FPS) + int(gy))
            for i in range(7):
                yy = gy - 50 - rng.random() * 400
                ln = (50 + rng.random() * 150) * (vv / 12.0)
                xx = xx0 - 110 - rng.random() * 300
                ctx.line([(xx, yy), (xx - ln, yy)],
                         fill=(190, 220, 235, int(16 + 30 * vv / 14.0)), width=3)
    # watcher
    layer, ld = figure_layer()
    wp = watcher_pose(t)
    head_r_, _, _ = draw_figure(ld, x_r, LANE1_Y, FIG_H, GREY, wp, facing=1,
                                token=RED, shoe=RED)
    composite_figure(ctx, layer, LANE1_Y, glow=0.20, reflect=0.26,
                     shadow_x=[(x_r, 115)])
    # label above head (persistent, small caps)
    # forward
    layer, ld = figure_layer()
    fp = forward_pose(t)
    draw_figure(ld, x_t, LANE2_Y, FIG_H, WHITE, fp, facing=1,
                token=TEAL, shoe=TEAL)
    composite_figure(ctx, layer, LANE2_Y, glow=0.62, reflect=0.34,
                     shadow_x=[(x_t, 110)])
    # foot-strike dust: burst at each strike (gait phase crossing 0 / 0.5)
    for (ph_arr, xx0, gy, vv) in ((PH_RED, x_r, LANE1_Y, v_r), (PH_TEAL, x_t, LANE2_Y, v_t)):
        if vv > 4:
            ph = at(ph_arr, t)
            # time of last strike: phase rate ~ v/7.6 cycles/s
            frac = (ph * 2) % 1.0
            t_strike = t - frac / (2 * max(vv, 1.0) / 7.6)
            dust_burst(ctx, xx0 + 70, gy, t_strike, t, n=9, power=0.6)
    dust_burst(ctx, x_r, LANE1_Y, 7.5, t, n=22, power=1.15)     # stumble
    dust_burst(ctx, x_r + 40, LANE1_Y, 17.6, t, n=18, power=0.9)  # knee
    dust_burst(ctx, x_r + 30, LANE1_Y, 23.3, t, n=16, power=0.9)  # cone
    dust_burst(ctx, x_t, LANE2_Y - 240, 27.85, t, color=GOLD, n=30, power=1.5)  # ribbon
    if 27.85 < t < 29.6:  # confetti fall at finish
        rng = np.random.default_rng(42)
        dt = t - 27.85
        for i in range(70):
            bx, by = rng.random(), rng.random()
            cxp = x_t - 320 + bx * 700 + math.sin(t * 3 + i) * 26
            cyp = LANE2_Y - 560 + ((by * 620 + dt * (150 + 130 * bx)) % 640)
            col = [GOLD, TEAL, (244, 244, 248), RED][i % 4]
            a = int(235 * (1 - seg(t, 29.0, 29.6)))
            ctx.rect([cxp, cyp, cxp + 11, cyp + 6], fill=col + (a,))
    particles(ctx, t, "dust", 40, (0, 420, W, 1780), seed=5, speed=0.8)
    cam_s, cam_cx, cam_cy = camera(t, x_r, x_t)
    return hud(ctx.finish(cam_scale=cam_s, cam_cx=cam_cx, cam_cy=cam_cy,
                          vignette=0.52), t)

if __name__ == "__main__":
    print("red final", round(float(D_RED[-1]), 1), "teal final", round(float(D_TEAL[-1]), 1))
    for tt in (1, 4, 6.5, 9.5, 13, 16.5, 20, 23, 26, 27.8, 29.4):
        print(tt, "red", round(at(D_RED, tt), 1), "teal", round(at(D_TEAL, tt), 1),
              "gap", round(at(D_TEAL, tt) - at(D_RED, tt), 1))
