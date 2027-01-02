"""2.5D clean stick renderer.

Measured reference-family technique only (original stories; no copied
frames, characters, story or audio): small round head, one-weight
tapered limbs, torso as one line, no clothing/accessories/face by
default, identity by whole-body colour, far limbs darker, near arm in
front of torso and near leg.  Depth comes from layered parallax sets,
occlusion, contact shadows and camera framing -- not 3D body shading.
"""
from __future__ import annotations

import math

# Units are fractions of figure height H.  Head width is 1/7.5 H;
# torso and limbs share one clean weight.
REFERENCE_CHARACTER = {
    "head_width": 1 / 7.5,
    "head_height": 0.140,
    "torso_diameter": 0.028,
    "limb_diameter": 0.028,
    "far_limb_diameter": 0.025,
    "hand_diameter": 0.030,
    "foot_length": 0.068,
    "foot_diameter": 0.020,
    "neck_gap": 0.0,
    "clothing": False,
    "accessories": False,
    "face": False,
}


def character_audit():
    """Measured character contract; issues means do not claim quality."""
    c = REFERENCE_CHARACTER
    checks = {
        "head_width_ratio": (c["head_width"], 0.120, 0.145),
        "head_height_ratio": (c["head_height"], 0.128, 0.150),
        "torso_diameter_ratio": (c["torso_diameter"], 0.024, 0.032),
        "limb_diameter_ratio": (c["limb_diameter"], 0.024, 0.032),
        "far_limb_diameter_ratio": (c["far_limb_diameter"], 0.021, 0.029),
        "hand_diameter_ratio": (c["hand_diameter"], 0.026, 0.034),
        "foot_length_ratio": (c["foot_length"], 0.055, 0.080),
        "neck_gap_ratio": (c["neck_gap"], -0.010, 0.010),
    }
    metrics, issues = {}, []
    for name, (value, lo, hi) in checks.items():
        metrics[name] = round(float(value), 4)
        if not lo <= value <= hi:
            issues.append(f"{name} {value:.3f} outside {lo:.3f}-{hi:.3f}")
    for name in ("clothing", "accessories", "face"):
        metrics[name] = bool(c[name])
        if c[name]:
            issues.append(f"default character has {name}")
    return {"metrics": metrics, "issues": issues, "ok": not issues}


def near_limb_visibility(img, screen):
    """Pixel gate: near arm/leg joints must be front-layer visible."""
    def visible(name):
        x, y = screen[name]
        best = 0
        for dy in range(-5, 6, 2):
            for dx in range(-5, 6, 2):
                px = img.getpixel((max(0, min(img.width - 1, int(x + dx))),
                                   max(0, min(img.height - 1, int(y + dy)))))
                best = max(best, sum(px[:3]))
        return best > 300
    return {"near_arm_visible": all(visible(n) for n in
                                    ("sh1", "elbow1", "hand1")),
            "near_leg_visible": all(visible(n) for n in
                                    ("knee1", "foot1"))}


def _line(ctx, p1, p2, width, color):
    ctx.line([p1, p2], color, width)
    for p in (p1, p2):
        r = width / 2
        ctx.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=color)


def _limb(ctx, root, mid, end, width, color):
    # Slight taper only; no joint spheres or segmented shading.
    _line(ctx, root, mid, width, color)
    _line(ctx, mid, end, width * 0.88, color)


