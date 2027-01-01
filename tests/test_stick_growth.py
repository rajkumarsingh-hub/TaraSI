"""Drawn to Growth port: generic engine, score, formats, wiring."""
import math
import tempfile
import unittest
import wave
from pathlib import Path

from tara.stick_figure import plan_scenes, render_frame, render_mode
from tara.stick_growth import (bpm_for_energy, canonical_caption_settings,
                               caption_chunk, caption_format, caption_lines,
                               camera_at, counter_value, elbow_angle_deg,
                               format_has_captions, format_has_voice,
                               gait_pose, mix_score, render_poster,
                               render_score, scene_energy, scene_theme,
                               score_plan, shot_list)
from tara.video_text_check import _adjudicate, text_check_policy

BRIEF = ("Maya runs fast in the big race. She slows down, tired and sad. "
         "She rises and runs again to win. She rests calm and happy at home.")


def growth_scenes(fmt="captions_only"):
    cast, scenes = plan_scenes(BRIEF, "multiple", count=2,
                               names=["Maya", "Rival"])
    for i, scene in enumerate(scenes):
        scene.render_style = "growth"
        scene.scene_index = i
        scene.scene_count = len(scenes)
        scene.duration = 4.0
        scene.caption_format = fmt
        scene.captions = format_has_captions(fmt)
    return cast, scenes


class GaitTests(unittest.TestCase):
    def test_elbow_near_ninety_through_sprint(self):
        angles = [elbow_angle_deg(gait_pose(p / 16), 1) for p in range(16)]
        self.assertTrue(all(75 <= a <= 115 for a in angles), angles)
        self.assertLess(min(angles), 90)       # closes in front (cheek)
        self.assertGreater(max(angles), 100)   # opens behind (pocket)

    def test_counter_rotation_opposite_legs(self):
        pose = gait_pose(0.0)  # leg 0 strikes forward -> arm 0 back
        self.assertLess(pose.shoulder_dx[0], pose.shoulder_dx[1])
        pose = gait_pose(0.5)
        self.assertGreater(pose.shoulder_dx[0], pose.shoulder_dx[1])

    def test_sprint_flight_and_walk_double_support(self):
        def airborne(pose):
            return all(feet[1] < pose.hip_h - 0.01 for feet in pose.feet)
        sprint = [gait_pose(p / 40) for p in range(40)]
        walk = [gait_pose(p / 40, walk=True) for p in range(40)]
        self.assertTrue(any(airborne(p) for p in sprint))
        self.assertFalse(any(airborne(p) for p in walk))

    def test_stance_foot_travels_back_no_skating(self):
        xs = [gait_pose(p / 100).feet[0][0] for p in range(0, 38, 6)]
        self.assertEqual(xs, sorted(xs, reverse=True))


