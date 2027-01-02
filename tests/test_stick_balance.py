"""Stick visual balance: stick-first proportions, pose gates,
world-anchored finish, label/banner/caption overlap probes.

Raj rejected the cinematic-3D figures as thick segmented
mannequins with an oversized pan cap, and the finish gantry as
glued to the racers (compressed mapping + pull-back), splitting
the hero, truncating FINISH behind labels.  These gates pin the
stick-first subtle-depth figure and the true world coordinates
so neither can regress, for any cast/story/action.
"""
import unittest

from tara.stick_2_5d import (REFERENCE_CHARACTER, character_audit,
                             near_limb_visibility, render_2_5d_scene)
from tara.stick_figure import Figure, Scene
from tara.stick_growth import (action_pose, caption_chunk,
                               caption_phrases, goal_hud_geometry,
                               label_layout, pose_quality, race_state,
                               render_2_5d_frame, sanitize_pose,
                               tableau_shown)

CAST = [Figure("Maya", color=(214, 48, 49), accessory="cap"),
        Figure("Rival", color=(45, 110, 255), accessory="scarf")]


def race_scene(index=0, count=1, **kw):
    scene = Scene(render_style="2_5d", caption_format="captions_only",
                  captions=True, duration=2.0, figures=[0, 1],
                  scene_index=index, scene_count=count, action="run",
                  place="track", outcome="hero_wins",
                  narration="Steady steps beat a fast start in the race")
    scene.timeline_start = index / count
    scene.timeline_end = (index + 1) / count
    for key, value in kw.items():
        setattr(scene, key, value)
    return scene


def info_at(progress, **kw):
    _img, _marks, info = render_2_5d_scene(
        CAST, race_scene(**kw), 1.6, 288, 512, progress=progress)
    return info


