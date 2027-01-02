"""Temporal/layering defects (Raj 1 Jan): head before body, bench
moving with the character / while sitting, bench slicing legs.

Generic gates for every story/prop/style:
- whole-character entrance: one alpha/offset per figure (head,
  torso, limbs, accessory, label, shadow appear together);
- anchored props: fixed world coordinates, screen motion is
  camera parallax only, sitting camera locked (bench still);
- sitting contact/occlusion: hip on seat, thighs/shins in front
  of seat/legs, backrest behind torso;
- mobility classification: anchored default, movable only on an
  explicit story action, ambient natural motion only.
"""
import math
import pathlib
import unittest

from tara.stick_2_5d import render_2_5d_scene

BENCH_WORLD_X = 0.0
from tara.stick_figure import Figure, Scene
from tara.stick_growth import (action_pose, apply_brief_semantics,
                               caption_chunk,
                               classify_mobility, parse_brief_semantics,
                               scene_mobility)

CAST = [Figure("Hero", color=(214, 48, 49), accessory="cap"),
        Figure("Rival", color=(45, 110, 255), accessory="scarf")]
BENCH_BRIEF = ("the figure walks in, sits down on a street bench "
               "and rests, then stands up from the bench and walks "
               "away down the street")


def make_scene(**kw):
    scene = Scene(render_style="2_5d", duration=2.0, figures=[0],
                  scene_index=1, scene_count=4,
                  narration="A quiet moment.")
    for key, value in kw.items():
        setattr(scene, key, value)
    return scene


def bench_frame(index, progress, t=1.0, width=288, height=512):
    beats = parse_brief_semantics(BENCH_BRIEF)
    scene = make_scene(scene_index=index)
    apply_brief_semantics(scene, beats, index, 4)
    return render_2_5d_scene(CAST[:1], scene, t, width, height,
                                    progress=progress)


class EntranceTests(unittest.TestCase):
    def test_part_alpha_equal_at_entrance(self):
        # Whole figure opaque from frame one; head/body/labels share
        # one alpha, so no head-before-body entrance is possible.
        for progress in (0.0, 0.02, 0.1, 0.5):
            scene = make_scene(scene_index=0, figures=[0, 1],
                               action="walk", place="street")
            _img, marks, info = render_2_5d_scene(
                CAST, scene, progress, 288, 512, progress=progress)
            self.assertEqual(info["enter"], 1.0)
            self.assertEqual([f["alpha"] for f in info["figures"]],
                             [255, 255])
            self.assertEqual([m[4] for m in marks], [255, 255])

    def test_entrance_multiple_figures_label_alpha_sync(self):
        prev_x = None
        for t in (0.0, 0.1, 0.2, 0.3, 0.4, 0.55):
            scene = make_scene(scene_index=0, figures=[0, 1],
                               action="walk", place="street")
            _img, marks, info = render_2_5d_scene(
                CAST, scene, t, 288, 512, progress=0.1)
            alphas = [f["alpha"] for f in info["figures"]]
            self.assertEqual(alphas[0], alphas[1])
            self.assertEqual([m[4] for m in marks], alphas)
            x = info["figures"][0]["x_px"]
            if prev_x is not None:
                self.assertLess(abs(x - prev_x), 42, (t, x, prev_x))
            prev_x = x
        self.assertEqual(alphas, [255, 255])

    def test_no_entrance_replay_after_first_scene(self):
        scene = make_scene(scene_index=2, action="walk", place="street")
        _img, _marks, info = render_2_5d_scene(
            CAST[:1], scene, 0.05, 288, 512, progress=0.02)
        self.assertEqual(info["figures"][0]["alpha"], 255)


