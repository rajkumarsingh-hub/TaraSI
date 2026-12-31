"""Drawn to Growth focus1 engine: dark cinematic glow-silhouette, 1080x1920@30.
Technique per reference-study.md: near-black stage, glowing white hero,
grey rival + one token, contact shadow + floor reflection, counters/labels,
spotlight pools, vignette, particles. Rendered at SS supersample, downscaled.
"""
import math
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1920
SS = 1.25
CW, CH = int(W * SS), int(H * SS)
FPS = 30

FONT_DIR = "/usr/share/fonts/truetype/noto/"
_fonts = {}
def font(size, weight="ExtraBold"):
    key = (int(size * SS), weight)
    if key not in _fonts:
        _fonts[key] = ImageFont.truetype(FONT_DIR + f"NotoSans-Condensed{weight}.ttf", key[0])
    return _fonts[key]

def clamp(v, a=0.0, b=1.0): return max(a, min(b, v))
def lerp(a, b, t): return a + (b - a) * t
def seg(t, a, b):  # eased 0..1 across [a,b]
    x = clamp((t - a) / (b - a)) if b > a else (1.0 if t >= b else 0.0)
    return x * x * (3 - 2 * x)
def pulse(t, a, b, c, d):  # rise a-b, hold, fall c-d
    return seg(t, a, b) * (1 - seg(t, c, d))
def mix(c1, c2, t):
    return tuple(int(lerp(c1[i], c2[i], t)) for i in range(3))

# palette
INK      = (6, 8, 14)        # near-black blue stage
INK2     = (13, 18, 30)
WHITE    = (250, 251, 253)
GREY     = (150, 156, 168)   # rival fill
GREY_D   = (92, 98, 112)
RED      = (198, 52, 48)     # rival token (muted)
RED_TXT  = (214, 92, 84)
TEAL     = (45, 196, 182)    # hero token
GOLD     = (244, 183, 64)    # the one accent: ribbon / counter / moral keyword
GOLD_TXT = (250, 199, 92)
MUTED    = (158, 166, 182)

class Ctx:
    """One frame. Draw in 1080x1920 coords; internally supersampled."""
    def __init__(self, sky_top=INK, sky_bot=INK2, glow_tint=(190, 215, 255)):
        self.img = Image.new("RGB", (CW, CH), sky_top)
        grad = np.zeros((CH, 1, 3), dtype=np.float32)
        for i in range(3):
            grad[:, 0, i] = np.linspace(sky_top[i], sky_bot[i], CH)
        self.img = Image.fromarray(np.repeat(grad, CW, axis=1).astype(np.uint8))
        self.d = ImageDraw.Draw(self.img, "RGBA")
        self.glow_tint = glow_tint
    def X(self, x): return x * SS
    def Y(self, y): return y * SS
    def pt(self, p): return (p[0] * SS, p[1] * SS)
    def line(self, pts, fill, width):
        self.d.line([self.pt(p) for p in pts], fill=fill, width=max(1, int(width * SS)), joint="curve")
    def ellipse(self, box, fill=None, outline=None, width=1):
        self.d.ellipse([box[0]*SS, box[1]*SS, box[2]*SS, box[3]*SS], fill=fill,
                       outline=outline, width=max(1, int(width*SS)))
    def rect(self, box, fill=None, outline=None, width=1):
        self.d.rectangle([box[0]*SS, box[1]*SS, box[2]*SS, box[3]*SS], fill=fill,
                         outline=outline, width=max(1, int(width*SS)))
    def poly(self, pts, fill=None, outline=None, width=1):
        self.d.polygon([self.pt(p) for p in pts], fill=fill, outline=outline,
                       width=max(1, int(width*SS)))
    def text(self, xy, s, size, fill, weight="ExtraBold", anchor="mm", spacing=0, shadow=0):
        f = font(size, weight)
        x, y = xy[0]*SS, xy[1]*SS
        if spacing:
            # letterspaced manual draw, centered
            widths = [self.d.textlength(ch, font=f) for ch in s]
            total = sum(widths) + spacing*SS*(len(s)-1)
            cx = x - total/2
            for ch, wch in zip(s, widths):
                if shadow:
                    self.d.text((cx+shadow*SS, y+shadow*SS), ch, font=f, fill=(0,0,0,200), anchor="lm")
                self.d.text((cx, y), ch, font=f, fill=fill, anchor="lm")
                cx += wch + spacing*SS
            return total/SS
        if shadow:
            self.d.text((x+shadow*SS, y+shadow*SS), s, font=f, fill=(0,0,0,200), anchor=anchor)
        self.d.text((x, y), s, font=f, fill=fill, anchor=anchor)
        return self.d.textlength(s, font=f)/SS
    def text_w(self, s, size, weight="ExtraBold"):
        return self.d.textlength(s, font=font(size, weight))/SS
    def finish(self, cam_scale=1.0, cam_cx=540, cam_cy=960, vignette=0.55):
        img = self.img
        if vignette > 0:
            img = Image.composite(Image.new("RGB", (CW, CH), (0,0,0)), img, _vignette_mask(vignette))
        if cam_scale != 1.0:
            cw, ch = CW/cam_scale, CH/cam_scale
            cx, cy = cam_cx*SS, cam_cy*SS
            x0 = clamp(cx-cw/2, 0, CW-cw); y0 = clamp(cy-ch/2, 0, CH-ch)
            img = img.crop((int(x0), int(y0), int(x0+cw), int(y0+ch)))
        return img.resize((W, H), Image.LANCZOS)