def draw_clean_figure(ctx, x, ground_y, h, color, pose, facing=1,
                      alpha=255, parts="all"):
    """Draw exact clean character; return head/hip/joints design coords."""
    from tara.stick_growth import BODY, ik, mix

    c = REFERENCE_CHARACTER
    a = max(0, min(255, int(alpha)))
    col = tuple(color) + (a,)
    far = mix(tuple(color), (8, 10, 18), 0.38) + (a,)
    glow = tuple(color) + (int(a * 0.16),)
    hip = (x + pose.hip_dx * h * facing, ground_y - pose.hip_h * h)
    shoulder = (hip[0] + pose.lean * h * facing,
                hip[1] - pose.shoulder_dy * h)
    head_w, head_h = c["head_width"] * h, c["head_height"] * h
    head = (shoulder[0] + (pose.head_dx + 0.006) * h * facing,
            shoulder[1] - head_h / 2 + 0.010 * h + pose.head_dy * h)
    shoulders = [(shoulder[0] + (-0.018 + pose.shoulder_dx[0]) * h * facing,
                  shoulder[1] + pose.shoulder_dy_i[0] * h),
                 (shoulder[0] + (0.010 + pose.shoulder_dx[1]) * h * facing,
                  shoulder[1] + pose.shoulder_dy_i[1] * h)]
    hips = [(hip[0] - 0.014 * h * facing, hip[1]),
            (hip[0] + 0.008 * h * facing, hip[1])]
    joints = {"head": head, "hip": hip, "shoulder": shoulder,
              "shoulders": shoulders, "hips": hips}
    for i in (0, 1):
        foot = (hip[0] + pose.feet[i][0] * h * facing,
                hip[1] + pose.feet[i][1] * h)
        joints[("leg", i)] = ik(hips[i], foot, BODY["thigh"] * h,
                                BODY["shin"] * h,
                                bend=pose.knee_bend[i] * facing)
        hand = (shoulder[0] + pose.hands[i][0] * h * facing,
                shoulder[1] + pose.hands[i][1] * h)
        joints[("arm", i)] = ik(shoulders[i], hand,
                                BODY["upper_arm"] * h,
                                BODY["forearm"] * h,
                                bend=pose.elbow_bend[i] * facing)

    def hand(i, colour):
        p = joints[("arm", i)][1]
        r = c["hand_diameter"] * h / 2
        ctx.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=colour)

    def foot(i, colour):
        p = joints[("leg", i)][1]
        toe = (p[0] + c["foot_length"] * h * facing, p[1])
        _line(ctx, (p[0] - 0.012 * h * facing, p[1]), toe,
              c["foot_diameter"] * h, colour)

    if parts in ("all", "back"):
        # Far side first, then torso/head.  Shoulder bridge is body
        # colour, so arms attach without a joint ball or clothing yoke.
        _line(ctx, shoulder, shoulders[0], c["far_limb_diameter"] * h, far)
        _limb(ctx, shoulders[0], *joints[("arm", 0)],
              c["far_limb_diameter"] * h, far)
        hand(0, far)
        _limb(ctx, hips[0], *joints[("leg", 0)],
              c["far_limb_diameter"] * h, far)
        foot(0, far)
        _line(ctx, hip, shoulder, c["torso_diameter"] * h * 1.55, glow)
        _line(ctx, hip, shoulder, c["torso_diameter"] * h, col)
        ctx.ellipse([head[0] - head_w * 0.62, head[1] - head_h * 0.62,
                     head[0] + head_w * 0.62, head[1] + head_h * 0.62],
                    fill=glow)
        ctx.ellipse([head[0] - head_w / 2, head[1] - head_h / 2,
                     head[0] + head_w / 2, head[1] + head_h / 2], fill=col)
    if parts in ("all", "front"):
        # Near leg, then near arm frontmost: it can never hide behind
        # torso or thigh.  No shoe/clothing colour breaks identity.
        _limb(ctx, hips[1], *joints[("leg", 1)],
              c["limb_diameter"] * h, col)
        foot(1, col)
        _line(ctx, shoulder, shoulders[1], c["limb_diameter"] * h, col)
        _limb(ctx, shoulders[1], *joints[("arm", 1)],
              c["limb_diameter"] * h, col)
        hand(1, col)
    return head, hip, joints


def _bench(ctx, cx, ground_y, h, layer):
    seat_y = ground_y - 0.302 * h
    wood = (122, 82, 52, 255)
    dark = (74, 50, 36, 255)
    if layer == "back":
        for dx in (-0.34, 0.34):
            ctx.rect([cx + dx * h - 7, seat_y - 0.30 * h,
                      cx + dx * h + 7, ground_y], fill=dark)
        ctx.rect([cx - 0.46 * h, seat_y - 0.30 * h,
                  cx + 0.46 * h, seat_y - 0.255 * h], fill=wood)
        ctx.rect([cx - 0.46 * h, seat_y - 0.20 * h,
                  cx + 0.46 * h, seat_y - 0.165 * h], fill=wood)
    else:
        ctx.rect([cx - 0.48 * h, seat_y, cx + 0.48 * h,
                  seat_y + 0.035 * h], fill=wood)
        for dx in (-0.38, 0.38):
            ctx.rect([cx + dx * h - 7, seat_y, cx + dx * h + 7,
                      ground_y], fill=dark)
    return seat_y


