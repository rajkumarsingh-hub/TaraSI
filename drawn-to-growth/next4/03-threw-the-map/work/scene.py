"""Story #3 — He Threw the Map. Who Reached Home? (narration+captions+music)
Ego vs learning. Dark glow-silhouette forest at dusk, one accent: warm amber
(house light / map route / counter / moral keyword). FIG_H 482, 1080x1920@30.
Narration chunks (edge-tts en-US-GuyNeural -12%) placed at CHUNK_T; captions
sync to those starts. Moral held + exact tagline."""
import math
import numpy as np
from PIL import Image, ImageDraw
from engine import *

DUR = 39.0
GY = 1420            # ground line
FIG_H = 482
AMBER = (245, 176, 65)
AMBER_TXT = (252, 196, 92)
CREAM = (238, 228, 200)
MUD = (52, 44, 38)

CHUNKS = [
 (0.6,  "Both wanted to reach home before dark.", "home"),
 (3.6,  "The proud one threw away the map.", "map"),
 (6.4,  "I know the way.", "way"),
 (8.9,  "He ignored the first sign.", "first"),
 (11.9, "Then the second.", "second"),
 (14.9, "The quiet one stopped, asked, and listened.", "listened"),
 (19.3, "One wrong step... and pride was stuck in the mud.", "mud"),
 (23.9, "Then a hand reached down.", "hand"),
 (26.9, "Not to mock. To help.", "help"),
 (30.6, "Ego falls alone. Learning reaches back.", None),
]
MORAL = "Ego falls alone. Learning reaches back."
MORAL_WORD_T = [30.7, 31.15, 31.55, 32.35, 32.95, 33.55]
TAGLINE = "Tiny Stories. Big Motivation."
SIGNS = [500, 1080, 1660]           # world x of signposts 1..3
COUNTER_T = [9.4, 12.5, 19.7]       # SIGNS IGNORED increments
MUD_X = 1850
HOUSE_X = 2480
EVENTS = [  # (time, sfx)
 (3.75, "crumple"), (4.55, "throw"), (5.35, "catch"), (6.9, "unfold"),
 (9.4, "creak"), (12.5, "creak"), (12.9, "scratch"), (13.5, "hat"),
 (15.6, "owl"), (19.7, "creak"), (20.05, "squelch"), (20.9, "splash"),
 (25.9, "clasp"), (27.6, "pull"), (28.35, "squelch"), (30.7, "chime"),
]

def track(keys, t):
    if t <= keys[0][0]: return keys[0][1]
    if t >= keys[-1][0]: return keys[-1][1]
    for (t0, v0), (t1, v1) in zip(keys, keys[1:]):
        if t0 <= t <= t1:
            return lerp(v0, v1, seg(t, t0, t1))
    return keys[-1][1]

GREY_X = [(0,-150),(3.4,-150),(6.2,-40),(8.9,360),(9.8,570),(11.9,900),
          (12.7,1100),(13.6,1300),(14.8,1440),(17.6,1570),(19.3,1640),
          (20.0,1810),(21.0,1850),(26.9,1850),(28.5,1710),(30.6,1770),
          (34.5,2160),(39,2220)]
HERO_X = [(0,-470),(5.2,-470),(6.4,-455),(8.2,-390),(14.6,395),(17.7,395),
          (23.5,1585),(26.9,1585),(28.5,1555),(30.6,1615),(34.5,1990),(39,2050)]

def _phase(keys, stride_k):
    n = int(DUR*FPS)+1; ph = np.zeros(n); prev = track(keys, 0)
    for i in range(1, n):
        x = track(keys, i/FPS); vx = (x-prev)*FPS; prev = x
        # stance foot travel = 2*amp*h over STANCE of cycle -> no skating
        amp = (0.155+0.115*0.35)*stride_k
        ph[i] = ph[i-1] + abs(vx)*STANCE/(2*amp*FIG_H)/FPS
    return ph
PH_G = _phase(GREY_X, 0.85); PH_H = _phase(HERO_X, 0.62)
def ph_at(arr, t):
    i = clamp(t*FPS, 0, len(arr)-1); i0 = int(i); f = i-i0
    return float(arr[i0]*(1-f)+arr[min(i0+1, len(arr)-1)]*f)
def vel(keys, t):
    return (track(keys, t+0.05)-track(keys, t-0.05))/0.1

def blend(p1, p2, t):
    p = Pose()
    for a in ("hip_h","hip_dx","lean","head_dx","head_dy","gaze","shoulder_dy"):
        setattr(p, a, lerp(getattr(p1,a), getattr(p2,a), t))
    p.feet = [(lerp(p1.feet[i][0],p2.feet[i][0],t), lerp(p1.feet[i][1],p2.feet[i][1],t)) for i in range(2)]
    p.hands = [(lerp(p1.hands[i][0],p2.hands[i][0],t), lerp(p1.hands[i][1],p2.hands[i][1],t)) for i in range(2)]
    p.shoulder_dx = [lerp(p1.shoulder_dx[i],p2.shoulder_dx[i],t) for i in range(2)]
    p.shoulder_dy_i = [lerp(p1.shoulder_dy_i[i],p2.shoulder_dy_i[i],t) for i in range(2)]
    p.knee_bend = p2.knee_bend if t > 0.5 else p1.knee_bend
    p.elbow_bend = p2.elbow_bend if t > 0.5 else p1.elbow_bend
    return p