_vig = {}
def _vignette_mask(strength):
    key = round(strength, 2)
    if key not in _vig:
        y, x = np.mgrid[0:CH, 0:CW]
        dx = (x-CW/2)/(CW*0.72); dy = (y-CH/2)/(CH*0.62)
        r = np.sqrt(dx*dx+dy*dy)
        m = np.clip(strength*np.clip(r-0.55, 0, 1)**1.6, 0, 1)  # 0 center -> dark edges
        _vig[key] = Image.fromarray((m*255).astype(np.uint8))
    return _vig[key]

_glow_cache = {}
def radial_glow(r, color, alpha):
    key = (int(r*SS), color, alpha)
    if key not in _glow_cache:
        s = int(r*2*SS)
        y, x = np.mgrid[0:s, 0:s]
        d = np.sqrt((x-s/2)**2 + (y-s/2)**2)/(s/2)
        a = np.clip(1-d, 0, 1)**2.2 * alpha
        arr = np.zeros((s, s, 4), dtype=np.uint8)
        arr[..., 0], arr[..., 1], arr[..., 2] = color
        arr[..., 3] = (a*255).astype(np.uint8)
        _glow_cache[key] = Image.fromarray(arr)
    return _glow_cache[key]

def paste_glow(ctx, cx, cy, r, color, alpha):
    g = radial_glow(r, color, alpha)
    ctx.img.paste(g, (int((cx-r)*SS), int((cy-r)*SS)), g)
    ctx.d = ImageDraw.Draw(ctx.img, "RGBA")

# ---------------- figure ----------------
def ik(root, target, l1, l2, bend=1):
    dx, dy = target[0]-root[0], target[1]-root[1]
    dist = math.hypot(dx, dy)
    dist = min(dist, (l1+l2)*0.999)
    if dist < 1e-6: dist = 1e-6
    a = (l1*l1 - l2*l2 + dist*dist) / (2*dist)
    h = math.sqrt(max(0.0, l1*l1 - a*a))
    ux, uy = dx/math.hypot(dx, dy), dy/math.hypot(dx, dy)
    mid = (root[0] + ux*a - uy*h*bend, root[1] + uy*a + ux*h*bend)
    end = (root[0] + ux*dist, root[1] + uy*dist)
    return mid, end

def _seg_draw(d, p1, p2, w1, w2, color):
    # tapered limb: two halves
    mx, my = (p1[0]+p2[0])/2, (p1[1]+p2[1])/2
    d.line([(p1[0]*SS, p1[1]*SS), (mx*SS, my*SS)], fill=color, width=max(1, int(w1*SS)))
    d.line([(mx*SS, my*SS), (p2[0]*SS, p2[1]*SS)], fill=color, width=max(1, int(w2*SS)))
    for p, w in ((p1, w1), ((mx, my), (w1+w2)/2), (p2, w2)):
        r = w/2*SS
        d.ellipse([p[0]*SS-r, p[1]*SS-r, p[0]*SS+r, p[1]*SS+r], fill=color)