def _finish(ctx, scene, progress, positions, ground_y, direction):
    from tara.stick_growth import (effective_outcome, race_goal,
                                   race_state, scene_story_progress)
    outcome = effective_outcome(scene)
    goal = race_goal(outcome)
    if not goal or not positions:
        return None
    p = progress  # caller passes exact story progress (poster payoff too)
    state = race_state(p, outcome)
    leader_m = max(state["hero_m"], state["rival_m"])
    leader_x = positions[0] if len(positions) == 1 or \
        state["hero_m"] >= state["rival_m"] else positions[1]
    # World-anchored: screen position derives from remaining metres,
    # never from figure position alone.
    fx = leader_x + direction * (goal["finish_m"] - leader_m) * 26.0
    if not -80 <= fx <= 1160 or goal["finish_m"] - leader_m > 12:
        return {"finish_x": fx, "visible": False,
                "leader_to_go_m": goal["finish_m"] - leader_m,
                "finish_m": goal["finish_m"],
                "winner_crossed": state["hero_crossed"] or state["rival_crossed"],
                "hero_crossed": state["hero_crossed"],
                "rival_crossed": state["rival_crossed"]}
    top, bottom = ground_y - 610, ground_y + 18
    ctx.line([(fx, top), (fx, bottom)], (226, 234, 248, 235), 7)
    sq = 18
    for row in range(int((bottom - top) // sq)):
        for col_i in range(2):
            ctx.rect([fx - sq + col_i * sq, top + row * sq,
                      fx + col_i * sq, top + (row + 1) * sq],
                     fill=(240, 244, 250, 235) if (row + col_i) % 2 == 0
                     else (12, 16, 28, 235))
    ctx.d.rounded_rectangle([(fx - 92) * ctx.ss, (top - 62) * ctx.ss,
                             (fx + 92) * ctx.ss, (top - 8) * ctx.ss],
                            radius=12 * ctx.ss, fill=(6, 9, 17, 225),
                            outline=(250, 199, 92, 255),
                            width=max(1, int(3 * ctx.ss)))
    ctx.text((fx, top - 35), "FINISH", 34, (250, 199, 92, 255), spacing=3)
    return {"finish_x": fx, "visible": True,
            "winner_crossed": state["hero_crossed"] or state["rival_crossed"],
            "hero_crossed": state["hero_crossed"],
            "rival_crossed": state["rival_crossed"],
            "leader_to_go_m": goal["finish_m"] - leader_m,
            "finish_m": goal["finish_m"]}


def render_2_5d_scene(cast, scene, t, width=576, height=1024,
                      progress=0.0, zoom=1.0, warm=0.0, tableau=False,
                      poster=False):
    """Layered parallax frame; returns (image, label_marks, info)."""
    from tara.stick_growth import (
        FIGURE_COLORS, GOLD_TXT, W, _Ctx, _backdrop, _prop, action_pose,
        camera_at, camera_framing, clamp, effective_outcome, figure_layout,
        gait_cycle_travel, gait_pose, pose_quality, race_layout, race_state,
        sanitize_pose, scene_energy, scene_is_stairs, scene_story_progress,
        seg, shot_list, stair_top)

    index = int(getattr(scene, "scene_index", 0) or 0)
    count = int(getattr(scene, "scene_count", 1) or 1)
    energy = scene_energy(scene, index, count)
    direction = -1 if getattr(scene, "direction", 1) < 0 else 1
    if getattr(scene, "backwards", False):
        direction = -direction
    idxs = list(getattr(scene, "figures", None) or [0])
    outcome = effective_outcome(scene)
    story_p = scene_story_progress(scene, index, count, progress)
    if poster and outcome:
        story_p = max(story_p, 0.97)
    race = outcome in ("hero_wins", "hero_loses", "draw", "time_trial") \
        and (len(idxs) >= 2 or outcome == "time_trial")
    if race:
        positions, fig_h, ground_y, lanes = race_layout(
            max(2, len(idxs)), energy, getattr(scene, "action", "run"),
            direction, outcome, story_p)
        positions, lanes = positions[:len(idxs)], lanes[:len(idxs)]
        cam_d = race_state(story_p, outcome)["cam_m"] * 26.0
    else:
        positions, fig_h, ground_y = figure_layout(
            len(idxs), energy, getattr(scene, "action", "stand"), direction)
        lanes = [0.0] * len(positions)
        travel = progress if getattr(scene, "action", "") in (
            "walk", "run", "carry", "hold", "climb") else progress * 0.25
        cam_d = direction * travel * 620.0

    ss = max(width, height) / 1920.0 * 2.0
    ctx = _Ctx(ss)
    _backdrop(ctx, scene, t, cam_d, warm, energy)

    bench = bool(getattr(scene, "show_bench", False)
                 or getattr(scene, "place", "") == "bench"
                 or getattr(scene, "action", "") in ("sit", "sleep"))
    bench_x = 540.0 + float(getattr(scene, "bench_offset", 0.0) or 0.0) * 90.0
    if bench and len(idxs) == 1:
        action = getattr(scene, "action", "stand")
        if action in ("sit", "sleep", "stand"):
            positions[0] = bench_x
        elif getattr(scene, "prev_action", "") in ("sit", "sleep", "stand"):
            positions[0] = bench_x + direction * seg(progress, 0.05, 0.95) * 430
        else:
            positions[0] = bench_x - direction * (1 - seg(progress, 0.05, 0.95)) * 430
    if bench:
        _bench(ctx, bench_x, ground_y, fig_h, "back")

    # Whole figure opaque from frame one: no head-before-body fade.
    enter = 1.0
    alpha = int(255 * enter)
    finish = _finish(ctx, scene, story_p, positions, ground_y, direction)
    marks, infos = [], []
    draw_front = []
    for n, fi in enumerate(idxs):
        fig = cast[fi % len(cast)]
        action = getattr(scene, "action", "stand")
        if race and action in ("sit", "sleep", "stand", "point", "wave",
                               "think", "talk", "jump"):
            action = "run"
        if scene_is_stairs(scene) and action in (
                "walk", "run", "stand", "point", "wave", "think", "talk"):
            action = "climb"
        fig_energy = energy if n == 0 else clamp(energy * 0.82)
        if race and n < 2:
            state = race_state(story_p, outcome)
            speed = [state["hero_v"], state["rival_v"]][n]
            fig_energy = clamp(speed / 11.0, 0.35, 0.98)
            pose_speed = 0.55 + 0.6 * fig_energy
            dist = [state["hero_m"], state["rival_m"]][n]
            pose = gait_pose(dist / max(0.1, gait_cycle_travel(pose_speed))
                             + n * 0.37, speed=pose_speed)
        else:
            pose = action_pose(action, t + n * 0.37, fig_energy)
        pose = sanitize_pose(pose, action)
        x = positions[n]
        if not poster and action not in ("sit", "sleep"):
            x -= direction * (1 - enter) * 90.0
        gy = ground_y + lanes[n]
        if scene_is_stairs(scene):
            gy = stair_top(x)
        h = fig_h * clamp(float(getattr(fig, "scale", 1.0) or 1.0), 0.96, 1.05)
        color = FIGURE_COLORS[n % len(FIGURE_COLORS)]
        # Contact shadow first; whole figure shares one entrance alpha.
        ctx.ellipse([x - 0.24 * h, gy - 7, x + 0.24 * h, gy + 11],
                    fill=(0, 0, 0, int(105 * enter)))
        head, hip, joints = draw_clean_figure(
            ctx, x, gy, h, color, pose, facing=direction, alpha=alpha,
            parts="back" if bench and n == 0 else "all")
        if bench and n == 0:
            draw_front.append((x, gy, h, color, pose, joints))
        marks.append((x, head[1] - REFERENCE_CHARACTER["head_height"] * h / 2,
                      str(getattr(fig, "name", "") or "").upper()[:14],
                      GOLD_TXT if n == 0 else color, alpha))
        infos.append({"name": marks[-1][2], "x": x, "ground_y": gy,
                      "height": h, "height_frac": h / 1920.0,
                      "alpha": alpha, "action": action,
                      "pose_issues": pose_quality(pose, action),
                      "world_m": (race_state(story_p, outcome)["hero_m"]
                                  if race and n == 0 else
                                  race_state(story_p, outcome)["rival_m"]
                                  if race and n == 1 else None),
                      "character_audit": character_audit(),
                      "joints": joints})
        if n == 0 and getattr(scene, "prop", ""):
            hand = joints[("arm", 1)][1]
            _prop(ctx, scene.prop, hand[0], hand[1], h, t)
            r = REFERENCE_CHARACTER["hand_diameter"] * h / 2
            ctx.ellipse([hand[0] - r, hand[1] - r, hand[0] + r,
                         hand[1] + r], fill=color + (alpha,))
    if bench:
        _bench(ctx, bench_x, ground_y, fig_h, "front")
        for x, gy, h, color, pose, _joints in draw_front:
            draw_clean_figure(ctx, x, gy, h, color, pose,
                              facing=direction, alpha=alpha, parts="front")

    duration = max(0.5, float(getattr(scene, "duration", 0) or 4.0) + 0.9)
    shots = shot_list(duration, figures=len(idxs), energy=energy)
    scale, cx, cy = camera_at(shots, progress * duration,
                              lambda focus: positions[focus]
                              if 0 <= focus < len(positions) else 540.0)
    max_scale, frame_cx, frame_cy, _l, _r = camera_framing(positions, fig_h)
    if len(idxs) >= 2:
        scale = min(scale, max_scale)
        cx, cy = frame_cx, frame_cy
    scale *= max(0.5, float(zoom or 1.0))
    camera_locked = bool(bench and getattr(scene, "action", "")
                         in ("sit", "sleep", "stand"))
    if bench:
        # Same bench scale in every beat; camera tracks the figure
        # on approach/leave and locks while sitting/standing.
        scale, cy = 1.38, 1040.0
        cx = 540.0 if camera_locked else positions[0]
    img = ctx.finish(width, height, cam_scale=scale, cam_cx=cx, cam_cy=cy)
    # Transform label marks into output design coords for _draw_labels.
    left = clamp(cx - W / (2 * scale), 0, W - W / scale)
    top = clamp(cy - 1920 / (2 * scale), 0, 1920 - 1920 / scale)
    marks = [((x - left) * scale, (y - top) * scale, name, col, a)
             for x, y, name, col, a in marks]
    for info in infos:
        joints = info["joints"]
        def screen_point(point):
            return ((point[0] - left) * scale * width / W,
                    (point[1] - top) * scale * height / 1920.0)
        info["screen"] = {
            "head": screen_point(joints["head"]),
            "shoulder": screen_point(joints["shoulder"]),
            "hip": screen_point(joints["hip"]),
            "sh0": screen_point(joints["shoulders"][0]),
            "sh1": screen_point(joints["shoulders"][1]),
            "hip0": screen_point(joints["hips"][0]),
            "hip1": screen_point(joints["hips"][1]),
            "elbow0": screen_point(joints[("arm", 0)][0]),
            "elbow1": screen_point(joints[("arm", 1)][0]),
            "hand0": screen_point(joints[("arm", 0)][1]),
            "hand1": screen_point(joints[("arm", 1)][1]),
            "knee0": screen_point(joints[("leg", 0)][0]),
            "knee1": screen_point(joints[("leg", 1)][0]),
            "foot0": screen_point(joints[("leg", 0)][1]),
            "foot1": screen_point(joints[("leg", 1)][1]),
        }
        info["head_y_px"] = info["screen"]["head"][1]
        info["x_px"] = info["screen"]["hip"][0]
        if info.get("world_m") is None:
            info["world_x"] = (info["x"] - bench_x) / 130.0
        info["base_y"] = 1920.0 - info["ground_y"]
    bench_info = ({"x": bench_x, "seat_y": ground_y - 0.302 * fig_h,
                   "ground_y": ground_y, "height": fig_h}
                  if bench else None)
    goal = None
    start_screen = None
    boards = []
    if race:
        from tara.stick_growth import race_goal as _race_goal
        goal = _race_goal(outcome)
        state = race_state(story_p, outcome)
        start_screen = {"visible": story_p < 0.12, "world_x": 0.0}
        for to_go in (50, 25, 10):
            boards.append({"to_go_m": to_go,
                           "drawn": abs((goal["finish_m"] - max(
                               state["hero_m"], state["rival_m"]))
                               - to_go) < 12})
        for info in infos:
            if info.get("world_m") is not None:
                info["world_x"] = info["world_m"]
                info["rel_x"] = direction * (info["world_m"] - state["cam_m"])
    finish_screen = ({"visible": False,
                      "leader_to_go_m": finish.get("leader_to_go_m"),
                      "rel_x": direction * (finish.get("finish_m", 0)
                                            - race_state(story_p, outcome)["cam_m"]),
                      "world_x": finish.get("finish_m"),
                      "x_px": ((finish["finish_x"] - left) * scale
                               * width / W),
                      "alpha": 1.0,
                      "hero_crossed": finish.get("hero_crossed"),
                      "rival_crossed": finish.get("rival_crossed"),
                      "stairs_top_step": getattr(scene, "place", "") == "stairs"}
                     if finish else None)
    if finish and finish.get("visible"):
        fx = (finish["finish_x"] - left) * scale
        finish_screen = {"finish_x": fx, "x_px": fx * width / W,
                         "visible": True, "alpha": 1.0,
                         "leader_to_go_m": finish.get("leader_to_go_m"),
                         "banner_rect": (fx - 92 * scale,
                                         (ground_y - 672 - top) * scale,
                                         fx + 92 * scale,
                                         (ground_y - 618 - top) * scale),
                         "banner_rect_px": ((fx - 92 * scale) * width / W,
                                            (ground_y - 672 - top) * scale * height / 1920.0,
                                            (fx + 92 * scale) * width / W,
                                            (ground_y - 618 - top) * scale * height / 1920.0),
                         "winner_crossed": finish.get("winner_crossed"),
                         "hero_crossed": finish.get("hero_crossed"),
                         "rival_crossed": finish.get("rival_crossed"),
                         "rel_x": direction * (finish.get("finish_m", 0)
                                            - race_state(story_p, outcome)["cam_m"]),
                         "world_x": finish.get("finish_m"),
                         "broken": 1.0 if finish.get("winner_crossed") else 0.0,
                         "base_y_px": (ground_y + 18 - top) * scale * height / 1920.0,
                         "top_y_px": (ground_y - 610 - top) * scale * height / 1920.0,
                         "near_post_drawn": False,
                         "stairs_top_step": getattr(scene, "place", "") == "stairs"}
    bench_geo = None
    if bench:
        bench_geo = {"world_x": 0.0, "mobility": "anchored",
                     "screen_x": (bench_x - left) * scale * width / W,
                     "screen_y": (ground_y - 0.302 * fig_h - top)
                     * scale * height / 1920.0,
                     "screen_width_px": 0.96 * fig_h * scale * width / W}
    anchored = []
    place = getattr(scene, "place", "")
    if place in ("street", "village", "city"):
        for kind, spacing in (("street_lamp", 520.0), ("tree", 760.0)):
            for k in range(-2, 8):
                world_x = k * spacing
                anchored.append({"kind": kind, "world_x": world_x,
                                 "screen_x": (540.0 + world_x - cam_d)
                                 * width / W})
    if place == "room":
        anchored.append({"kind": "door", "world_x": 820.0,
                         "screen_x": 820.0 * width / W})
    if place == "stairs":
        anchored.append({"kind": "stairs", "world_x": 540.0,
                         "screen_x": 540.0 * width / W})
    return img, marks, {"figures": infos, "finish": finish,
                        "finish_screen": finish_screen,
                        "bench": bench_info, "bench_geo": bench_geo,
                        "anchored": anchored, "enter": enter,
                        "camera_locked": camera_locked,
                        "entrance_alpha": alpha,
                        "action": infos[0]["action"] if infos else None,
                        "goal": goal, "start_screen": start_screen,
                        "boards": boards,
                        "lanes": lanes,
                        "render_mode": "2_5d", "camera_scale": scale}