def walk_pose(t, keys, ph, speed, stride, arm_amp=0.8):
    v = abs(vel(keys, t))
    p = gait_pose(ph_at(ph, t), speed, stride=stride, arm_amp=arm_amp)
    stand = stand_pose(lean=0.02, hands=[(-0.15,0.20),(0.16,0.20)],
                       feet=[(-0.13,0.54),(0.15,0.54)])
    return blend(stand, p, clamp(v/90.0)), v

def hand_to(pose, fig_x, gy, facing, target):
    """Set near hand (idx1) so it lands exactly on world/screen target.
    Shoulder computed as in draw_figure (hip_dx=0 assumed)."""
    hip = (fig_x, gy - pose.hip_h*FIG_H)
    sh = (hip[0] + pose.lean*FIG_H*facing, hip[1] - pose.shoulder_dy*FIG_H)
    pose.hands[1] = ((target[0]-sh[0])/FIG_H*facing, (target[1]-sh[1])/FIG_H)
    pose.shoulder_dx[1] = 0.014; pose.shoulder_dy_i[1] = 0.0
    return pose

# ---------------- set dressing ----------------
_rng = np.random.default_rng(23)
TREES = []
for layer, (par, base_y, hmin, hmax, col) in enumerate((
        (0.25, 1180, 520, 820, (16,22,38)), (0.5, 1300, 640, 980, (11,16,29)),
        (0.85, GY+6, 760, 1150, (7,10,19)))):
    trees = []
    x = -200
    while x < 3400:
        trees.append((x, hmin+_rng.random()*(hmax-hmin), 0.8+_rng.random()*0.5))
        x += 150+_rng.random()*190
    TREES.append((par, base_y, col, trees))
STARS = [(_rng.random(), _rng.random()*0.34, 0.7+_rng.random()*1.5) for _ in range(80)]

def sx(wx, camx): return 540 + (wx - camx)

def backdrop(ctx, t, camx):
    for (fx, fy, r) in STARS:
        a = int(80*(0.5+0.5*math.sin(t*1.2+fx*40)))
        if a > 5:
            ctx.ellipse([fx*W-r, fy*H-r, fx*W+r, fy*H+r], fill=(210,225,255,a))
    # moon + distant home glow on the horizon (right)
    paste_glow(ctx, 150, 300, 120, (200,218,250), 0.30)
    ctx.ellipse([118,268,182,332], fill=(226,234,248,235))
    ctx.ellipse([140,258,196,318], fill=(10,14,26,255))
    paste_glow(ctx, 985, 1090, 300, AMBER, round(0.20+0.05*math.sin(t*2.1),2))
    # layered pine silhouettes, parallax
    for par, base_y, col, trees in TREES:
        for (wx, th, ws) in trees:
            x = 540 + (wx - camx*par)
            if x < -260 or x > W+260: continue
            wdt = th*0.30*ws
            ctx.rect([x-7*ws, base_y-th*0.16, x+7*ws, base_y], fill=col+(255,))
            for k in range(3):
                yy = base_y - th*(0.10+0.27*k); ww = wdt*(1-0.26*k)
                ctx.poly([(x-ww, yy), (x+ww, yy), (x, yy-th*0.42)], fill=col+(255,))

def ground(ctx, t, camx):
    ctx.rect([0, GY, W, H], fill=(9,12,20,255))
    ctx.rect([0, GY, W, GY+3], fill=(64,76,102,190))
    # fork: dark trail diverging up-right from wx=0 (no stones)
    fx = sx(0, camx)
    if -300 < fx < W+300:
        ctx.poly([(fx-60,GY+4),(fx+520,GY-150),(fx+640,GY-150),(fx+150,GY+4)],
                 fill=(13,16,26,255))
    # white stepping stones along the right path
    for i, wx in enumerate(range(-760, 2700, 92)):
        x = sx(wx, camx)
        if x < -80 or x > W+80: continue
        dy = 26+((i*37) % 3)*30; wdt = 34+((i*53) % 3)*9
        ctx.ellipse([x-wdt, GY+dy-9, x+wdt, GY+dy+11], fill=(196,204,218,150))
        ctx.ellipse([x-wdt*0.7, GY+dy-11, x+wdt*0.7, GY+dy+4], fill=(228,233,242,170))
    # foreground grass tufts sweeping (fast parallax)
    for i in range(26):
        wx = i*173+40; x = 540+(wx-camx*1.25) % 1500-210
        for k in (-1,0,1):
            ctx.line([(x+k*7, GY+210+((i*29)%120)), (x+k*13, GY+168+((i*29)%120))],
                     fill=(6,8,15,220), width=4)