class Pose:
    """Joint targets relative to hip, in units of figure height h.
    x right = facing dir, y down. hip_h = hip height above ground / h."""
    def __init__(self):
        self.hip_h = 0.54; self.hip_dx = 0.0; self.lean = 0.03  # lean: shoulder dx
        self.head_dx = 0.02; self.head_dy = 0.0; self.shoulder_dy = 0.26
        self.gaze = 1.0        # +1 forward, -1 looking back (cap brim + eye)
        self.feet = [(-0.10, 0.54), (0.12, 0.54)]   # rel hip, y down to ground
        self.hands = [(-0.16, 0.18), (0.18, 0.16)]
        # per-arm shoulder offsets (counter-rotation): [far, near], rel
        # centre shoulder, units of h. Forward arm's shoulder protracts.
        self.shoulder_dx = [0.0, 0.0]
        self.shoulder_dy_i = [0.0, 0.0]
        # IK bend sign: mid-joint offset = (-uy, ux)*h*bend. For a limb
        # pointing down, bend=-1 puts the joint FORWARD (+x, knee) and
        # bend=+1 puts it BACK (-x, elbow). v1 had both reversed, which
        # made knees bend backwards and read as "dragged by a rope".
        self.knee_bend = [-1, -1]; self.elbow_bend = [1, 1]
        self.knees = None  # explicit knee targets rel hip (seated pose)
        self.alpha = 1.0

# Sprint cycle keyframes per leg, u = leg phase 0..1.
# u=0 foot strike (ahead of hip), 0..STANCE stance (foot travels back at
# constant speed = ground speed, no skating), toe-off, heel recovery,
# knee drive, extension, paw-back into next strike. Flight phase occurs
# when neither leg is in stance (stance 0.38 < 0.5).
STANCE = 0.38
_SWING_KEYS = [  # (u, x/A, lift/h at full speed)
    (0.38, -1.00, 0.015),   # toe-off, leg extended behind
    (0.47, -0.74, 0.20),    # heel recovery: shin folds, foot tucks up
    (0.58, -0.12, 0.295),   # knee driving forward/up
    (0.70,  0.46, 0.30),    # thigh up, foot under knee
    (0.84,  0.88, 0.175),   # shin extends forward
    (0.94,  1.03, 0.055),   # reach, starting paw-back
    (1.00,  1.00, 0.0),     # strike
]
def _foot_traj(u, amp, lift_scale):
    u = u % 1.0
    if u < STANCE:
        # stance: linear backward travel, foot planted on ground
        return amp * (1.0 - 2.0 * u / STANCE), 0.0
    for (u0, x0, l0), (u1, x1, l1) in zip(_SWING_KEYS, _SWING_KEYS[1:]):
        if u0 <= u <= u1:
            k = (u - u0) / (u1 - u0)
            k = k * k * (3 - 2 * k)
            return amp * lerp(x0, x1, k), lerp(l0, l1, k) * lift_scale
    return amp, 0.0