class ProportionGateTests(unittest.TestCase):
    def test_exact_reference_character_ratios(self):
        c = REFERENCE_CHARACTER
        self.assertAlmostEqual(c["head_width"], 1 / 7.5, places=6)
        self.assertEqual(c["torso_diameter"], c["limb_diameter"])
        self.assertLess(c["far_limb_diameter"], c["limb_diameter"])
        self.assertEqual(c["neck_gap"], 0.0)
        self.assertFalse(c["clothing"] or c["accessories"] or c["face"])
        self.assertTrue(character_audit()["ok"], character_audit())

    def test_anatomy_joins_close_up(self):
        for action in ("stand", "run", "walk", "sit"):
            scene = race_scene(action=action, outcome="", figures=[0],
                               place="bench" if action == "sit" else "street")
            _img, _m, info = render_2_5d_scene(
                CAST[:1], scene, 0.7, 288, 512, progress=0.9)
            fig = info["figures"][0]
            J, h = fig["joints"], fig["height"]
            head_bottom = J["head"][1] + REFERENCE_CHARACTER["head_height"] * h / 2
            self.assertLess(abs(head_bottom - J["shoulder"][1]), 0.035 * h,
                            (action, head_bottom, J["shoulder"]))
            for side in (0, 1):
                self.assertLess(abs(J["shoulders"][side][0]
                                    - J["shoulder"][0]), 0.06 * h)
                self.assertLess(abs(J["hips"][side][0] - J["hip"][0]),
                                0.04 * h)
        self.assertLess(REFERENCE_CHARACTER["foot_length"], 0.08)
        self.assertGreater(REFERENCE_CHARACTER["hand_diameter"],
                           REFERENCE_CHARACTER["limb_diameter"])

    def test_measured_body_plan_and_upright_stand(self):
        # Raj cycle: shoulder join/angular arms, long thin legs,
        # hunched stand, plank shoes.  Pin measured proportions.
        from tara.stick_growth import BODY, gait_pose
        self.assertLessEqual(BODY["thigh"] + BODY["shin"], 0.52)
        self.assertGreaterEqual(BODY["torso"], 0.26)
        self.assertLess(BODY["thigh"] + BODY["shin"],
                        1.85 * BODY["torso"])
        stand = action_pose("stand", 0.7)
        self.assertLessEqual(abs(stand.lean), 0.015)
        self.assertLessEqual(abs(stand.head_dx), 0.012)
        self.assertEqual(pose_quality(stand, "stand"), [])
        for action in ("stand", "walk", "run", "sit"):
            scene = race_scene(action=action, outcome="", figures=[0],
                               place="bench" if action == "sit" else "street")
            _img, _m, info = render_2_5d_scene(
                CAST[:1], scene, 0.7, 288, 512, progress=0.9)
            fig = info["figures"][0]
            J, h = fig["joints"], fig["height"]
            for i in (0, 1):
                join = abs(J["shoulders"][i][0] - J["shoulder"][0]) / h
                self.assertLessEqual(join, 0.06, (action, i, join))
        angles = []
        from tara.stick_growth import elbow_angle_deg
        for k in range(32):
            angles.append(elbow_angle_deg(gait_pose(k / 32), 1))
        self.assertGreaterEqual(min(angles), 72)
        self.assertLessEqual(max(angles), 124)
        self.assertGreater(max(angles) - min(angles), 40)

    def test_opposite_shoulder_hip_sides_all_actions(self):
        import math
        for action in ("stand", "walk", "run", "sit", "climb",
                       "jump", "wave", "point", "carry", "think",
                       "water", "talk", "hold"):
            scene = race_scene(action=action, outcome="", figures=[0],
                               place="bench" if action == "sit" else "street")
            _img, _m, info = render_2_5d_scene(
                CAST[:1], scene, 0.7, 288, 512, progress=0.9)
            fig = info["figures"][0]
            J, h = fig["joints"], fig["height"]
            self.assertLess(J["shoulders"][0][0], J["shoulders"][1][0], action)
            self.assertLess(J["hips"][0][0], J["hips"][1][0], action)
            for i in (0, 1):
                upper = math.dist(J["shoulders"][i], J[("arm", i)][0]) / h
                fore = math.dist(J[("arm", i)][0], J[("arm", i)][1]) / h
                thigh = math.dist(J["hips"][i], J[("leg", i)][0]) / h
                shin = math.dist(J[("leg", i)][0], J[("leg", i)][1]) / h
                self.assertTrue(0.10 < upper < 0.22, (action, upper))
                self.assertTrue(0.09 < fore < 0.22, (action, fore))
                self.assertTrue(0.18 < thigh < 0.34, (action, thigh))
                self.assertTrue(0.18 < shin < 0.34, (action, shin))

    def test_near_arm_front_layer_motion_strip(self):
        # Raj: near (right) hand must stay attached/visible while
        # running; far (left) may hide behind the body.  Pixel-probe
        # near shoulder/elbow/hand across a run cycle: bright skin
        # or red sleeve at each joint, never vest-painted-over.
        from tara.stick_figure import Figure, Scene
        cast = [Figure("Hero", color=(214, 48, 49), accessory="cap"),
                Figure("Rival", color=(45, 110, 255),
                       accessory="scarf")]
        for t in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
            scene = Scene(render_style="2_5d", duration=2,
                          figures=[0, 1], scene_index=1, scene_count=4,
                          action="run", place="track",
                          narration="quiet", outcome="hero_wins")
            scene.timeline_start, scene.timeline_end = 0, 1
            img, _m, info = render_2_5d_scene(
                cast, scene, t, 576, 1024, progress=0.45)
            screen = info["figures"][0]["screen"]
            for joint in ("sh1", "elbow1", "hand1"):
                x, y = screen[joint]
                best = max(
                    sum(img.getpixel((int(x + dx), int(y + dy)))[:3])
                    for dx in (-4, 0, 4) for dy in (-4, 0, 4))
                self.assertGreater(best, 300, (t, joint, best))


    def test_near_limb_visibility_every_frame(self):
        # Hard gate all body parts: near shoulder/elbow/hand and
        # knee/ankle pixel-visible front layer in every frame of
        # run/walk/sit/stand; far side may occlude.
        from tara.stick_figure import Figure, Scene
        cast = [Figure("Hero", color=(214, 48, 49), accessory="cap"),
                Figure("Rival", color=(45, 110, 255),
                       accessory="scarf")]
        for action, place in (("run", "track"), ("walk", "street"),
                              ("sit", "bench"), ("stand", "street")):
            for t in (0.0, 0.25, 0.5, 0.75, 1.0, 1.4):
                scene = Scene(render_style="2_5d", duration=2,
                              figures=[0, 1] if action == "run"
                              else [0],
                              scene_index=1, scene_count=4,
                              action=action, place=place,
                              narration="quiet",
                              outcome="hero_wins"
                              if action == "run" else "")
                if action == "run":
                    scene.timeline_start, scene.timeline_end = 0, 1
                img, _m, info = render_2_5d_scene(
                    cast, scene, t, 576, 1024,
                    progress=0.45 if action == "run" else 0.9)
                vis = near_limb_visibility(
                    img, info["figures"][0]["screen"])
                self.assertTrue(vis["near_arm_visible"],
                                (action, t, vis))
                self.assertTrue(vis["near_leg_visible"],
                                (action, t, vis))


    def test_near_arm_depth_plane_outside_near_leg(self):
        # Painter order is the depth contract: far limbs, torso/head,
        # near leg, then near arm frontmost.
        import pathlib
        src = pathlib.Path("tara/stick_2_5d.py").read_text()
        order = [src.index('shoulders[0], *joints[("arm", 0)]'),
                 src.index('_line(ctx, hip, shoulder'),
                 src.index('hips[1], *joints[("leg", 1)]'),
                 src.index('shoulders[1], *joints[("arm", 1)]')]
        self.assertEqual(order, sorted(order))