def signpost(ctx, t, camx, wx, idx):
    x = sx(wx, camx)
    if x < -220 or x > W+220: return
    buried = 78 if idx == 2 else 0
    tilt = [0, 7, 16][idx]
    top = GY-368+buried
    wob = math.sin((t-COUNTER_T[idx])*16)*6*math.exp(-max(0,t-COUNTER_T[idx])*3) \
          if t > COUNTER_T[idx] else 0
    dx = tilt+wob
    ctx.line([(x, GY+4), (x+dx, top)], fill=(58,50,44,255), width=17)
    ctx.line([(x, GY+4), (x+dx, top)], fill=(84,72,58,255), width=8)
    # arrow board pointing right (home), amber tip
    bx, by = x+dx, top+16
    ctx.poly([(bx-58,by-27),(bx+88,by-27),(bx+132,by),(bx+88,by+27),(bx-58,by+27)],
             fill=(44,38,34,255), outline=(110,94,72,255), width=3)
    ctx.poly([(bx+88,by-27),(bx+132,by),(bx+88,by+27)], fill=AMBER+(255,))
    ctx.ellipse([bx-44,by-8,bx-28,by+8], fill=CREAM+(255,))   # carved dot = home
    if idx == 1:  # owl appears for the listen beat (on sign 1 handled separately)
        pass

def owl(ctx, t, camx):
    """Small owl on signpost 1 during stopped/asked/listened."""
    a = pulse(t, 14.7, 15.3, 18.6, 19.2)
    if a <= 0: return
    x = sx(SIGNS[0], camx)+64; y = GY-404
    bob = math.sin(t*2.4)*3
    col = (128,138,162,int(255*a))
    ctx.ellipse([x-27,y-34+bob,x+27,y+30+bob], fill=col)
    ctx.ellipse([x-20,y-52+bob,x+20,y-14+bob], fill=col)
    for sgn in (-1,1):
        ctx.poly([(x+sgn*16,y-50+bob),(x+sgn*24,y-70+bob),(x+sgn*6,y-56+bob)], fill=col)
        ex = x+sgn*9
        ctx.ellipse([ex-6,y-42+bob,ex+6,y-30+bob], fill=AMBER+(int(255*a),))
        ctx.ellipse([ex-2.5,y-39+bob,ex+2.5,y-33+bob], fill=(10,12,20,int(255*a)))
    ctx.poly([(x-5,y-29+bob),(x+5,y-29+bob),(x,y-21+bob)], fill=AMBER+(int(255*a),))

def bushes(ctx, t, camx):
    for wx in range(1180, 1420, 62):
        x = sx(wx, camx)
        if x < -160 or x > W+160: continue
        for (ox, oy, r) in ((-38,-52,58),(0,-88,74),(40,-50,56),(0,-30,66)):
            ctx.ellipse([x+ox-r, GY+oy-r, x+ox+r, GY+oy+r], fill=(10,18,17,255))
        rng = np.random.default_rng(wx)
        for i in range(14):  # thorn scratches of light
            a = rng.random()*6.28; rr = 30+rng.random()*55
            px, py = x+math.cos(a)*rr, GY-62+math.sin(a)*rr*0.7
            ctx.line([(px,py),(px+16,py-9)], fill=(70,96,84,170), width=3)

def mud(ctx, t, camx, sink):
    x = sx(MUD_X, camx)
    if x < -420 or x > W+420: return
    ctx.ellipse([x-258, GY-20, x+258, GY+62], fill=MUD+(255,))
    ctx.ellipse([x-214, GY-12, x+214, GY+48], fill=(66,56,46,255))
    ctx.ellipse([x-180, GY-6, x+60, GY+34], fill=(84,72,58,120))  # sheen
    if sink > 4:  # ripples around the stuck figure
        gx = sx(track(GREY_X,t), camx)
        for k in range(3):
            ph = ((t*0.55)+k/3) % 1.0
            r = 46+ph*150; a = int(215*(1-ph)*clamp(sink/90))
            ctx.ellipse([gx-r, GY+6-r*0.16, gx+r, GY+6+r*0.16],
                        outline=(168,150,122,a), width=5)

def house(ctx, t, camx):
    x = sx(HOUSE_X, camx)
    if x < -380 or x > W+380: return
    warm = 0.55+0.45*seg(t, 28, 34)
    paste_glow(ctx, x, GY-190, 340, AMBER, round(0.34*warm,2))
    ctx.rect([x-130, GY-250, x+130, GY], fill=(14,17,28,255))
    ctx.poly([(x-162,GY-248),(x+162,GY-248),(x,GY-392)], fill=(9,11,20,255))
    ctx.rect([x+62, GY-392, x+102, GY-300], fill=(12,15,25,255))  # chimney
    # lit window (amber accent) + door
    ctx.rect([x-86, GY-196, x-14, GY-104], fill=AMBER+(255,))
    ctx.line([(x-50,GY-196),(x-50,GY-104)], fill=(120,80,30,255), width=6)
    ctx.line([(x-86,GY-150),(x-14,GY-150)], fill=(120,80,30,255), width=6)
    ctx.rect([x+34, GY-168, x+104, GY], fill=(20,24,38,255))
    ctx.ellipse([x+88,GY-88,x+98,GY-78], fill=AMBER+(255,))