def gait_pose(phase, speed=1.0, lean=None, arm_amp=1.0, stride=1.0):
    """Sprint cycle. phase in cycles (2 steps). speed 0..1.3 scales
    stride/lift/lean. Body drives FORWARD: ~10deg lean, head leading."""
    p = Pose()
    s = clamp(speed, 0, 1.3)
    # shoulder dx for ~7-12deg forward lean over shoulder_dy=0.26
    # torso counter-rotation: shoulders rock against pelvis each stride
    p.lean = ((0.026 + 0.030*s) + 0.014*s*math.sin(phase*2*math.pi)) if lean is None else lean
    p.shoulder_dy = 0.26 + 0.010*s*math.sin(phase*2*math.pi)
    # bob: dip at each strike (phase 0, 0.5), rise through flight
    p.hip_h = 0.532 - 0.008*(1-s) - 0.015*s*math.cos(phase*4*math.pi)
    p.hip_dx = 0.006*math.sin(phase*2*math.pi)      # slight pelvis sway
    p.head_dx = 0.022 + 0.016*s                     # head leads the lean
    p.head_dy = -0.004*math.cos(phase*4*math.pi)    # head stays level-ish
    amp = (0.155 + 0.115*s) * stride                # half stride length / h
    lift_scale = 0.45 + 0.55*s
    # ---- v4 arm action: forward kinematics, not a hand target ----
    # v3 placed the hand on a shallow line past the chest, so at mid-swing
    # the hand passed ~0.09h from the shoulder and the elbow collapsed to
    # ~35deg (tucked/chicken-wing). Real sprint arm action is driven from
    # the shoulder: upper arm swings in the sagittal plane, elbow held
    # ~90deg (closing slightly in front, opening slightly behind), hand
    # travels cheek-to-pocket on an arc at near-constant radius.
    # FK here, then IK in draw_figure recovers the same elbow.
    upper, fore = 0.175, 0.165                      # segment lengths / h
    # shoulder swing amplitude scales with speed and arm_amp (copying
    # beat uses arm_amp=0.35 for stiff arms; watcher slows -> shorter)
    alpha_amp = math.radians(27 + 17*s) * clamp(arm_amp, 0, 1.2)
    alpha_mid = math.radians(-10)                   # back bias: elbow drives back
    for i in range(2):
        u = (phase + i*0.5) % 1.0
        fx, lift = _foot_traj(u, amp, lift_scale)
        p.feet[i] = (fx, p.hip_h - lift)
        p.knee_bend[i] = -1                          # knee forward, always
        # Arm opposite to same-side leg, phase-locked: same-side leg
        # strikes forward (u=0) -> this arm at back extreme (w=-1);
        # opposite leg strikes (u=0.5) -> this hand at cheek (w=+1).
        # tanh shaping: dwell at the extremes, accelerate through
        # mid-swing — no robotic linear swing.
        w = math.tanh(1.35 * -math.cos(u*2*math.pi)) / math.tanh(1.35)
        alpha = alpha_mid + alpha_amp * w           # upper arm from vertical
        elbow_ang = math.radians(95 - 14*w)         # 81deg front, 109deg back
        # elbow rel. its own shoulder (x fwd, y down)
        ex, ey = upper*math.sin(alpha), upper*math.cos(alpha)
        # forearm rotated forward from upper arm by (180 - elbow angle)
        beta = alpha + (math.pi - elbow_ang)
        hx = ex + fore*math.sin(beta)
        hy = ey + fore*math.cos(beta)
        # shoulder counter-rotation against the pelvis: forward arm's
        # shoulder protracts forward and dips slightly, other retracts
        rot = 0.024 * (0.35 + 0.65*s) * clamp(arm_amp, 0, 1.2)
        # constant depth offset so near/far arms separate when passing
        p.shoulder_dx[i] = (0.014 if i else -0.014) + rot * w
        p.shoulder_dy_i[i] = 0.008 * w
        p.hands[i] = (p.shoulder_dx[i] + hx, p.shoulder_dy_i[i] + hy)
        p.elbow_bend[i] = 1                          # elbow points back
    return p

def stand_pose(lean=0.02, hands=None, feet=None, hip_h=0.54):
    p = Pose(); p.lean = lean; p.hip_h = hip_h
    if hands: p.hands = hands
    if feet: p.feet = feet
    return p