class PoseGateTests(unittest.TestCase):
    def test_all_actions_pass_gates_varied(self):
        for action in ("run", "walk", "carry", "hold", "climb", "sit",
                       "sleep", "stand", "point", "wave", "think",
                       "talk", "jump", "water"):
            for energy in (0.1, 0.5, 0.95):
                for k in range(24):
                    pose = sanitize_pose(
                        action_pose(action, k * 0.17, energy), action)
                    self.assertEqual(pose_quality(pose, action), [],
                                     (action, energy, k))

    def test_gates_reject_bad_poses(self):
        seated_run = action_pose("run", 0.5, 0.8)
        seated_run.hip_h = 0.30
        seated_run.lean = 0.22
        self.assertTrue(pose_quality(seated_run, "run"))
        slumped_sleep = action_pose("sleep", 0.5)
        slumped_sleep.lean = 0.22
        self.assertTrue(any("reclined" in i
                            for i in pose_quality(slumped_sleep, "sleep")))
        floating_sit = action_pose("sit", 0.5)
        floating_sit.feet = [(0.20, 0.10), (0.27, 0.10)]
        self.assertTrue(pose_quality(floating_sit, "sit"))

    def test_gait_feet_alternate_below_hips(self):
        signs = []
        for k in range(60):
            pose = action_pose("run", k * 0.05, 0.8)
            signs.append(pose.feet[0][0] > pose.feet[1][0])
            self.assertTrue(0.44 <= pose.hip_h <= 0.51)
        self.assertTrue(any(signs) and not all(signs))

    def test_stairs_proportionate_and_feet_on_steps(self):
        scene = race_scene(action="walk", place="stairs", outcome="",
                           figures=[0],
                           narration="He climbed the stairs to the door")
        _img, _m, info = render_2_5d_scene(
            CAST, scene, 1.2, 288, 512, progress=0.55)
        fig = info["figures"][0]
        self.assertEqual(fig["action"], "climb")
        self.assertEqual(fig["pose_issues"], [])
        J = fig["joints"]
        grounds = [J[("leg", 0)][1][1], J[("leg", 1)][1][1]]
        self.assertLessEqual(abs(grounds[0] - grounds[1]), 180)