def draw_map(ctx, cx, cy, wdt, rot=0.0, ball=0.0, alpha=255):
    """Folded map: cream rect, dotted amber route to X. ball=1 crumpled."""
    if ball > 0.5:
        r = wdt*0.30
        pts = []
        for k in range(11):
            a = k/11*2*math.pi; rr = r*(0.88+0.15*math.sin(k*2.7))
            pts.append((cx+math.cos(a)*rr, cy+math.sin(a)*rr*0.88))
        ctx.poly(pts, fill=CREAM+(alpha,), outline=(150,138,110,alpha), width=3)
        ctx.line([(cx-r*0.6,cy-r*0.3),(cx+r*0.5,cy+r*0.4)], fill=(150,138,110,alpha), width=3)
        ctx.line([(cx-r*0.4,cy+r*0.55),(cx+r*0.65,cy-r*0.45)], fill=(150,138,110,alpha), width=3)
        return
    hgt = wdt*0.72; cs, sn = math.cos(rot), math.sin(rot)
    def P(dx, dy): return (cx+dx*cs-dy*sn, cy+dx*sn+dy*cs)
    ctx.poly([P(-wdt/2,-hgt/2),P(wdt/2,-hgt/2),P(wdt/2,hgt/2),P(-wdt/2,hgt/2)],
             fill=CREAM+(alpha,), outline=(150,138,110,alpha), width=3)
    ctx.line([P(-wdt/6,-hgt/2),P(-wdt/6,hgt/2)], fill=(190,176,142,alpha), width=3)
    ctx.line([P(wdt/6,-hgt/2),P(wdt/6,hgt/2)], fill=(190,176,142,alpha), width=3)
    route = [(-0.38,0.26),(-0.18,0.05),(0.02,0.18),(0.18,-0.08),(0.34,-0.24)]
    for (ax,ay),(bx,by) in zip(route, route[1:]):
        for k in range(4):
            px, py = P(lerp(ax,bx,k/4)*wdt, lerp(ay,by,k/4)*hgt)
            ctx.ellipse([px-4,py-4,px+4,py+4], fill=AMBER+(alpha,))
    ex, ey = P(0.36*wdt, -0.26*hgt)  # X marks home
    ctx.line([(ex-11,ey-11),(ex+11,ey+11)], fill=(178,60,44,alpha), width=6)
    ctx.line([(ex-11,ey+11),(ex+11,ey-11)], fill=(178,60,44,alpha), width=6)

# ---------------- poses ----------------
def grey_pose(t, camx):
    gx = sx(track(GREY_X,t), camx)
    p, v = walk_pose(t, GREY_X, PH_G, 0.42, 0.85, arm_amp=0.9)
    p.lean -= 0.045*clamp(v/160)          # chest out, proud
    p.head_dy -= 0.018; p.gaze = 1.0
    if t < 3.6:  # holding map open, looking at it, unimpressed
        p = stand_pose(lean=0.05, hands=[(-0.10,0.06),(0.24,0.04)],
                       feet=[(-0.13,0.54),(0.15,0.54)])
        p.gaze = 0.7; p.head_dy = 0.03
    if 3.6 <= t < 4.55:  # crumple: both hands squeeze together
        k = seg(t, 3.6, 4.15)
        p = stand_pose(lean=0.06, hands=[(lerp(-0.10,0.10,k),0.05),(lerp(0.24,0.13,k),0.04)],
                       feet=[(-0.13,0.54),(0.15,0.54)])
        p.gaze = 0.8
        if t > 4.15:  # wind up over shoulder
            k2 = seg(t, 4.15, 4.55)
            p.hands[1] = (lerp(0.13,-0.26,k2), lerp(0.04,-0.34,k2))
            p.lean = lerp(0.06,-0.06,k2); p.gaze = -0.6
    if 4.55 <= t < 5.4:  # throw follow-through, chest out, turns away
        k = seg(t, 4.55, 5.0)
        p = stand_pose(lean=lerp(-0.06,-0.02,k),
                       hands=[(-0.16,0.18),(lerp(-0.26,0.20,k),lerp(-0.34,0.16,k))],
                       feet=[(-0.15,0.54),(0.17,0.54)])
        p.gaze = lerp(-0.6,1.0,seg(t,4.8,5.4)); p.head_dy = -0.02
    if 5.4 <= t < 6.6:  # "I know the way": hands on hips, chin up
        hips = stand_pose(lean=-0.05, hands=[(-0.20,0.24),(0.10,0.26)],
                          feet=[(-0.17,0.54),(0.19,0.54)])
        hips.gaze = 1.0; hips.head_dy = -0.025
        hips.elbow_bend = [-1,-1]
        p = blend(hips, p, seg(t, 6.1, 6.6)) if t > 6.1 else hips
    if 12.2 <= t < 13.0:  # wave sign 2 away
        k = math.sin(seg(t,12.2,13.0)*math.pi)
        p.hands[1] = (lerp(p.hands[1][0],0.30,k), lerp(p.hands[1][1],-0.30,k))
        p.gaze = 1.0
    if 12.9 <= t < 14.2:  # bushes scratch: flinch, shield face
        k = pulse(t, 12.9, 13.15, 13.7, 14.2)
        fl = stand_pose(lean=0.14, hands=[(0.16,-0.30),(0.24,-0.36)],
                        feet=[(-0.20,0.54),(0.24,0.50)])
        fl.gaze = 0.4; fl.head_dy = 0.03
        p = blend(p, fl, k*0.85)
    sink = sink_amount(t)
    if sink > 0 and t < 26.9:  # stuck: flail then still, head down
        flail = clamp(1-seg(t, 21.6, 22.6))
        w = (t-20.0)*7.0
        p = stand_pose(lean=0.10, feet=[(-0.16,0.54),(0.20,0.54)],
                       hands=[(math.cos(w)*0.30*flail-0.05, -0.34*flail+0.10),
                              (math.cos(w+math.pi)*0.30*flail+0.05, -0.34*flail+0.10)])
        p.gaze = lerp(1.0, 0.1, seg(t,21.6,22.6)); p.head_dy = 0.05*(1-flail)
        p.elbow_bend = [1,-1]
    return p, gx, sink