def draw_figure(layer_draw, x, gy, h, color, pose, facing=1, token=None,
                token_kind="cap", eye=True, shoe=None):
    """Draw figure onto an RGBA layer (supersampled coords via SS).
    x = hip ground x, gy = ground y. Returns head center (x,y)."""
    d = layer_draw
    hip = (x + pose.hip_dx*h*facing, gy - pose.hip_h*h)
    shoulder = (hip[0] + pose.lean*h*facing, hip[1] - pose.shoulder_dy*h)
    head_r = h/9.1
    head = (shoulder[0] + (pose.head_dx*h + 0.015*h)*facing,
            shoulder[1] - 0.055*h - head_r + pose.head_dy*h)
    col = color + (int(255*pose.alpha),) if len(color) == 3 else color
    torso_w = h*0.092; limb_w = h*0.063; shin_w = h*0.047
    thigh = shin = 0.285*h; upper = 0.175*h; fore = 0.165*h
    # far limbs slightly darker for depth
    far = mix(color[:3], (10, 12, 20), 0.40) + (col[3],)
    joints = {}
    for i in (0, 1):
        foot = (hip[0] + pose.feet[i][0]*h*facing, hip[1] + pose.feet[i][1]*h)
        if getattr(pose, 'knees', None):
            knee = (hip[0] + pose.knees[i][0]*h*facing, hip[1] + pose.knees[i][1]*h)
            foot2 = foot
        else:
            knee, foot2 = ik(hip, foot, thigh, shin, bend=pose.knee_bend[i]*facing)
        joints[("leg", i)] = (knee, foot2)
    # per-arm shoulder points (counter-rotation offsets from gait_pose)
    shoulders = [(shoulder[0] + pose.shoulder_dx[i]*h*facing,
                  shoulder[1] + pose.shoulder_dy_i[i]*h) for i in (0, 1)]
    for i in (0, 1):
        hand = (shoulder[0] + pose.hands[i][0]*h*facing, shoulder[1] + pose.hands[i][1]*h)
        elbow, hand2 = ik(shoulders[i], hand, upper, fore, bend=pose.elbow_bend[i]*facing)
        joints[("arm", i)] = (elbow, hand2)
    # arm widths: near arm larger/brighter, far arm smaller/darker (depth)
    arm_w = [(limb_w*0.88, limb_w*0.74), (limb_w*1.08, limb_w*0.92)]
    # far arm, far leg, torso, near leg, near arm, head
    for kind, i, c in (("arm", 0, far), ("leg", 0, far)):
        mid, end = joints[(kind, i)]
        root = shoulders[i] if kind == "arm" else hip
        w1, w2 = arm_w[i] if kind == "arm" else (limb_w, limb_w*0.85)
        _seg_draw(d, root, mid, w1, w2, c)
        _seg_draw(d, mid, end, w2, shin_w if kind == "leg" else w2*0.82, c)
    _seg_draw(d, hip, shoulder, torso_w, torso_w*0.92, col)
    # shoulder bar: makes counter-rotation readable in side view
    _seg_draw(d, shoulders[0], shoulders[1], torso_w*0.80, torso_w*0.80, col)
    for kind, i in (("leg", 1), ("arm", 1)):
        mid, end = joints[(kind, i)]
        root = shoulders[i] if kind == "arm" else hip
        w1, w2 = arm_w[i] if kind == "arm" else (limb_w, limb_w*0.85)
        if kind == "arm":
            # dark under-stroke: near arm separates from white torso when
            # it crosses the body (invisible against the dark stage)
            edge = (16, 20, 32, col[3])
            _seg_draw(d, root, mid, w1 + h*0.016, w2 + h*0.016, edge)
            _seg_draw(d, mid, end, w2 + h*0.016, w2*0.82 + h*0.016, edge)
        _seg_draw(d, root, mid, w1, w2, col)
        _seg_draw(d, mid, end, w2, shin_w if kind == "leg" else w2*0.82, col)
    # hands: relaxed fist — oval aligned with forearm, near hand larger
    for i in (0, 1):
        (exx, eyy), (hx, hy) = joints[("arm", i)]
        dx, dy = hx-exx, hy-eyy
        dl = math.hypot(dx, dy) or 1.0
        ux, uy = dx/dl, dy/dl
        la = h*(0.046 if i else 0.040)   # half-length along forearm
        lb = h*(0.034 if i else 0.029)   # half-width
        cx, cy = hx + ux*la*0.35, hy + uy*la*0.35
        for grow, fc in ((h*0.009, (16, 20, 32, col[3])), (0.0, col if i else far)):
            if grow and not i:
                continue
            pts = []
            for k in range(14):
                a = k/14*2*math.pi
                px = cx + ux*math.cos(a)*(la+grow) - uy*math.sin(a)*(lb+grow)
                py = cy + uy*math.cos(a)*(la+grow) + ux*math.sin(a)*(lb+grow)
                pts.append((px*SS, py*SS))
            d.polygon(pts, fill=fc)
        fx, fy = joints[("leg", i)][1]
        sc = (shoe + (col[3],)) if shoe else (col if i else far)
        # shoe: rounded wedge pointing facing
        pts = [(fx-0.030*h*facing, fy-0.010*h), (fx+0.062*h*facing, fy-0.010*h),
               (fx+0.070*h*facing, fy+0.013*h), (fx-0.030*h*facing, fy+0.013*h)]
        d.polygon([(px*SS, py*SS) for px, py in pts], fill=sc)
    # neck + head
    _seg_draw(d, shoulder, (head[0], head[1]+head_r*0.55), h*0.05, h*0.045, col)
    d.ellipse([(head[0]-head_r)*SS, (head[1]-head_r)*SS,
               (head[0]+head_r)*SS, (head[1]+head_r)*SS], fill=col)
    # token: cap with brim toward gaze (gaze = story!), or headband
    if token:
        tc = token + (col[3],)
        if token_kind == "cap":
            gz = pose.gaze * facing
            d.pieslice([(head[0]-head_r*1.02)*SS, (head[1]-head_r*1.05)*SS,
                        (head[0]+head_r*1.02)*SS, (head[1]+head_r*0.75)*SS],
                       start=180, end=360, fill=tc)
            brim_y = head[1] - head_r*0.18
            d.polygon([(head[0]*SS, (brim_y-head_r*0.16)*SS),
                       ((head[0]+gz*head_r*1.85)*SS, (brim_y+head_r*0.05)*SS),
                       ((head[0]+gz*head_r*1.8)*SS, (brim_y+head_r*0.34)*SS),
                       (head[0]*SS, (brim_y+head_r*0.30)*SS)], fill=tc)
        elif token_kind == "band":
            d.arc([(head[0]-head_r*1.0)*SS, (head[1]-head_r*1.0)*SS,
                   (head[0]+head_r*1.0)*SS, (head[1]+head_r*1.0)*SS],
                  start=195, end=345, fill=tc, width=max(2, int(h*0.028*SS)))
    if eye:
        # single dark eye dot toward gaze — makes looking-sideways legible
        ex = head[0] + pose.gaze*facing*head_r*0.52
        ey = head[1] + head_r*0.05
        r = max(2.2, h*0.011)
        d.ellipse([(ex-r)*SS, (ey-r)*SS, (ex+r)*SS, (ey+r)*SS], fill=(12, 14, 22, col[3]))
    return head, hip, joints