class AnchoredBenchTests(unittest.TestCase):
    def test_bench_world_constant_and_sitting_still(self):
        screens = []
        for index in range(4):
            for progress in (0.0, 0.25, 0.5, 0.75, 1.0):
                _img, _m, info = bench_frame(index, progress,
                                             t=0.5 + progress)
                geo = info["bench_geo"]
                self.assertEqual(geo["world_x"], BENCH_WORLD_X)
                self.assertEqual(geo["mobility"], "anchored")
                if index in (1, 2):      # sit / stand: locked camera
                    screens.append((geo["screen_x"], geo["screen_y"]))
                    self.assertTrue(info["camera_locked"])
        for screen in screens:
            self.assertAlmostEqual(screen[0], screens[0][0], delta=0.01)
            self.assertAlmostEqual(screen[1], screens[0][1], delta=0.01)

    def test_walk_away_bench_recedes_figure_leaves(self):
        bench_xs, fig_worlds = [], []
        for progress in (0.0, 0.33, 0.66, 1.0):
            _img, _m, info = bench_frame(3, progress)
            bench_xs.append(info["bench_geo"]["screen_x"])
            fig_worlds.append(info["figures"][0]["world_x"])
            self.assertEqual(info["bench_geo"]["world_x"],
                             BENCH_WORLD_X)
        # Bench screen-x monotonic toward the edge (camera parallax
        # only); figure world-x monotonic away from the bench.
        self.assertEqual(bench_xs, sorted(bench_xs, reverse=True))
        self.assertEqual(fig_worlds, sorted(fig_worlds))
        self.assertLess(bench_xs[-1], 60)        # exiting frame edge
        self.assertGreater(fig_worlds[-1], 2.0)

    def test_approach_and_matched_cuts(self):
        _i, _m, approach_end = bench_frame(0, 1.0)
        _i, _m, sit = bench_frame(1, 0.0)
        _i, _m, stand = bench_frame(2, 1.0)
        _i, _m, leave_start = bench_frame(3, 0.0)
        for a, b in ((approach_end, sit), (stand, leave_start)):
            self.assertAlmostEqual(a["bench_geo"]["screen_x"],
                                   b["bench_geo"]["screen_x"], delta=1.0)
            self.assertAlmostEqual(a["figures"][0]["world_x"],
                                   b["figures"][0]["world_x"], delta=0.05)
        _i, _m, approach_start = bench_frame(0, 0.0)
        self.assertLess(approach_start["figures"][0]["world_x"], -2.0)
        self.assertGreater(approach_start["bench_geo"]["screen_x"],
                           sit["bench_geo"]["screen_x"])


class SittingOcclusionTests(unittest.TestCase):
    def test_hip_seat_contact_and_leg_geometry(self):
        _img, _m, info = bench_frame(1, 0.9, width=576, height=1024)
        fig = info["figures"][0]
        J = fig["joints"]
        seat_y = info["bench"]["seat_y"]
        self.assertAlmostEqual(J["hip"][1], seat_y, delta=45)
        for side in (0, 1):
            knee, foot = J[("leg", side)]
            self.assertAlmostEqual(foot[1], fig["ground_y"], delta=35)
            self.assertGreater(knee[0], J["hip"][0] + 40)
            shin_deg = math.degrees(math.atan2(
                abs(knee[0] - foot[0]), max(1.0, foot[1] - knee[1])))
            self.assertLess(shin_deg, 35, (side, shin_deg))

    def test_thigh_shin_pixels_in_front_of_bench(self):
        img, _m, info = bench_frame(1, 0.9, width=576, height=1024)
        screen = info["figures"][0]["screen"]
        mid = lambda a, b: (int((a[0] + b[0]) / 2),
                            int((a[1] + b[1]) / 2))
        for part in (mid(screen["hip"], screen["knee1"]),
                     mid(screen["knee1"], screen["foot1"])):
            px = img.getpixel(part)
            # Leg/shorts in front: bright shin or red shorts,
            # never bench wood/iron slicing across it.
            self.assertTrue(sum(px) > 330 or px[0] > px[1] + 40,
                            (part, px))
        # Seat slat visible away from the figure is bench wood.
        geo = info["bench_geo"]
        px = img.getpixel((int(geo["screen_x"] - 70),
                           int(geo["screen_y"])))
        self.assertGreater(px[0], px[2], px)