class DirectorTests(unittest.TestCase):
    def test_energy_arc_from_brief(self):
        _cast, scenes = growth_scenes()
        energies = [scene_energy(s, i, len(scenes))
                    for i, s in enumerate(scenes)]
        self.assertGreater(energies[0], energies[1])   # race > tired
        self.assertGreater(energies[2], energies[1])   # comeback
        self.assertLess(energies[3], 0.35)             # warm settle
        self.assertEqual(scene_theme(scenes[-1], 3, 4), "warm")

    def test_bpm_156_at_full_activeness(self):
        self.assertEqual(bpm_for_energy(1.0), 156)
        self.assertLess(bpm_for_energy(0.1), 90)

    def test_shot_list_alternates_wide_and_closeup(self):
        shots = shot_list(9.2, figures=2, energy=0.9)
        scales = [s[1] for s in shots]
        # Multi-cast: opening establishes both, close-ups stay gentle
        # enough that the rival is never cropped out of the story.
        self.assertEqual(shots[0][2], -1)
        self.assertTrue(all(s <= 1.55 for s in scales), scales)
        self.assertTrue(any(s < 1.1 for s in scales))  # wide / both
        single = shot_list(9.2, figures=1, energy=0.9)
        self.assertTrue(any(s[1] > 1.7 for s in single))  # hero close-up

    def test_counter_increases_with_distance(self):
        _cast, scenes = growth_scenes()
        v1, unit = counter_value(scenes[0], 1.0, 0)
        v2, _ = counter_value(scenes[0], 3.0, 0)
        self.assertEqual(unit, "M")
        self.assertGreater(v2, v1)

    def test_caption_formats(self):
        self.assertEqual(caption_format("captions-only"), "captions_only")
        self.assertTrue(format_has_voice("narration"))
        self.assertFalse(format_has_voice("captions_only"))
        self.assertTrue(format_has_captions("captions_only"))
        self.assertFalse(format_has_captions("music_only"))
        self.assertEqual(caption_format("bogus", captions=False), "music_only")
        self.assertIn("runs", caption_chunk("Maya runs fast today", 0.4))

    def test_canonical_caption_settings_no_mismatch(self):
        self.assertEqual(canonical_caption_settings("captions_only", False),
                         ("captions_only", True))
        self.assertEqual(canonical_caption_settings("music_only", True),
                         ("music_only", False))
        self.assertEqual(canonical_caption_settings("narration", False),
                         ("narration", True))

    def test_caption_lines_never_clip(self):
        from tara.stick_growth import _Ctx, INK, INK2
        ctx = _Ctx(0.533, INK, INK2)
        chunk = "extraordinarily determined competitors keep running"
        lines, size = caption_lines(ctx, chunk, max_w=920)
        self.assertLessEqual(len(lines), 2)
        for line in lines:
            self.assertLessEqual(ctx.text_w(line, size), 920, line)

    def test_rival_visible_in_opening_frame(self):
        cast, scenes = growth_scenes()
        img = render_frame(cast, scenes[0], 0.4, 288, 512, progress=0.2)
        right = img.crop((170, 180, 288, 430))
        bright = sum(1 for px in right.getdata() if sum(px) > 420)
        self.assertGreater(bright, 120)  # rival body, not just HUD

    def test_render_mode_growth(self):
        self.assertEqual(render_mode("drawn_to_growth"), "growth")
        self.assertEqual(render_mode("growth"), "growth")


class RenderTests(unittest.TestCase):
    def test_frames_all_formats(self):
        for fmt in ("narration", "captions_only", "music_only"):
            cast, scenes = growth_scenes(fmt)
            img = render_frame(cast, scenes[0], 1.3, 288, 512, progress=0.35)
            self.assertEqual(img.size, (288, 512))
            pixels = list(img.getdata())
            bright = sum(1 for p in pixels if sum(p) > 600)
            self.assertGreater(bright, 200)  # white hero + HUD present

    def test_final_scene_tableau_and_poster(self):
        cast, scenes = growth_scenes()
        img = render_frame(cast, scenes[-1], 1.5, 288, 512, progress=0.5)
        self.assertEqual(img.size, (288, 512))
        poster = render_poster(cast, scenes[0],
                               "Why did looking sideways slow him?",
                               "Tiny Stories. Big Motivation.")
        self.assertEqual(poster.size, (1080, 1920))


class ScoreTests(unittest.TestCase):
    SEGMENTS = [{"duration": 2.0, "energy": 0.15, "theme": "tense"},
                {"duration": 3.0, "energy": 0.95, "theme": "drive"},
                {"duration": 2.0, "energy": 0.3, "theme": "tense"},
                {"duration": 3.0, "energy": 0.9, "theme": "drive"},
                {"duration": 3.0, "energy": 0.15, "theme": "warm"}]

    def test_score_plan_arc(self):
        kinds = [p["kind"] for p in score_plan(self.SEGMENTS)]
        self.assertEqual(kinds, ["heartbeat", "comeback", "falter",
                                 "comeback", "warm_tableau"])

    def test_render_and_mix_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            score = Path(tmp) / "score.wav"
            info = render_score(score, self.SEGMENTS)
            self.assertAlmostEqual(info["duration"], 13.0)
            with wave.open(str(score)) as wav:
                self.assertEqual(wav.getnchannels(), 2)
                self.assertEqual(wav.getframerate(), 48000)
                frames = wav.readframes(wav.getnframes())
            self.assertTrue(any(frames))
            # wordless mix passes score; narration mix ducks under voice
            out = Path(tmp) / "mixed.wav"
            mix_score(None, score, out)
            self.assertTrue(out.is_file() and out.stat().st_size > 1000)