def sink_amount(t):
    if t < 20.0: return 0.0
    if t < 26.9: return 118*seg(t, 20.0, 21.4)
    return 118*(1-seg(t, 26.9, 28.5))

def hero_pose(t, camx):
    hx = sx(track(HERO_X,t), camx)
    p, v = walk_pose(t, HERO_X, PH_H, 0.30, 0.62, arm_amp=0.65)
    p.gaze = 1.0
    if t < 4.55:  # watching grey, hands ready
        p = stand_pose(lean=0.03, hands=[(-0.14,0.20),(0.17,0.18)],
                       feet=[(-0.13,0.54),(0.15,0.54)])
        p.gaze = 1.0
    if 4.55 <= t < 6.4:  # reach up and catch the map ball
        k = seg(t, 4.55, 5.35)
        p = stand_pose(lean=0.06, hands=[(lerp(-0.14,0.20,k),lerp(0.20,-0.30,k)),
                                         (lerp(0.17,0.30,k),lerp(0.18,-0.34,k))],
                       feet=[(-0.13,0.54),(0.17,0.54)])
        if t > 5.35:  # bring it down, look at it
            k2 = seg(t, 5.35, 6.0)
            p.hands = [(lerp(0.20,-0.06,k2),lerp(-0.30,0.08,k2)),
                       (lerp(0.30,0.20,k2),lerp(-0.34,0.06,k2))]
            p.head_dy = 0.04*k2; p.gaze = 0.8
    if 6.4 <= t < 8.4:  # unfold map right-side up, study it
        k = seg(t, 6.4, 7.3)
        p = stand_pose(lean=0.05, hands=[(lerp(-0.06,-0.16,k),0.07),(lerp(0.20,0.28,k),0.05)],
                       feet=[(-0.13,0.54),(0.15,0.54)])
        p.head_dy = 0.045; p.gaze = 0.7
        if t > 7.7:
            p = blend(p, walk_pose(t, HERO_X, PH_H, 0.30, 0.62, 0.5)[0], seg(t,7.7,8.4))
            p.hands = [(-0.14,0.16),(0.24,0.14)]  # carry map while walking
    if 8.4 <= t < 14.6:  # walking the stones, map in near hand, glancing at it
        p.hands[1] = (0.24, 0.14)
        p.head_dy = 0.02+0.02*math.sin(t*0.9)
    if 14.6 <= t < 17.8:  # stopped, asked, listened: cup ear to owl, nod, point
        p = stand_pose(lean=0.02, hands=[(-0.14,0.20),(0.24,0.14)],
                       feet=[(-0.13,0.54),(0.15,0.54)])
        k = pulse(t, 14.9, 15.5, 16.9, 17.4)
        p.hands[0] = (lerp(-0.14,-0.03,k), lerp(0.20,-0.31,k))  # hand cups ear
        p.elbow_bend = [-1,1]; p.gaze = lerp(1.0,0.2,k); p.head_dy = -0.01*k
        if t > 16.9:  # nod + point along the stones
            k2 = seg(t, 16.9, 17.4)
            p.hands[1] = (lerp(0.24,0.36,k2), lerp(0.14,-0.06,k2))
            p.head_dy = 0.03*math.sin(seg(t,16.9,17.8)*math.pi*2)
            p.gaze = 1.0
    if 17.8 <= t < 23.5:  # hurrying along stones, map in hand
        p.hands[1] = (0.24, 0.14)
    return p, hx

# hand-meet geometry (screen coords via camx): hero reaches down, grey up
def meet_point(t, camx):
    hx = sx(track(HERO_X,t), camx); gx = sx(track(GREY_X,t), camx)
    k = seg(t, 26.9, 28.5)
    return (lerp((hx+gx)/2-6, (hx+gx)/2-16, k), lerp(GY-264, GY-278, k))

# ---------------- camera ----------------
# (t, scale, focus, cy) focus: grey/hero/mid/sign1/meet/house
SHOTS = [
 (0.0,1.16,"mid",1140),(2.4,1.72,"grey",1110),(4.7,1.62,"hero",1100),
 (6.5,1.55,"grey",1110),(8.0,1.22,"mid",1130),(9.6,1.52,"grey",1110),
 (11.6,1.58,"grey",1110),(14.6,1.70,"hero",1100),(16.4,1.66,"hero",1100),
 (18.2,1.30,"mid",1130),(20.0,1.78,"grey",1180),(22.4,1.85,"grey",1190),
 (24.2,1.95,"meet",1140),(26.2,1.90,"meet",1140),(28.2,1.45,"mid",1130),
 (30.4,1.20,"house",1120),(33.5,1.30,"house",1120),(39.0,1.36,"house",1120),
]
def camx_at(t):
    # world camera follows the action focus smoothly
    keys = [(0,-310),(2.4,-150),(4.7,-330),(6.5,-60),(8.0,60),(9.6,470),
            (11.6,1010),(14.0,430),(16.4,430),(18.2,1150),(20.0,1780),
            (22.4,1820),(24.2,1740),(26.2,1740),(28.2,1660),(30.4,2050),
            (33.5,2120),(39,2140)]
    return track(keys, t)