class AnchoredSetTests(unittest.TestCase):
    def test_street_lamp_tree_pass_by_parallax(self):
        tracks = {}
        for t in (0.5, 1.5, 2.5, 3.5):
            scene = make_scene(action="walk", place="street")
            _img, _m, info = render_2_5d_scene(
                CAST[:1], scene, t, 288, 512, progress=0.5)
            for obj in info["anchored"]:
                if obj["kind"] in ("street_lamp", "tree"):
                    tracks.setdefault((obj["kind"], obj["world_x"]),
                                      []).append(obj["screen_x"])
        long_tracks = [v for v in tracks.values() if len(v) >= 3]
        self.assertTrue(long_tracks, tracks)
        for screens in long_tracks:
            # Same world object: screen moves only with the camera.
            self.assertEqual(screens, sorted(screens, reverse=True))

    def test_room_door_and_stairs_anchored(self):
        door_screens = []
        for progress in (0.0, 0.5, 1.0):
            scene = make_scene(action="stand", place="room")
            _img, _m, info = render_2_5d_scene(
                CAST[:1], scene, 1.0 + progress, 288, 512,
                progress=progress)
            door = [o for o in info["anchored"]
                    if o["kind"] == "door"][0]
            door_screens.append((door["world_x"], door["screen_x"]))
        self.assertEqual(len({d[0] for d in door_screens}), 1)
        self.assertAlmostEqual(door_screens[0][1], door_screens[-1][1],
                               delta=0.01)
        stair_worlds, base_ys = set(), []
        for progress in (0.1, 0.5, 0.9):
            scene = make_scene(action="walk", place="stairs",
                               narration="He climbs the staircase.")
            _img, _m, info = render_2_5d_scene(
                CAST[:1], scene, 1.0, 288, 512, progress=progress)
            stairs = [o for o in info["anchored"]
                      if o["kind"] == "stairs"][0]
            stair_worlds.add(stairs["world_x"])
            base_ys.append(info["figures"][0]["base_y"])
        self.assertEqual(len(stair_worlds), 1)
        self.assertEqual(base_ys, sorted(base_ys))

    def test_finish_world_constant(self):
        worlds = set()
        for progress in (0.3, 0.6, 0.9):
            scene = make_scene(scene_index=3, scene_count=5,
                               action="run", place="track",
                               figures=[0, 1], outcome="hero_wins")
            _img, _m, info = render_2_5d_scene(
                CAST, scene, 1.0, 288, 512, progress=progress)
            worlds.add(info["finish_screen"]["world_x"])
        self.assertEqual(len(worlds), 1)


class MobilityTests(unittest.TestCase):
    def mob(self, text, **kw):
        return {k: v["mobility"]
                for k, v in classify_mobility(text, **kw).items()}

    def test_anchored_default(self):
        self.assertEqual(self.mob("sits on a bench")["bench"],
                         "anchored")
        self.assertEqual(self.mob("walks past a tree and a street "
                                  "lamp")["tree"], "anchored")
        self.assertEqual(self.mob("stands by the door")["door"],
                         "anchored")
        self.assertEqual(self.mob("ball on the ground")["ball"],
                         "anchored")

    def test_movable_only_on_explicit_action(self):
        self.assertEqual(self.mob("pushes the bench across the "
                                  "street")["bench"], "movable")
        self.assertEqual(self.mob("pulls the chair out")["chair"],
                         "movable")
        opened = self.mob("opens the door and walks in")
        self.assertEqual(opened["door"], "movable")
        self.assertEqual(opened["door_frame"], "anchored")
        self.assertEqual(self.mob("kicks the ball")["ball"], "movable")
        self.assertEqual(self.mob("holds an umbrella")["umbrella"],
                         "movable")
        self.assertEqual(self.mob("drives the car")["vehicle"],
                         "movable")
        self.assertEqual(self.mob("car parked by the house")["vehicle"],
                         "anchored")

    def test_immovable_and_ambient(self):
        # A tree/building never translates, whatever the verb.
        self.assertEqual(self.mob("pushes the tree")["tree"],
                         "anchored")
        self.assertEqual(self.mob("moves the building")["building"],
                         "anchored")
        amb = self.mob("leaves sway and clouds drift over the river")
        self.assertEqual(amb["leaves"], "ambient")
        self.assertEqual(amb["clouds"], "ambient")

    def test_planner_mobility_field(self):
        beats = parse_brief_semantics(BENCH_BRIEF)
        for index in range(4):
            scene = make_scene(scene_index=index)
            apply_brief_semantics(scene, beats, index, 4)
            self.assertEqual(scene.mobility["bench"]["mobility"],
                             "anchored")
        scene = make_scene(action="carry", place="street",
                           prop="umbrella",
                           narration="She carries an umbrella.")
        mob = scene_mobility(scene)
        self.assertEqual(mob["umbrella"]["mobility"], "movable")
        self.assertEqual(mob["street_lamp"]["mobility"], "anchored")
        self.assertEqual(mob["tree"]["mobility"], "anchored")


