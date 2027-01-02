"""Tile-matching stick doodle renderer (the Tara stick-figure tile style).

Bold rounded black outlines on white/paper, big-head cute stick figure,
outline house/tree/flower/path/props, minimal fill.  This is the default
stick-figure look: what the style tile promises is what Tara draws.
Palette modes only change paper/ink/fill tints; the doodle line work,
walk cycle (shared skeleton) and generic place/prop/action staging stay.
No text is ever drawn, so the visible-text gate is clear by construction.
"""
from __future__ import annotations

import math
import random

# palette -> ink, paper, fills (minimal; black_white = the tile itself)
PALETTES = {
    "black_white": dict(ink=(18, 18, 18), paper=(255, 255, 255),
                        roof=(255, 255, 255), wall=(255, 255, 255),
                        tree=(255, 255, 255), ground=(255, 255, 255),
                        accent=(18, 18, 18), prop=(255, 255, 255),
                        flower=(255, 255, 255), water=(18, 18, 18),
                        sun=(255, 255, 255)),
    "colour": dict(ink=(22, 22, 26), paper=(255, 255, 255),
                   roof=(244, 150, 130), wall=(255, 248, 232),
                   tree=(178, 226, 178), ground=(232, 246, 220),
                   accent=(220, 60, 60), prop=(255, 236, 190),
                   flower=(252, 190, 215), water=(90, 160, 230),
                   sun=(255, 224, 130)),
    "sepia": dict(ink=(62, 42, 26), paper=(250, 240, 214),
                  roof=(222, 190, 150), wall=(248, 236, 208),
                  tree=(214, 196, 158), ground=(240, 226, 192),
                  accent=(140, 92, 52), prop=(238, 216, 178),
                  flower=(232, 200, 168), water=(140, 110, 80),
                  sun=(246, 220, 170)),
    "pastel": dict(ink=(52, 48, 64), paper=(255, 250, 246),
                   roof=(250, 205, 205), wall=(255, 250, 240),
                   tree=(205, 238, 210), ground=(238, 248, 230),
                   accent=(240, 140, 160), prop=(255, 240, 205),
                   flower=(252, 215, 235), water=(170, 210, 245),
                   sun=(255, 238, 180)),
    "night": dict(ink=(245, 247, 255), paper=(30, 38, 74),
                  roof=(52, 62, 110), wall=(44, 54, 96),
                  tree=(40, 70, 80), ground=(36, 48, 88),
                  accent=(255, 210, 110), prop=(60, 70, 120),
                  flower=(120, 110, 180), water=(150, 200, 255),
                  sun=(245, 247, 255)),
}


def _pal(mode):
    from tara.stick_figure import palette_mode
    return PALETTES[palette_mode(mode)]


def _line(draw, pts, ink, w):
    """Bold rounded line through points (round caps + joints)."""
    draw.line(list(pts), fill=ink, width=w, joint="curve")
    r = w / 2
    for x, y in pts:
        draw.ellipse([x - r, y - r, x + r, y + r], fill=ink)


def _shape(draw, pts, pal, fill_key, w):
    draw.polygon(list(pts), fill=pal[fill_key])
    _line(draw, list(pts) + [pts[0]], pal["ink"], w)


def _ellipse(draw, box, pal, fill_key, w):
    draw.ellipse(box, fill=pal[fill_key], outline=pal["ink"], width=w)


def _blob(draw, cx, cy, rx, ry, pal, fill_key, w, bumps=7, phase=0.0):
    """Single scalloped outline blob (tile canopy/cloud/bush)."""
    pts = []
    for i in range(72):
        a = i * math.tau / 72
        k = 1 + 0.10 * math.sin(a * bumps + phase)
        pts.append((cx + math.cos(a) * rx * k, cy + math.sin(a) * ry * k))
    draw.polygon(pts, fill=pal[fill_key])
    _line(draw, pts + [pts[0]], pal["ink"], w)