class WiringTests(unittest.TestCase):
    def test_text_policy_intentional_hud(self):
        policy = text_check_policy({
            "visual_style": "stick_figure", "stick_render_mode": "growth",
            "stick_caption_format": "captions_only",
            "story_plan": {"narration": [{"text": "Maya runs fast"}]}})
        self.assertTrue(policy["intentional_hud"])
        self.assertTrue(policy["intentional_captions"])
        result = _adjudicate(
            {"status": "text_detected", "text": "DISTANCE 42 M",
             "reason": "ocr"}, policy)
        self.assertEqual(result["status"], "clear")
        self.assertEqual(result["reason"], "intentional_growth_hud")

    def test_deep_narrator_is_installed_default(self):
        from tara.voice_presets import preset_id
        self.assertEqual(preset_id(None), "deep_narrator")
        self.assertEqual(preset_id("bogus"), "deep_narrator")

    def test_no_voice_timing_estimates_reading_time(self):
        # prepare_timing wordless branch: silent mix, no TTS call.
        from unittest import mock
        from tara import production_timing
        project = {
            "id": "x", "frame_rate": 24, "target_duration": 12.0,
            "aspect_ratio": "9:16", "prompt": BRIEF,
            "manifest": {"visual_style": "stick_figure",
                         "stick_render_mode": "growth",
                         "stick_caption_format": "captions_only",
                         "narration_requested": True,
                         "story_plan": {
                             "shots": [{"start_seconds": 0, "end_seconds": 6,
                                        "action": "run"},
                                       {"start_seconds": 6, "end_seconds": 12,
                                        "action": "rest"}],
                             "narration": [
                                 {"time_seconds": 0.5,
                                  "text": "Maya runs fast in the race"},
                                 {"time_seconds": 6.5,
                                  "text": "She rests calm at home"}],
                             "dialogues": []}}}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("tara.scene_speech._synthesize_cue",
                           side_effect=AssertionError("TTS must not run")):
            prepared, timeline, measured = production_timing.prepare_timing(
                project, Path(tmp), settings=None,
                stop=__import__('threading').Event())
            self.assertTrue(measured)
            self.assertFalse(prepared["manifest"]["narration_requested"])
            self.assertTrue((Path(tmp) / "speech" / "mix.wav").is_file())
            self.assertEqual(len(timeline), 2)

    def test_captions_only_keeps_planned_duration(self):
        # Regression: 10s plan became 26.5s from reading-time layout.
        from unittest import mock
        from tara import production_timing
        shots = [{"start_seconds": i * 2, "end_seconds": i * 2 + 2,
                  "action": "run"} for i in range(5)]
        narration = [{"time_seconds": i * 2 + 0.3,
                      "text": "Maya keeps running faster every single "
                              "day without looking sideways at all"}
                     for i in range(5)]
        project = {
            "id": "x", "frame_rate": 24, "target_duration": 10.0,
            "aspect_ratio": "9:16", "prompt": BRIEF,
            "manifest": {"visual_style": "stick_figure",
                         "stick_render_mode": "growth",
                         "stick_caption_format": "captions_only",
                         "stick_captions": False,
                         "narration_requested": True,
                         "story_plan": {"shots": shots,
                                        "narration": narration,
                                        "dialogues": []}}}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("tara.scene_speech._synthesize_cue",
                           side_effect=AssertionError("TTS must not run")):
            prepared, timeline, measured = production_timing.prepare_timing(
                project, Path(tmp), settings=None,
                stop=__import__('threading').Event())
            self.assertTrue(measured)
            self.assertAlmostEqual(prepared["target_duration"], 10.0)
            self.assertEqual(sum(s["end"] - s["start"] for s in timeline),
                             240)
            self.assertTrue(prepared["manifest"]["stick_captions"])


if __name__ == "__main__":
    unittest.main()