def figure_layer():
    img = Image.new("RGBA", (CW, CH), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img)

def composite_figure(ctx, layer, gy, glow=0.55, reflect=0.30, shadow=True, shadow_x=None):
    """Glow (blurred copy under), floor reflection, contact shadow, then figure.
    Works on the figure bbox only (full-frame blurs are too slow)."""
    if shadow and shadow_x is not None:
        for (sx, sw) in shadow_x:
            ctx.ellipse([sx-sw, gy-5, sx+sw, gy+10], fill=(0, 0, 0, 105))
    bbox = layer.getbbox()
    if bbox is None:
        return
    pad = int(90*SS)
    x0 = max(0, bbox[0]-pad); y0 = max(0, bbox[1]-pad)
    x1 = min(CW, bbox[2]+pad); y1 = min(CH, bbox[3]+pad)
    crop = layer.crop((x0, y0, x1, y1))
    if reflect > 0:
        gy_px = int(gy*SS)
        band_h = int(340*SS)
        top = max(y0, gy_px-band_h)
        if gy_px > top:
            band = layer.crop((x0, top, x1, gy_px)).transpose(Image.FLIP_TOP_BOTTOM)
            band = band.filter(ImageFilter.GaussianBlur(5*SS))
            fade = np.linspace(1.0, 0.0, band.height, dtype=np.float32)**1.7
            a_arr = (np.asarray(band.split()[3]).astype(np.float32) * fade[:, None] * reflect).astype(np.uint8)
            band.putalpha(Image.fromarray(a_arr))
            ctx.img.paste(band, (x0, gy_px+int(4*SS)), band)
    if glow > 0:
        for blur, k in ((9, glow), (26, glow*0.45)):
            g = crop.filter(ImageFilter.GaussianBlur(blur*SS))
            g.putalpha(g.split()[3].point(lambda v, k=k: int(v*k)))
            ctx.img.paste(g, (x0, y0), g)
    ctx.img.paste(crop, (x0, y0), crop)
    ctx.d = ImageDraw.Draw(ctx.img, "RGBA")

def particles(ctx, t, kind, n=40, region=(0, 0, W, H), seed=3, color=(200, 215, 240), speed=1.0):
    rng = np.random.default_rng(seed)
    x0, y0, x1, y1 = region
    for i in range(n):
        bx, by = rng.random(), rng.random()
        if kind == "dust":
            x = x0 + ((bx - t*0.045*speed) % 1.0) * (x1-x0)
            y = y0 + by*(y1-y0) + math.sin(t*0.7+i)*8
            r = 1.2 + rng.random()*2.4
            a = int(26 + 40*rng.random())
        elif kind == "snow":
            x = x0 + ((bx + math.sin(t*0.6+i*1.7)*0.012) % 1.0)*(x1-x0)
            y = y0 + ((by + t*0.035*speed*(0.6+rng.random())) % 1.0)*(y1-y0)
            r = 1.6 + rng.random()*3.0
            a = int(70 + 110*rng.random())
        elif kind == "rain":
            x = x0 + ((bx - t*0.10*speed) % 1.0)*(x1-x0)
            y = y0 + ((by + t*0.55*speed) % 1.0)*(y1-y0)
            ctx.line([(x, y), (x-7, y+30)], fill=color+(90,), width=2)
            continue
        elif kind == "spark":
            x = x0 + bx*(x1-x0); y = y0 + by*(y1-y0)
            r = 1.4; a = int(60+120*abs(math.sin(t*2+i)))
        else:
            continue
        ctx.ellipse([x-r, y-r, x+r, y+r], fill=color+(a,))