def _grass(draw, x, y, s, pal, w, sway=0.0):
    for dx in (-0.35, 0.0, 0.35):
        _line(draw, [(x, y), (x + dx * s + sway, y - s)], pal["ink"], max(2, w // 2))


def _bush(draw, x, base, s, pal, w):
    """Scalloped outline bush sitting on the ground line."""
    _blob(draw, x, base - s * 0.28, s * 0.72, s * 0.34, pal, "tree", w, bumps=6)
    draw.rectangle([x - s * 0.78, base - s * 0.06, x + s * 0.78, base + s * 0.10],
                   fill=pal["ground"])
    _line(draw, [(x - s * 0.72, base), (x + s * 0.72, base)], pal["ink"], w)


def _tree(draw, x, base, H, pal, w, sway=0.0):
    """Outline tree: trunk with branch fork + cloud canopy (tile style)."""
    top = base - H * 1.55
    tw = H * 0.055
    _shape(draw, [(x - tw, base), (x - tw * 0.5, base - H * 0.62),
                  (x - H * 0.30 + sway, base - H * 0.98),
                  (x - H * 0.16 + sway, base - H * 1.02),
                  (x - tw * 0.2, base - H * 0.80),
                  (x + H * 0.05 + sway, base - H * 1.08),
                  (x + H * 0.20 + sway, base - H * 1.02),
                  (x + tw * 0.5, base - H * 0.62), (x + tw, base)],
           pal, "wall", w)
    _blob(draw, x + sway, top + H * 0.36, H * 0.52, H * 0.40, pal, "tree", w, bumps=8)
    _line(draw, [(x - H * 0.18 + sway, base - H * 0.98), (x, base - H * 0.74),
                 (x + H * 0.20 + sway, base - H * 0.98)], pal["ink"], w)


def _house(draw, x, base, H, pal, w, lit=False):
    """Outline house: pitched roof, chimney, arched door, cross window."""
    hw, wall_h, peak = H * 1.02, H * 0.72, H * 1.30
    top = base - wall_h
    # chimney behind roof
    cx = x + hw * 0.74
    draw.rectangle([cx, base - peak * 0.98, cx + hw * 0.13, base - peak * 0.70],
                   fill=pal["wall"], outline=pal["ink"], width=w)
    draw.rectangle([cx - hw * 0.02, base - peak * 1.04, cx + hw * 0.15,
                    base - peak * 0.96], fill=pal["roof"],
                   outline=pal["ink"], width=w)
    # wall + roof (roof overhangs, rounded eaves via thick line)
    draw.rectangle([x, top, x + hw, base], fill=pal["wall"],
                   outline=pal["ink"], width=w)
    roof = [(x - hw * 0.10, top + H * 0.02), (x + hw * 0.5, base - peak),
            (x + hw * 1.10, top + H * 0.02)]
    draw.polygon(roof, fill=pal["roof"])
    _line(draw, roof, pal["ink"], int(w * 1.25))
    _line(draw, [(x - hw * 0.10, top + H * 0.02),
                 (x + hw * 1.10, top + H * 0.02)], pal["ink"], w)
    # arched door with knob
    dw, dh = hw * 0.26, wall_h * 0.72
    dx = x + hw * 0.20
    draw.rounded_rectangle([dx, base - dh, dx + dw, base], radius=dw * 0.48,
                           fill=pal["prop"], outline=pal["ink"], width=w)
    _line(draw, [(dx, base), (dx + dw, base)], pal["ink"], w)
    kr = max(3, int(H * 0.018))
    draw.ellipse([dx + dw * 0.76 - kr, base - dh * 0.45 - kr,
                  dx + dw * 0.76 + kr, base - dh * 0.45 + kr], fill=pal["ink"])
    # cross window
    wx, wy, ws = x + hw * 0.60, top + wall_h * 0.24, hw * 0.26
    draw.rounded_rectangle([wx, wy, wx + ws, wy + ws], radius=H * 0.03,
                           fill=pal["sun"] if lit else pal["wall"],
                           outline=pal["ink"], width=w)
    _line(draw, [(wx + ws / 2, wy), (wx + ws / 2, wy + ws)], pal["ink"], max(2, w - 2))
    _line(draw, [(wx, wy + ws / 2), (wx + ws, wy + ws / 2)], pal["ink"], max(2, w - 2))
    return dx + dw / 2  # door centre x (path starts here)


def _flower(draw, x, base, H, pal, w, sway=0.0, big=False):
    s = H * (0.27 if big else 0.13)
    top = base - s * 1.5
    _line(draw, [(x, base), (x + sway, top + s * 0.4)], pal["ink"], w)
    for sign in (-1, 1):  # leaves
        pts = [(x, base - s * 0.25),
               (x + sign * s * 0.85, base - s * 0.55),
               (x + sign * s * 0.95, base - s * 0.05),
               (x + sign * s * 0.30, base + s * 0.02)]
        _shape(draw, pts, pal, "tree", max(2, w - 2))
    cx, cy = x + sway, top
    for i in range(6):
        a = i * math.tau / 6 - math.pi / 2
        px, py = cx + math.cos(a) * s * 0.52, cy + math.sin(a) * s * 0.52
        _ellipse(draw, [px - s * 0.34, py - s * 0.34, px + s * 0.34, py + s * 0.34],
                 pal, "flower", w)
    _ellipse(draw, [cx - s * 0.30, cy - s * 0.30, cx + s * 0.30, cy + s * 0.30],
             pal, "sun", w)
    return cx, cy


def _cloud(draw, x, y, s, pal, w):
    _blob(draw, x, y, s * 0.62, s * 0.30, pal, "wall", w, bumps=6)


def _sun(draw, x, y, r, pal, w, t=0.0):
    for i in range(8):
        a = i * math.tau / 8 + t * 0.15
        _line(draw, [(x + math.cos(a) * r * 1.25, y + math.sin(a) * r * 1.25),
                     (x + math.cos(a) * r * 1.65, y + math.sin(a) * r * 1.65)],
              pal["ink"], w)
    _ellipse(draw, [x - r, y - r, x + r, y + r], pal, "sun", w)


def _background(draw, scene, t, cam, H, W, Hh, pal, w):
    ground = Hh * 0.845
    lit = scene.time_of_day in ("sunset", "night")
    # sky doodles
    if scene.time_of_day == "night":
        mx, my, mr = W * 0.84 + cam * 0.2, Hh * 0.10, H * 0.14
        _ellipse(draw, [mx - mr, my - mr, mx + mr, my + mr], pal, "sun", w)
        draw.ellipse([mx - mr * 0.1, my - mr * 1.05, mx + mr * 1.1, my + mr * 0.95],
                     fill=pal["paper"])
        rng = random.Random(9)
        for _ in range(26):
            sx, sy = rng.random() * W, rng.random() * Hh * 0.34
            r = max(2, int(H * 0.012))
            draw.ellipse([sx - r, sy - r, sx + r, sy + r], fill=pal["ink"])
    elif scene.weather == "rain":
        _cloud(draw, W * 0.28 + cam * 0.3, Hh * 0.09, H * 0.62, pal, w)
        _cloud(draw, W * 0.78 + cam * 0.3, Hh * 0.07, H * 0.48, pal, w)
    elif scene.weather == "sun" or scene.time_of_day in ("morning", "sunset"):
        sx = W * (0.14 if scene.time_of_day == "morning" else 0.86) + cam * 0.2
        _sun(draw, sx, Hh * (0.30 if scene.time_of_day == "sunset" else 0.11),
             H * 0.15, pal, w, t)
        _cloud(draw, W * 0.52 + cam * 0.3, Hh * 0.08, H * 0.44, pal, w)
    else:
        _cloud(draw, W * 0.20 + cam * 0.3, Hh * 0.08, H * 0.44, pal, w)
        _cloud(draw, W * 0.82 + cam * 0.3, Hh * 0.12, H * 0.38, pal, w)
    if scene.weather != "rain" and scene.time_of_day != "night":
        for i, (bx, by) in enumerate(((0.38, 0.20), (0.52, 0.16), (0.64, 0.22))):
            flap = math.sin(t * 4 + i * 1.7) * H * 0.015
            px, py = W * bx + cam * 0.25, Hh * by
            draw.arc([px - H * 0.07, py - H * 0.045 - flap, px, py + H * 0.02],
                     180, 360, fill=pal["ink"], width=max(2, w - 2))
            draw.arc([px, py - H * 0.045 - flap, px + H * 0.07, py + H * 0.02],
                     180, 360, fill=pal["ink"], width=max(2, w - 2))
    # ground band + line
    draw.rectangle([0, ground, W, Hh], fill=pal["ground"])
    _line(draw, [(0, ground), (W, ground)], pal["ink"], w)
    sway = math.sin(t * 1.6) * H * 0.012
    place = scene.place
    door_x = None
    if place in ("village", "house", "farm"):
        _tree(draw, W * 0.17 + cam, ground, H, pal, w, sway)
        door_x = _house(draw, W * 0.56 + cam, ground, H, pal, w, lit)
        _bush(draw, W * 0.50 + cam, ground, H * 0.30, pal, w)
    elif place == "market":
        _house(draw, W * 0.04 + cam, ground, H, pal, w, lit)
        ax, ay = W * 0.58 + cam, ground - H * 0.95
        for i in range(5):  # scalloped awning
            sx = ax + i * H * 0.20
            draw.pieslice([sx, ay, sx + H * 0.20, ay + H * 0.20], 0, 180,
                          fill=pal["roof"] if i % 2 == 0 else pal["wall"],
                          outline=pal["ink"], width=w)
        _line(draw, [(ax, ay + H * 0.10), (ax + H * 1.0, ay + H * 0.10)], pal["ink"], w)
        for px in (ax + H * 0.05, ax + H * 0.95):
            _line(draw, [(px, ay + H * 0.10), (px, ground)], pal["ink"], w)
        draw.rectangle([ax, ground - H * 0.42, ax + H * 1.0, ground],
                       fill=pal["prop"], outline=pal["ink"], width=w)
        for i in range(3):
            bx = ax + H * (0.16 + i * 0.32)
            _ellipse(draw, [bx - H * 0.10, ground - H * 0.60, bx + H * 0.10,
                            ground - H * 0.40], pal, "flower", w)
        _tree(draw, W * 0.95 + cam, ground, H, pal, w, sway)
    elif place == "school":
        door_x = _house(draw, W * 0.30 + cam, ground, H, pal, w, lit)
        pole = W * 0.86 + cam
        _line(draw, [(pole, ground), (pole, ground - H * 1.7)], pal["ink"], w)
        wave = math.sin(t * 3.0) * H * 0.03
        _shape(draw, [(pole, ground - H * 1.7),
                      (pole + H * 0.42, ground - H * 1.56 + wave),
                      (pole, ground - H * 1.42)], pal, "roof", w)
        _tree(draw, W * 0.12 + cam, ground, H, pal, w, sway)
    elif place == "temple":
        tx, twd = W * 0.34 + cam, H * 1.15
        draw.rectangle([tx, ground - H * 0.80, tx + twd, ground],
                       fill=pal["wall"], outline=pal["ink"], width=w)
        for i in range(3):
            sw = twd * (0.92 - i * 0.26)
            sy = ground - H * (0.80 + i * 0.30)
            _shape(draw, [(tx + twd / 2 - sw / 2, sy),
                          (tx + twd / 2, sy - H * 0.34),
                          (tx + twd / 2 + sw / 2, sy)], pal, "roof", w)
        dw, dh = twd * 0.26, H * 0.58
        draw.rounded_rectangle([tx + twd * 0.37, ground - dh,
                                tx + twd * 0.37 + dw, ground],
                               radius=dw * 0.48, fill=pal["prop"],
                               outline=pal["ink"], width=w)
        _tree(draw, W * 0.14 + cam, ground, H, pal, w, sway)
        _tree(draw, W * 0.90 + cam, ground, H, pal, w, -sway)
    elif place == "city":
        for i, bh in enumerate((1.5, 2.0, 1.25, 1.75)):
            bx = W * (0.03 + i * 0.24) + cam
            bw = H * 0.62
            draw.rectangle([bx, ground - H * bh, bx + bw, ground],
                           fill=pal["wall"], outline=pal["ink"], width=w)
            for r in range(int(bh / 0.38)):
                for c in range(2):
                    wx = bx + bw * (0.16 + c * 0.42)
                    wy = ground - H * bh + H * (0.18 + r * 0.38)
                    draw.rectangle([wx, wy, wx + bw * 0.24, wy + H * 0.20],
                                   fill=pal["sun"] if lit else pal["wall"],
                                   outline=pal["ink"], width=max(2, w - 2))
        _tree(draw, W * 0.94 + cam, ground, H, pal, w, sway)
    elif place == "river":
        _tree(draw, W * 0.14 + cam, ground, H, pal, w, sway)
        _house(draw, W * 0.66 + cam, ground, H, pal, w, lit)
        # arched bridge + wave lines in the foreground band
        draw.arc([W * 0.16 + cam, ground - H * 0.30, W * 0.84 + cam,
                  ground + H * 0.42], 180, 360, fill=pal["ink"], width=int(w * 1.4))
        for i in range(6):
            wx = W * (0.08 + i * 0.15) + cam + math.sin(t * 2 + i) * H * 0.02
            wy = Hh * (0.93 + 0.03 * (i % 2))
            draw.arc([wx, wy, wx + H * 0.22, wy + H * 0.10], 180, 360,
                     fill=pal["water"], width=w)
    elif place == "track":
        # Flat 2D race set: lanes and dashes only; no house/tree
        # substitution. Finish is drawn by caller from race metres.
        for lane_y in (ground + H * 0.10, ground + H * 0.34,
                       ground + H * 0.58):
            _line(draw, [(0, lane_y), (W, lane_y)], pal["ink"], max(2, w - 2))
        dash_off = cam % (H * 0.42)
        for i in range(-1, 7):
            x = dash_off + i * H * 0.42
            _line(draw, [(x, ground + H * 0.22), (x + H * 0.20,
                          ground + H * 0.22)], pal["ink"], max(2, w - 2))
    elif place == "bench":
        _tree(draw, W * 0.16 + cam, ground, H, pal, w, sway)
        _bush(draw, W * 0.84 + cam, ground, H * 0.32, pal, w)
    elif place == "stairs":
        for i in range(6):
            x0 = W * 0.08 + i * W * 0.14
            top = ground - i * H * 0.11
            draw.rectangle([x0, top, x0 + W * 0.14, ground + H * 0.55],
                           fill=pal["wall"], outline=pal["ink"], width=w)
    else:
        _tree(draw, W * 0.15 + cam, ground, H, pal, w, sway)
        door_x = _house(draw, W * 0.58 + cam, ground, H, pal, w, lit)
        _bush(draw, W * 0.50 + cam, ground, H * 0.32, pal, w)
    # stepping-stone path from the door toward the viewer (tile motif)
    if door_x is not None:
        for i in range(4):
            k = i / 3
            px = door_x + H * (0.02 + 0.34 * k) + cam * 0.2
            py = ground + (Hh - ground) * (0.16 + 0.62 * k)
            rw = H * (0.10 + 0.10 * k)
            _ellipse(draw, [px - rw, py - rw * 0.32, px + rw, py + rw * 0.32],
                     pal, "wall", max(2, w - 2))
    # grass tufts + small flowers along the ground
    rng = random.Random(42)
    for i in range(9):
        gx = (rng.random() * W + cam * 1.2) % W
        gy = ground + (Hh - ground) * (0.25 + 0.7 * rng.random())
        _grass(draw, gx, gy, H * 0.09, pal, w, math.sin(t * 2 + i) * H * 0.008)
    if scene.weather == "rain":  # outline drops, outdoors only
        for i in range(42):
            rx = (i * 173 + int(t * 520)) % int(W + 60) - 30
            ry = (i * 211 + int(t * 860)) % int(Hh * 0.88)
            ln = H * 0.09
            _line(draw, [(rx, ry), (rx - ln * 0.25, ry + ln)],
                  pal["water"], max(2, w - 2))
        for i in range(5):  # puddle ovals with ripple
            px = W * (0.14 + 0.18 * i) + cam
            py = Hh * (0.93 + 0.025 * (i % 3))
            pw = H * 0.30
            _ellipse(draw, [px - pw / 2, py - pw * 0.10, px + pw / 2, py + pw * 0.10],
                     pal, "wall", max(2, w - 2))
    return ground


def _prop(draw, prop, hand, H, pal, w, t, facing=1):
    """Outline props, exactly one, gripped at ``hand``. Returns tip point."""
    x, y = hand
    f = facing
    if prop == "watering_can":
        bw, bh = H * 0.34, H * 0.30
        cx = x + f * bw * 0.42
        # spout to a rose head, angled down toward the flower
        tip = (cx + f * bw * 1.25, y + bh * 0.42)
        _shape(draw, [(cx + f * bw * 0.30, y + bh * 0.05),
                      (tip[0], tip[1] - bh * 0.16),
                      (tip[0] + f * bw * 0.10, tip[1] + bh * 0.20),
                      (cx + f * bw * 0.34, y + bh * 0.55)], pal, "prop", w)
        _ellipse(draw, [tip[0] - bw * 0.10, tip[1] - bh * 0.20,
                        tip[0] + bw * 0.16, tip[1] + bh * 0.24], pal, "prop", w)
        # body + top handle + back handle through the gripping hand
        draw.rounded_rectangle([cx - bw / 2, y - bh * 0.28, cx + bw / 2, y + bh * 0.72],
                               radius=bw * 0.16, fill=pal["prop"],
                               outline=pal["ink"], width=w)
        draw.arc([cx - bw * 0.34, y - bh * 0.78, cx + bw * 0.34, y - bh * 0.05],
                 180, 360, fill=pal["ink"], width=w)
        draw.arc([x - bw * 0.30, y - bh * 0.42, x + bw * 0.30, y + bh * 0.42],
                 90 if f > 0 else 270, 270 if f > 0 else 90,
                 fill=pal["ink"], width=w)
        # animated water drops from the rose
        for i in range(5):
            k = ((t * 1.7 + i * 0.2) % 1.0)
            dx = tip[0] + f * bw * (0.16 + 0.30 * k)
            dy = tip[1] + bh * (0.24 + 0.95 * k)
            r = max(3.5, H * 0.022 * (1 - k * 0.4))
            draw.ellipse([dx - r * 0.7, dy - r, dx + r * 0.7, dy + r],
                         fill=pal["water"])
        return tip
    if prop == "umbrella":
        cw = H * 0.98
        top = y - H * 1.04
        # opaque dome (paper/accent fill, never see-through) + scallops
        draw.pieslice([x - cw / 2, top, x + cw / 2, top + cw * 0.86],
                      180, 360, fill=pal["accent"] if pal["accent"] != pal["ink"]
                      else pal["wall"], outline=pal["ink"], width=w)
        for i in range(4):
            sx = x - cw / 2 + i * cw / 4
            draw.arc([sx, top + cw * 0.30, sx + cw / 4, top + cw * 0.52],
                     0, 180, fill=pal["ink"], width=max(2, w - 2))
        for a in (0.25, 0.5, 0.75):  # ribs
            ang = math.pi * (1 - a)
            _line(draw, [(x, top + H * 0.02),
                         (x + math.cos(ang) * cw / 2,
                          top + cw * 0.43 - math.sin(ang) * cw * 0.43)],
                  pal["ink"], max(2, w - 2))
        _line(draw, [(x, top - H * 0.07), (x, y + H * 0.10)], pal["ink"], w)
        draw.arc([x - H * 0.07, y + H * 0.02, x + H * 0.07, y + H * 0.20],
                 0, 180, fill=pal["ink"], width=w)
        for i in range(5):  # drips off the edge
            dx = x - cw * 0.42 + i * cw * 0.21
            drip = ((t * 1.6 + i * 0.23) % 1.0) * H * 0.08
            _line(draw, [(dx, top + cw * 0.44 + drip),
                         (dx, top + cw * 0.50 + drip)], pal["water"], max(2, w - 2))
        return (x, top)
    if prop == "ball":
        r = H * 0.14
        _ellipse(draw, [x - r, y - r, x + r, y + r], pal, "flower", w)
        draw.arc([x - r, y - r, x + r, y + r], 300, 60, fill=pal["ink"], width=w)
        draw.arc([x - r * 0.45, y - r, x + r * 0.45, y + r], 90, 270,
                 fill=pal["ink"], width=max(2, w - 2))
        return (x, y)
    if prop in ("basket", "bag", "box", "pot", "book"):
        bw = H * 0.36
        if prop == "basket":
            _shape(draw, [(x - bw / 2, y), (x + bw / 2, y),
                          (x + bw * 0.36, y + bw * 0.60),
                          (x - bw * 0.36, y + bw * 0.60)], pal, "prop", w)
            for i in range(3):
                yy = y + bw * (0.16 + i * 0.16)
                _line(draw, [(x - bw * (0.46 - i * 0.04), yy),
                             (x + bw * (0.46 - i * 0.04), yy)],
                      pal["ink"], max(2, w - 2))
            for i in range(3):  # fruit circles above the rim
                fx = x - bw * 0.26 + i * bw * 0.26
                _ellipse(draw, [fx - bw * 0.13, y - bw * 0.30,
                                fx + bw * 0.13, y - bw * 0.04], pal, "flower", w)
            draw.arc([x - bw * 0.42, y - bw * 0.62, x + bw * 0.42, y + bw * 0.22],
                     180, 360, fill=pal["ink"], width=w)
        elif prop == "pot":
            _shape(draw, [(x - bw * 0.36, y), (x + bw * 0.36, y),
                          (x + bw * 0.26, y + bw * 0.55),
                          (x - bw * 0.26, y + bw * 0.55)], pal, "roof", w)
            _line(draw, [(x, y), (x, y - bw * 0.48)], pal["ink"], w)
            for dx, dy in ((-0.24, -0.44), (0.24, -0.44), (0.0, -0.62)):
                _ellipse(draw, [x + (dx - 0.15) * bw, y + (dy - 0.10) * bw,
                                x + (dx + 0.15) * bw, y + (dy + 0.10) * bw],
                         pal, "tree", max(2, w - 2))
        elif prop == "book":
            _shape(draw, [(x - bw * 0.44, y - bw * 0.48), (x, y - bw * 0.36),
                          (x, y + bw * 0.44), (x - bw * 0.44, y + bw * 0.32)],
                   pal, "wall", w)
            _shape(draw, [(x + bw * 0.44, y - bw * 0.48), (x, y - bw * 0.36),
                          (x, y + bw * 0.44), (x + bw * 0.44, y + bw * 0.32)],
                   pal, "wall", w)
        else:
            draw.rounded_rectangle([x - bw / 2, y - bw * 0.08, x + bw / 2, y + bw * 0.60],
                                   radius=bw * 0.10, fill=pal["prop"],
                                   outline=pal["ink"], width=w)
            draw.arc([x - bw * 0.30, y - bw * 0.52, x + bw * 0.30, y + bw * 0.10],
                     180, 360, fill=pal["ink"], width=w)
        return (x, y)
    if prop == "lantern":
        draw.rounded_rectangle([x - H * 0.09, y, x + H * 0.09, y + H * 0.24],
                               radius=H * 0.04, fill=pal["sun"],
                               outline=pal["ink"], width=w)
        _line(draw, [(x, y), (x, y - H * 0.10)], pal["ink"], w)
        _ellipse(draw, [x - H * 0.035, y + H * 0.07, x + H * 0.035, y + H * 0.17],
                 pal, "accent", max(2, w - 2))
        return (x, y)
    if prop == "kite":
        kx = x + f * H * 0.48 + math.sin(t * 1.7) * H * 0.05
        ky = y - H * 1.0 + math.cos(t * 2.3) * H * 0.05
        s = H * 0.20
        _line(draw, [(x, y), (kx, ky)], pal["ink"], max(2, w - 2))
        _shape(draw, [(kx, ky - s), (kx + s * 0.72, ky), (kx, ky + s * 1.15),
                      (kx - s * 0.72, ky)], pal, "flower", w)
        _line(draw, [(kx, ky - s), (kx, ky + s * 1.15)], pal["ink"], max(2, w - 2))
        for i in range(3):
            tx, ty = kx - i * H * 0.04, ky + s * 1.15 + i * H * 0.09
            _shape(draw, [(tx, ty), (tx - H * 0.045, ty + H * 0.04),
                          (tx + H * 0.045, ty + H * 0.04)], pal, "roof",
                   max(2, w - 2))
        return (kx, ky)
    if prop == "stick":
        _line(draw, [(x, y), (x + f * H * 0.10, y + H * 0.44)], pal["ink"], w)
        return (x, y)
    return (x, y)


def _figure(draw, fig, action, expression, t, x, ground, H, pal, w,
            label=False, facing=1, facing_scale=None):
    """Big-head doodle figure on the shared biped skeleton."""
    from tara.stick_figure import skeleton
    j = skeleton(action, t, x, ground, H, facing=facing,
                 facing_scale=facing_scale)
    ink = pal["ink"]
    # soft ground shadow (outline only in B&W: a flat ellipse stroke)
    draw.arc([x - H * 0.24, ground - H * 0.035, x + H * 0.24,
              ground + H * 0.035], 15, 165, fill=ink, width=max(2, w - 3))
    if action == "sit":
        by = ground - H * 0.36
        draw.rounded_rectangle([x - H * 0.36, by, x + H * 0.40, by + H * 0.08],
                               radius=H * 0.03, fill=pal["prop"],
                               outline=ink, width=w)
        for bx in (x - H * 0.27, x + H * 0.29):
            _line(draw, [(bx, by + H * 0.08), (bx, ground)], ink, w)
    for knee, foot, toe in zip(j["knees"], j["feet"], j["toes"]):
        _line(draw, [j["hip"], knee, foot, toe], ink, w)
    if getattr(fig, "skirt", False):
        hx, hy = j["hip"]
        _shape(draw, [(hx, hy - H * 0.05), (hx - H * 0.21, hy + H * 0.21),
                      (hx + H * 0.21, hy + H * 0.21)], pal, "flower", w)
    _line(draw, [j["shoulder"], j["hip"]], ink, int(w * 1.1))
    for elbow, hand in zip(j["elbows"], j["hands"]):
        _line(draw, [j["shoulder"], elbow, hand], ink, w)
        hr = H * 0.045  # tile-style round outline hand
        draw.ellipse([hand[0] - hr, hand[1] - hr, hand[0] + hr, hand[1] + hr],
                     fill=pal["paper"], outline=ink, width=max(2, w - 2))
    # Big head: diameter ~37% of figure height (tile proportions).
    r = H * 0.185
    cx = j["shoulder"][0]
    cy = j["shoulder"][1] - r - H * 0.015
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=pal["paper"],
                 outline=ink, width=int(w * 1.1))
    face = j["facing"]
    for ex in (-0.34, 0.34):
        exx = cx + ex * r
        er = r * 0.085
        draw.ellipse([exx - er, cy - r * 0.14 - er, exx + er, cy - r * 0.14 + er],
                     fill=ink)
    mw = max(3, int(w * 0.8))
    if expression == "happy":
        draw.arc([cx - r * 0.40, cy + r * 0.10, cx + r * 0.40, cy + r * 0.78],
                 15, 165, fill=ink, width=mw)
    elif expression == "sad":
        draw.arc([cx - r * 0.36, cy + r * 0.44, cx + r * 0.36, cy + r * 1.04],
                 200, 340, fill=ink, width=mw)
        draw.arc([cx - r * 0.60, cy - r * 0.48, cx - r * 0.12, cy - r * 0.16],
                 200, 340, fill=ink, width=mw)
        draw.arc([cx + r * 0.12, cy - r * 0.48, cx + r * 0.60, cy - r * 0.16],
                 200, 340, fill=ink, width=mw)
    elif expression == "surprised":
        draw.ellipse([cx - r * 0.16, cy + r * 0.30, cx + r * 0.16, cy + r * 0.70],
                     outline=ink, width=mw)
    elif expression == "angry":
        _line(draw, [(cx - r * 0.58, cy - r * 0.44), (cx - r * 0.12, cy - r * 0.22)],
              ink, mw)
        _line(draw, [(cx + r * 0.58, cy - r * 0.44), (cx + r * 0.12, cy - r * 0.22)],
              ink, mw)
        _line(draw, [(cx - r * 0.28, cy + r * 0.52), (cx + r * 0.28, cy + r * 0.52)],
              ink, mw)
    else:
        draw.arc([cx - r * 0.34, cy + r * 0.16, cx + r * 0.34, cy + r * 0.68],
                 25, 155, fill=ink, width=mw)
    acc = fig.accessory
    accent = pal["accent"] if pal["accent"] != ink else ink
    if acc in ("cap", "hat"):
        draw.arc([cx - r * 1.02, cy - r * 1.30, cx + r * 1.02, cy - r * 0.05],
                 180, 360, fill=accent, width=w)
        _line(draw, [(cx + face * r * 0.55, cy - r * 0.64), (cx + face * r * 1.55, cy - r * 0.58)],
              accent, w)
    elif acc == "bow":
        bx, by = cx + r * 0.48, cy - r * 0.92
        for sign in (-1, 1):
            _shape(draw, [(bx, by), (bx + sign * r * 0.58, by - r * 0.34),
                          (bx + sign * r * 0.58, by + r * 0.34)], pal, "flower", w)
        draw.ellipse([bx - r * 0.13, by - r * 0.13, bx + r * 0.13, by + r * 0.13],
                     fill=pal["paper"], outline=ink, width=max(2, w - 2))
    elif acc == "glasses":
        for ex in (-0.34, 0.34):
            draw.ellipse([cx + ex * r - r * 0.30, cy - r * 0.42,
                          cx + ex * r + r * 0.30, cy + r * 0.16],
                         outline=ink, width=mw)
        _line(draw, [(cx - r * 0.04, cy - r * 0.14), (cx + r * 0.04, cy - r * 0.14)],
              ink, mw)
    elif acc == "scarf":
        sx, sy = j["shoulder"]
        draw.arc([sx - r * 0.85, sy - H * 0.08, sx + r * 0.85, sy + H * 0.06],
                 0, 180, fill=accent, width=w)
        _line(draw, [(sx + face * r * 0.55, sy + H * 0.02),
                     (sx + face * r * 0.88, sy + H * 0.22)], accent, w)
    elif acc == "flower":
        _flower(draw, cx + r * 0.80, cy - r * 0.55, H * 0.55, pal,
                max(2, w - 2))
    elif acc == "band":
        draw.arc([cx - r * 1.0, cy - r * 1.08, cx + r * 1.0, cy + r * 0.22],
                 195, 345, fill=accent, width=w)
    elif acc == "tie":
        sx, sy = j["shoulder"]
        _shape(draw, [(sx, sy + H * 0.01), (sx - H * 0.04, sy + H * 0.11),
                      (sx, sy + H * 0.22), (sx + H * 0.04, sy + H * 0.11)],
               pal, "flower", max(2, w - 2))
    if label:
        draw.text((x, ground + H * 0.07), fig.name, fill=ink, anchor="ma")
    j["head"] = (cx, cy)
    j["head_r"] = r
    return j


def render_doodle_frame(cast, scene, t, width=576, height=1024, labels=False,
                        zoom=1.0, progress=0.0, palette=None,
                        previous_direction=None):
    """One tile-style doodle frame, supersampled for clean bold lines."""
    from PIL import Image, ImageDraw
    from tara.stick_figure import SUPERSAMPLE, facing_factor
    ss = SUPERSAMPLE
    W, Hh = width * ss, height * ss
    pal = _pal(palette or getattr(scene, "palette", "black_white"))
    img = Image.new("RGB", (W, Hh), pal["paper"])
    draw = ImageDraw.Draw(img)
    idx = scene.figures or [0]
    H = min(height * 0.355, width * 0.50) * ss
    if len(idx) > 1:
        H *= 0.80
    w = max(5, int(H * 0.030))
    direction = -1 if getattr(scene, "direction", 1) < 0 else 1
    # Anchored set: background objects are world-fixed; only
    # locomotion moves the camera past them (parallax).  A sitting/
    # standing figure gets a locked camera -- the set never drifts
    # behind a still character.
    if scene.action in ("walk", "run", "carry", "hold"):
        cam = -direction * (progress - 0.5) * W * 0.20
    else:
        cam = 0.0
    ground = _background(draw, scene, t, cam, H, W, Hh, pal, w)
    fig_ground = ground + H * 0.30
    sway = math.sin(t * 1.8) * H * 0.01
    # Foreground hero flower when watering / gardening (tile composition).
    hero_flower = scene.prop == "watering_can" or scene.place == "farm"
    for n, fi in enumerate(idx):
        fig = cast[fi % len(cast)]
        face_dir = -direction if getattr(scene, "backwards", False) else direction
        prev = None if previous_direction is None else (
            -previous_direction if getattr(scene, "backwards", False)
            else previous_direction)
        scale = facing_factor(progress, face_dir, prev)
        lane_y = 0.0
        if len(idx) == 1:
            x = W * (0.38 if hero_flower else 0.44)
        elif len(idx) == 2 and getattr(scene, "outcome", "") in (
                "hero_wins", "hero_loses", "draw", "time_trial"):
            from tara.stick_growth import (race_layout,
                                           scene_story_progress)
            story_p = scene_story_progress(
                scene, int(getattr(scene, "scene_index", 0) or 0),
                int(getattr(scene, "scene_count", 1) or 1), progress)
            positions, _rh, _rg, lanes = race_layout(
                2, 0.7, scene.action, direction, scene.outcome, story_p)
            x = positions[n] / 1080.0 * W
            lane_y = lanes[n] / 1920.0 * Hh
        else:
            x = W * (0.22 + 0.50 * n / max(1, len(idx) - 1))
        j = _figure(draw, fig, scene.action, scene.expression, t + n * 0.7,
                    x, fig_ground + lane_y, H * fig.scale, pal, w, label=labels,
                    facing=face_dir, facing_scale=scale)
        if scene.prop and n == 0:
            if scene.prop in ("umbrella", "watering_can") or \
                    scene.action in ("hold", "point", "water"):
                hand = j["hands"][1]
            else:
                hand = ((j["hands"][0][0] + j["hands"][1][0]) / 2,
                        (j["hands"][0][1] + j["hands"][1][1]) / 2)
            _prop(draw, scene.prop, hand, H * fig.scale, pal, w, t,
                  facing=face_dir)
            hr = H * 0.045  # gripping hand over the handle/shaft
            draw.ellipse([hand[0] - hr, hand[1] - hr, hand[0] + hr, hand[1] + hr],
                         fill=pal["paper"], outline=pal["ink"],
                         width=max(2, w - 2))
    if hero_flower:
        _flower(draw, W * 0.78, Hh * 0.985, H, pal, w, sway, big=True)
    if zoom and abs(zoom - 1.0) > 0.001:
        cw, ch = int(W / zoom), int(Hh / zoom)
        left, top = (W - cw) // 2, int((Hh - ch) * 0.42)
        img = img.crop((left, top, left + cw, top + ch))
    return img.resize((width, height), Image.LANCZOS)
