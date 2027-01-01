"""3D cinematic stick renderer + caption pacing + soundscape verdict."""
import math
import unittest

from tara.soundscape import verify_soundscape
from tara.stick_cinematic3d import (Camera, Canvas, capsule, draw_figure3d,
                                   entrance_factor, joints3d,
                                   render_cinematic3d_scene, set_kind,
                                   _bench_back, _bench_front)
from tara.stick_figure import Figure, Scene, render_frame
from tara.stick_growth import (action_pose, caption_chunk,
                               caption_cue_schedule, hud_counter_values,
                               hud_gap_label, outcome_record, render_poster)

CAST = [Figure("Maya", color=(214, 48, 49), accessory="cap"),
        Figure("Rival", color=(45, 110, 255), accessory="scarf")]


def make_scene(**kw):
    scene = Scene(render_style="growth", caption_format="captions_only",
                  captions=True, duration=4.0, figures=[0, 1],
                  scene_index=1, scene_count=5)
    for key, value in kw.items():
        setattr(scene, key, value)
    return scene


def render_info(scene, t=1.6, progress=0.45):
    return render_cinematic3d_scene(CAST, scene, t, 288, 512,
                                    progress=progress)


class SetKindTests(unittest.TestCase):
    def test_literal_vs_metaphor(self):
        # metaphor steps: flat track (race outcome), never a staircase
        self.assertEqual(set_kind(make_scene(
            narration="Steady steps beat a fast start", action="walk",
            place="village")), "track")
        self.assertEqual(set_kind(make_scene(
            narration="Small steps every day grow quietly", action="walk",
            place="village")), "street")
        self.assertEqual(set_kind(make_scene(
            narration="He climbed the stairs to the door", action="walk",
            place="stairs")), "stairs")           # literal stairs
        self.assertEqual(set_kind(make_scene(
            narration="She sprinted on the track to the finish line",
            action="run", place="track")), "track")
        self.assertEqual(set_kind(make_scene(
            narration="At home she pointed at the window", action="point",
            place="house")), "room")
        self.assertEqual(set_kind(make_scene(
            narration="She walked through the city", action="walk",
            place="city")), "street")
        self.assertEqual(set_kind(make_scene(
            narration="He rested by the river", action="sit",
            place="river")), "plain")

    def test_crowd_only_on_track(self):
        _img, _marks, info = render_info(make_scene(
            narration="The race on the track", action="run",
            place="track", outcome="hero_wins"))
        self.assertTrue(info["crowd"])
        for scene in (make_scene(narration="City walk", action="walk",
                                 place="city", figures=[0]),
                      make_scene(narration="At home", action="point",
                                 place="house", figures=[0]),
                      make_scene(narration="Steady steps keep going",
                                 action="walk", place="village",
                                 figures=[0])):
            _img, _marks, info = render_info(scene)
            self.assertFalse(info["crowd"], info["set_kind"])


class PoseJointTests(unittest.TestCase):
    def test_sit_knees_forward_feet_on_ground(self):
        pose = action_pose("sit", 0.5)
        pose.hip_h = 0.302
        J = joints3d(pose, 0.0, 0.0)
        for i in (0, 1):
            self.assertGreater(J[f"knee{i}"][0], J["hip"][0] + 0.15)
            self.assertLess(J[f"foot{i}"][1], 0.10)      # feet grounded
            self.assertGreater(J[f"knee{i}"][1], J[f"foot{i}"][1])
        self.assertAlmostEqual(J["hip"][1], 0.302 * 1.82, places=2)

    def test_stand_and_run_joint_sanity(self):
        for action in ("stand", "run", "walk", "point", "wave", "think",
                       "sleep", "carry"):
            J = joints3d(action_pose(action, 0.7, 0.8), 0.0, 0.0)
            self.assertGreater(J["head"][1], J["shoulder"][1], action)
            self.assertGreater(J["shoulder"][1], J["hip"][1], action)
            for i in (0, 1):
                thigh = math.dist(J["hip"], J[f"knee{i}"])
                shin = math.dist(J[f"knee{i}"], J[f"foot{i}"])
                self.assertAlmostEqual(thigh, 0.285 * 1.82, delta=0.03)
                self.assertAlmostEqual(shin, 0.285 * 1.82, delta=0.03)
                self.assertGreaterEqual(J[f"foot{i}"][1], 0.02, action)
                # elbow never fold-collapses or hyperextends
                upper = math.dist(J[f"sh{i}"], J[f"elbow{i}"])
                fore = math.dist(J[f"elbow{i}"], J[f"hand{i}"])
                self.assertAlmostEqual(upper, 0.175 * 1.82, delta=0.03)
                self.assertAlmostEqual(fore, 0.165 * 1.82, delta=0.03)