def camera(t, camx):
    def focus_x(f):
        if f == "grey": return sx(track(GREY_X,t), camx)
        if f == "hero": return sx(track(HERO_X,t), camx)
        if f == "meet": return meet_point(t, camx)[0]
        if f == "house": return 600
        return 540
    if t <= SHOTS[0][0]:
        _, sc, fo, cy = SHOTS[0]; return sc, focus_x(fo), cy
    if t >= SHOTS[-1][0]:
        _, sc, fo, cy = SHOTS[-1]; return sc, focus_x(fo), cy
    for (t0,s0,f0,c0),(t1,s1,f1,c1) in zip(SHOTS, SHOTS[1:]):
        if t0 <= t <= t1:
            k = seg(t, max(t0,t1-0.85), t1)  # hold shot, move into next
            return lerp(s0,s1,k), lerp(focus_x(f0), focus_x(f1), k), lerp(c0,c1,k)

# ---------------- HUD (after camera) ----------------
from PIL import ImageDraw as _ID, ImageFont as _IF
_hfonts = {}
def _hf(size, weight="ExtraBold"):
    k = (size, weight)
    if k not in _hfonts:
        _hfonts[k] = _IF.truetype(FONT_DIR+f"NotoSans-Condensed{weight}.ttf", size)
    return _hfonts[k]
def _ht(d, xy, s, size, fill, anchor="mm", spacing=0, weight="ExtraBold"):
    f = _hf(size, weight)
    if spacing:
        ws = [d.textlength(ch, font=f) for ch in s]
        tot = sum(ws)+spacing*(len(s)-1); x = xy[0]-tot/2
        for ch, w in zip(s, ws):
            d.text((x+2,xy[1]+2), ch, font=f, fill=(0,0,0,190), anchor="lm")
            d.text((x,xy[1]), ch, font=f, fill=fill, anchor="lm"); x += w+spacing
        return tot
    d.text((xy[0]+2,xy[1]+2), s, font=f, fill=(0,0,0,190), anchor=anchor)
    d.text(xy, s, font=f, fill=fill, anchor=anchor)
    return d.textlength(s, font=f)

def hud(img, t):
    d = _ID.Draw(img, "RGBA")
    # top scrim
    for i in range(34):
        d.rectangle([0,i*10,W,i*10+10], fill=(3,5,10,int(140*(1-i/34))))
    # SIGNS IGNORED counter
    if 8.3 <= t < 29.6:
        n = sum(1 for ct in COUNTER_T if t >= ct)
        pop = 1.0
        for ct in COUNTER_T:
            if 0 <= t-ct < 0.45: pop = 1+0.22*math.sin((t-ct)/0.45*math.pi)
        a = seg(t, 8.3, 8.7)*(1-seg(t, 29.0, 29.6))
        s = f"SIGNS IGNORED   {n}"
        w = _hf(50).getlength("SIGNS IGNORED")+150
        d.rounded_rectangle([540-w/2,64,540+w/2,140], radius=38,
                            fill=(8,10,18,int(215*a)), outline=AMBER+(int(230*a),), width=3)
        _ht(d, (505,103), "SIGNS IGNORED", 50, (240,244,250,int(255*a)), spacing=3)
        _ht(d, (540+w/2-44,103), str(n), int(62*pop), AMBER_TXT+(int(255*a),))
    # caption pill (synced to narration chunks; last chunk = moral text)
    cur = None
    for i, (ts, text, acc) in enumerate(CHUNKS[:-1]):
        if t >= ts: cur = (ts, text, acc)
    if cur and t < 30.2:
        ts, text, acc = cur; a = seg(t, ts, ts+0.22); size = 64
        words = text.split(); f = _hf(size)
        # wrap to <= 920px lines
        lines, line = [], []
        for w in words:
            if d.textlength(" ".join(line+[w]), font=f) > 920 and line:
                lines.append(line); line = [w]
            else: line.append(w)
        if line: lines.append(line)
        lh = 76; y0 = 1712-(len(lines)-1)*lh/2+(1-a)*14
        maxw = max(d.textlength(" ".join(l), font=f) for l in lines)
        d.rounded_rectangle([540-maxw/2-36, y0-50, 540+maxw/2+36, y0+(len(lines)-1)*lh+50],
                            radius=26, fill=(4,6,12,int(175*a)))
        for li, l in enumerate(lines):
            widths = [d.textlength(w+" ", font=f) for w in l]
            total = sum(widths)-d.textlength(" ", font=f); x = 540-total/2
            for w, ww in zip(l, widths):
                col = AMBER_TXT if acc and w.strip(".,").lower() == acc else (248,250,253)
                _ht(d, (x, y0+li*lh), w, size, col+(int(255*a),), anchor="lm")
                x += ww
    # moral tableau
    if t >= 30.6:
        for i in range(56):
            d.rectangle([0,i*10,W,i*10+10], fill=(3,5,10,int(160*(1-i/56))))
        lines = [["Ego","falls","alone."],["Learning","reaches","back."]]
        idx = 0; y = 272
        for line in lines:
            f = _hf(94)
            widths = [d.textlength(w+" ", font=f) for w in line]
            total = sum(widths)-d.textlength(" ", font=f); x = 540-total/2
            for w, ww in zip(line, widths):
                if t >= MORAL_WORD_T[idx]:
                    a = seg(t, MORAL_WORD_T[idx], MORAL_WORD_T[idx]+0.3)
                    col = AMBER_TXT if w == "Learning" else (250,252,254)
                    _ht(d, (x,y), w, 94, col+(int(255*a),), anchor="lm")
                x += ww; idx += 1
            y += 114
        if t > 34.6:
            a = seg(t, 34.6, 35.2)
            _ht(d, (540,548), TAGLINE.upper(), 42, (214,224,240,int(255*a)), spacing=8, weight="Bold")
            _ht(d, (540,606), "DRAWN TO GROWTH", 34, MUTED+(int(235*a),), spacing=10, weight="Bold")
    return img