class MacBaselineTests(unittest.TestCase):
    def test_caption_whole_cue_from_start(self):
        # Mac 7fc2afa fragments: "Consistency beats" / "A quiet".
        for cue in ("Consistency beats speed in every race.",
                    "A quiet moment on a busy street."):
            for progress in (0.0, 0.05, 0.2, 0.5, 1.0):
                self.assertEqual(caption_chunk(cue, progress), cue)

    def test_bench_scale_constant_across_scenes(self):
        widths = {}
        for index, progress in ((0, 1.0), (1, 0.0), (1, 0.5),
                                (1, 1.0), (2, 0.5), (3, 0.0)):
            _img, _m, info = bench_frame(index, progress)
            widths[(index, progress)] = \
                info["bench_geo"]["screen_width_px"]
        vals = list(widths.values())
        self.assertLess(max(vals) - min(vals), 1.0, widths)

    def test_ui_soundscape_note_aligns_with_verdict(self):
        src = pathlib.Path(
            "frontend/src/NewVideoPage.tsx").read_text()
        self.assertIn("status === 'verified'", src)
        self.assertIn("Scene sounds verified.", src)


if __name__ == "__main__":
    unittest.main()


class RemainingDefectTests(unittest.TestCase):
    """Mac 5f60376 self-review: ghost entrance, semi-seated bench
    transition, ground colour shift, race overlap / finish pole."""

    def test_entrance_opaque_from_first_frame(self):
        for t in (0.0, 0.1, 0.2, 0.4):
            scene = make_scene(scene_index=0, figures=[0, 1],
                               action="run", place="track",
                               outcome="hero_wins",
                               narration="Steady steps win the race")
            scene.timeline_start, scene.timeline_end = 0.0, 1.0
            _img, marks, info = render_2_5d_scene(
                CAST, scene, t, 288, 512, progress=0.02)
            self.assertEqual([f["alpha"] for f in info["figures"]],
                             [255, 255], t)
            self.assertEqual([m[4] for m in marks], [255, 255], t)
            self.assertEqual(info["enter"], 1.0)

    def test_bench_transition_short_and_floor_contact(self):
        for index, seated in ((1, True), (2, False)):
            for progress in (0.0, 0.28, 0.9):
                _img, _m, info = bench_frame(index, progress)
                fig = info["figures"][0]
                J = fig["joints"]
                for side in (0, 1):
                    foot = J[("leg", side)][1]
                    self.assertAlmostEqual(foot[1], fig["ground_y"],
                                           delta=45,
                                           msg=(index, progress, side))
                if progress >= 0.28:
                    if seated:
                        self.assertAlmostEqual(
                            J["hip"][1], info["bench"]["seat_y"], delta=45)
                    else:
                        self.assertLess(J["hip"][1],
                                        info["bench"]["seat_y"] - 80)

    def test_warm_grade_does_not_repaint_ground(self):
        pixels = []
        for warm in (0.0, 1.0):
            beats = parse_brief_semantics(BENCH_BRIEF)
            scene = make_scene(scene_index=3)
            apply_brief_semantics(scene, beats, 3, 4)
            img, _m, _info = render_2_5d_scene(
                CAST[:1], scene, 1.0, 576, 1024, progress=0.9,
                warm=warm)
            pixels.append(img.getpixel((80, 850)))
        delta = sum(abs(a - b) for a, b in zip(*pixels))
        self.assertLess(delta, 60, pixels)   # lighting tint only

    def _race_info(self, progress):
        scene = make_scene(scene_index=0, scene_count=1, figures=[0, 1],
                           action="run", place="track",
                           outcome="hero_wins",
                           narration="Steady steps beat a fast start")
        scene.timeline_start, scene.timeline_end = 0.0, 1.0
        return render_2_5d_scene(CAST, scene, 1.6, 576, 1024,
                                        progress=progress)

    def test_race_pass_heads_separated(self):
        _img, _m, info = self._race_info(0.75)
        hero, rival = info["figures"]
        dist = math.hypot(hero["x_px"] - rival["x_px"],
                          hero["head_y_px"] - rival["head_y_px"])
        self.assertGreater(dist, 55, (hero, rival))
        self.assertGreater(abs(hero["x_px"] - rival["x_px"]), 20)

    def test_finish_hero_not_sliced_by_near_pole(self):
        _img, _m, info = self._race_info(0.97)
        self.assertFalse(info["finish_screen"]["near_post_drawn"])
        # Winner past the line, rival short of it, both in frame.
        hero, rival = info["figures"]
        self.assertGreater(hero["x_px"], rival["x_px"] + 150)