class DepthOrderTests(unittest.TestCase):
    def _cam(self):
        return Camera((-0.55, 1.4, -4.6), (0.12, 1.02, 0.4), 288, 512)

    def test_front_capsule_occludes_back_prop(self):
        cv = Canvas(288, 512, (10, 14, 26), (22, 30, 50))
        cam = self._cam()
        capsule(cv, cam, (0, 0.4, 0.6), (0, 1.4, 0.6), 0.16,
                (200, 40, 40))                       # back prop
        capsule(cv, cam, (0, 0.4, -0.6), (0, 1.4, -0.6), 0.16,
                (245, 246, 248))                     # front figure limb
        p = cam.project((0, 0.9, -0.6))
        r, g, b = cv.img.convert("RGB").getpixel((int(p[0]), int(p[1])))
        self.assertGreater(r, 170)
        self.assertGreater(g, 170)                   # white, not red

    def test_bench_front_slat_occludes_thigh(self):
        cv = Canvas(288, 512, (10, 14, 26), (22, 30, 50))
        cam = self._cam()
        _bench_back(cv, cam, 0.0, 0.0)
        pose = action_pose("sit", 0.5)
        pose.hip_h = 0.302
        J = joints3d(pose, 0.0, 0.0)
        draw_figure3d(cv, cam, J, (245, 246, 248), token=(214, 48, 49))
        _bench_front(cv, cam, 0.0, 0.0)
        # probe on the front slat, left of the sitter's thigh line
        p = cam.project((-0.75, 0.46, -0.24))
        r, g, b = cv.img.convert("RGB").getpixel((int(p[0]), int(p[1])))
        self.assertGreater(r, g)                     # wood, warm
        self.assertGreater(g, b)
        self.assertLess(r, 190)                      # not white thigh


class ContinuityTests(unittest.TestCase):
    def test_entrance_bounded_no_pop(self):
        factors = [entrance_factor(t / 24, 0) for t in range(0, 25)]
        self.assertEqual(factors[0], 0.0)
        self.assertEqual(factors[-1], 1.0)
        for a, b in zip(factors, factors[1:]):
            self.assertLessEqual(b - a, 0.12)        # bounded per frame
        self.assertEqual(entrance_factor(0.0, 1), 1.0)   # persists at cuts

    def test_figure_alpha_and_position_continuous(self):
        scene = make_scene(narration="The race", action="run",
                           place="track", outcome="hero_wins",
                           scene_index=0, scene_count=1)
        prev = None
        for k in range(0, 20):
            _img, _m, info = render_cinematic3d_scene(
                CAST, scene, k / 24, 288, 512, progress=k / 200)
            fig = info["figures"][0]
            if prev is not None:
                self.assertLessEqual(abs(fig["alpha"] - prev["alpha"]), 32)
                self.assertLessEqual(abs(fig["x_px"] - prev["x_px"]), 26)
            prev = fig


class ClothingAndHudTests(unittest.TestCase):
    def test_clothing_token_colour_present(self):
        for accessory in ("cap", "scarf", "band", "glasses"):
            cast = [Figure("Maya", color=(214, 48, 49),
                           accessory=accessory)]
            scene = make_scene(narration="She stood and thought",
                               action="think", place="village",
                               figures=[0])
            img, _m, _info = render_cinematic3d_scene(
                cast, scene, 1.6, 288, 512, progress=0.45)
            reds = sum(1 for px in img.getdata()
                       if px[0] > 110 and px[0] > px[1] + 45
                       and px[0] > px[2] + 45)
            self.assertGreater(reds, 60, accessory)

    def test_hud_gap_caption_outcome_unchanged(self):
        scene = make_scene(narration="Steady steps beat a fast start",
                           action="run", place="track",
                           outcome="hero_wins", scene_index=4)
        scene._hud_progress = 0.9
        vals, unit = hud_counter_values(scene, 3.0, 4, 5)
        label = hud_gap_label(["MAYA", "RIVAL"], vals, unit)
        self.assertIn(f"+{abs(vals[0] - vals[1])}", label)
        self.assertTrue(caption_chunk(scene.narration, 0.2))
        record = outcome_record(scene, 4, 5, progress=1.0)
        self.assertTrue(record["hero_ahead"], record)
        img = render_frame(CAST, scene, 1.6, 288, 512, progress=0.6)
        self.assertEqual(img.size, (288, 512))
        poster = render_poster(CAST, scene, "Steady steps win",
                               "Tiny Stories. Big Motivation.")
        self.assertEqual(poster.size, (1080, 1920))