class WorldAnchorTests(unittest.TestCase):
    def test_linear_world_scale_no_compression(self):
        gaps = []
        for p in (0.1, 0.4, 0.7, 0.9):
            state = race_state(p)
            gaps.append(state["finish_m"] - state["cam_m"])
        self.assertEqual(gaps, sorted(gaps, reverse=True))
        self.assertEqual(info_at(0.05)["start_screen"]["world_x"], 0.0)

    def test_finish_fixed_world_screen_monotonic(self):
        infos = [info_at(p) for p in (0.80, 0.85, 0.90, 0.94, 0.97, 0.99)]
        worlds = [i["finish_screen"]["world_x"] for i in infos]
        self.assertTrue(all(w == worlds[0] for w in worlds), worlds)
        xs = [i["finish_screen"]["x_px"] for i in infos]
        self.assertEqual(xs, sorted(xs, reverse=True), xs)
        starts = [info_at(p)["start_screen"]["world_x"]
                  for p in (0.05, 0.5, 0.94)]
        self.assertEqual(starts, [0.0, 0.0, 0.0])
        self.assertTrue(info_at(0.05)["start_screen"]["visible"])

    def test_crossing_hero_at_fixed_finish_posts_outside_lanes(self):
        info = info_at(0.94)
        fs = info["finish_screen"]
        self.assertAlmostEqual(info["figures"][0]["world_x"],
                               fs["world_x"], delta=0.02)
        self.assertLess(info["figures"][1]["world_x"], fs["world_x"])
        # banner fully inside frame, below HUD, readable alpha
        self.assertGreater(fs["alpha"], 0.9)
        bx0, by0, bx1, by1 = fs["banner_rect"]
        self.assertTrue(0 <= bx0 < bx1 <= 1080, fs["banner_rect"])
        self.assertGreater(by0, 250)          # below HUD goal bar
        hero_head_top = info["figures"][0]["head_y_px"] * 1920 / 512 - 90
        self.assertLess(by1, hero_head_top + 60)

    def test_direction_mirrored_world(self):
        infos = [info_at(p, direction=-1) for p in (0.85, 0.94, 0.99)]
        worlds = [i["finish_screen"]["world_x"] for i in infos]
        self.assertTrue(all(w == worlds[0] > 0 for w in worlds))
        xs = [i["finish_screen"]["x_px"] for i in infos]
        self.assertEqual(xs, sorted(xs), xs)  # approaches from left
        self.assertAlmostEqual(infos[1]["figures"][0]["world_x"], worlds[0], delta=0.02)

    def test_figure_height_balance(self):
        for p in (0.05, 0.25, 0.5, 0.75, 0.94):
            hero = info_at(p)["figures"][0]
            self.assertTrue(0.30 <= hero["height_frac"] <= 0.46,
                            (p, hero["height_frac"]))
            self.assertEqual(hero["pose_issues"], [])