# ---------------- frame ----------------
def frame(t, hud_on=True):
    dusk = seg(t, 26, 34)  # slight warm lift toward home
    ctx = Ctx(mix((5,7,16),(12,13,30),dusk), mix((26,24,42),(52,38,36),dusk))
    camx = camx_at(t)
    paste_glow(ctx, 900, 1150, 760, AMBER, round(0.10+0.14*dusk,2))
    backdrop(ctx, t, camx)
    house(ctx, t, camx)
    ground(ctx, t, camx)
    for i, wx in enumerate(SIGNS): signpost(ctx, t, camx, wx, i)
    owl(ctx, t, camx)
    bushes(ctx, t, camx)
    sink = sink_amount(t)
    mud(ctx, t, camx, sink)

    gp, gx, _ = grey_pose(t, camx)
    hp, hx = hero_pose(t, camx)
    grey_facing = 1; hero_facing = 1
    # hand-reach / pull: hands must meet exactly at meet_point
    if 23.5 <= t < 29.2:
        mp = meet_point(t, camx)
        reach = seg(t, 23.9, 24.9)          # hero hand comes down
        hesitate = seg(t, 24.9, 25.9)       # grey hand rises, hesitates
        clasp = seg(t, 25.9, 26.3)
        # hero: crouch-lean at mud edge, hand down toward mp
        hp = stand_pose(lean=0.20, hip_h=0.47, hands=[(-0.18,0.22),(0.3,0.1)],
                        feet=[(-0.22,0.47),(0.20,0.47)])
        hp.shoulder_dy = 0.22; hp.gaze = 1.0; hp.head_dy = 0.03
        hero_target = (lerp(hx+120, mp[0], reach), lerp(GY-380, mp[1], reach))
        hp = hand_to(hp, hx, GY-38, 1, hero_target)
        # grey: turned back toward hero, hand up; hesitates short of mp, then takes it
        grey_facing = -1
        gp = stand_pose(lean=0.14, hands=[(-0.16,0.20),(0.3,0.0)],
                        feet=[(-0.16,0.54),(0.18,0.54)])
        gp.gaze = 1.0; gp.head_dy = lerp(0.05,-0.01,hesitate)
        short = (mp[0]+64, mp[1]+58)        # hesitating hand, short of hero's
        grey_target = (lerp(gx-40, short[0], hesitate), lerp(GY-180, short[1], hesitate))
        grey_target = (lerp(grey_target[0], mp[0], clasp), lerp(grey_target[1], mp[1], clasp))
        gp = hand_to(gp, gx, GY+sink, -1, grey_target)
        if t >= 28.5:  # released, both stand; grey turns forward again
            k = seg(t, 28.5, 29.2)
            gp2, _, _ = grey_pose(29.3, camx)
            gp = blend(gp, gp2, k); grey_facing = -1 if k < 0.5 else 1
            hp2, _ = hero_pose(29.3, camx)
            hp = blend(hp, hp2, k)
    if t >= 29.2:  # tableau walk home together
        gp, gx, _ = grey_pose(t, camx); hp, hx = hero_pose(t, camx)
        if t < 31.2:  # grey looks at map hero handed him
            gp.hands = [(-0.08,0.08),(0.26,0.06)]; gp.head_dy = 0.04; gp.gaze = 0.8
            hp.hands[1] = (0.22,0.16)
        else:
            gp.hands[1] = (0.26,0.10)       # grey carries the map now
            gp.gaze = 1.0
    # grey hat lost in bushes at 13.5
    grey_token = (74,80,94) if t < 13.5 else None
    layer, ld = figure_layer()
    draw_figure(ld, gx, GY+sink, FIG_H, GREY, gp, facing=grey_facing,
                token=grey_token, shoe=GREY_D)
    composite_figure(ctx, layer, GY, glow=0.20, reflect=0.16, shadow_x=[(gx,115)])
    if sink > 4:  # mud lip over shins + ripples on top
        ctx.ellipse([gx-175, GY-18, gx+175, GY+124], fill=(56,47,40,255))
        ctx.ellipse([gx-130, GY-12, gx+130, GY+40], fill=(68,58,48,255))
        mud(ctx, t, camx, sink)
    hero_dy = -38*pulse(t, 23.5, 24.0, 28.5, 29.2)  # stands on boulder at mud edge
    if hero_dy < -2:
        ctx.ellipse([hx-105, GY-52, hx+105, GY+26], fill=(44,52,72,255))
        ctx.ellipse([hx-80, GY-58, hx+70, GY-6], fill=(62,72,96,255))
    layer, ld = figure_layer()
    draw_figure(ld, hx, GY+hero_dy, FIG_H, WHITE, hp, facing=hero_facing,
                token=AMBER, token_kind="band", shoe=AMBER)
    composite_figure(ctx, layer, GY+hero_dy, glow=0.60, reflect=0.20, shadow_x=[(hx,110)])
    if 25.85 < t < 28.55:  # clasped hands on top: contact must read
        mp = meet_point(t, camx)
        ctx.ellipse([mp[0]-17,mp[1]-15,mp[0]+17,mp[1]+15], fill=GREY+(255,))
        ctx.ellipse([mp[0]-20,mp[1]-18,mp[0]+8,mp[1]+10], fill=WHITE+(255,))

    # ---- map prop states ----
    if t < 3.6:      # open in grey's hands
        draw_map(ctx, gx+40, GY-378, 172, rot=-0.06)
    elif t < 4.15:   # crumpling
        k = seg(t, 3.6, 4.15)
        draw_map(ctx, gx+52, GY-384, lerp(172,118,k), ball=1 if k > 0.45 else 0)
    elif t < 4.55:   # wound up over shoulder
        k = seg(t, 4.15, 4.55)
        draw_map(ctx, lerp(gx+52,gx-118,k), lerp(GY-396,GY-470,k), 120, ball=1)
    elif t < 5.35:   # thrown arc to hero's hands
        k = seg(t, 4.55, 5.35)
        x0, y0 = sx(track(GREY_X,4.55),camx)-118, GY-470
        x1, y1 = hx+128, GY-452
        mx = lerp(x0,x1,k); my = lerp(y0,y1,k)-math.sin(k*math.pi)*150
        draw_map(ctx, mx, my, 118, rot=k*5.0, ball=1)
    elif t < 6.4:    # caught, brought down
        k = seg(t, 5.35, 6.0)
        draw_map(ctx, lerp(hx+128,hx+34,k), lerp(GY-452,GY-398,k), 118, ball=1)
    elif t < 7.3:    # unfolding
        k = seg(t, 6.4, 7.3)
        draw_map(ctx, hx+34, GY-384, lerp(118,178,k), rot=lerp(0.5,0.0,k),
                 ball=1 if k < 0.35 else 0)
    elif t < 23.5:   # hero carries it (open, right-side up)
        bob = math.sin(t*3.1)*5 if abs(vel(HERO_X,t)) > 30 else 0
        draw_map(ctx, hx+112, GY-356+bob, 138, rot=0.05*math.sin(t*1.7))
    elif t < 29.2:   # tucked away during rescue (small, at hero's side)
        draw_map(ctx, hx-92, GY-336, 92, rot=0.3)
    elif t < 31.2:   # handed to grey
        k = seg(t, 29.6, 30.6)
        draw_map(ctx, lerp(hx+104,gx+44,k), lerp(GY-352,GY-380,k), lerp(138,172,k))
    else:            # grey holds it now, walking home
        bob = math.sin(t*3.0)*5 if abs(vel(GREY_X,t)) > 30 else 0
        draw_map(ctx, gx+114, GY-352+bob, 144, rot=0.05*math.sin(t*1.6+1))
    # lost hat on the ground after bushes
    if t >= 13.5:
        if t < 14.3:
            k = seg(t, 13.5, 14.3)
            hx_ = sx(1300,camx)+k*130; hy_ = GY-452+ (k*k)*430
            rot = k*6
        else:
            hx_ = sx(1430,camx); hy_ = GY-16; rot = 0.4
        if -80 < hx_ < W+80:
            ctx.ellipse([hx_-44,hy_-14,hx_+44,hy_+12], fill=(74,80,94,255))
            ctx.ellipse([hx_-26,hy_-30,hx_+26,hy_+6], fill=(92,98,112,255))
    # scratch leaves burst
    if 12.9 < t < 14.0:
        rng = np.random.default_rng(9); dt = t-12.9
        for i in range(22):
            px = gx-60+rng.random()*160+dt*90*(rng.random()-0.3)
            py = GY-300+rng.random()*260+dt*160
            ctx.ellipse([px-6,py-4,px+6,py+4], fill=(86,120,96,int(200*(1-dt/1.1))))
    # fireflies (amber) + dust
    particles(ctx, t, "spark", 34, (0,620,W,1400), seed=8, color=AMBER)
    particles(ctx, t, "dust", 30, (0,500,W,1600), seed=5, speed=0.7)
    cam_s, cam_cx, cam_cy = camera(t, camx)
    img = ctx.finish(cam_scale=cam_s, cam_cx=cam_cx, cam_cy=cam_cy, vignette=0.52)
    return hud(img, t) if hud_on else img

if __name__ == "__main__":
    for tt in (1,4,5.3,7,9.4,12.5,15.5,20.5,25.5,27.5,32,37):
        print(tt, "grey", round(track(GREY_X,tt)), "hero", round(track(HERO_X,tt)),
              "camx", round(camx_at(tt)), "sink", round(sink_amount(tt)))