class CaptionPacingTests(unittest.TestCase):
    TEXTS = ["He ran fast at the start",
             "Then he looked sideways and slowed down",
             "Steady steps kept going every day",
             "He passed his tired rival",
             "He wins the race today"]

    def test_one_per_scene_total_preserved_no_payoff_compression(self):
        for scene_count, total in ((5, 10.0), (5, 15.0), (3, 10.0),
                                   (7, 14.0), (2, 8.0), (1, 6.0),
                                   (5, 30.0), (4, 12.0)):
            schedule = caption_cue_schedule(self.TEXTS, scene_count, total)
            self.assertEqual(len(schedule), scene_count)
            self.assertAlmostEqual(schedule[-1]["end"], total, places=2)
            starts = [e["start"] for e in schedule]
            self.assertEqual(starts, sorted(starts))
            durations = [e["duration"] for e in schedule]
            # payoff cue is never the compressed runt of the schedule
            self.assertGreaterEqual(durations[-1],
                                    0.6 * max(durations),
                                    (scene_count, total, durations))
            if total / scene_count >= 2.0:
                self.assertTrue(all(d >= 1.2 for d in durations),
                                (scene_count, total, durations))

    def test_proportional_to_word_count(self):
        schedule = caption_cue_schedule(
            ["Short one", "A much longer caption line with many words "
                          "to read carefully today"], 2, 12.0)
        self.assertGreater(schedule[1]["duration"],
                           schedule[0]["duration"] * 1.4)

    def test_payoff_complete_before_end_with_hold(self):
        schedule = caption_cue_schedule(self.TEXTS, 5, 10.0)
        final = schedule[-1]
        self.assertGreaterEqual(final["duration"], 1.4)
        self.assertLess(final["start"], 10.0 - 1.4)


class SoundscapeVerdictTests(unittest.TestCase):
    def test_captions_only_music_verified_at_measured_lufs(self):
        verdict = verify_soundscape(
            "captions_only", True,
            {"present": True, "integrated_lufs": -14.39})
        self.assertEqual(verdict["status"], "verified")

    def test_music_only_verified_mean_peak(self):
        verdict = verify_soundscape(
            "music_only", True,
            {"present": True, "mean_volume_db": -18.0,
             "peak_volume_db": -1.5})
        self.assertEqual(verdict["status"], "verified")

    def test_wordless_missing_or_silent_flagged(self):
        self.assertEqual(verify_soundscape(
            "captions_only", False,
            {"present": True, "integrated_lufs": -14.0})["status"],
            "unverified")
        self.assertEqual(verify_soundscape(
            "captions_only", True, {"present": False})["status"],
            "unverified")
        self.assertEqual(verify_soundscape(
            "music_only", True,
            {"present": True, "mean_volume_db": -60.0,
             "peak_volume_db": -55.0})["status"], "unverified")
        self.assertEqual(verify_soundscape(
            "captions_only", True,
            {"present": True, "integrated_lufs": -30.0})["status"],
            "unverified")

    def test_narration_verifies_through_speech(self):
        audio = {"present": True, "mean_volume_db": -20.0,
                 "peak_volume_db": -2.0}
        self.assertEqual(verify_soundscape(
            "narration", False, audio,
            {"status": "verified"})["status"], "verified")
        self.assertEqual(verify_soundscape(
            "narration", False,
            {"present": True, "mean_volume_db": -60.0,
             "peak_volume_db": -55.0},
            {"status": "verified"})["status"], "unverified")
        self.assertEqual(verify_soundscape(
            "narration", False, audio,
            {"status": "mismatch"})["status"], "unverified")


if __name__ == "__main__":
    unittest.main()