class OverlapProbeTests(unittest.TestCase):
    def test_hud_dots_never_overlap_text(self):
        for k in range(21):
            g = goal_hud_geometry(race_state(k / 20))
            tx0, ty0, tx1, ty1 = g["text_rect"]
            for dx, dy in ((g["hero_x"], g["bar_y"] - 10),
                           (g["rival_x"], g["bar_y"] + 10),
                           (g["flag_x"], g["bar_y"])):
                self.assertFalse(
                    tx0 - g["dot_r"] < dx < tx1 + g["dot_r"]
                    and ty0 - g["dot_r"] < dy < ty1 + g["dot_r"],
                    (k, dx, dy, g["text_rect"]))
            self.assertGreater(g["rect"][1], 304)   # below gap pill

    def test_labels_separated_and_banner_suppression(self):
        marks = [(500, 700, "MAYA", (1, 2, 3)),
                 (530, 710, "RIVAL", (4, 5, 6))]
        placed = label_layout(marks, [170, 190])
        self.assertTrue(all(p[6] for p in placed))
        self.assertGreaterEqual(abs(placed[0][0] - placed[1][0]), 190)
        banner = (400, 560, 700, 640)
        placed = label_layout([(540, 660, "MAYA", (1, 2, 3))], [170],
                              banner_rect=banner)
        # Offset below the banner, never suppressed/removed.
        self.assertTrue(placed[0][6])
        self.assertGreater(placed[0][1] - 34, banner[3])

    def test_caption_never_truncated_mid_phrase(self):
        for text in ("Steady steps beat a fast start in the race",
                     "He looked sideways and slowed down in the race",
                     "Small steps every day grow into a big win"):
            for phrase in caption_phrases(text):
                last = phrase.split()[-1].strip(".,!?").lower()
                self.assertNotIn(last, ("a", "the", "in", "of", "to"),
                                 phrase)
        # Whole cue shown (prefix reveal, complete by 60%, hold):
        # never a tail fragment replacing the line.
        self.assertEqual(
            caption_chunk("Steady steps beat a fast start in the race",
                          0.95),
            "Steady steps beat a fast start in the race")
        self.assertEqual(
            caption_chunk("Steady steps beat a fast start in the race",
                          0.6),
            "Steady steps beat a fast start in the race")
        self.assertEqual(tableau_shown(9, 0.55), 9)
        self.assertEqual(tableau_shown(9, 0.75), 9)

    def test_crossing_banner_pixels_readable(self):
        scene = race_scene(index=4, count=5)
        _img, _m, info = render_2_5d_scene(
            CAST, scene, 1.5, 576, 1024, progress=0.75)
        fs = info["finish_screen"]
        self.assertTrue(fs["visible"] and fs["alpha"] > 0.9)
        img = render_2_5d_frame(CAST, scene, 1.5, 576, 1024,
                                  progress=0.75)
        bx0, by0, bx1, by1 = [int(v) for v in fs["banner_rect_px"]]
        gold = sum(1 for y in range(by0, by1) for x in range(bx0, bx1)
                   if (lambda px: px[0] > 180 and px[1] > 120
                       and px[2] < 120)(img.getpixel((x, y))))
        self.assertGreater(gold, 120)         # FINISH text in plaque


if __name__ == "__main__":
    unittest.main()


class MacBaselineDefectTests(unittest.TestCase):
    """2027-01-01 Mac baseline: soundscape attention at -14.46 LUFS,
    duplicated payoff caption, early finish, hero/rival scale gap."""

    def test_soundscape_verdict_all_metadata_shapes(self):
        from tara.soundscape import (dedupe_attention_reasons,
                                     export_soundscape_verdict)
        shapes = [
            ({"stick_caption_format": "captions_only",
              "stick_render_mode": "growth"}, [],
             {"present": True, "integrated_lufs": -14.46}),
            ({"stick_caption_format": "captions-only",
              "stick_render_mode": "drawn-to-growth"}, [],
             {"present": True, "mean_volume_db": -18,
              "peak_volume_db": -2}),
            ({"caption_format": "captionsOnly"}, [{"music": True}],
             {"present": True, "loudness": {"lufs": "-14.46 LUFS"}}),
            ({}, [{"caption_format": "captions_only",
                   "generation_record": {"params":
                                         {"music_kind": "steady"}}}],
             {"present": True, "mean_volume": -20,
              "max_volume_db": -3}),
            ({"stick_caption_format": "music_only",
              "stick_music": True}, [],
             {"present": True, "integrated_lufs": -14.46}),
        ]
        for manifest, scenes, review in shapes:
            verdict = export_soundscape_verdict(
                manifest, scenes, review, {"status": "not_requested"})
            self.assertEqual(verdict["status"], "verified",
                             (manifest, verdict))
        # genuinely missing/silent audio still flags attention
        bad = export_soundscape_verdict(
            {"stick_caption_format": "captions_only"}, [],
            {"present": False, "status": "missing"},
            {"status": "not_requested"})
        self.assertEqual(bad["status"], "unverified")
        self.assertEqual(
            dedupe_attention_reasons(
                ["soundscape:unverified", "soundscape:unverified",
                 "speech:x", "speech:x"], "verified"),
            ["speech:x"])
        self.assertEqual(
            dedupe_attention_reasons(
                ["soundscape:unverified"] * 2, "unverified"),
            ["soundscape:unverified"])

    def test_caption_duplicate_payoff_merged(self):
        from tara.stick_growth import caption_cue_schedule
        texts = ["He ran fast at the start",
                 "Then he looked sideways",
                 "Steady steps kept going",
                 "Consistency wins over speed in the end.",
                 "Consistency wins over speed in the end."]
        schedule = caption_cue_schedule(texts, 5, 10.0)
        # One distinct payoff cue spanning two scenes (per-scene
        # entries share cue_index/cue timing, revealed once).
        payoff = [e for e in schedule if e["text"] == texts[-1]]
        self.assertEqual(len({e["cue_index"] for e in payoff}), 1)
        self.assertEqual(schedule[-1]["scenes"], 2)
        self.assertEqual(len(schedule), 5)
        self.assertAlmostEqual(schedule[-1]["end"], 10.0, places=2)
        self.assertGreater(schedule[-1]["cue_duration"],
                           schedule[0]["cue_duration"])

    def test_finish_enters_only_when_camera_close(self):
        for p in (0.05, 0.25, 0.5, 0.65, 0.75):
            fs = info_at(p)["finish_screen"]
            self.assertGreater(fs["leader_to_go_m"], 15, p)
            self.assertFalse(fs["visible"], (p, fs))
        near = info_at(0.9)["finish_screen"]
        self.assertLess(near["leader_to_go_m"], 15)
        self.assertTrue(near["visible"])
        # hero at ~65 m is nowhere near the checker strip
        info = info_at(0.85)
        self.assertGreater(
            info["finish_screen"]["world_x"]
            - info["figures"][0]["world_x"], 8)
        # start line only beside racers at the opening
        self.assertTrue(info_at(0.05)["start_screen"]["visible"])
        self.assertFalse(info_at(0.25)["start_screen"]["visible"])

    def test_lane_screen_scale_equalised(self):
        for p in (0.05, 0.25, 0.5, 0.75, 0.85, 0.94, 0.99):
            hs = [f["height_frac"] for f in info_at(p)["figures"]]
            diff = abs(hs[0] - hs[1]) / max(hs)
            self.assertLessEqual(diff, 0.06, (p, hs))


