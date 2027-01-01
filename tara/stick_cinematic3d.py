"""Generic 3D-projection cinematic renderer for Tara stick growth.

Technique only (no story/frame/character copied from any reference):
a true perspective camera with an eased shot list (wide / close-up /
push-in / tracking), capsule limbs and sphere heads shaded per pixel
with wrapped (half-Lambert) diffuse, rim light, specular streak,
joint/crease ambient occlusion and fabric folds, far-limb darkening,
contact + cast shadows, glow sprites, a depth-of-field blurred
background layer (crowd bodies+arms in tiered stands, buildings),
motion-ghost limbs on fast action, painter depth ordering for
props/figures/bench, whole opaque figures from the first frame
(head, torso, limbs, accessory, label and shadow together --
never head-first, never semi-transparent), scenery parallax matched to the
gait/race distance integral, and a vignette + warm grade finish.

World object mobility (standing rule): non-movable objects do not
move unless the story explicitly moves them.  Anchored objects
(bench/tree/street lamp/building/house/mountain/door frame/
stairs/track/start/finish/boards/furniture) keep fixed world
coordinates in every scene; their screen motion is camera
parallax only (screen = world - camera), never recentred per
scene or glued to a character.  Movable objects move only on an
explicit actor action with contact (carry/hold/push/pull/open/
kick/drive; see stick_growth.classify_mobility).  Ambient motion
(leaves/water/clouds) never translates an anchored object.  A
sitting camera is locked, so a bench under a sitter is still.

Everything is driven only by the brief-derived scene plan (action,
place, literal-vs-metaphor semantics, outcome, energy) and the cast
data (stable colour/accessory identity per cast member).  No story,
character, place or caption is hardcoded.  Deterministic: seeded
scatter only, same inputs -> same frame.  Pillow + numpy (both
already Tara dependencies); no downloads, no new heavy dependency.
"""
from __future__ import annotations

import math

from tara.stick_growth import (FIGURE_COLORS, GOLD, GOLD_TXT, RACE_OUTCOMES,
                               RIVAL, TEAL, action_pose, camera_at, clamp,
                               effective_outcome, ik, literal_place, lerp,
                               mix, pose_quality, race_goal, race_layout,
                               race_speeds, race_state, sanitize_pose,
                               scene_energy, scene_is_stairs,
                               scene_outcome, seg, shot_list)

FH = 1.82                      # figure height, metres

# Stick-first proportions (subtle depth only): thin stick limbs with
# rounded caps and a soft cylindrical gradient, slim single-colour
# vest/shorts, bean head ~1/6 of body height, cap sized to the head.
# Radii are metres at FH; gates in tests pin these ratios so the
# figure can never regress to a thick segmented mannequin.
PROPORTIONS = {
    # Anatomy-balanced stick figure: head joined by a short thick
    # neck, clothing with real volume, visible shoulders/hands,
    # shaped shoes -- still stick limbs, never a mannequin.
    "head_r_ratio": 1 / 11.8,          # bean height 2.28r ~ 0.19 FH
    "thigh_r": 0.044, "shin_r": 0.035,
    "upper_arm_r": 0.034, "forearm_r": 0.029,
    "torso_r": 0.064, "vest_r": 0.074, "shorts_r": 0.056,
    "neck_r": 0.037, "hand_r": 0.042, "shoe_r": 0.033,
    "shoulder_r": 0.046, "sleeve_r": 0.042,
    "cap_crown_ratio": 0.60,           # crown height above brow / head_r
    "cap_brim_ratio": 0.48,            # brim past crown edge / head_r
    "far_limb_scale": 0.90,            # far limbs slightly thinner
}
# True world scale for races: 1 race metre = 0.16 world metres for
# racers, start, finish, boards and camera alike (no compression).
WORLD_SCALE = 0.16
LANE_Z = (-0.55, 0.55)                 # hero near, rival far
CHECKER_HALF_W = 0.14                  # world m; <1 race metre
GOAL_Z_NEAR, GOAL_Z_FAR = -2.9, 2.2    # gantry posts outside lanes
# Anchored set geometry: fixed world coordinates for every story.
# The bench never follows the character or the camera; the figure
# walks to/from BENCH_WORLD_X and the camera alone moves its
# screen position.  Room/stairs sets are likewise world-fixed.
BENCH_WORLD_X, BENCH_Z, BENCH_SEAT_Y = 0.0, 0.0, 0.46
ROOM_WORLD_X = 0.0                     # door at +1.75, window -1.22
STAIR_WORLD_X = 0.0
LAMP_PERIOD, LAMP_PHASE, LAMP_Z = 9.0, -4.6, 1.7
TREE_PERIOD, TREE_PHASE, TREE_Z = 11.0, 2.2, 2.1
_TOKEN_COLORS = (None, (45, 110, 255), (255, 90, 160), (45, 196, 182),
                 (128, 62, 176), (35, 92, 168))
_SHOE_COLORS = (TEAL, GOLD, (255, 110, 190), TEAL, GOLD, TEAL)
_TOKEN_KINDS = {"cap": "cap", "band": "band", "scarf": "scarf",
                "hat": "cap", "bow": "band", "glasses": "glasses",
                "flower": "band", "tie": "scarf"}


def _rng(seed, n):
    """Deterministic scatter values in [0,1): hashed, no global state."""
    out = []
    x = (seed * 2654435761) & 0xFFFFFFFF
    for _ in range(n):
        x = (x * 1664525 + 1013904223) & 0xFFFFFFFF
        out.append(x / 4294967296.0)
    return out


# ---------------------------------------------------------------- camera
class Camera:
    """Perspective camera. World: X travel, Y up, Z away from camera."""

    def __init__(self, pos, look, width, height, fov_deg=52.0):
        import numpy as np
        self.width, self.height = int(width), int(height)
        self.pos = tuple(float(v) for v in pos)
        fwd = np.array(look, float) - np.array(pos, float)
        fwd = fwd / np.linalg.norm(fwd)
        right = np.cross([0, 1, 0], fwd)
        right = right / np.linalg.norm(right)
        up = np.cross(fwd, right)
        self._r, self._u, self._w = tuple(right), tuple(up), tuple(fwd)
        self.f = (self.height / 2) / math.tan(math.radians(fov_deg / 2))

    def project(self, p):
        dx, dy, dz = p[0] - self.pos[0], p[1] - self.pos[1], p[2] - self.pos[2]
        z = dx * self._w[0] + dy * self._w[1] + dz * self._w[2]
        if z < 0.3:
            return None
        x = self.width / 2 + self.f * (dx * self._r[0] + dy * self._r[1]
                                       + dz * self._r[2]) / z
        y = self.height / 2 - self.f * (dx * self._u[0] + dy * self._u[1]
                                        + dz * self._u[2]) / z
        return (x, y, z)

    def scale(self, z):
        """Pixels per metre at depth z."""
        return self.f / z


# ---------------------------------------------------------------- canvas
_sky_cache = {}
_glow_cache = {}
_ao_cache = {}
_vig_cache = {}