class CharacterQualityAuditTests(unittest.TestCase):
    def test_audit_all_actions_no_default_accessories(self):
        for action in ("stand", "walk", "run", "sit", "climb", "jump"):
            scene = race_scene(action=action, outcome="", figures=[0],
                               place="bench" if action == "sit" else "street")
            _img, _m, info = render_2_5d_scene(
                CAST[:1], scene, 0.7, 288, 512, progress=0.9)
            audit = info["figures"][0]["character_audit"]
            self.assertTrue(audit["ok"], (action, audit))
            self.assertFalse(audit["metrics"]["clothing"])
            self.assertFalse(audit["metrics"]["accessories"])
            self.assertFalse(audit["metrics"]["face"])

    def test_render_info_carries_character_audit(self):
        info = info_at(0.45)
        for fig in info["figures"]:
            self.assertTrue(fig["character_audit"]["ok"], fig)


class MeasuredGaitGateTests(unittest.TestCase):
    def test_hands_opposite_never_cross_hips_proportionate(self):
        from tara.stick_growth import gait_audit
        for walk in (False, True):
            for speed in (0.4, 0.7, 1.0):
                audit = gait_audit(walk=walk, speed=speed)
                self.assertTrue(audit["ok"], audit)
                self.assertGreater(audit["opposite_phase"], 0)
                self.assertLessEqual(audit["hand_span"], 0.46)
                self.assertGreaterEqual(audit["hip_h_range"][0], 0.44)
                self.assertLessEqual(audit["hip_h_range"][1], 0.51)

    def test_moonwalk_detected_and_planted_passes(self):
        from tara.stick_growth import gait_audit, gait_cycle_travel
        bad = gait_audit(walk=True, speed=0.6, body_speed=1.35,
                         cycle_hz=0.77)
        self.assertFalse(bad["ok"])
        self.assertGreater(bad["moonwalk_ratio"], 0.15)
        good = gait_audit(
            walk=True, speed=0.6,
            body_speed=gait_cycle_travel(0.6, walk=True) * 0.77,
            cycle_hz=0.77)
        self.assertTrue(good["ok"], good)
        self.assertEqual(good["moonwalk_ratio"], 0.0)