class Canvas:
    def __init__(self, width, height, sky_top=None, sky_bot=None):
        from PIL import Image, ImageDraw
        self.width, self.height = int(width), int(height)
        if sky_top is None:                       # transparent layer
            self.img = Image.new("RGBA", (self.width, self.height),
                                 (0, 0, 0, 0))
        else:
            key = (self.width, self.height, sky_top, sky_bot)
            if key not in _sky_cache:
                if len(_sky_cache) > 16:
                    _sky_cache.clear()
                import numpy as np
                grad = np.zeros((self.height, 1, 3), np.float32)
                for i in range(3):
                    grad[:, 0, i] = np.linspace(sky_top[i], sky_bot[i],
                                                self.height)
                _sky_cache[key] = Image.fromarray(
                    np.repeat(grad, self.width, axis=1).astype(np.uint8)
                ).convert("RGBA")
            self.img = _sky_cache[key].copy()
        self.d = ImageDraw.Draw(self.img, "RGBA")

    def refresh(self):
        from PIL import ImageDraw
        self.d = ImageDraw.Draw(self.img, "RGBA")

    def poly(self, pts, fill):
        if len(pts) >= 3:
            self.d.polygon([(p[0], p[1]) for p in pts], fill=fill)

    def quad3(self, cam, pts, fill):
        p = [cam.project(q) for q in pts]
        if all(p):
            self.poly(p, fill)
        return p

    def line(self, pts, fill, width=2):
        self.d.line([(p[0], p[1]) for p in pts], fill=fill,
                    width=max(1, int(width)))

    def line3(self, cam, a, b, fill, width_m=0.02):
        pa, pb = cam.project(a), cam.project(b)
        if pa and pb:
            self.line([pa, pb], fill, width_m * cam.scale(pa[2]))

    def ellipse(self, box, fill):
        self.d.ellipse(box, fill=fill)

    def paste_layer(self, layer, blur=0.0):
        """Composite a same-size layer, optionally DOF-blurred at half res."""
        from PIL import Image, ImageFilter
        img = layer.img
        if blur > 0:
            small = img.resize((max(8, self.width // 2),
                                max(8, self.height // 2)), Image.BILINEAR)
            img = small.filter(ImageFilter.GaussianBlur(blur)).resize(
                (self.width, self.height), Image.BILINEAR)
        self.img.paste(img, (0, 0), img)
        self.refresh()

    def finish(self, vignette=0.5, grade_warm=0.0):
        from PIL import Image, ImageChops
        img = self.img.convert("RGB")
        if grade_warm:
            r, g, b = img.split()
            r = r.point(lambda v: min(255, int(v * (1 + 0.045 * grade_warm))))
            b = b.point(lambda v: int(v * (1 - 0.025 * grade_warm)))
            img = Image.merge("RGB", (r, g, b))
        if vignette > 0:
            img = ImageChops.multiply(
                img, _vig_image(self.width, self.height, vignette))
        return img

def _vig_image(width, height, v):
    key = ("img", width, height, round(v, 3))
    if key not in _vig_cache:
        from PIL import Image
        import numpy as np
        mask = (1 - _vig_mask(width, height, v)) * 255
        _vig_cache[key] = Image.fromarray(
            np.repeat(mask[..., None], 3, axis=2).astype(np.uint8))
    return _vig_cache[key]


def _vig_mask(width, height, v):
    key = (width, height, round(v, 3))
    if key not in _vig_cache:
        if len(_vig_cache) > 12:
            _vig_cache.clear()
        import numpy as np
        y, x = np.mgrid[0:height, 0:width]
        r = np.sqrt(((x - width / 2) / (width * 0.78)) ** 2
                    + ((y - height / 2) / (height * 0.64)) ** 2)
        _vig_cache[key] = np.clip(
            v * np.clip(r - 0.52, 0, 1) ** 1.7, 0, 1).astype(np.float32)
    return _vig_cache[key]


def _glow_sprite(r, color, alpha):
    from PIL import Image
    import numpy as np
    r = max(8, int(round(r / 8) * 8))
    key = (r, color, round(alpha, 2))
    if key not in _glow_cache:
        if len(_glow_cache) > 48:
            _glow_cache.clear()
        s = r * 2
        y, x = np.mgrid[0:s, 0:s]
        d = np.sqrt((x - s / 2) ** 2 + (y - s / 2) ** 2) / (s / 2)
        a = np.clip(1 - d, 0, 1) ** 2.4 * alpha
        arr = np.zeros((s, s, 4), np.uint8)
        arr[..., 0], arr[..., 1], arr[..., 2] = color
        arr[..., 3] = (a * 255).astype(np.uint8)
        _glow_cache[key] = Image.fromarray(arr)
    return _glow_cache[key]


def paste_glow(cv, cx, cy, r, color, alpha):
    if r < 4 or alpha <= 0:
        return
    g = _glow_sprite(r, color, alpha)
    cv.img.paste(g, (int(cx - g.width / 2), int(cy - g.height / 2)), g)
    cv.refresh()


def _ao_sprite(rx, ry, alpha):
    from PIL import Image
    import numpy as np
    rx, ry = min(700, max(6, int(rx))), min(500, max(4, int(ry)))
    key = (rx // 8, ry // 4, int(alpha * 20))
    if key not in _ao_cache:
        if len(_ao_cache) > 64:
            _ao_cache.clear()
        y, x = np.mgrid[0:ry * 2, 0:rx * 2].astype(np.float32)
        d2 = ((x - rx) / rx) ** 2 + ((y - ry) / ry) ** 2
        a = np.clip(1 - d2, 0, 1) ** 1.6 * alpha
        arr = np.zeros((ry * 2, rx * 2, 4), np.uint8)
        arr[..., 0], arr[..., 1], arr[..., 2] = 2, 3, 8
        arr[..., 3] = (a * 255).astype(np.uint8)
        _ao_cache[key] = Image.fromarray(arr)
    return _ao_cache[key]


def ao_blob(cv, cam, centre, r_m, alpha=0.2, squash=1.0):
    p = cam.project(centre)
    if not p:
        return
    r = r_m * cam.scale(p[2])
    if r < 5:
        return
    spr = _ao_sprite(r, r * squash, alpha)
    cv.img.paste(spr, (int(p[0] - spr.width / 2),
                       int(p[1] - spr.height / 2)), spr)
    cv.refresh()


def ground_ao(cv, cam, centre, rx_m, rz_m, alpha=0.4):
    """Radial-gradient AO ellipse on the ground plane (perspective squash)."""
    c = cam.project((centre[0], 0.01, centre[2]))
    ex = cam.project((centre[0] + rx_m, 0.01, centre[2]))
    ez = cam.project((centre[0], 0.01, centre[2] + rz_m))
    if not (c and ex and ez):
        return
    if not (-400 < c[0] < cv.width + 400 and -400 < c[1] < cv.height + 400):
        return
    rx = abs(ex[0] - c[0])
    ry = max(4.0, abs(ez[1] - c[1]) * 1.6)
    if rx > 1000 or ry > 700:
        return
    spr = _ao_sprite(rx, ry, alpha)
    cv.img.paste(spr, (int(c[0] - spr.width / 2),
                       int(c[1] - spr.height / 2)), spr)
    cv.refresh()


# ------------------------------------------------------- shaded primitives
def _shade_rgb(color, diff, rimf, specf):
    return tuple(max(0, min(255, int(color[i] * diff
                                     + (175, 205, 255)[i] * (rimf + specf))))
                 for i in range(3))


def capsule(cv, cam, p1, p2, r_m, color, alpha=255, rim=0.35, spec=0.16,
            ao=0.20, fabric=0.0, fabric_phase=0.0, seam=0.0, knit=0.0):
    """Cylinder between 3D points with cylindrical shading.

    The wrapped-diffuse + rim + specular model is evaluated per
    cross-section strip (normal across the cylinder) and drawn as
    PIL line strips -- the same shading technique as a per-pixel
    pass, at C speed on any machine.  Fabric folds/wrinkles/knit
    modulate strip colour along the length; a stitched seam runs at
    a fixed surface angle.  Translucent capsules composite via a
    layer so alpha blends correctly.
    """
    a, b = cam.project(p1), cam.project(p2)
    if not a or not b or alpha <= 0:
        return
    r1 = r_m * cam.scale(a[2])
    r2 = r_m * cam.scale(b[2])
    if max(r1, r2) > 340:
        return
    if alpha < 255:
        x0 = max(0, int(min(a[0] - r1, b[0] - r2)) - 2)
        x1 = min(cv.width, int(max(a[0] + r1, b[0] + r2)) + 3)
        y0 = max(0, int(min(a[1] - r1, b[1] - r2)) - 2)
        y1 = min(cv.height, int(max(a[1] + r1, b[1] + r2)) + 3)
        if x1 <= x0 or y1 <= y0:
            return
        layer = Canvas(x1 - x0, y1 - y0)
        layer.ox, layer.oy = x0, y0
        capsule(layer, cam, p1, p2, r_m, color, 255, rim, spec, ao,
                fabric, fabric_phase, seam, knit)
        layer.img.putalpha(layer.img.split()[3].point(
            lambda v: v * alpha // 255))
        cv.img.paste(layer.img, (x0, y0), layer.img)
        cv.refresh()
        return
    ox, oy = getattr(cv, "ox", 0), getattr(cv, "oy", 0)
    ax, ay, bx, by = a[0] - ox, a[1] - oy, b[0] - ox, b[1] - oy
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy) or 1.0
    px, py = -dy / length, dx / length
    r_avg = (r1 + r2) / 2
    strips = max(5, min(17, int(r_avg / 1.9)))
    segs = 5 if (fabric > 0 or knit > 0) else 1
    width = max(1, int(math.ceil(2 * r_avg / strips)) + 1)
    d = cv.d
    # end caps under the strips
    for cx, cy, rr in ((ax, ay, r1), (bx, by, r2)):
        if rr > 1.5:
            d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr],
                      fill=_shade_rgb(color, 0.78, 0.02, 0.0) + (255,))
    for si in range(strips):
        u = -1 + 2 * (si + 0.5) / strips
        nz = math.sqrt(max(0.0, 1 - u * u))
        nx, ny = px * u, py * u
        ndl = nz * 0.72 - nx * 0.38 - ny * 0.30
        w = min(1.0, max(0.0, ndl * 0.5 + 0.5))
        diff = 0.30 + 1.10 * w * w * (0.45 + 0.55 * w)
        diff *= 1 - 0.10 * max(0.0, ny)
        ndh = min(1.0, max(0.0, nz * 0.94 - nx * 0.20 - ny * 0.16))
        specf = ndh ** 26 * spec
        rm = max(0.0, 1 - nz)
        rimf = rm ** 3 * rim * max(0.0, 0.55 - nx * 0.8)
        ang = math.asin(min(1.0, max(-1.0, u)))
        for gi in range(segs):
            t0, t1 = gi / segs, (gi + 1) / segs
            tm = (t0 + t1) / 2
            dmult = 1.0
            if fabric > 0 or knit > 0:
                folds = math.sin(ang * 4.0 + tm * 3.0 + fabric_phase) * nz
                end_ao = min(1.0, max(0.0, 1 - tm * 7) ** 2
                             + max(0.0, 1 - (1 - tm) * 7) ** 2)
                wrinkle = math.sin(tm * length * 0.55 + fabric_phase) * end_ao
                dmult = 1.0 + fabric * (0.085 * folds + 0.07 * wrinkle)
                if knit > 0:
                    dmult += knit * (0.07 * math.sin(
                        tm * length * 0.85 + abs(ang) * 5.0 + fabric_phase)
                        + 0.04 * math.sin(tm * length * 1.7))
            end_ao = min(1.0, max(0.0, 1 - tm * 7) ** 2
                         + max(0.0, 1 - (1 - tm) * 7) ** 2)
            _df = diff * dmult * (1 - ao * end_ao * 0.55)
            _rs = rimf + specf
            col = (min(255, int(color[0] * _df + 175 * _rs)),
                   min(255, int(color[1] * _df + 205 * _rs)),
                   min(255, int(color[2] * _df + 255 * _rs)), 255)
            # extend end segments by the cap radius along the axis
            ext0 = r1 * 0.92 if gi == 0 else 0.0
            ext1 = r2 * 0.92 if gi == segs - 1 else 0.0
            x_a = ax + dx * t0 + px * r1 * u - dx / length * ext0
            y_a = ay + dy * t0 + py * r1 * u - dy / length * ext0
            x_b = ax + dx * t1 + px * r2 * u + dx / length * ext1
            y_b = ay + dy * t1 + py * r2 * u + dy / length * ext1
            d.line([(x_a, y_a), (x_b, y_b)], fill=col, width=width)
    if seam > 0:                                # dashed stitch line
        u = 0.52
        nz = math.sqrt(max(0.0, 1 - u * u))
        col = _shade_rgb(color, 0.45, 0.0, 0.0) + (255,)
        dash = 8.0
        s_pos = 0.0
        while s_pos < length:
            t0 = s_pos / length
            t1 = min(1.0, (s_pos + dash) / length)
            d.line([(ax + dx * t0 + px * r1 * u, ay + dy * t0 + py * r1 * u),
                    (ax + dx * t1 + px * r2 * u, ay + dy * t1 + py * r2 * u)],
                   fill=col, width=max(1, int(r_avg * 0.10)))
            s_pos += dash * 1.9


def sphere(cv, cam, centre, r_m, color, alpha=255, spec=0.20,
           ao_bottom=0.16, fabric=0.0):
    """Shaded sphere: concentric offset ellipses from shadow rim to
    lit highlight (wrapped diffuse + specular + rim + underside AO)."""
    c = cam.project(centre)
    if not c or alpha <= 0:
        return None
    r = r_m * cam.scale(c[2])
    if r > 340:
        return c
    if alpha < 255:
        x0 = max(0, int(c[0] - r) - 2)
        y0 = max(0, int(c[1] - r) - 2)
        x1 = min(cv.width, int(c[0] + r) + 3)
        y1 = min(cv.height, int(c[1] + r) + 3)
        if x1 <= x0 or y1 <= y0:
            return c
        layer = Canvas(x1 - x0, y1 - y0)
        layer.ox, layer.oy = x0, y0
        sphere(layer, cam, centre, r_m, color, 255, spec, ao_bottom, fabric)
        layer.img.putalpha(layer.img.split()[3].point(
            lambda v: v * alpha // 255))
        cv.img.paste(layer.img, (x0, y0), layer.img)
        cv.refresh()
        return c
    ox, oy = getattr(cv, "ox", 0), getattr(cv, "oy", 0)
    cx, cy = c[0] - ox, c[1] - oy
    d = cv.d
    steps = max(5, min(11, int(r / 3.5)))
    for i in range(steps):
        f = i / steps                           # 0 rim -> 1 highlight
        rr = r * (1 - f * 0.82)
        # centre drifts toward the light (upper left, camera side)
        ex = cx - r * 0.34 * f
        ey = cy - r * 0.30 * f
        nz = math.sqrt(max(0.0, 1 - (1 - f) ** 2))
        w = clamp((nz * 0.68 + 0.42 * 0.34 + 0.34 * 0.30) * 0.5 + 0.5
                  - (1 - f) * 0.42)
        diff = 0.30 + 1.12 * w * w * (0.5 + 0.5 * w)
        if i == 0:
            diff *= 0.72                        # shadow/rim edge
        specf = (f ** 6) * spec
        rimf = ((1 - f) ** 3) * 0.30 if i < 2 else 0.0
        d.ellipse([ex - rr, ey - rr, ex + rr, ey + rr],
                  fill=_shade_rgb(color, diff, rimf, specf) + (255,))
    if ao_bottom > 0 and r > 8:                 # underside AO crescent
        d.arc([cx - r * 0.92, cy - r * 0.55, cx + r * 0.92, cy + r * 0.98],
              start=25, end=155, fill=(4, 5, 10, int(64 * ao_bottom / 0.16)),
              width=max(1, int(r * 0.10)))
    return c


def shadow_blob(cv, cam, centre, rx_m, rz_m, alpha=140):
    """Soft penumbra: wide faint layer + tighter darker core."""
    a = alpha / 255.0
    ground_ao(cv, cam, centre, rx_m * 1.38, rz_m * 1.38, alpha=a * 0.42)
    ground_ao(cv, cam, centre, rx_m * 0.96, rz_m * 0.96, alpha=a * 0.62)


# ---------------------------------------------------------------- figure
def joints3d(pose, x_world, z_lane, facing=1, h=FH, base_y=0.0,
             ground_y_fn=None):
    """Pose (units of figure height) -> 3D joints with depth lanes.

    Leg IK knee bends forward, arm IK elbow bends back; hand distance
    is clamped to joint limits so elbows never fold-collapse or
    hyperextend.  Index 0 = far side (z +), 1 = near side (z -).
    """
    hip = (x_world + pose.hip_dx * h * facing, base_y + pose.hip_h * h, z_lane)
    shoulder = (hip[0] + pose.lean * h * facing,
                hip[1] + pose.shoulder_dy * h, z_lane)
    head_r = h * PROPORTIONS["head_r_ratio"]
    head = (shoulder[0] + (pose.head_dx * h + 0.015 * h) * facing,
            shoulder[1] + 0.018 * h + head_r * 0.98 - pose.head_dy * h, z_lane)
    J = {"hip": hip, "shoulder": shoulder, "head": head, "head_r": head_r,
         "gaze": pose.gaze, "facing": facing, "h": h, "base_y": base_y}
    for i in (0, 1):
        # Opposite body sides: far side back (+z), near side front
        # (-z), with a small profile x offset so shoulders/hips do
        # not collapse onto one attachment point in profile.
        zoff = 0.075 * h / FH if i == 0 else -0.075 * h / FH
        side_dx = (-0.028 if i == 0 else 0.018) * h * facing
        J[f"hip{i}"] = (hip[0] + side_dx, hip[1], z_lane + zoff)
        foot2 = (pose.feet[i][0] * h, pose.feet[i][1] * h)
        knee2, foot2e = ik((0, 0), foot2, 0.285 * h, 0.285 * h,
                           bend=pose.knee_bend[i])
        J[f"knee{i}"] = (hip[0] + knee2[0] * facing, hip[1] - knee2[1],
                         z_lane + zoff)
        foot_x = hip[0] + foot2e[0] * facing
        ground_y = ground_y_fn(foot_x) if ground_y_fn else base_y
        J[f"foot_ground{i}"] = ground_y
        J[f"foot{i}"] = (foot_x,
                         max(ground_y + 0.025, hip[1] - foot2e[1]),
                         z_lane + zoff)
        sh = (shoulder[0] + side_dx + pose.shoulder_dx[i] * h * facing,
              shoulder[1] + pose.shoulder_dy_i[i] * h, z_lane + zoff * 1.15)
        hand2 = (pose.hands[i][0] * h, pose.hands[i][1] * h)
        hx = hand2[0] - pose.shoulder_dx[i] * h
        hy = hand2[1] - pose.shoulder_dy_i[i] * h
        hd = math.hypot(hx, hy)
        hc = min(max(hd, 0.108 * h), 0.330 * h)
        if hd > 1e-6 and abs(hc - hd) > 1e-9:
            hand2 = (pose.shoulder_dx[i] * h + hx * hc / hd,
                     pose.shoulder_dy_i[i] * h + hy * hc / hd)
        elbow2, hand2e = ik((0, 0), (hand2[0] - pose.shoulder_dx[i] * h,
                                     hand2[1] - pose.shoulder_dy_i[i] * h),
                            0.175 * h, 0.165 * h, bend=pose.elbow_bend[i])
        J[f"sh{i}"] = sh
        J[f"elbow{i}"] = (sh[0] + elbow2[0] * facing, sh[1] - elbow2[1],
                          z_lane + zoff * 1.15)
        J[f"hand{i}"] = (sh[0] + hand2e[0] * facing, sh[1] - hand2e[1],
                         z_lane + zoff * 1.15)
    return J


def enhance_gait(pose, t, speed=1.0):
    """Weight transfer: bounce synced to strikes, lean pulse, head
    counter-bob, lateral sway (on top of the pose system's gait)."""
    ph = t * 1.55
    pose.hip_h += -0.014 * speed * math.cos(ph * 4 * math.pi) + 0.006 * speed
    pose.lean += 0.008 * speed + 0.006 * speed * math.sin(ph * 2 * math.pi)
    pose.head_dy += 0.008 * math.cos(ph * 4 * math.pi)
    pose.hip_dx += 0.008 * math.sin(ph * 2 * math.pi)
    return pose


def _bean_head(cv, cam, J, color, alpha):
    """Bean head (taller than wide) with soft shading + simple face.

    Returns (cx, cy, rx, ry) screen px, or None off-camera.  The
    shading is concentric offset ellipses (subtle depth); the face
    is one eye dot and a small smile arc on the gaze side.
    """
    c = cam.project(J["head"])
    if not c:
        return None
    r = J["head_r"] * cam.scale(c[2])
    rx, ry = r, r * 1.14
    ox, oy = getattr(cv, "ox", 0), getattr(cv, "oy", 0)
    cx, cy = c[0] - ox, c[1] - oy
    d = cv.d
    steps = max(5, min(10, int(r / 3.0)))
    for i in range(steps):
        f = i / steps
        ex, ey = cx - rx * 0.30 * f, cy - ry * 0.28 * f
        erx, ery = rx * (1 - f * 0.80), ry * (1 - f * 0.80)
        w = clamp(0.62 + f * 0.55 - (1 - f) * 0.30)
        diff = 0.42 + 0.78 * w * w
        if i == 0:
            diff *= 0.78                # soft rim/shadow edge
        d.ellipse([ex - erx, ey - ery, ex + erx, ey + ery],
                  fill=_shade_rgb(color, diff, (1 - f) ** 3 * 0.16,
                                  f ** 6 * 0.10) + (alpha,))
    gz = J["gaze"] * J["facing"]
    # Profile face, consistent every frame: nose bump on the facing
    # edge, eye above/behind it, smile below -- all on the gaze side.
    nose_x, nose_y = cx + gz * rx * 0.90, cy + ry * 0.10
    nr = max(1.5, r * 0.11)
    d.ellipse([nose_x - nr, nose_y - nr * 0.8, nose_x + nr,
               nose_y + nr * 0.8],
              fill=_shade_rgb(color, 0.92, 0.0, 0.05) + (alpha,))
    eye_x, eye_y = cx + gz * rx * 0.52, cy - ry * 0.14
    er = max(1.8, r * 0.12)
    d.ellipse([eye_x - er, eye_y - er, eye_x + er, eye_y + er],
              fill=(10, 12, 20, alpha))
    sx = cx + gz * rx * 0.42
    d.arc([sx - rx * 0.30, cy + ry * 0.16, sx + rx * 0.30,
           cy + ry * 0.54], start=25 if gz >= 0 else 115,
          end=125 if gz >= 0 else 215, fill=(10, 12, 20, alpha),
          width=max(1, int(r * 0.075)))
    return cx, cy, rx, ry


def _cap(cv, cam, J, token, alpha, head_px):
    """Cap sized to the head: low crown following the bean curvature
    (height <=0.45 head_r above the brow), short brim angled down
    (<=0.9 head_r past the crown), panel seams, small button.
    Never an oversized pan/dome with a handle brim."""
    if not head_px:
        return
    cx, cy, rx, ry = head_px
    r = rx
    d = cv.d
    brow_y = cy - ry * 0.46
    crown_top = brow_y - PROPORTIONS["cap_crown_ratio"] * r
    # crown: pieslice of an ellipse hugging the head top
    d.pieslice([cx - rx * 1.06, crown_top - ry * 0.42,
                cx + rx * 1.06, brow_y + ry * 0.62],
               start=180, end=360, fill=token + (alpha,))
    # shading crescent on the far side + panel seams
    shade = mix(token, (8, 10, 16), 0.30)
    for fx in (-0.45, 0.45):            # seams inside the crown
        d.line([(cx + fx * rx * 0.55, crown_top + r * 0.10),
                (cx + fx * rx, brow_y + r * 0.05)],
               fill=shade + (alpha,), width=max(1, int(r * 0.04)))
    gz = J["gaze"] * J["facing"]
    brim = PROPORTIONS["cap_brim_ratio"] * r
    x0 = cx + gz * rx * 0.35
    tip_x = cx + gz * (rx * 0.92 + brim)
    # brim: slight downward curve, thin, darker underside
    d.polygon([(x0, brow_y - r * 0.16),
               (cx + gz * rx * 0.98, brow_y - r * 0.10),
               (tip_x, brow_y + r * 0.10),
               (tip_x - gz * r * 0.08, brow_y + r * 0.34),
               (x0, brow_y + r * 0.20)], fill=token + (alpha,))
    d.line([(cx + gz * rx * 0.95, brow_y + r * 0.10),
            (tip_x - gz * r * 0.06, brow_y + r * 0.30)],
           fill=shade + (alpha,), width=max(1, int(r * 0.06)))
    br = max(1.5, r * 0.09)            # small button
    d.ellipse([cx - br, crown_top - br * 0.6, cx + br, crown_top + br],
              fill=shade + (alpha,))


def draw_figure3d(cv, cam, J, color, token=None, token_kind="cap",
                  shoe=None, alpha=255, time=0.0, clothing=True,
                  ghost=False, parts="all"):
    """Stick-first figure with subtle depth: thin stick limbs
    (rounded caps, soft cylindrical gradient, far limbs thinner and
    darker, NO ball joints or segmented mannequin parts), slim
    single-colour vest + shorts with only a hem/fold line, bean
    head with eye/smile, head-sized cap/scarf/band/glasses token,
    small shoes.  Driven only by cast colour/token identity.

    ``parts`` splits the figure for depth-sorted occlusion against
    furniture: "torso" (arms/torso/vest/head/accessory) and "legs"
    (thighs/shins/shorts/shoes), so a bench seat can paint between
    them -- backrest -> torso/hips -> seat -> thighs/shins/feet --
    and never slice across the legs.  "all" is the single-pass
    figure used when no furniture interleaves.
    """
    want_torso = parts in ("all", "torso")
    want_legs = parts in ("all", "legs")
    P = PROPORTIONS
    far = mix(color, (8, 10, 18), 0.38)
    R = J["h"] / FH
    fs = P["far_limb_scale"]
    if not ghost:
        c = cam.project((J["hip"][0], J["base_y"] + 0.95 * R, J["hip"][2]))
        if c:
            paste_glow(cv, c[0], c[1], 0.62 * cam.scale(c[2]),
                       (200, 225, 255), 0.13 * alpha / 255)
    soft = dict(rim=0.22, spec=0.06, ao=0.10)
    # painter order: far limbs, torso, near limbs, head
    if want_torso:
        capsule(cv, cam, J["sh0"], J["elbow0"],
                P["upper_arm_r"] * fs * R, far, alpha, **soft)
        capsule(cv, cam, J["elbow0"], J["hand0"],
                P["forearm_r"] * fs * R, far, alpha, **soft)
        if clothing and token:
            # Far shoulder/sleeve/hand are occluded by the torso:
            # painted before it, darker, on the far body side.
            sh, el = J["sh0"], J["elbow0"]
            sleeve_end = tuple(sh[k] + (el[k] - sh[k]) * 0.42
                               for k in range(3))
            capsule(cv, cam, sh, sleeve_end, P["sleeve_r"] * fs * R,
                    mix(token, (8, 10, 16), 0.38), alpha,
                    fabric=0.35, spec=0.05, rim=0.18, ao=0.08)
            sphere(cv, cam, sh, P["shoulder_r"] * fs * R,
                   mix(token, (8, 10, 16), 0.34), alpha, spec=0.06)
        sphere(cv, cam, J["elbow0"], P["forearm_r"] * 1.08 * R,
               far, alpha, spec=0.06)
        sphere(cv, cam, J["hand0"], P["hand_r"] * fs * R,
               far, alpha, spec=0.08)
    if want_legs:
        capsule(cv, cam, J.get("hip0", J["hip"]), J["knee0"], P["thigh_r"] * fs * R,
                far, alpha, **soft)
        capsule(cv, cam, J["knee0"], J["foot0"], P["shin_r"] * fs * R,
                far, alpha, **soft)
    if want_torso:
        capsule(cv, cam, J["hip"], J["shoulder"], P["torso_r"] * R,
                color, alpha, **soft)
    if want_legs:
        capsule(cv, cam, J.get("hip1", J["hip"]), J["knee1"], P["thigh_r"] * R,
                color, alpha, **soft)
        capsule(cv, cam, J["knee1"], J["foot1"], P["shin_r"] * R,
                color, alpha, **soft)
    if clothing and token and want_torso:
        # slim single-colour vest (no stripes/bands/segments): one
        # hem line and one soft fold line only
        hip_v = (J["hip"][0], J["hip"][1] + 0.07 * R, J["hip"][2])
        sh_v = (J["shoulder"][0], J["shoulder"][1] - 0.02 * R,
                J["shoulder"][2])
        capsule(cv, cam, hip_v, sh_v, P["vest_r"] * R, token, alpha,
                fabric=0.35, fabric_phase=J["hip"][0] * 2.0, spec=0.05,
                rim=0.20, ao=0.08)
        # Shoulder yoke: clothing volume across both shoulder joints
        # so arms attach to a chest, not to a narrow strip.
        capsule(cv, cam, J["sh0"], J["sh1"], P["shoulder_r"] * R,
                token, alpha, fabric=0.35, spec=0.05, rim=0.20, ao=0.08)
        for i in (1,):                  # near sleeve in front
            sh, el = J[f"sh{i}"], J[f"elbow{i}"]
            sleeve_end = tuple(sh[k] + (el[k] - sh[k]) * 0.42
                               for k in range(3))
            capsule(cv, cam, sh, sleeve_end, P["sleeve_r"] * R,
                    mix(token, (8, 10, 16), 0.18 if i else 0.38), alpha,
                    fabric=0.35, spec=0.05, rim=0.18, ao=0.08)
            sphere(cv, cam, sh, P["shoulder_r"] * R,
                   mix(token, (8, 10, 16), 0.12 if i else 0.34), alpha,
                   spec=0.06)
        hem_a = tuple(hip_v[i] + (sh_v[i] - hip_v[i]) * 0.06
                      for i in range(3))
        hem_b = tuple(hip_v[i] + (sh_v[i] - hip_v[i]) * 0.13
                      for i in range(3))
        capsule(cv, cam, hem_a, hem_b, P["vest_r"] * 1.01 * R,
                mix(token, (8, 10, 16), 0.35), alpha, spec=0.04,
                rim=0.15, ao=0.05)
        fold_z = J["hip"][2] - P["vest_r"] * 0.92 * R
        capsule(cv, cam, (hip_v[0] + 0.012 * R, hip_v[1] + 0.05 * R, fold_z),
                (sh_v[0] + 0.012 * R, sh_v[1] - 0.05 * R, fold_z),
                0.006 * R, mix(token, (8, 10, 16), 0.30), alpha,
                spec=0.0, rim=0.0, ao=0.0)
    if want_torso:
        # Near arm is the FRONT layer: painted after torso/vest so
        # shoulder pivot, upper arm, elbow, wrist and hand stay
        # attached and visible through the whole motion cycle.
        # (Far arm above is behind the torso and may be occluded.)
        capsule(cv, cam, J["sh1"], J["elbow1"], P["upper_arm_r"] * R,
                color, alpha, **soft)
        capsule(cv, cam, J["elbow1"], J["hand1"],
                P["forearm_r"] * R, color, alpha, **soft)
        if clothing and token:
            sh, el = J["sh1"], J["elbow1"]
            sleeve_end = tuple(sh[k] + (el[k] - sh[k]) * 0.42
                               for k in range(3))
            capsule(cv, cam, sh, sleeve_end, P["sleeve_r"] * R,
                    mix(token, (8, 10, 16), 0.18), alpha,
                    fabric=0.35, spec=0.05, rim=0.18, ao=0.08)
            sphere(cv, cam, sh, P["shoulder_r"] * R,
                   mix(token, (8, 10, 16), 0.12), alpha, spec=0.06)
    if clothing and token and want_legs:
        for i in (0, 1):                # slim shorts, single colour
            hip_i = J.get(f"hip{i}", J["hip"])
            mid = tuple(hip_i[k] + (J[f"knee{i}"][k] - hip_i[k]) * 0.54
                        for k in range(3))
            capsule(cv, cam, hip_i, mid, P["shorts_r"] * R,
                    mix(token, (10, 14, 26), 0.55 if i else 0.72), alpha,
                    fabric=0.3, fabric_phase=i * 2.1, spec=0.04,
                    rim=0.16, ao=0.08)
    if clothing and token and want_legs:
        # Pelvis/shorts volume joining torso to both thighs.
        capsule(cv, cam,
                (J["hip"][0], J["hip"][1] + 0.03 * R, J["hip"][2] - 0.05 * R),
                (J["hip"][0], J["hip"][1] + 0.03 * R, J["hip"][2] + 0.05 * R),
                P["shorts_r"] * 1.08 * R,
                mix(token, (10, 14, 26), 0.58), alpha,
                fabric=0.3, spec=0.04, rim=0.16, ao=0.08)
    for i in (0, 1):
        if want_torso and i == 1:
            sphere(cv, cam, J["elbow1"], P["forearm_r"] * 1.08 * R,
                   color, alpha, spec=0.06)
            # Visible hand: palm sphere + short finger capsule in
            # the forearm direction (never a bare stick end).
            hand = J[f"hand{i}"]
            elbow = J[f"elbow{i}"]
            dx, dy = hand[0] - elbow[0], hand[1] - elbow[1]
            dl = max(1e-6, (dx * dx + dy * dy) ** 0.5)
            fingers = (hand[0] + dx / dl * 0.045 * R,
                       hand[1] + dy / dl * 0.045 * R, hand[2])
            capsule(cv, cam, hand, fingers, P["hand_r"] * 0.62 * R,
                    color if i else far, alpha, spec=0.08)
            sphere(cv, cam, hand, P["hand_r"] * R,
                   color if i else far, alpha, spec=0.08)
        if not want_legs:
            continue
        sphere(cv, cam, J[f"knee{i}"], P["shin_r"] * 1.10 * R,
               color if i else far, alpha, spec=0.06)
        sphere(cv, cam, J[f"foot{i}"], P["shin_r"] * 0.95 * R,
               color if i else far, alpha, spec=0.06)
        f, fwd = J[f"foot{i}"], J["facing"]
        ground_y = J.get(f"foot_ground{i}", J["base_y"])
        pitch = clamp((f[1] - ground_y - 0.04) * 0.5, 0, 0.07)
        sc = shoe or (color if i else far)
        if i == 0:
            sc = mix(sc, (8, 10, 18), 0.35)
        # Shaped shoe: ankle collar, heel, toe box -- length ~3.4x
        # height, never a flat plank under the shin.
        capsule(cv, cam, (f[0] - 0.01 * fwd * R, f[1] + 0.055 * R, f[2]),
                (f[0], f[1] + 0.01 * R, f[2]), P["shoe_r"] * 0.82 * R,
                sc, alpha, fabric=0.3, spec=0.12, rim=0.16, ao=0.06)
        capsule(cv, cam, (f[0] - 0.038 * fwd * R, f[1] + 0.016 * R
                          + pitch * 0.4, f[2]),
                (f[0] + 0.072 * fwd * R, f[1] + 0.010 * R - pitch, f[2]),
                P["shoe_r"] * R, sc, alpha, fabric=0.3, spec=0.14,
                rim=0.18, ao=0.06)
        sphere(cv, cam, (f[0] + 0.078 * fwd * R,
                         f[1] + 0.008 * R - pitch, f[2]),
               P["shoe_r"] * 0.92 * R, sc, alpha, spec=0.14)
        capsule(cv, cam, (f[0] - 0.040 * fwd * R,
                          f[1] - 0.018 * R + pitch * 0.4, f[2]),
                (f[0] + 0.082 * fwd * R, f[1] - 0.020 * R - pitch, f[2]),
                0.011 * R, (238, 240, 244) if i else (150, 154, 164),
                alpha, spec=0.06, rim=0.10, ao=0.04)
    if not want_torso:
        return J
    if clothing and token and token_kind == "scarf":
        _scarf(cv, cam, J, token, alpha, time)
    # Short thick neck overlapping shoulder yoke and head underside:
    # head, neck and torso read as one joined figure in profile.
    capsule(cv, cam,
            (J["shoulder"][0], J["shoulder"][1] - 0.015 * R,
             J["shoulder"][2]),
            (J["head"][0], J["head"][1] - J["head_r"] * 0.30,
             J["head"][2]),
            P["neck_r"] * R, color, alpha, **soft)
    if clothing and token:
        capsule(cv, cam,
                (J["shoulder"][0] - 0.02 * R, J["shoulder"][1] + 0.01 * R,
                 J["shoulder"][2] - 0.055 * R),
                (J["shoulder"][0] - 0.02 * R, J["shoulder"][1] + 0.01 * R,
                 J["shoulder"][2] + 0.055 * R),
                0.040 * R, mix(token, (8, 10, 16), 0.25), alpha,
                fabric=0.35, spec=0.05, rim=0.18, ao=0.08)
    head_px = _bean_head(cv, cam, J, color, alpha)
    if clothing and token and head_px:
        cx, cy, rx, ry = head_px
        gz = J["gaze"] * J["facing"]
        if token_kind == "cap":
            _cap(cv, cam, J, token, alpha, head_px)
        elif token_kind == "band":
            # headband arc hugging the bean, sized to the head
            cv.d.arc([cx - rx * 1.02, cy - ry * 1.02, cx + rx * 1.02,
                      cy + ry * 0.55], start=185, end=355,
                     fill=token + (alpha,), width=max(2, int(rx * 0.20)))
        elif token_kind == "glasses":
            for sgn in (-1, 1):
                gx = cx + gz * rx * 0.42 + sgn * rx * 0.34
                gy = cy - ry * 0.06
                gr = rx * 0.26
                cv.d.ellipse([gx - gr, gy - gr, gx + gr, gy + gr],
                             outline=(16, 18, 28, alpha),
                             width=max(1, int(rx * 0.07)))
            cv.d.line([(cx + gz * rx * 0.42 - rx * 0.34, cy - ry * 0.06),
                       (cx + gz * rx * 0.42 + rx * 0.34, cy - ry * 0.06)],
                      fill=(16, 18, 28, alpha),
                      width=max(1, int(rx * 0.06)))
    return J


def _scarf(cv, cam, J, scarf, alpha, time):
    """Slim knit scarf: neck wrap + short trailing tail + drape,
    sized to the figure (never a thick segmented collar)."""
    R = J["h"] / FH
    neck = (J["shoulder"][0], J["shoulder"][1] + 0.05 * R, J["shoulder"][2])
    capsule(cv, cam, (neck[0] - 0.015, neck[1], neck[2] - 0.07 * R),
            (neck[0] + 0.015, neck[1] + 0.02 * R, neck[2] + 0.07 * R),
            0.042 * R, scarf, alpha, fabric=0.4, knit=0.7, spec=0.05,
            rim=0.18, ao=0.06)

    def sway(k):
        return (0.020 * R * math.sin(time * 3.4 - k * 0.85 + J["hip"][0] * 2.0)
                * (0.4 + k * 0.3),
                0.014 * R * math.sin(time * 4.6 - k * 1.1) * (0.4 + k * 0.25))

    for k in range(4):
        sa, sb = sway(k), sway(k + 1)
        a = (neck[0] - J["facing"] * (0.05 + k * 0.065) * R + sa[0],
             neck[1] - k * 0.060 * R + sa[1], neck[2])
        b = (neck[0] - J["facing"] * (0.115 + k * 0.065) * R + sb[0],
             neck[1] - (k + 1) * 0.060 * R + sb[1], neck[2])
        capsule(cv, cam, a, b, (0.026 - 0.002 * k) * R, scarf, alpha,
                fabric=0.4, knit=0.7, fabric_phase=k * 1.7, spec=0.05,
                rim=0.16, ao=0.05)
    for k in range(3):
        a = (neck[0] + J["facing"] * 0.045 * R,
             neck[1] - 0.04 * R - k * 0.09 * R, neck[2] - 0.04 * R)
        b = (neck[0] + J["facing"] * 0.060 * R,
             neck[1] - 0.04 * R - (k + 1) * 0.09 * R, neck[2] - 0.04 * R)
        capsule(cv, cam, a, b, 0.024 * R, scarf, alpha, fabric=0.4,
                knit=0.7, fabric_phase=2.0 + k * 1.7, spec=0.05,
                rim=0.16, ao=0.05)


def draw_figure_entrance(cv, cam, J, color, token=None,
                         token_kind="cap", shoe=None, alpha=255,
                         time=0.0, parts="all"):
    """Draw one figure (or part group) with a SINGLE entrance alpha.

    Root cause of the head-first entrance: the bean head/cap were
    drawn straight onto the canvas as stacked translucent ellipses,
    so their alpha accumulated and the head reached full opacity
    frames before the capsule body (which composites via one
    layer).  Here the whole figure renders opaque into a cropped
    layer and composites once at ``alpha``: head, torso, limbs and
    accessory share exactly one alpha and one position transform,
    appearing in the same frame at the same opacity.
    """
    if alpha <= 0:
        return
    if alpha >= 255:
        draw_figure3d(cv, cam, J, color, token=token,
                      token_kind=token_kind, shoe=shoe, alpha=255,
                      time=time, parts=parts)
        return
    pts = []
    for key in ("head", "shoulder", "hip", "knee0", "knee1",
                "foot0", "foot1", "elbow0", "elbow1", "hand0",
                "hand1"):
        q = cam.project(J[key])
        if q:
            pts.append(q)
    if not pts:
        return
    pad = 0.55 * cam.scale(pts[0][2])     # cap brim/scarf/shoe room
    x0 = max(0, int(min(q[0] for q in pts) - pad))
    x1 = min(cv.width, int(max(q[0] for q in pts) + pad) + 1)
    y0 = max(0, int(min(q[1] for q in pts) - pad))
    y1 = min(cv.height, int(max(q[1] for q in pts) + pad) + 1)
    if x1 <= x0 or y1 <= y0:
        return
    layer = Canvas(x1 - x0, y1 - y0)
    layer.ox, layer.oy = x0, y0
    # Glow sprite inside draw_figure3d pastes at absolute coords;
    # ghost=True suppresses it on the cropped entrance layer (the
    # spotlight pool under the action already lights the figure).
    draw_figure3d(layer, cam, J, color, token=token,
                  token_kind=token_kind, shoe=shoe, alpha=255,
                  time=time, ghost=True, parts=parts)
    layer.img.putalpha(layer.img.split()[3].point(
        lambda v: v * alpha // 255))
    cv.img.paste(layer.img, (x0, y0), layer.img)
    cv.refresh()


def figure_shadow(cv, cam, J, alpha=165):
    """Layered penumbra cast shadow + ground AO + per-foot contact
    cores (higher foot = larger, fainter, more offset core)."""
    if J["base_y"] > 0.02 or J.get("foot_ground1", 0) > 0.02:
        for i in (0, 1):                       # on stairs: contact only
            f = J[f"foot{i}"]
            gy = J.get(f"foot_ground{i}", J["base_y"])
            p = cam.project((f[0] + 0.05, gy + 0.01, f[2]))
            if p:
                r = 0.16 * cam.scale(p[2])
                cv.ellipse([p[0] - r, p[1] - r * 0.3, p[0] + r,
                            p[1] + r * 0.3], (2, 3, 8, int(alpha * 0.55)))
        return
    cx = (J["foot0"][0] + J["foot1"][0]) / 2
    shadow_blob(cv, cam, (cx + 0.28, 0, J["hip"][2] - 0.18), 0.88, 0.36, alpha)
    ground_ao(cv, cam, (cx + 0.06, 0, J["hip"][2] - 0.05), 0.62, 0.30,
              alpha=0.40 * alpha / 165)
    for i in (0, 1):
        f = J[f"foot{i}"]
        hgt = clamp(f[1] - 0.03, 0, 0.85)
        ground_ao(cv, cam, (f[0] + 0.05 + hgt * 0.22, 0, f[2] - hgt * 0.10),
                  0.20 + hgt * 0.30, 0.11 + hgt * 0.16,
                  alpha=(0.52 - hgt * 0.34) * alpha / 165)


def motion_ghosts(cv, cam, J, color, facing):
    """Translucent trailing limbs/torso on fast action (motion blur).
    Limb capsules only, composited as one layer per trail."""
    R = J["h"] / FH
    far = mix(color, (8, 10, 18), 0.45)
    for dx, a in ((-0.15, 16), (-0.075, 30)):
        layer = Canvas(cv.width, cv.height)

        def sh(p, dx=dx):
            return (p[0] + dx * facing, p[1], p[2])
        capsule(layer, cam, sh(J["hip"]), sh(J["knee0"]), 0.034 * R, far,
                255, rim=0.15, spec=0.0)
        capsule(layer, cam, sh(J["knee0"]), sh(J["foot0"]), 0.027 * R, far,
                255, rim=0.15, spec=0.0)
        capsule(layer, cam, sh(J["hip"]), sh(J["shoulder"]), 0.050 * R,
                color, 255, rim=0.15, spec=0.0)
        capsule(layer, cam, sh(J["hip"]), sh(J["knee1"]), 0.037 * R, color,
                255, rim=0.15, spec=0.0)
        capsule(layer, cam, sh(J["knee1"]), sh(J["foot1"]), 0.029 * R,
                color, 255, rim=0.15, spec=0.0)
        capsule(layer, cam, sh(J["sh1"]), sh(J["elbow1"]), 0.027 * R, color,
                255, rim=0.15, spec=0.0)
        capsule(layer, cam, sh(J["elbow1"]), sh(J["hand1"]), 0.045 * R,
                color, 255, rim=0.15, spec=0.0)
        bbox = layer.img.getbbox()
        if bbox:
            crop = layer.img.crop(bbox)
            crop.putalpha(crop.split()[3].point(lambda v: v * a // 255))
            cv.img.paste(crop, (bbox[0], bbox[1]), crop)
    cv.refresh()


# ------------------------------------------------------------------- sets
def set_kind(scene):
    """Generic set from literal semantics only.

    Metaphorical steps stay flat (never a staircase); a crowd/stadium
    appears only for a literal track/race; houses are a room for
    indoor actions, a street otherwise.
    """
    text = " ".join(str(getattr(scene, k, "") or "")
                    for k in ("narration", "title"))
    if scene_is_stairs(scene):
        return "stairs"
    if scene_outcome(scene) or getattr(scene, "place", "") == "track" \
            or literal_place(text) == "track":
        return "track"
    place = getattr(scene, "place", "village")
    action = getattr(scene, "action", "stand")
    if place == "room" or (place == "house" and action in (
            "sit", "sleep", "stand", "think", "talk", "point",
            "wave", "hold")):
        return "room"
    if place in ("city", "market", "school", "temple", "village",
                 "house", "bench", "street"):
        return "street"
    return "plain"


def _ground(cv, cam, cx, warm, track=False):
    for i in range(16):
        z0 = -4.2 + i * 0.58
        z1 = z0 + 0.60
        k = i / 15
        if track:
            base = mix((62, 72, 108), (34, 42, 70), k)
        else:
            base = mix((52, 62, 84), (22, 28, 44), k)
        if warm:
            base = mix(base, (86, 72, 58), warm * 0.05)
        cv.quad3(cam, [(cx - 42, 0, z0), (cx + 55, 0, z0),
                       (cx + 55, 0, z1), (cx - 42, 0, z1)], base + (255,))
    if track:
        for z in (-1.65, -1.1, 0.0, 1.1, 1.65):   # lane boundaries
            pa = cam.project((cx - 42, 0.01, z))
            pb = cam.project((cx + 55, 0.01, z))
            if pa and pb:
                cv.line([pa, pb], (232, 240, 252, 195),
                        min(4, max(2, 0.045 * cam.scale(pa[2]))))
        # cross lines every 10 race metres, world-anchored absolute
        step = 10 * WORLD_SCALE
        m0 = int((cx - 12) / step) * step
        for k in range(16):
            m = m0 + k * step
            pa = cam.project((m, 0.01, -1.1))
            pb = cam.project((m, 0.01, 1.1))
            if pa and pb:
                cv.line([pa, pb], (190, 206, 228, 95), 2)
        speck = _rng(41, 380 * 3)
        for i in range(380):
            x, z, r = speck[3 * i] * 90, speck[3 * i + 1] * 7 - 3.2, speck[3 * i + 2]
            xx = cx + ((x - cx) % 90) - 25
            p = cam.project((xx, 0.01, z))
            if p and 0 < p[0] < cv.width and 0 < p[1] < cv.height:
                ln = (0.3 + r * 0.8) * cam.scale(p[2]) * 0.4
                cv.line([(p[0], p[1]), (p[0] + ln, p[1])],
                        (190, 210, 240, int(26 + r * 44)), 2)
    else:
        x = cx - 14 + (-(cx % 1.4))
        while x < cx + 15:                      # pavement slab joints
            pa = cam.project((x, 0.012, -2.6))
            pb = cam.project((x, 0.012, 2.4))
            if pa and pb:
                cv.line([pa, pb], (150, 165, 190, 65), 2)
            x += 1.4
        for z in (-2.6, 2.4):
            pa = cam.project((cx - 16, 0.012, z))
            pb = cam.project((cx + 16, 0.012, z))
            if pa and pb:
                cv.line([pa, pb], (170, 185, 210, 105), 3)


_crowd_cache = {}


def _crowd_layer(cv, cam, cx, t, cheer, warm):
    """Tiered stands + volumetric crowd (bodies+arms+heads) on a DOF
    layer, cached wide and shifted by parallax between rebuilds
    (the blur is the expensive part; crowd depth moves slowly)."""
    dist = -cam.pos[2]
    key = (cv.width, cv.height, round(cheer * 4), round(warm * 4),
           round(dist * 2))
    entry = _crowd_cache.get(key)
    if entry is None or abs(cx - entry[0]) >= 6.0:
        if len(_crowd_cache) > 12:
            _crowd_cache.clear()
        entry = (cx, _build_crowd(cv, cam, cx, t, cheer, warm))
        _crowd_cache[key] = entry
    cx0, img = entry
    dx = int(-(cx - cx0) * cam.f / (dist + 11.0))
    cv.img.paste(img, (dx - 520, 0), img)
    cv.refresh()
    for i in range(9):                          # floodlights (live)
        fx = cx - 32 + i * 9
        p = cam.project((fx, 6.9, 15))
        if p and -100 < p[0] < cv.width + 100:
            paste_glow(cv, p[0], p[1], 0.085 * cv.width,
                       (205, 228, 255), 0.75)
            cv.ellipse([p[0] - 4, p[1] - 4, p[0] + 4, p[1] + 4],
                       (240, 248, 255, 255))
    for i in range(10):                         # ad boards (live)
        bx = cx - 36 + i * 9 - (cx % 9)
        pts = cv.quad3(cam, [(bx, 0, 5.4), (bx + 8.6, 0, 5.4),
                             (bx + 8.6, 0.95, 5.4), (bx, 0.95, 5.4)],
                       (14, 20, 36, 255) if int(round(bx / 9)) % 2
                       else (18, 26, 44, 255))
        if all(pts):
            cv.line([pts[3], pts[2]], (70, 110, 150, 160), 2)


def _build_crowd(cv, cam, cx, t, cheer, warm):
    OX = 520
    wide = Canvas(cv.width + 1040, cv.height)
    for row in range(5):                        # stand tiers
        z = 7.0 + row * 2.6
        y = 1.2 + row * 1.55
        shade = 26 + row * 5
        pts = [cam.project(q) for q in
               [(cx - 45, y, z), (cx + 55, y, z),
                (cx + 55, y + 1.55, z + 2.6), (cx - 45, y + 1.55, z + 2.6)]]
        if all(pts):
            wide.poly([(q[0] + OX, q[1]) for q in pts],
                      (shade, shade + 4, shade + 14, 255))
    layer = Canvas(cv.width + 1040, cv.height)
    near = Canvas(cv.width + 1040, cv.height)
    palette = [(52, 58, 78), (70, 62, 72), (44, 66, 80), (84, 70, 62),
               (58, 74, 66), (76, 58, 66)]
    vals = _rng(7, 14 * 215 * 4)
    idx = 0
    for row in range(14):
        z = 7.5 + row * 0.95
        y = 1.6 + row * 0.62
        for _ in range(215):
            x = vals[idx] * 130 - 40
            yy = y + vals[idx + 1] * 0.25
            zz = z + vals[idx + 2] * 0.4
            r = vals[idx + 3]
            idx += 4
            xx = cx + ((x - cx) % 130) - 35
            bob = 0.06 * math.sin(t * (2 + 6 * cheer) + x * 3) if cheer > 0 \
                else 0.02 * math.sin(t * 1.5 + x)
            p = cam.project((xx, yy + bob, zz))
            if not p or p[0] < -540 or p[0] > cv.width + 540 \
                    or p[1] < 0 or p[1] > cv.height * 0.62:
                continue
            px = p[0] + OX
            rad = max(1.0, 0.060 * cam.scale(p[2]))
            base = palette[int(r * 997) % len(palette)]
            lum = 0.48 + r * 0.42 + cheer * 0.22
            col = tuple(min(255, int(c * lum)) for c in base) + (238,)
            bw, bh = rad * 2.5, rad * 4.4
            d = near.d if zz < 9.6 else layer.d
            d.polygon([(px - bw / 2, p[1] + bh), (px + bw / 2, p[1] + bh),
                       (px + bw * 0.34, p[1] + rad * 0.7),
                       (px - bw * 0.34, p[1] + rad * 0.7)], fill=col)
            if cheer > 0.02 and r > 0.55:      # raised arms
                d.line([(px - bw * 0.32, p[1] + rad),
                        (px - bw * (0.32 + 0.43 * cheer),
                         p[1] + rad - rad * 3.2 * cheer)],
                       fill=col, width=max(1, int(rad * 0.55)))
                d.line([(px + bw * 0.32, p[1] + rad),
                        (px + bw * (0.32 + 0.43 * cheer),
                         p[1] + rad - rad * 3.2 * cheer)],
                       fill=col, width=max(1, int(rad * 0.55)))
            elif zz < 9.6:                      # resting arms
                d.line([(px - bw * 0.36, p[1] + rad * 0.9),
                        (px - bw * 0.44, p[1] + bh * 0.72)],
                       fill=col, width=max(1, int(rad * 0.5)))
                d.line([(px + bw * 0.36, p[1] + rad * 0.9),
                        (px + bw * 0.44, p[1] + bh * 0.72)],
                       fill=col, width=max(1, int(rad * 0.5)))
            skin = tuple(min(255, int(c * (0.72 + r * 0.38)))
                         for c in (150, 128, 112)) + (240,)
            d.ellipse([px - rad, p[1] - rad * 1.15,
                       px + rad, p[1] + rad * 1.05], fill=skin)
            if zz < 9.6:
                hair = (26, 22, 24, 245) if r < 0.75 else \
                    tuple(min(255, int(c * 0.55)) for c in col[:3]) + (245,)
                d.pieslice([px - rad, p[1] - rad * 1.2,
                            px + rad, p[1] + rad * 0.55],
                           180, 360, fill=hair)
            if r > 0.965:                       # phone light
                d.ellipse([px + rad * 1.6, p[1] - rad * 1.8,
                           px + rad * 2.1, p[1] - rad * 1.3],
                          fill=(225, 238, 255, 255))
    wide.paste_layer(layer, blur=2.2)           # far crowd: heavy DOF
    wide.paste_layer(near, blur=1.2)            # near rows: softer DOF
    return wide.img


def _distance_boards(cv, cam, cx):
    from tara.stick_cinematic import caption_font
    step = 50 * WORLD_SCALE
    m0 = int((cx - 10) / step) * step
    for k in range(4):
        m = m0 + k * step
        p = cam.project((m, 0, 2.65))
        if p and -80 < p[0] < cv.width + 80:
            sc = cam.scale(p[2])
            cv.d.rectangle([p[0] - 0.34 * sc, p[1] - 0.92 * sc,
                            p[0] + 0.34 * sc, p[1] - 0.34 * sc],
                           fill=(16, 22, 38, 255),
                           outline=(110, 128, 158, 255), width=2)
            font = caption_font(max(11, int(0.34 * sc)), "50")[0]
            cv.d.text((p[0], p[1] - 0.63 * sc), "50",
                      fill=(215, 226, 242, 255), anchor="mm", font=font)


# ------------------------------------------------------- race goal world
# TRUE world coordinates, one scale for everything: a race distance
# of m metres sits at world x = direction * m * WORLD_SCALE, the
# start is fixed at 0, the finish is fixed at finish_m, and the
# tracking camera moves through that world with lag/easing.  Screen
# motion is therefore world-minus-camera: the finish enters through
# the frame edge as the camera approaches, grows only by
# perspective, and racers cross relative to the fixed line.  No
# compressed mapping, no gantry glued to the racers, no post in a
# lane splitting a body (posts sit outside the lane boundaries),
# and the banner is a horizontal beam above head height whose
# FINISH text is fully readable at the crossing.
def world_x(metres, direction=1):
    """Fixed world x of a race distance (start 0, finish finish_m)."""
    return direction * float(metres) * WORLD_SCALE


def goal_rel_x(metres, cam_m, direction=1):
    """World x offset from the camera centre for a race distance.

    Linear in metres (true world scale): equal metre gaps are equal
    world gaps everywhere on the course, start to finish.
    """
    return direction * (float(metres) - float(cam_m)) * WORLD_SCALE


def _checker_strip(cv, cam, x, alpha=1.0, z0=-1.1, z1=1.1,
                   half_w=CHECKER_HALF_W):
    a = int(245 * alpha)
    if a <= 4:
        return
    cells = 8
    for i in range(cells):
        za = z0 + (z1 - z0) * i / cells
        zb = z0 + (z1 - z0) * (i + 1) / cells
        for j in range(2):
            xa = x - half_w + j * half_w
            cv.quad3(cam, [(xa, 0.015, za), (xa + half_w, 0.015, za),
                           (xa + half_w, 0.015, zb), (xa, 0.015, zb)],
                     (232, 237, 246, a) if (i + j) % 2 == 0
                     else (16, 20, 34, a))


def _world_text(cv, cam, pos, text, height_m, color, alpha=1.0):
    from tara.stick_cinematic import caption_font
    p = cam.project(pos)
    if not p or alpha <= 0.02:
        return None
    size = max(10, int(height_m * cam.scale(p[2])))
    font = caption_font(size, text)[0]
    cv.d.text((p[0], p[1]), text, fill=color + (int(255 * alpha),),
              anchor="mm", font=font, stroke_width=max(1, size // 14),
              stroke_fill=(6, 8, 16, int(235 * alpha)))
    return p


def _start_line(cv, cam, x, direction=1):
    """Ground checker at m=0 + small START board beside the track.

    No pole in any lane: the board stands on the far side (z=2.05),
    outside the far lane boundary, and reads as a start marker as
    the racers leave it behind.
    """
    _checker_strip(cv, cam, x, 1.0)
    bx = x
    for dx in (-0.34, 0.34):
        capsule(cv, cam, (bx + dx, 0, 2.05), (bx + dx, 0.78, 2.05),
                0.026, (110, 122, 148))
    cv.quad3(cam, [(bx - 0.46, 0.78, 2.05), (bx + 0.46, 0.78, 2.05),
                   (bx + 0.46, 1.24, 2.05), (bx - 0.46, 1.24, 2.05)],
             (14, 20, 38, 248))
    pa = cam.project((bx - 0.46, 1.24, 2.05))
    pb = cam.project((bx + 0.46, 1.24, 2.05))
    if pa and pb:
        cv.line([pa, pb], GOLD + (248,), 3)
    _world_text(cv, cam, (bx, 1.01, 2.02), "START", 0.24,
                (232, 240, 252), 1.0)


def _finish_gantry_far(cv, cam, x, direction=1):
    """Checker strip + far post + horizontal FINISH banner.

    Posts are outside the lanes (z=-2.9 / +2.2 vs lane boundaries
    +/-1.7); the banner beam is horizontal in screen space between
    the projected post tops, above head height, with FINISH centred
    and checkered trim -- fully readable at the crossing, never
    truncated behind a figure label (labels are suppressed over
    the returned banner rect).  Returns banner geometry in px.
    """
    _checker_strip(cv, cam, x, 1.0)
    capsule(cv, cam, (x, 0, GOAL_Z_FAR), (x, 2.42, GOAL_Z_FAR), 0.032,
            (96, 108, 134))
    sphere(cv, cam, (x, 2.47, GOAL_Z_FAR), 0.055, GOLD)
    near_top = cam.project((x, 2.42, GOAL_Z_NEAR))
    far_top = cam.project((x, 2.42, GOAL_Z_FAR))
    mid = cam.project((x, 2.42, 0.1))
    if not (near_top and far_top and mid):
        return None
    # diagonal beam between the post tops (world-anchored), with a
    # horizontal FINISH plaque at its midpoint: below the HUD zone,
    # above head height, text never diagonal or truncated.  The
    # plaque itself is drawn by the caller after the near post.
    cv.line([far_top, mid], (20, 26, 44, 248), 7)
    cv.line([far_top, mid], GOLD + (220,), 2)
    sc = cam.scale(mid[2])
    w_px, h_px = max(0.26 * cv.width, 1.05 * sc), 0.36 * sc
    x0, x1 = mid[0] - w_px / 2, mid[0] + w_px / 2
    y_top = mid[1] - h_px / 2 + 0.14 * sc  # below HUD zone
    # never draw a truncated plaque: fade in only after the whole
    # rect is inside the frame, as it moves away from the edge;
    # while the gantry enters, posts/ribbon/checker carry it.
    overflow = max(0.0, 10 - x0) + max(0.0, x1 - (cv.width - 10))
    alpha = 0.0 if overflow > 0 else clamp(
        min(x0 - 10, cv.width - 10 - x1) / (0.10 * cv.width))
    return {"rect_px": (x0, y_top, x1, y_top + h_px), "alpha": alpha,
            "scale": sc,
            "near_post_x_px": near_top[0], "far_post_x_px": far_top[0]}


def _draw_banner_plaque(cv, geo):
    """FINISH plaque (drawn after posts/figures, below labels)."""
    if not geo or geo["alpha"] <= 0.02:
        return
    x0, y_top, x1, y_bot = geo["rect_px"]
    h_px = y_bot - y_top
    a = int(248 * geo["alpha"])
    cv.poly([(x0, y_top), (x1, y_top), (x1, y_bot), (x0, y_bot)],
            (13, 18, 34, a))
    cells = 12
    trim = h_px * 0.20
    for i in range(cells):
        xa = x0 + (x1 - x0) * i / cells
        xb = x0 + (x1 - x0) * (i + 1) / cells
        cv.poly([(xa, y_bot - trim), (xb, y_bot - trim),
                 (xb, y_bot), (xa, y_bot)],
                (232, 237, 246, a) if i % 2 == 0 else (16, 20, 34, a))
    cv.line([(x0, y_top), (x1, y_top)], GOLD + (a,), 3)
    from tara.stick_cinematic import caption_font
    size = max(11, int(0.23 * geo["scale"]))
    cv.d.text(((x0 + x1) / 2, y_top + h_px * 0.40), "FINISH",
              fill=GOLD_TXT + (a,), anchor="mm",
              font=caption_font(size, "FINISH")[0],
              stroke_width=max(1, size // 14),
              stroke_fill=(6, 8, 16, a))


def _finish_near_post(cv, cam, x):
    """Near gantry post, outside the near lane (painter-sorted)."""
    capsule(cv, cam, (x, 0, GOAL_Z_NEAR), (x, 2.42, GOAL_Z_NEAR), 0.016,
            (48, 56, 74))
    sphere(cv, cam, (x, 2.46, GOAL_Z_NEAR), 0.045, GOLD)


def _ribbon_segment(cv, cam, x, broken, t, far_half):
    """One half of the finish ribbon at torso height, post-anchored.

    Intact it spans to the lane centre; once the winner crosses
    (``broken`` 0->1) the free end drops, pulls back toward its
    post and flutters -- the crossing is seen, not cut.
    """
    z_post = GOAL_Z_FAR if far_half else -1.65
    z_mid = 0.1
    pull = 0.78 * broken
    flutter = 0.04 * broken * math.sin(t * 11.0 + (2.0 if far_half else 0.0))
    z_end = z_mid + (z_post - z_mid) * pull
    # After the break BOTH ends droop below chest height (post end
    # included) so the ribbon never crosses the winner's torso in
    # projection while it flutters back to its post.
    y_post = 1.28 - 0.58 * broken
    y_end = 1.28 - 0.82 * broken + flutter
    sag = 0.04 * (1 - broken)
    pts = [cam.project(q) for q in
           [(x, y_post, z_post),
            (x, (y_post + y_end) / 2 - sag, (z_post + z_end) / 2),
            (x, y_end, z_end),
            (x, y_end - 0.09, z_end),
            (x, (y_post + y_end) / 2 - sag - 0.09, (z_post + z_end) / 2),
            (x, y_post - 0.09, z_post)]]
    if all(pts):
        cv.poly(pts, GOLD + (245,))


def _to_go_boards(cv, cam, finish_m, direction):
    """Countdown boards (50/40/30/20/10/5 m to go) beside the track
    at their fixed world positions: they pass by in order as the
    tracking camera moves through the world."""
    boards = []
    cands = [(finish_m - tg, tg) for tg in (50, 40, 30, 20, 10, 5)
             if finish_m - tg > 0]
    # nearest board ahead of the camera focus and nearest behind:
    # world-anchored countdown without a clutter of boards
    focus_world = cam.pos[0] + 0.35 * direction
    ahead = [c for c in cands
             if (world_x(c[0], direction) - focus_world) * direction >= 0]
    behind = [c for c in cands
              if (world_x(c[0], direction) - focus_world) * direction < 0]
    chosen = set()
    if ahead:
        chosen.add(min(ahead)[1])
    if behind:
        chosen.add(max(behind)[1])
    for m, to_go in cands:
        x = world_x(m, direction)
        p = cam.project((x, 0.82, 3.2))
        drawn = bool(to_go in chosen and p
                     and -70 < p[0] < cv.width + 70)
        boards.append({"to_go_m": to_go, "world_x": x,
                       "x_px": round(p[0], 1) if p else None,
                       "drawn": drawn})
        if not drawn:
            continue
        capsule(cv, cam, (x, 0, 3.2), (x, 0.55, 3.2), 0.024,
                (96, 108, 134))
        cv.quad3(cam, [(x - 0.32, 0.55, 3.2), (x + 0.32, 0.55, 3.2),
                       (x + 0.32, 1.10, 3.2), (x - 0.32, 1.10, 3.2)],
                 (14, 20, 38, 245))
        pa = cam.project((x - 0.32, 1.10, 3.2))
        pb = cam.project((x + 0.32, 1.10, 3.2))
        if pa and pb:
            cv.line([pa, pb], GOLD + (245,), 3)
        _world_text(cv, cam, (x, 0.92, 3.17), str(to_go), 0.25,
                    (232, 240, 252), 1.0)
        _world_text(cv, cam, (x, 0.68, 3.17), "TO GO", 0.09,
                    GOLD_TXT, 1.0)
    return boards


def _crossing_confetti(cv, cam, x, age, direction):
    """Subtle deterministic confetti above the finish (age 0..1):
    small pieces falling around the gantry, never a clutter burst
    over the winner's torso."""
    if age < 0 or age > 1:
        return
    p = cam.project((x, 2.1, 0.1))
    if p:
        paste_glow(cv, p[0], p[1], 0.8 * cam.scale(p[2]), (255, 205, 110),
                   0.26 * (1 - age))
    vals = _rng(97, 26 * 4)
    colors = (GOLD, TEAL, RIVAL, (240, 244, 252))
    for i in range(26):
        r1, r2, r3, r4 = vals[4 * i:4 * i + 4]
        px = x + direction * (r1 - 0.35) * 1.3 * age
        # Capped below the banner plaque (drawn behind it too):
        # confetti never covers the FINISH text.
        py = min(1.92, 1.45 + r2 * 0.45
                 + age * (0.25 + r3 * 0.25) - age * age * 1.5)
        pz = -1.2 + r4 * 2.6
        if py < 0.35:
            continue
        q = cam.project((px, py, pz))
        if not q or not (0 < q[0] < cv.width and 0 < q[1] < cv.height):
            continue
        s = max(2.0, 0.040 * cam.scale(q[2]))
        spin = age * 9.0 + i
        dx, dy = math.cos(spin) * s, math.sin(spin) * s * 0.45
        cv.poly([(q[0] - dx, q[1] - dy), (q[0] + dx, q[1] - dy * 0.4),
                 (q[0] + dx * 0.6, q[1] + s * 0.7),
                 (q[0] - dx * 0.6, q[1] + s * 0.7)],
                colors[i % len(colors)] + (int(225 * (1 - age * 0.75)),))


def _stairs_finish_marker(cv, cam, cx, t):
    """Top-step goal for a literal-stairs competition only: checkered
    flag + FINISH label at the top step (no track gantry, no bar)."""
    top_x = cx - 1.36 + STAIR_STEPS * STAIR_W      # top step right edge
    top_y = (STAIR_STEPS - 1) * STAIR_H
    capsule(cv, cam, (top_x - 0.06, top_y, 0.72),
            (top_x - 0.06, top_y + 1.25, 0.72), 0.028, (150, 162, 184))
    wave = 0.05 * math.sin(t * 6.0)
    for i in range(4):
        for j in range(2):
            xa = top_x - 0.06 - (i + 1) * 0.11
            xb = top_x - 0.06 - i * 0.11
            ya = top_y + 1.25 - j * 0.13 + wave * i / 4
            cv.quad3(cam, [(xa, ya - 0.13, 0.72), (xb, ya - 0.13, 0.72),
                           (xb, ya, 0.72), (xa, ya, 0.72)],
                     (232, 237, 246, 248) if (i + j) % 2 == 0
                     else (16, 20, 34, 248))
    pa = cam.project((cx + 0.95, top_y + 0.012, -0.8))
    pb = cam.project((cx + 1.36, top_y + 0.012, -0.8))
    if pa and pb:
        cv.line([pa, pb], GOLD + (245,), 4)
    _world_text(cv, cam, (cx + 0.92, top_y + 1.52, 0.35), "FINISH", 0.24,
                GOLD_TXT, 1.0)


_building_cache = {}


def _buildings(cv, cam, cx, place, warm):
    """DOF background: city blocks / village houses / temple tower /
    market awnings / school block, windows lit, parallax by depth.
    Cached wide + shifted between rebuilds like the crowd layer."""
    dist = -cam.pos[2]
    key = (cv.width, cv.height, place, round(warm * 4), round(dist * 2))
    entry = _building_cache.get(key)
    if entry is not None and abs(cx - entry[0]) < 6.0:
        dx = int(-(cx - entry[0]) * cam.f / (dist + 11.0))
        cv.img.paste(entry[1], (dx - 520, 0), entry[1])
        cv.refresh()
        return
    if len(_building_cache) > 12:
        _building_cache.clear()
    layer = Canvas(cv.width + 1040, cv.height)
    OX = 520
    vals = _rng(19, 220 * 3)
    if place in ("village", "house"):
        specs = [(-11, 5.5, 3.6, 10), (-5.5, 5, 4.2, 11.5), (0, 5.5, 3.4, 9.5),
                 (5.5, 5, 4.4, 12), (11, 5.5, 3.8, 10.5)]
    elif place == "temple":
        specs = [(-10, 5, 4.5, 11), (-4.5, 4.5, 7.5, 12), (1, 5, 5, 10.5),
                 (6.5, 4.5, 8.5, 12.5), (11.5, 5, 4.5, 11)]
    else:
        specs = [(-13, 7, 9, 11), (-6.5, 6, 12, 13), (0, 7, 8, 10.5),
                 (6.5, 6, 13, 14), (12.5, 7, 10, 12)]
    for i, (bx, bw, bh, z) in enumerate(specs):
        # world-anchored wrap: buildings travel past at parallax depth
        wx = cx + ((bx - cx) % 30) - 15
        pts = [cam.project((wx, 0, z)), cam.project((wx + bw, 0, z)),
               cam.project((wx + bw, bh, z)), cam.project((wx, bh, z))]
        if not all(pts):
            continue
        shade = 34 + i * 5
        body = mix((shade, shade + 5, shade + 16), (58, 44, 40), warm * 0.5)
        layer.poly([(q[0] + OX, q[1]) for q in pts], body + (255,))
        if place in ("village", "house"):       # pitched roof
            roof = [cam.project((wx - 0.3, bh, z)),
                    cam.project((wx + bw / 2, bh + 1.3, z)),
                    cam.project((wx + bw + 0.3, bh, z))]
            if all(roof):
                layer.poly([(q[0] + OX, q[1]) for q in roof], mix((30, 24, 30), (70, 46, 38), warm * 0.5)
                           + (255,))
        if place == "temple":                   # stepped tower cap
            for s_i in range(3):
                inset = 0.5 + s_i * 0.55
                cap = [cam.project((wx + inset, bh + s_i * 0.8, z)),
                       cam.project((wx + bw - inset, bh + s_i * 0.8, z)),
                       cam.project((wx + bw - inset - 0.4,
                                    bh + (s_i + 1) * 0.8, z)),
                       cam.project((wx + inset + 0.4, bh + (s_i + 1) * 0.8, z))]
                if all(cap):
                    layer.poly([(q[0] + OX, q[1]) for q in cap],
                               mix(body, GOLD, 0.18) + (255,))
        if place == "market":                   # awning stripe
            awn = [cam.project((wx, 2.6, z - 0.4)),
                   cam.project((wx + bw, 2.6, z - 0.4)),
                   cam.project((wx + bw, 2.05, z - 1.4)),
                   cam.project((wx, 2.05, z - 1.4))]
            if all(awn):
                layer.poly([(q[0] + OX, q[1]) for q in awn], ((150, 60, 54) if i % 2 else (46, 110, 104))
                           + (255,))
        for j in range(44):
            u, v, r = vals[(i * 44 + j) * 3:(i * 44 + j) * 3 + 3]
            if r <= 0.30:
                continue
            p = cam.project((wx + 0.5 + u * (bw - 1),
                             0.9 + v * (bh - 1.8), z - 0.05))
            if p:
                s = max(2.0, 0.16 * cam.scale(p[2]))
                layer.d.rectangle([p[0] + OX - s / 2, p[1] - s * 0.7,
                                   p[0] + OX + s / 2, p[1] + s * 0.7],
                                  fill=(246, 205, 130, int(80 + r * 110)))
    wide = Canvas(cv.width + 1040, cv.height)
    wide.paste_layer(layer, blur=1.6)
    _building_cache[key] = (cx, wide.img)
    cv.img.paste(wide.img, (-520, 0), wide.img)
    cv.refresh()


def _lamp(cv, cam, x, z=1.6, on=1.0):
    capsule(cv, cam, (x, 0, z), (x, 3.1, z), 0.045, (38, 44, 58))
    capsule(cv, cam, (x, 3.1, z), (x + 0.55, 3.28, z), 0.035, (38, 44, 58))
    sphere(cv, cam, (x + 0.62, 3.22, z), 0.13, (255, 226, 170))
    p = cam.project((x + 0.62, 3.22, z))
    if p and on > 0:
        paste_glow(cv, p[0], p[1], 0.9 * cam.scale(p[2]),
                   (255, 205, 130), 0.5 * on)
        g = cam.project((x + 0.62, 0.02, z - 0.4))
        if g:
            paste_glow(cv, g[0], g[1], 1.1 * cam.scale(g[2]),
                       (255, 205, 130), 0.15 * on)


def _tree(cv, cam, x, z=1.9, leaves=0.7, seed=5):
    capsule(cv, cam, (x, 0, z), (x + 0.12, 1.7, z), 0.14, (42, 36, 34))
    for a, b in (((x + 0.12, 1.7, z), (x - 0.95, 2.75, z)),
                 ((x + 0.12, 1.7, z), (x + 1.0, 2.9, z)),
                 ((x + 0.1, 1.35, z), (x - 0.8, 2.1, z)),
                 ((x + 0.12, 1.85, z), (x + 0.25, 3.25, z))):
        capsule(cv, cam, a, b, 0.045, (48, 40, 38))
    if leaves > 0:
        vals = _rng(seed, 90 * 3)
        for i in range(int(90 * leaves)):
            lx = x + (vals[3 * i] - 0.5) * 2.3
            ly = 2.15 + vals[3 * i + 1] * 1.25
            sphere(cv, cam, (lx, ly, z + (vals[3 * i + 2] - 0.5) * 0.5),
                   0.075, (96, 138, 82) if i % 3 else (150, 168, 92))


def _bench_back(cv, cam, cx, z, seat_y=BENCH_SEAT_Y):
    """Bench parts BEHIND sitters: backrest, rear legs, seat rear
    slats.  Painter order with the figure split: backrest ->
    torso/hips -> seat/front -> thighs/shins/feet, so the seat
    supports the hip (seat top = hip_y - thigh_r) and no slat or
    rail ever slices across a leg."""
    wood, wood2, iron = (96, 66, 48), (78, 52, 38), (30, 34, 44)
    for i, y in enumerate((0.78, 0.98, 1.16)):
        capsule(cv, cam, (cx - 0.88, y, z + 0.34), (cx + 0.88, y, z + 0.34),
                0.055, wood if i % 2 == 0 else wood2, fabric=0.4)
    for sx in (-0.76, 0.76):
        capsule(cv, cam, (cx + sx, seat_y, z + 0.34),
                (cx + sx, 1.22, z + 0.34), 0.035, iron)
        capsule(cv, cam, (cx + sx, 0.02, z + 0.30),
                (cx + sx, seat_y, z + 0.30), 0.035, iron)
    for dz in (-0.02, 0.20):                   # seat under thighs
        capsule(cv, cam, (cx - 0.88, seat_y, z + dz),
                (cx + 0.88, seat_y, z + dz), 0.052,
                wood if dz == -0.02 else wood2, fabric=0.4)


def _bench_front(cv, cam, cx, z, seat_y=BENCH_SEAT_Y):
    """Seat front slat + armrests + front legs.  Painted AFTER the
    torso/hips but BEFORE thighs/shins/feet: thighs rest in front
    of the seat front edge, shins hang vertical in front of the
    bench legs, feet on the floor -- the front rail sits below the
    thighs and never overlaps the shins."""
    wood, iron = (96, 66, 48), (30, 34, 44)
    capsule(cv, cam, (cx - 0.88, seat_y, z - 0.24),
            (cx + 0.88, seat_y, z - 0.24), 0.052, wood, fabric=0.4)
    for sx in (-0.76, 0.76):
        capsule(cv, cam, (cx + sx, 0.02, z - 0.28),
                (cx + sx, seat_y, z - 0.28), 0.035, iron)
        capsule(cv, cam, (cx + sx, 0.66, z - 0.30),
                (cx + sx, 0.66, z + 0.34), 0.032, iron)
        capsule(cv, cam, (cx + sx, seat_y, z - 0.30),
                (cx + sx, 0.66, z - 0.30), 0.030, iron)


def _room(cv, cam, cx, warm):
    """Interior: back wall, lit window, door, picture, rug, floor."""
    wall = mix((46, 44, 58), (72, 56, 50), warm)
    cv.quad3(cam, [(cx - 7, 0, 3.4), (cx + 7, 0, 3.4),
                   (cx + 7, 4.6, 3.4), (cx - 7, 4.6, 3.4)], wall + (255,))
    cv.quad3(cam, [(cx - 2.0, 1.5, 3.35), (cx - 0.45, 1.5, 3.35),
                   (cx - 0.45, 3.3, 3.35), (cx - 2.0, 3.3, 3.35)],
             (168, 196, 226, 255))
    p = cam.project((cx - 1.22, 2.4, 3.3))
    if p:
        paste_glow(cv, p[0], p[1], 1.5 * cam.scale(p[2]),
                   (190, 215, 250), 0.30)
    for x in (cx - 2.0, cx - 1.22, cx - 0.45):
        capsule(cv, cam, (x, 1.5, 3.3), (x, 3.3, 3.3), 0.035, (30, 30, 38))
    capsule(cv, cam, (cx - 2.0, 2.4, 3.3), (cx - 0.45, 2.4, 3.3),
            0.035, (30, 30, 38))
    cv.quad3(cam, [(cx + 1.25, 0, 3.35), (cx + 2.25, 0, 3.35),
                   (cx + 2.25, 2.6, 3.35), (cx + 1.25, 2.6, 3.35)],
             (70, 52, 42, 255))
    sphere(cv, cam, (cx + 2.05, 1.25, 3.25), 0.05, (220, 190, 120))
    cv.quad3(cam, [(cx + 0.2, 2.2, 3.35), (cx + 1.1, 2.2, 3.35),
                   (cx + 1.1, 3.0, 3.35), (cx + 0.2, 3.0, 3.35)],
             mix((60, 80, 110), GOLD, 0.25) + (255,))
    for i in range(10):                         # floor boards
        z0 = -3.4 + i * 0.72
        base = mix((66, 50, 42), (40, 32, 34), i / 9)
        cv.quad3(cam, [(cx - 8, 0, z0), (cx + 8, 0, z0),
                       (cx + 8, 0, z0 + 0.74), (cx - 8, 0, z0 + 0.74)],
                 base + (255,))
    cv.quad3(cam, [(cx - 2.2, 0.015, -1.2), (cx + 2.2, 0.015, -1.2),
                   (cx + 2.2, 0.015, 2.2), (cx - 2.2, 0.015, 2.2)],
             (92, 58, 62, 255))
    capsule(cv, cam, (cx - 7, 0.09, 3.38), (cx + 7, 0.09, 3.38),
            0.045, (28, 28, 38))


STAIR_STEPS, STAIR_W, STAIR_H = 8, 0.34, 0.18
STAIR_LEFT = -1.36                     # first step left edge (rel cx)


def stair_base_y(x_rel):
    """Top surface height of the step under a relative x.

    Rise 0.18 m against a 1.82 m figure: proportionate steps the
    figure climbs one at a time, never a giant staircase prop.
    """
    step = clamp(int((x_rel - STAIR_LEFT) // STAIR_W), 0, STAIR_STEPS - 1)
    return step * STAIR_H


def _stairs(cv, cam, cx):
    for i in range(STAIR_STEPS):
        y = i * STAIR_H
        x = cx + STAIR_LEFT + i * STAIR_W
        cv.quad3(cam, [(x, y, -0.8), (x + STAIR_W, y, -0.8),
                       (x + STAIR_W, y, 0.9), (x, y, 0.9)], (84, 90, 108, 255))
        cv.quad3(cam, [(x, y - STAIR_H, -0.8), (x, y, -0.8),
                       (x, y, 0.9), (x, y - STAIR_H, 0.9)], (56, 62, 80, 255))
        pa = cam.project((x, y + 0.005, -0.8))
        pb = cam.project((x + STAIR_W, y + 0.005, -0.8))
        if pa and pb:
            cv.line([pa, pb], GOLD + (200,), 3)
    # handrail on the FAR side (z=+0.95, behind the climber) so it
    # never cuts across the figure's body
    capsule(cv, cam, (cx + STAIR_LEFT - 0.18, 0.72, 1.35),
            (cx + STAIR_LEFT + STAIR_STEPS * STAIR_W,
             0.72 + (STAIR_STEPS - 1) * STAIR_H, 1.35), 0.024,
            (110, 118, 136))
    for i in range(0, STAIR_STEPS, 2):
        x = cx + STAIR_LEFT + i * STAIR_W + STAIR_W / 2
        capsule(cv, cam, (x, i * STAIR_H, 1.35),
                (x, 0.72 + i * STAIR_H, 1.35), 0.018, (100, 108, 126))


def _particles(cv, cam, cx, t, kind):
    vals = _rng(3, 42 * 3)
    for i in range(42):
        bx, by, r = vals[3 * i], vals[3 * i + 1], vals[3 * i + 2]
        if kind == "rain":
            x = cx - 5 + ((bx - t * 0.10) % 1.0) * 10
            y = 4.4 - ((by * 4.4 + t * 2.6) % 4.4)
            pa = cam.project((x, y, -1 + r * 3))
            pb = cam.project((x - 0.05, y - 0.32, -1 + r * 3))
            if pa and pb:
                cv.line([pa, pb], (200, 215, 240, 95), 2)
        else:
            x = cx - 5 + ((bx - t * 0.045) % 1.0) * 10
            y = 0.3 + by * 3.4 + math.sin(t * 0.7 + i) * 0.05
            p = cam.project((x, y, -1 + r * 3))
            if p and 0 < p[0] < cv.width and 0 < p[1] < cv.height:
                rad = max(1.0, (0.008 + r * 0.014) * cam.scale(p[2]))
                cv.ellipse([p[0] - rad, p[1] - rad, p[0] + rad, p[1] + rad],
                           (200, 215, 240, int(30 + 45 * r)))


# ------------------------------------------------------------------- prop
def draw_prop3d(cv, cam, prop, hand, facing, alpha=255, time=0.0):
    """Token prop held at the near hand, at the hand's depth so it
    overlaps/occludes correctly against figures and set."""
    x, y, z = hand
    if prop == "umbrella":
        capsule(cv, cam, (x, y - 0.30, z), (x, y + 0.62, z), 0.018,
                (200, 205, 220), alpha)
        for k in range(7):
            a0 = math.pi * k / 7
            a1 = math.pi * (k + 1) / 7
            pts = [cam.project(q) for q in
                   [(x, y + 0.78, z),
                    (x + math.cos(a0) * 0.62, y + 0.62 + math.sin(a0) * 0.16, z),
                    (x + math.cos(a1) * 0.62, y + 0.62 + math.sin(a1) * 0.16, z)]]
            if all(pts):
                cv.poly(pts, (198, 52, 48, alpha) if k % 2
                        else (168, 40, 40, alpha))
    elif prop in ("lamp", "lantern"):
        p = cam.project(hand)
        if p:
            paste_glow(cv, p[0], p[1], 0.55 * cam.scale(p[2]),
                       (244, 183, 64), 0.4 * alpha / 255)
        capsule(cv, cam, (x, y - 0.13, z), (x, y + 0.13, z), 0.085,
                GOLD, alpha, spec=0.3)
        capsule(cv, cam, (x, y + 0.13, z), (x, y + 0.22, z), 0.02,
                (90, 70, 40), alpha)
    elif prop == "ball":
        sphere(cv, cam, hand, 0.16, (198, 52, 48), alpha, spec=0.3)
    elif prop == "book":
        cv.quad3(cam, [(x - 0.14, y - 0.18, z), (x + 0.14, y - 0.18, z),
                       (x + 0.14, y + 0.04, z), (x - 0.14, y + 0.04, z)],
                 (45, 196, 182, alpha))
        cv.quad3(cam, [(x - 0.12, y - 0.16, z - 0.01),
                       (x + 0.12, y - 0.16, z - 0.01),
                       (x + 0.12, y + 0.02, z - 0.01),
                       (x - 0.12, y + 0.02, z - 0.01)],
                 (238, 240, 244, alpha))
    elif prop in ("basket", "bag", "box", "pot", "watering_can"):
        cv.quad3(cam, [(x - 0.19, y - 0.02, z), (x + 0.19, y - 0.02, z),
                       (x + 0.14, y - 0.30, z), (x - 0.14, y - 0.30, z)],
                 (176, 116, 62, alpha))
        capsule(cv, cam, (x - 0.16, y - 0.02, z), (x, y + 0.14, z),
                0.02, (140, 92, 48), alpha)
        capsule(cv, cam, (x, y + 0.14, z), (x + 0.16, y - 0.02, z),
                0.02, (140, 92, 48), alpha)
        if prop == "watering_can":
            capsule(cv, cam, (x + 0.16 * facing, y - 0.10, z),
                    (x + 0.42 * facing, y + 0.04, z), 0.035,
                    (120, 150, 170), alpha)
    elif prop == "kite":
        kx = x + facing * 0.7
        ky = y + 1.15 + math.sin(time * 2) * 0.06
        pa, pb = cam.project(hand), cam.project((kx, ky, z + 0.4))
        if pa and pb:
            cv.line([pa, pb], (220, 226, 240, 190), 2)
        cv.quad3(cam, [(kx, ky + 0.30, z + 0.4), (kx + 0.22, ky, z + 0.4),
                       (kx, ky - 0.38, z + 0.4), (kx - 0.22, ky, z + 0.4)],
                 GOLD + (alpha,))
    elif prop == "stick":
        capsule(cv, cam, (x, y + 0.10, z),
                (x + facing * 0.12, y - 0.85, z), 0.028,
                (176, 140, 90), alpha)
    elif prop == "cup":
        capsule(cv, cam, (x, y - 0.05, z), (x, y + 0.07, z), 0.055,
                (236, 238, 242), alpha)
        for k in range(3):
            sphere(cv, cam, (x + math.sin(k * 1.8 + time * 2) * 0.02,
                             y + 0.14 + k * 0.07, z), 0.022,
                   (220, 230, 242), alpha=int(alpha * (0.35 - k * 0.09)))


# -------------------------------------------------------------- continuity
def entrance_factor(t, scene_index=0):
    """Whole-figure presence factor: always fully opaque.

    A fade/slide entrance read as semi-transparent ghosts at the
    start line / bench approach (Mac 5f60376 t=0.2s), and a part
    could still appear before the body.  Characters are present,
    whole and opaque, from the first frame; story entrance is the
    locomotion itself (walk-in / race start), not an alpha ramp.
    ``t``/``scene_index`` kept for call-site compatibility.
    """
    return 1.0


# ----------------------------------------------------------------- render
def render_cinematic3d_scene(cast, scene, t, width=576, height=1024,
                             progress=0.0, zoom=1.0, warm=0.0,
                             tableau=False, poster=False):
    """One 3D cinematic frame (no HUD/captions; caller overlays those).

    Returns (image, label_marks, info).  label_marks are
    (design_x, design_head_top_y, name, colour) in 1080x1920 design
    coords; info carries set kind / crowd / camera / figure screen
    positions for verification.  Raises on render error -- no silent
    fallback to a lesser renderer.
    """
    from tara.stick_growth import INK, INK2, scene_story_progress
    index = int(getattr(scene, "scene_index", 0) or 0)
    count = int(getattr(scene, "scene_count", 1) or 1)
    energy = scene_energy(scene, index, count)
    action = getattr(scene, "action", "stand") or "stand"
    # Grouped brief beats render in order within the scene: the
    # sub-action at this progress is the pose/set driver, so a
    # sit->stand->walk sequence grouped into fewer scenes still
    # shows every beat instead of only the first.
    sequence = [b for b in (getattr(scene, "action_sequence", None)
                            or []) if isinstance(b, dict)]
    seq_prev_action = getattr(scene, "prev_action", "") or ""
    beat_progress = clamp(progress)
    if len(sequence) > 1:
        seg_idx = min(len(sequence) - 1,
                      int(clamp(progress) * len(sequence)))
        action = sequence[seg_idx].get("action") or action
        beat_progress = clamp(progress * len(sequence) - seg_idx)
        if seg_idx > 0:
            seq_prev_action = sequence[seg_idx - 1].get("action", "")
    direction = -1 if getattr(scene, "direction", 1) < 0 else 1
    idxs = list(getattr(scene, "figures", None) or [0])
    outcome = effective_outcome(scene)
    s_progress = scene_story_progress(scene, index, count, progress)
    goal = race_goal(outcome)
    if poster and goal:
        # Poster sells the payoff: winner just past the finish line,
        # loser still approaching, whichever scene it came from.
        s_progress = goal["crossing_progress"] + 0.03
    kind = set_kind(scene)
    # Warm resolution grade is lighting only, capped subtle: at full
    # strength the ground/buildings visibly changed material colour
    # (blue pavement -> brown) during the final scene.
    warm = clamp(float(warm or 0.0)) * 0.35
    duration = max(0.5, float(getattr(scene, "duration", 0) or 4.0) + 0.9)

    # ---- true world placement: one scale for racers, start, finish,
    # boards and camera.  cam_world is the tracking-camera centre in
    # world metres; rel_x is each figure's world offset from it.
    layout_x, fig_h, _gy, _lanes = race_layout(
        len(idxs), energy, action, direction, outcome, s_progress)
    race = outcome in RACE_OUTCOMES and kind != "stairs"
    state = None
    focus_m = None
    if race:
        state = race_state(s_progress, outcome)
        cam_world = world_x(state["cam_m"], direction)
        speeds = race_speeds(s_progress, outcome)
        # Tracking camera with lag + anticipation: it lags the leader
        # early (racers run into frame) and eases its focus toward
        # the finish as the leader closes, so the whole gantry is
        # framed at the crossing without the goal ever being glued
        # to the racers -- screen motion stays world-minus-camera.
        leader_to_go = goal["finish_m"] - max(state["hero_m"],
                                              state["rival_m"])
        anticip = 1.0 - seg(leader_to_go, 4.0, 16.0)
        focus_m = state["cam_m"] - 1.2 * (1.0 - anticip) \
            + 1.1 * anticip
        if poster:
            # poster framing: winner clear of the near gantry post
            focus_m = max(state["hero_m"], state["rival_m"]) - 0.5
    elif action == "run":
        cam_world = t * (2.6 + 2.2 * energy) * direction
        speeds = (7.5, 6.0)
    elif action in ("walk", "carry", "hold"):
        cam_world = t * 1.35 * direction
        speeds = (1.6, 1.4)
    else:
        cam_world = t * 0.12 * direction    # gentle living drift
        speeds = (0.0, 0.0)
    if kind in ("room", "stairs") or (poster and not race):
        cam_world = 0.0
    rel_x = [(x - 540.0) / 300.0 for x in layout_x]
    if race:
        dists = [state["hero_m"], state["rival_m"]]
        for n in range(min(len(idxs), 2)):
            rel_x[n] = goal_rel_x(dists[n], state["cam_m"], direction)
        for n in range(2, len(idxs)):
            rel_x[n] = rel_x[1] - direction * 0.5 * (n - 1)
    lanes_z = []
    for n in range(len(idxs)):
        if race and len(idxs) == 1:
            lanes_z.append(0.0)
        elif race:
            lanes_z.append(LANE_Z[0] if n == 0 else LANE_Z[1] if n == 1
                           else 0.0)
        elif len(idxs) == 1:
            lanes_z.append(0.0)
        else:
            lanes_z.append(-0.35 + 0.45 * n)
    if kind == "stairs":
        # Climb across the proportionate steps; a stairs competition
        # ends at the top-step goal, a plain climb travels gentler.
        travel = 2.05 if outcome in RACE_OUTCOMES else 1.70
        hero_rel = -0.95 + clamp(progress) * travel
        rel_x = [hero_rel - 0.52 * n for n in range(len(idxs))]
    if race and len(idxs) == 2:
        # Overtake separation: when the metre gap closes, lanes
        # spread in depth and the leader staggers slightly ahead
        # in x (true to the counters) so bodies/labels never tangle
        # into one figure at the pass.
        gap_m = state["hero_m"] - state["rival_m"]
        close = math.exp(-((gap_m / 2.6) ** 2))
        # Lanes converge slightly at the pass: spreading them made
        # the diagonal camera project the far rival rightwards and
        # near hero leftwards, cancelling the x gap and stacking
        # the bodies (rival reading as riding the hero).
        lanes_z = [LANE_Z[0] * (1.0 - 0.25 * close),
                   LANE_Z[1] * (1.0 - 0.25 * close)]
        # Minimum silhouette separation through the pass: stagger
        # scales with the signed gap (leader ahead in x, smooth
        # through level) and is wide enough that heads/torsos never
        # clip into one figure at the overtake (Mac 5f60376 t=7s).
        # Counters/HUD still carry the exact metre gap.
        stagger = 0.42 * close * math.tanh(gap_m / 1.4) * direction
        rel_x[0] += stagger
        rel_x[1] -= stagger
    bench = (action in ("sit", "sleep")
             or getattr(scene, "place", "") == "bench"
             or getattr(scene, "show_bench", False)
             or any(b.get("place") == "bench" for b in sequence)) \
        and kind != "stairs" and not race
    if bench and action in ("sit", "sleep") and len(idxs) >= 2:
        rel_x = [-0.55 + 1.10 * n / max(1, len(idxs) - 1)
                 for n in range(len(idxs))]
        lanes_z = [0.0] * len(idxs)
    # ---- anchored bench: fixed world x, figure travels to/from it.
    # The bench NEVER follows the character/camera (old defect:
    # bench_cx = cam_world + figure + offset glued it to the screen
    # and it drifted even while sitting).  Approach: figure world x
    # goes -2.3 -> bench; sit/stand: at the bench; walk-away:
    # bench -> +2.3 (direction-signed).  Camera partially tracks
    # locomotion (bench recedes/enters by parallax only) and is
    # LOCKED while sitting/standing, so the bench is perfectly
    # still under the sitter.  Scene cuts are matched: approach
    # ends where sit begins, stand ends where walk-away begins.
    bench_phase = ""
    if bench and not poster:
        leaving = seq_prev_action in ("sit", "sleep", "stand") or \
            float(getattr(scene, "bench_offset", 0.0) or 0.0) < 0
        travel = 2.3
        if action in ("walk", "run", "carry", "hold") and leaving:
            bench_phase = "leave"
            mean_world = BENCH_WORLD_X + direction * travel * \
                seg(beat_progress, 0.0, 1.0)
            lane = -0.38 * seg(beat_progress, 0.0, 0.6)
        elif action in ("walk", "run", "carry", "hold"):
            bench_phase = "approach"
            mean_world = BENCH_WORLD_X + direction * travel * \
                (seg(beat_progress, 0.0, 1.0) - 1.0)
            lane = -0.38 * (1.0 - seg(beat_progress, 0.4, 1.0))
        else:
            bench_phase = "at_bench"
            mean_world = BENCH_WORLD_X
            lane = 0.0
        offsets = [r - sum(rel_x) / len(rel_x) for r in rel_x] \
            if action in ("sit", "sleep") and len(idxs) >= 2 else \
            [0.0] * len(idxs) if len(idxs) == 1 else \
            [r - sum(rel_x) / len(rel_x) for r in rel_x]
        fig_world = [mean_world + o for o in offsets]
        # Partial tracking on locomotion; locked at the bench.
        cam_world = BENCH_WORLD_X + 0.62 * (mean_world - BENCH_WORLD_X) \
            if bench_phase in ("approach", "leave") else BENCH_WORLD_X
        rel_x = [w - cam_world for w in fig_world]
        if len(idxs) == 1:
            lanes_z = [lane]
        elif action in ("sit", "sleep"):
            lanes_z = [0.0] * len(idxs)
    anchored_lock = bool(bench and not poster) or \
        kind in ("room", "stairs")

    # ---- camera: eased shot list -> distance, tracking the world.
    # Figure height on main beats stays ~35-45% of frame: distance
    # is bounded below and race close-ups are capped.
    shots = shot_list(duration, len(idxs), energy)

    def focus_x(focus):
        if focus < 0 or not rel_x:
            return 0.0
        return rel_x[min(focus, len(rel_x) - 1)]

    scale, focus_rel, _cy = camera_at(shots, t, focus_x)
    if race:
        scale = min(scale, 1.08)
        focus_rel = goal_rel_x(focus_m, state["cam_m"], direction)
    if tableau:
        scale = 0.92 if race else 1.15
        if not race:
            focus_rel = 0.0
    if poster:
        scale = 0.95
        if not race:
            focus_rel = 0.0
    if anchored_lock and not poster:
        # Anchored set (bench/room/stairs): locked camera -- no
        # shot-list zoom/pan/drift moving fixed objects on screen.
        # Screen motion of anchored props is then exactly zero
        # while sitting, and pure parallax while walking past.
        scale, focus_rel = 1.0, 0.0
        if kind in ("room", "stairs"):
            cam_world = ROOM_WORLD_X if kind == "room" else STAIR_WORLD_X
    scale = clamp(scale * max(0.8, float(zoom or 1.0)), 0.8, 1.30)
    base_dist = 5.0 if len(idxs) == 1 else 5.05 if len(idxs) == 2 else 5.8
    dist = base_dist * 1.10 / scale
    if race:
        # gentle pull-back as the finish approaches (eased by the
        # leader's distance to go) so banner + both racers frame
        dist += 0.30 * anticip
    goal_geo = None
    if race and goal:
        winner_crossed = state["rival_crossed"] \
            if outcome == "hero_loses" else state["hero_crossed"]
        goal_geo = {
            "finish_world_x": world_x(goal["finish_m"], direction),
            "start_world_x": world_x(goal["start_m"], direction),
            "finish_rel": goal_rel_x(goal["finish_m"], state["cam_m"],
                                     direction),
            "start_rel": goal_rel_x(goal["start_m"], state["cam_m"],
                                    direction),
            "broken": seg(s_progress, goal["crossing_progress"],
                          goal["crossing_progress"] + 0.02)
            if winner_crossed else 0.0,
            "winner_crossed": winner_crossed}
    look_y = 1.00 if kind != "stairs" else 1.12
    cam_h = 1.42 + 0.22 * clamp((scale - 1.0), 0, 0.6)
    if poster:
        look_y, cam_h = 1.50, 1.72       # cast below the title block

    def make_cam(d):
        return Camera((cam_world + focus_rel - 0.75 * direction, cam_h, -d),
                      (cam_world + focus_rel + 0.08 * direction, look_y, 0.4),
                      width, height, fov_deg=52)

    cam = make_cam(dist)
    # Verify with real projection (near lane is closer than the
    # framing plane): pull back until every figure's extent, limbs
    # included, is inside the frame -- payoff included.  The finish
    # is NOT forced into frame: it enters naturally at the edge.
    for _ in range(5):
        outside = False
        for n in range(len(idxs)):
            for extent in (-0.48, 0.48):
                p = cam.project((cam_world + rel_x[n] + extent, 1.0,
                                 lanes_z[n]))
                if p and not (6 <= p[0] <= width - 6):
                    outside = True
        if not outside:
            break
        dist *= 1.09
        cam = make_cam(dist)
    if poster and race and goal_geo is not None:
        # Poster framing must not put the near gantry post through
        # the hero or the FINISH plaque: search small camera-focus
        # offsets (world stays fixed) for the best post separation
        # that keeps the whole cast in frame.
        fx = goal_geo["finish_world_x"]
        base_focus = focus_rel
        best = None
        for step in range(-10, 11):
            focus_rel = base_focus + step * 0.06 * direction
            cam = make_cam(dist)
            post = cam.project((fx, 1.4, GOAL_Z_NEAR))
            hero = cam.project((cam_world + rel_x[0], 1.4, lanes_z[0]))
            plaque = cam.project((fx, 2.42, 0.1))
            if not (post and hero and plaque):
                continue
            in_frame = all(
                (lambda p: p and 0.04 * width < p[0] < 0.96 * width)(
                    cam.project((cam_world + rel_x[n], 1.0, lanes_z[n])))
                for n in range(len(idxs)))
            if not in_frame:
                continue
            plaque_half = max(0.13 * width, 0.55 * cam.scale(plaque[2]))
            score = min(abs(post[0] - hero[0]) / (0.10 * width),
                        abs(post[0] - plaque[0]) / plaque_half)
            # Prefer the smallest shift achieving clear separation.
            rank = (min(score, 1.0), -abs(step))
            if best is None or rank > best[0]:
                best = (rank, focus_rel)
        focus_rel = best[1] if best else base_focus
        cam = make_cam(dist)

    sky_top = mix(INK, (16, 18, 34), warm)
    sky_bot = mix(INK2, (58, 42, 38), warm)
    cv = Canvas(width, height, sky_top, sky_bot)
    if warm > 0:
        p = cam.project((cam_world, 1.1, 6))
        if p:
            paste_glow(cv, p[0], p[1], width * 0.75, (244, 170, 80),
                       0.22 * warm)
    crowd = False
    boards = []
    banner_geo = None
    anchored = []           # fixed-world objects drawn this frame

    def note_anchored(kind_name, world_x, z, y=0.0):
        q = cam.project((world_x, y, z))
        anchored.append({"kind": kind_name, "world_x": float(world_x),
                         "z": float(z),
                         "screen_x": q[0] if q else None,
                         "screen_y": q[1] if q else None,
                         "mobility": "anchored"})

    def lattice(phase, period):
        """Anchored repeating set dressing: fixed world positions
        phase + k*period; only the camera moves them on screen
        (pass-by parallax), they never translate or recentre."""
        k0 = int((cam_world - 9.0 - phase) // period)
        return [phase + k * period for k in range(k0, k0 + 4)
                if abs(phase + k * period - cam_world) < 9.0]
    if kind == "track":
        cheer = clamp(energy - 0.35) + (0.5 if s_progress > 0.8 else 0.0)
        _crowd_layer(cv, cam, cam_world, t, clamp(cheer), warm)
        crowd = True
        _ground(cv, cam, cam_world, warm, track=True)
        if goal_geo is not None:
            boards = _to_go_boards(cv, cam, goal["finish_m"], direction)
            _start_line(cv, cam, goal_geo["start_world_x"], direction)
            banner_geo = _finish_gantry_far(
                cv, cam, goal_geo["finish_world_x"], direction)
        else:
            _distance_boards(cv, cam, cam_world)
    elif kind == "room":
        _room(cv, cam, ROOM_WORLD_X, warm)
        note_anchored("door", ROOM_WORLD_X + 1.75, 3.35, y=1.3)
        note_anchored("window", ROOM_WORLD_X - 1.22, 3.35, y=2.4)
    elif kind == "stairs":
        _buildings(cv, cam, cam_world, "village", warm)
        _ground(cv, cam, cam_world, warm)
        _stairs(cv, cam, STAIR_WORLD_X)
        note_anchored("stairs", STAIR_WORLD_X + STAIR_LEFT, 0.0)
        if outcome in RACE_OUTCOMES:
            _stairs_finish_marker(cv, cam, STAIR_WORLD_X, t)
    elif kind == "street":
        # Backdrop identity is world continuity, not per-scene
        # place wording: a bench on a street keeps the same houses
        # as the approach/walk-away scenes (no building jump at
        # the cut).  Only explicit city/market/school/temple sets
        # change the backdrop.
        backdrop = getattr(scene, "place", "village")
        if backdrop not in ("city", "market", "school", "temple",
                            "village", "house"):
            backdrop = "village"
        _buildings(cv, cam, cam_world, backdrop, warm)
        _ground(cv, cam, cam_world, warm)
        for lx in lattice(LAMP_PHASE, LAMP_PERIOD):
            _lamp(cv, cam, lx, z=LAMP_Z)
            note_anchored("street_lamp", lx, LAMP_Z, y=1.5)
        for tx in lattice(TREE_PHASE, TREE_PERIOD):
            _tree(cv, cam, tx, z=TREE_Z, leaves=0.75)
            note_anchored("tree", tx, TREE_Z, y=1.5)
    else:                                       # plain / gradient fallback
        layer = Canvas(width, height)
        for i in range(4):
            hx = cam_world + ((i * 7.0 - cam_world) % 28.0) - 12.0
            pts = [cam.project((hx, 0, 13)), cam.project((hx + 5, 3.2, 13)),
                   cam.project((hx + 10, 0, 13))]
            if all(pts):
                layer.poly(pts, mix((34, 46, 74), (74, 56, 58), warm) + (255,))
        cv.paste_layer(layer, blur=1.4)
        _ground(cv, cam, cam_world, warm)
        for tx in lattice(2.6, 12.0):
            _tree(cv, cam, tx, z=2.2, leaves=0.8)
            note_anchored("tree", tx, 2.2, y=1.5)
        for lx in lattice(-3.8, 10.0):
            _lamp(cv, cam, lx, z=1.8)
            note_anchored("street_lamp", lx, 1.8, y=1.5)
    # spotlight pool under the action
    p = cam.project((cam_world + focus_rel, 0.02, 0))
    if p:
        paste_glow(cv, p[0], p[1], 1.5 * cam.scale(p[2]),
                   (190, 215, 255), 0.12 + 0.07 * energy)

    # ---- figures + bench + prop in painter depth order (far first)
    enter = entrance_factor(t, index) if not poster else 1.0
    drawables = []          # (z, order, callable)
    marks = []
    fig_info = []
    # Anchored bench at fixed world coordinates in EVERY scene
    # (approach/sit/stand/walk-away): no camera/figure-relative
    # offset, no depth jump between scenes.
    bench_cx = BENCH_WORLD_X if bench else None
    bench_z = BENCH_Z
    if bench:
        note_anchored("bench", BENCH_WORLD_X, BENCH_Z, y=BENCH_SEAT_Y)
    if goal_geo is not None:
        fx = goal_geo["finish_world_x"]
        broken = goal_geo["broken"]
        # Ribbon halves + near post painter-sorted against the lanes;
        # posts are outside the lanes so neither splits a body.
        drawables.append((0.55, 55,
                          lambda: _ribbon_segment(cv, cam, fx, broken,
                                                  t, True)))
        drawables.append((-0.55, 56,
                          lambda: _ribbon_segment(cv, cam, fx, broken,
                                                  t, False)))
        # No near vertical post: a foreground pole inevitably
        # aligns through the winner's silhouette at/after the
        # crossing (Mac 5f60376 t=9.7s hero occluded/sliced).
        # Far post + cantilever plaque + checker + ribbon carry
        # the finish; the near ribbon anchors at the track edge.
        # Plaque + checker are redrawn frontmost after confetti
        # below: neither post nor confetti may split/cover them.
    if bench:
        # Depth-sorted occlusion: backrest (far) -> figure torso/
        # hips -> seat/front -> figure thighs/shins/feet (near).
        # Figure part drawables use lane z and lane-0.02 keys, so
        # the seat key sits between them for every lane.
        drawables.append((bench_z + 0.36, 0,
                          lambda: _bench_back(cv, cam, bench_cx, bench_z)))
        drawables.append((-0.01, 90,
                          lambda: _bench_front(cv, cam, bench_cx, bench_z)))
    for n, fi in enumerate(idxs):
        fig = cast[fi % len(cast)]
        fig_action = action
        if race and fig_action in ("sit", "sleep", "stand", "point", "wave",
                                   "think", "talk", "jump"):
            fig_action = "run"      # race payoff: both keep running forward
        if kind == "stairs" and fig_action in ("walk", "run", "stand",
                                               "point", "wave", "think",
                                               "talk"):
            fig_action = "climb"
        fig_energy = energy if n == 0 else clamp(energy * 0.82)
        if race:
            fig_energy = clamp(speeds[min(n, 1)] / 11.0, 0.35, 0.98)
        pose = action_pose(fig_action, t + n * 0.37, fig_energy)
        # Posture transitions are seen, not cut: stand after sit
        # rises from the bench over the first 60% of the scene;
        # sit after walk/stand lowers onto it over the first 45%.
        transition_k = None
        if n == 0 and not race:
            from tara.stick_growth import blend_pose
            # Short beat-local transition (~first quarter of the
            # beat): a long 45-60% blend held a semi-seated hover
            # in front of the bench for over a second.  Feet stay
            # planted (both endpoint poses floor-contact), torso
            # leans into the move and hands brace toward the seat.
            if fig_action == "stand" and seq_prev_action in (
                    "sit", "sleep"):
                transition_k = seg(beat_progress, 0.0, 0.28)
                pose = blend_pose(
                    action_pose(seq_prev_action, t, fig_energy), pose,
                    transition_k)
            elif fig_action in ("sit", "sleep") and seq_prev_action in (
                    "walk", "stand", "run", "carry"):
                transition_k = seg(beat_progress, 0.0, 0.28)
                pose = blend_pose(
                    action_pose("stand", t, fig_energy), pose,
                    transition_k)
            if transition_k is not None and 0.0 < transition_k < 1.0:
                brace = math.sin(math.pi * transition_k)
                pose.lean = clamp(pose.lean + 0.055 * brace, -0.05, 0.13)
                pose.hands = [(hx - 0.05 * brace, hy + 0.05 * brace)
                              for hx, hy in pose.hands]
                # Hip travels only between seat and standing heights;
                # feet never leave the floor during the transfer.
                pose.hip_h = clamp(pose.hip_h, 0.302, 0.56)
                pose.feet = [(fx, pose.hip_h) for fx, _fy in pose.feet]
        if fig_action == "run":
            pose = enhance_gait(pose, t + n * 0.37, clamp(fig_energy))
        if tableau and outcome == "hero_wins" and n == 1:
            pose.head_dy += 0.02
        if getattr(scene, "expression", "") == "sad":
            pose.gaze = -1.0 if action == "run" else 0.3
            pose.head_dy += 0.015
        transitioning = bool(
            n == 0 and not race and transition_k is not None
            and transition_k < 1.0)
        if not transitioning:
            pose = sanitize_pose(pose, fig_action)
        issues = [] if transitioning else pose_quality(pose, fig_action)
        color = FIGURE_COLORS[n % len(FIGURE_COLORS)]
        accent = tuple(fig.color) if n == 0 else \
            _TOKEN_COLORS[n % len(_TOKEN_COLORS)]
        token_kind = _TOKEN_KINDS.get(getattr(fig, "accessory", ""), "cap")
        shoe = _SHOE_COLORS[n % len(_SHOE_COLORS)]
        h = FH * clamp(float(getattr(fig, "scale", 1.0) or 1.0), 0.96, 1.05)
        if len(idxs) >= 2:
            # Equalise screen scale across depth lanes (hero must
            # not dwarf the rival): compensate figure height by
            # lane depth so both read the same size (<=6% diff),
            # proportions within each figure unchanged.
            h *= clamp((dist + lanes_z[n]) / dist, 0.75, 1.30)
        # Whole-figure entrance: ONE slide offset + ONE alpha for
        # head/torso/limbs/accessory/label/shadow.  Seated figures
        # fade in place on the bench (no sliding across the seat).
        slide = 0.0 if fig_action in ("sit", "sleep") else \
            direction * (1 - enter) * 0.42
        x_world = cam_world + rel_x[n] - slide
        base_y = stair_base_y(rel_x[n]) if kind == "stairs" else 0.0
        ground_fn = (lambda wx: stair_base_y(wx - cam_world)) \
            if kind == "stairs" else None
        J = joints3d(pose, x_world, lanes_z[n], facing=direction, h=h,
                     base_y=base_y, ground_y_fn=ground_fn)
        alpha = int(255 * enter)
        head_p = cam.project(J["head"])
        if head_p:
            marks.append((head_p[0] * 1080.0 / width,
                          (head_p[1] - J["head_r"] * 1.30
                           * cam.scale(head_p[2])) * 1920.0 / height,
                          str(getattr(fig, "name", "") or "").upper()[:14],
                          GOLD_TXT if n == 0 else color, alpha))
            top_p = cam.project((J["head"][0],
                                 J["head"][1] + J["head_r"] * 1.14,
                                 J["head"][2]))
            foot_p = cam.project((J["hip"][0], base_y, lanes_z[n]))
            height_frac = ((foot_p[1] - top_p[1]) / height
                           if top_p and foot_p else None)
            fig_info.append({"name": marks[-1][2], "x_px": head_p[0],
                             "head_y_px": head_p[1], "alpha": alpha,
                             "lane_z": lanes_z[n], "rel_x": rel_x[n],
                             "world_x": x_world, "base_y": base_y,
                             "height_frac": height_frac,
                             "pose_issues": issues, "action": fig_action,
                             "joints": J,
                             "screen": {k: (lambda q: (q[0], q[1])
                                            if q else None)(
                                 cam.project(J[k]))
                                 for k in ("head", "shoulder", "hip",
                                           "sh0", "sh1", "hip0", "hip1",
                                           "elbow0", "elbow1",
                                           "knee0", "knee1", "foot0",
                                           "foot1", "hand0", "hand1")}})
        ghost = fig_action == "run" and fig_energy > 0.55 and alpha > 200

        def draw_fig(J=J, color=color, accent=accent, token_kind=token_kind,
                     shoe=shoe, alpha=alpha, ghost=ghost, parts="all"):
            if parts == "all":
                figure_shadow(cv, cam, J, alpha=int(150 * alpha / 255))
            if ghost and parts == "all":
                motion_ghosts(cv, cam, J, color, direction)
            draw_figure_entrance(cv, cam, J, color, token=accent,
                                 token_kind=token_kind, shoe=shoe,
                                 alpha=alpha, time=t, parts=parts)
        if bench:
            # Shadow under the bench, torso before the seat, legs
            # after it (see bench painter keys above).
            drawables.append((bench_z + 0.50, 5 + n,
                              lambda J=J, alpha=alpha: figure_shadow(
                                  cv, cam, J,
                                  alpha=int(150 * alpha / 255))))
            drawables.append((lanes_z[n], 10 + n,
                              lambda draw_fig=draw_fig:
                              draw_fig(parts="torso")))
            drawables.append((lanes_z[n] - 0.02, 20 + n,
                              lambda draw_fig=draw_fig:
                              draw_fig(parts="legs")))
        else:
            drawables.append((lanes_z[n], 10 + n, draw_fig))
        if n == 0 and getattr(scene, "prop", ""):
            hand = J["hand1"]
            prop = scene.prop
            drawables.append((hand[2] - 0.02, 80,
                              lambda hand=hand, prop=prop, alpha=alpha:
                              draw_prop3d(cv, cam, prop, hand, direction,
                                          alpha=alpha, time=t)))
    for _z, _order, fn in sorted(drawables, key=lambda d: (-d[0], d[1])):
        fn()

    if goal_geo is not None and goal_geo["winner_crossed"]:
        age = (s_progress - goal["crossing_progress"]) / 0.09
        _crossing_confetti(cv, cam, goal_geo["finish_world_x"],
                           age, direction)
    if goal_geo is not None:
        # Frontmost finish furniture: checker strip redrawn over
        # the near post's ground crossing, FINISH plaque over
        # posts/confetti -- text and checker never split.
        _checker_strip(cv, cam, goal_geo["finish_world_x"], 1.0)
        if banner_geo is not None:
            _draw_banner_plaque(cv, banner_geo)
    weather = getattr(scene, "weather", "")
    if weather == "rain":
        _particles(cv, cam, cam_world, t, "rain")
    elif getattr(scene, "time_of_day", "") == "night" or weather == "sun":
        _particles(cv, cam, cam_world, t, "dust")
    img = cv.finish(vignette=0.38, grade_warm=warm)
    from tara.stick_growth import scene_mobility
    bench_geo = None
    if bench:
        seat_p = cam.project((BENCH_WORLD_X, BENCH_SEAT_Y, BENCH_Z))
        edge_l = cam.project((BENCH_WORLD_X - 0.88, BENCH_SEAT_Y,
                              BENCH_Z))
        edge_r = cam.project((BENCH_WORLD_X + 0.88, BENCH_SEAT_Y,
                              BENCH_Z))
        bench_geo = {"world_x": BENCH_WORLD_X, "z": BENCH_Z,
                     "seat_y": BENCH_SEAT_Y,
                     "seat_top_y": BENCH_SEAT_Y + 0.052,
                     "screen_x": seat_p[0] if seat_p else None,
                     "screen_y": seat_p[1] if seat_p else None,
                     "phase": bench_phase, "mobility": "anchored",
                     "screen_width_px": (edge_r[0] - edge_l[0])
                     if edge_l and edge_r else None}
    info = {"set_kind": kind, "crowd": crowd, "cam_world": cam_world,
            "bench": bool(bench), "bench_cx": bench_cx,
            "bench_geo": bench_geo, "anchored": anchored,
            "camera_locked": bool(anchored_lock and not poster),
            "mobility": getattr(scene, "mobility", None)
            or scene_mobility(scene),
            "action": action, "lanes_z": list(lanes_z),
            "camera_dist": dist, "scale": scale, "enter": enter,
            "figures": fig_info, "race": race, "outcome": outcome,
            "story_progress": s_progress, "goal": goal,
            "boards": boards, "finish_screen": None,
            "start_screen": None, "world_scale": WORLD_SCALE,
            "focus_m": focus_m}
    if goal_geo is not None:
        fx = goal_geo["finish_world_x"]
        top = cam.project((fx, 2.48, 0.1))
        base = cam.project((fx, 0.0, 0.1))
        start_p = cam.project((goal_geo["start_world_x"], 0.0, 0.0))
        banner_rect = None
        if banner_geo and banner_geo["alpha"] > 0.35:
            bx0, by0, bx1, by1 = banner_geo["rect_px"]
            banner_rect = (bx0 * 1080.0 / width, by0 * 1920.0 / height,
                           bx1 * 1080.0 / width, by1 * 1920.0 / height)
        info["finish_screen"] = {
            "x_px": base[0] if base else None,
            "top_y_px": top[1] if top else None,
            "base_y_px": base[1] if base else None,
            "height_px": (base[1] - top[1]) if top and base else None,
            "rel_x": goal_geo["finish_rel"],
            "world_x": fx,
            "cam_m": state["cam_m"],
            "alpha": banner_geo["alpha"] if banner_geo else 0.0,
            "banner_rect": banner_rect,
            "banner_rect_px": banner_geo["rect_px"] if banner_geo else None,
            "near_post_x_px": banner_geo["near_post_x_px"]
            if banner_geo else None,
            "far_post_x_px": banner_geo["far_post_x_px"]
            if banner_geo else None,
            "post_z": (GOAL_Z_NEAR, GOAL_Z_FAR),
            "near_post_drawn": False,
            "lane_z": LANE_Z,
            "visible": bool(base and -40 < base[0] < width + 40),
            "broken": goal_geo["broken"],
            "winner_crossed": goal_geo["winner_crossed"],
            "hero_m": state["hero_m"], "rival_m": state["rival_m"],
            "hero_crossed": state["hero_crossed"],
            "rival_crossed": state["rival_crossed"],
            "finish_m": goal["finish_m"],
            "leader_to_go_m": goal["finish_m"]
            - max(state["hero_m"], state["rival_m"])}
        info["start_screen"] = {
            "x_px": start_p[0] if start_p else None,
            "rel_x": goal_geo["start_rel"],
            "world_x": goal_geo["start_world_x"],
            "visible": bool(start_p and -40 < start_p[0] < width + 40)}
    elif outcome in RACE_OUTCOMES and kind == "stairs":
        info["finish_screen"] = {"visible": True, "stairs_top_step": True,
                                 "finish_m": goal["finish_m"] if goal else None}
    return img, marks, info
