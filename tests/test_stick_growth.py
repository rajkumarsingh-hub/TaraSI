"""Drawn to Growth port: generic engine, score, formats, wiring."""
import math
import tempfile
import unittest
import wave
from pathlib import Path

from tara.stick_figure import plan_scenes, render_frame, render_mode
from tara.stick_growth import (FIGURE_COLORS, FIGURE_EXTENT, RIVAL, W,
                               bpm_for_energy, camera_framing,
                               canonical_caption_settings, caption_chunk,
                               caption_format, caption_lines, camera_at,
                               counter_value, elbow_angle_deg, figure_layout,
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
        self.assertTrue(all(60 <= a <= 122 for a in angles), angles)
        self.assertGreater(max(angles) - min(angles), 40)  # not stiff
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


class RivalFramingTests(unittest.TestCase):
    """Smoke defects: rival indistinct / overlapping / gone at 9.5s."""

    def test_rival_colour_distinct_from_hero(self):
        hero, rival = FIGURE_COLORS[0], FIGURE_COLORS[1]
        self.assertEqual(rival, RIVAL)
        # Saturated coral, not white/grey: channels far apart.
        self.assertGreater(max(rival) - min(rival), 120)
        self.assertGreater(abs(hero[1] - rival[1]), 80)

    def test_layout_minimum_separation_no_overlap(self):
        for count in (2, 3, 4):
            for energy in (0.0, 0.25, 0.5, 0.75, 1.0):
                for direction in (1, -1):
                    pos, height, _gy = figure_layout(count, energy, "run",
                                                     direction)
                    for a, b in zip(pos, pos[1:]):
                        self.assertGreaterEqual(
                            b - a, 2 * FIGURE_EXTENT * height,
                            (count, energy, direction, pos, height))
                    self.assertGreaterEqual(pos[0] - FIGURE_EXTENT * height, 24)
                    self.assertLessEqual(pos[-1] + FIGURE_EXTENT * height,
                                         W - 24)

    def test_camera_framing_contains_every_figure(self):
        for count in (2, 3):
            pos, height, _gy = figure_layout(count, 1.0, "run", 1)
            max_scale, cx, _cy, left, right = camera_framing(pos, height)
            crop_half = W / max_scale / 2
            self.assertLessEqual(cx - crop_half, left)
            self.assertGreaterEqual(cx + crop_half, right)

    def test_multi_cast_shots_never_focus_one_figure(self):
        # Every duration/energy, incl. the finish shot: both in frame.
        for duration in (2.5, 4.0, 9.2, 10.0, 11.0, 14.0):
            for energy in (0.05, 0.5, 0.95):
                shots = shot_list(duration, figures=2, energy=energy)
                self.assertTrue(all(f == -1 for _t, _s, f in shots),
                                (duration, energy, shots))
                self.assertTrue(all(s <= 1.2 for _t, s, _f in shots), shots)

    def _coral_counts(self, img):
        left = right = 0
        px = img.load()
        for y in range(img.height):
            for x in range(img.width):
                r, g, b = px[x, y]
                if r > 200 and 70 < g < 185 and b < 165 and r - b > 90:
                    if x < img.width // 2:
                        left += 1
                    else:
                        right += 1
        return left, right

    def test_rival_present_and_separated_through_finish(self):
        cast, scenes = growth_scenes()
        for scene in scenes:
            scene.duration = 9.1     # ~10s scene incl. lead/breath
        # Opening, old close-up window, 9.5s, and the final tableau.
        for scene, t in ((scenes[0], 0.4), (scenes[0], 6.0),
                         (scenes[0], 9.5), (scenes[1], 6.0),
                         (scenes[-1], 9.5)):
            img = render_frame(cast, scene, t, 288, 512, zoom=1.06,
                               progress=min(1.0, t / 10.0))
            left, right = self._coral_counts(img)
            self.assertGreater(right, 150, (scene.scene_index, t, left, right))
            # Rival body stays on its own side: no overlap into hero.
            self.assertLess(left, right * 0.35, (scene.scene_index, t, left, right))

    def test_poster_shows_rival(self):
        cast, scenes = growth_scenes()
        poster = render_poster(cast, scenes[0], "Why did looking sideways "
                               "slow him?", "Tiny Stories. Big Motivation.")
        self.assertEqual(poster.size, (1080, 1920))
        _left, right = self._coral_counts(poster.resize((288, 512)))
        self.assertGreater(right, 150)

    def test_frame_contrast_and_figure_presence(self):
        cast, scenes = growth_scenes()
        img = render_frame(cast, scenes[0], 1.3, 288, 512, progress=0.3)
        pixels = list(img.getdata())
        bright = sum(1 for p in pixels if sum(p) > 600)
        mid = sum(1 for p in pixels if 150 < sum(p) <= 600)
        self.assertGreater(bright, 500)    # big white hero + HUD
        self.assertGreater(mid, 3000)      # backdrop/ground not crushed black


class PosterGuaranteeTests(unittest.TestCase):
    """poster.png for every stick style / indices / re-render."""

    def _production(self):
        from unittest import mock
        from tara.video_production import VideoProduction
        return VideoProduction(mock.Mock(), mock.Mock(), mock.Mock())

    def _project(self, style):
        return {"id": "smoke", "title": "Sideways Slow",
                "aspect_ratio": "9:16", "frame_rate": 24,
                "target_duration": 10.0,
                "manifest": {"visual_style": "stick_figure",
                             "stick_render_mode": style,
                             "tagline": "Tiny Stories. Big Motivation."}}

    def _frame(self, root, index=0):
        from PIL import Image
        path = root / f"scene-{index}.png"
        Image.new("RGB", (288, 512), (30, 40, 70)).save(path)
        return path

    def test_poster_from_scene_frame_for_non_growth_styles(self):
        for style in ("doodle", "depth", "depth3d"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                self._frame(root)
                state = {"scenes": [{}]}
                ok = self._production()._ensure_stick_poster(
                    root, state, self._project(style))
                self.assertTrue(ok, style)
                self.assertTrue((root / "poster.png").is_file())
                self.assertEqual(state["poster"]["file"], "poster.png")
                self.assertEqual(state["poster"]["source"], "scene_frame")
                self.assertEqual(state["scenes"][0]["poster_asset"],
                                 state["poster"]["asset"])
                from PIL import Image
                with Image.open(root / "poster.png") as img:
                    self.assertEqual(img.size, (1080, 1920))

    def test_poster_regenerated_after_deletion_and_state_loss(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._frame(root)
            prod = self._production()
            state = {"scenes": [{}]}
            self.assertTrue(prod._ensure_stick_poster(
                root, state, self._project("doodle")))
            # File deleted, state kept: regenerate.
            (root / "poster.png").unlink()
            self.assertTrue(prod._ensure_stick_poster(
                root, state, self._project("doodle")))
            self.assertTrue((root / "poster.png").is_file())
            # State lost, file kept: adopt with a fresh asset stamp.
            state = {"scenes": [{}]}
            self.assertTrue(prod._ensure_stick_poster(
                root, state, self._project("doodle")))
            self.assertIn("asset", state["poster"])
            self.assertEqual(state["scenes"][0]["poster_asset"],
                             state["poster"]["asset"])

    def test_poster_from_later_scene_candidate_only(self):
        # Re-render indices without scene 0, growth style, no poster:
        # candidate from scene 2 must still produce poster.png.
        cast, scenes = growth_scenes()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frame = self._frame(root, 2)
            state = {"scenes": [{}, {}, {}]}
            candidate = (2, cast, scenes[2], "Sideways Slow", frame)
            ok = self._production()._ensure_stick_poster(
                root, state, self._project("growth"), candidate=candidate)
            self.assertTrue(ok)
            self.assertTrue((root / "poster.png").is_file())
            self.assertEqual(state["poster"]["source"], "growth_poster")

    def test_growth_poster_failure_falls_back_to_scene_frame(self):
        from unittest import mock
        cast, scenes = growth_scenes()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frame = self._frame(root, 0)
            state = {"scenes": [{}]}
            candidate = (0, cast, scenes[0], "Sideways Slow", frame)
            with mock.patch("tara.stick_growth.render_poster",
                            side_effect=RuntimeError("font missing")):
                ok = self._production()._ensure_stick_poster(
                    root, state, self._project("growth"),
                    candidate=candidate, force=True)
            self.assertTrue(ok)
            self.assertEqual(state["poster"]["source"], "scene_frame")
            self.assertTrue((root / "poster.png").is_file())

    def test_no_poster_without_any_frame_or_candidate(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = {"scenes": [{}]}
            self.assertFalse(self._production()._ensure_stick_poster(
                Path(tmp), state, self._project("growth")))

    def test_figure_labels_are_intentional_hud_text(self):
        policy = text_check_policy({
            "visual_style": "stick_figure", "stick_render_mode": "growth",
            "stick_caption_format": "captions_only",
            "story_plan": {"characters": [{"name": "Maya"},
                                          {"name": "Rival"}],
                           "narration": [{"text": "Maya runs fast"}]}})
        result = _adjudicate(
            {"status": "text_detected", "text": "RIVAL",
             "reason": "ocr"}, policy)
        self.assertEqual(result["status"], "clear")

    def test_stick_clips_rerender_later_scene_still_makes_poster(self):
        # Full wiring: re-render only scene 2 (indices=[1]), any style,
        # no poster on disk -> poster.png + state asset afterwards,
        # and the named two-person cast gets no invented third figure.
        from unittest import mock
        for style in ("growth", "doodle"):
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "speech").mkdir()
                with wave.open(str(root / "speech" / "mix.wav"), "wb") as wav:
                    wav.setnchannels(2)
                    wav.setsampwidth(2)
                    wav.setframerate(48000)
                    wav.writeframes(b"\x00\x00\x00\x00" * 48000 * 6)
                project = self._project(style)
                project["manifest"].update({
                    "stick_cast_mode": "multiple",
                    "stick_caption_format": "captions_only",
                    "source_brief": BRIEF,
                    "story_plan": {
                        "characters": [{"name": "Maya"}, {"name": "Rival"}],
                        "narration": [
                            {"time_seconds": 0.5, "text": "Maya runs fast"},
                            {"time_seconds": 3.5, "text": "Rival runs too"}],
                        "dialogues": []}})
                state = {"scenes": [
                    {"start": 0, "end": 72, "shot": {"action": "run"}},
                    {"start": 72, "end": 144, "shot": {"action": "run"}}]}
                seen = {}

                def fake_render(cast, scenes, target, **kwargs):
                    seen["cast"] = [f.name for f in cast]
                    seen["figures"] = list(scenes[0].figures)
                    Path(target).write_bytes(b"clip")

                prod = self._production()
                prod.service.settings.data = {}
                import threading
                with mock.patch("tara.stick_figure.render_video",
                                side_effect=fake_render):
                    prod._stick_clips(project, root, state, [1],
                                      threading.Event())
                self.assertEqual(seen["cast"], ["Maya", "Rival"], style)
                self.assertEqual(seen["figures"], [0, 1], style)
                self.assertTrue((root / "poster.png").is_file(), style)
                self.assertEqual(state["poster"]["file"], "poster.png")
                self.assertIn("asset", state["poster"])
                self.assertEqual(state["scenes"][0]["poster_asset"],
                                 state["poster"]["asset"])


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
            # Long wordless shots split into ~3.5s caption beats.
            self.assertGreaterEqual(len(timeline), 2)
            self.assertAlmostEqual(prepared["target_duration"], 12.0)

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


class SmokeDefectTests(unittest.TestCase):
    """2027-01-01 smoke: ENGLISH/FRIEND 1 labels, no staircase,
    single caption, poster claim without file, scene-sounds warning."""

    def test_language_word_is_not_a_cast_name(self):
        from tara.stick_figure import build_cast
        cast = build_cast("multiple", ["English"],
                          brief="Steady daily steps beat a fast start "
                                "in the race")
        self.assertEqual([f.name for f in cast], ["Hero", "Rival"])
        cast = build_cast("multiple", ["the stick figures", "Friend 1"],
                          brief="Two friends help each other together")
        self.assertEqual([f.name for f in cast], ["Hero", "Friend"])
        cast = build_cast("multiple", ["Maya"],
                          brief="Maya races her rival")
        self.assertEqual([f.name for f in cast], ["Maya", "Rival"])

    def test_caption_phrases_change_through_scene(self):
        text = "Steady daily steps beat a fast start."
        chunks = {caption_chunk(text, p / 20) for p in range(21)}
        self.assertGreaterEqual(len(chunks), 2)
        # Whole cue by 60% and held; every chunk is a word-prefix.
        self.assertIn(text, chunks)
        for chunk in chunks:
            self.assertTrue(text.startswith(chunk), chunk)

    def test_staircase_set_and_step_counter(self):
        from tara.stick_growth import scene_is_stairs, stair_top
        cast, scenes = plan_scenes(
            "Steady daily steps beat a fast start. He climbs the "
            "staircase one step at a time.", "multiple", count=2,
            names=["Hero", "Rival"])
        # Metaphor scene: flat, no staircase. Literal scene: stairs.
        self.assertFalse(scene_is_stairs(scenes[0]))
        scene = scenes[1]
        scene.render_style = "growth"
        scene.caption_format = "captions_only"
        scene.captions = True
        self.assertTrue(scene_is_stairs(scene))
        self.assertLess(stair_top(788), stair_top(292))
        value, unit = counter_value(scene, 2.0, 0)
        self.assertEqual(unit, "STEP")
        img = render_frame(cast, scene, 1.0, 360, 640, progress=0.4)
        # Gold step edges are present in the lower half.
        pixels = [img.getpixel((x, y)) for x in range(0, 360, 6)
                  for y in range(380, 600, 6)]
        gold = sum(1 for r, g, b in pixels if r > 180 and 120 < g < 210
                   and b < 110)
        self.assertGreater(gold, 10)

    def test_wrong_size_poster_is_regenerated_and_state_proves_it(self):
        from PIL import Image
        prod = PosterGuaranteeTests()._production()
        project = PosterGuaranteeTests()._project("growth")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            PosterGuaranteeTests()._frame(root)
            # Library-thumbnail-sized claim must not be adopted.
            Image.new("RGB", (270, 480), (20, 20, 30)).save(
                root / "poster.png")
            state = {"scenes": [{}]}
            self.assertTrue(prod._ensure_stick_poster(root, state, project))
            with Image.open(root / "poster.png") as img:
                self.assertEqual(img.size, (1080, 1920))
                self.assertEqual(img.format, "PNG")
            self.assertEqual((state["poster"]["width"],
                              state["poster"]["height"]), (1080, 1920))
            public = prod._public(state, project)
            self.assertEqual(public["poster"]["width"], 1080)
            # Unverified claim is hidden from the UI.
            state["poster"] = {"file": "poster.png"}
            self.assertIsNone(prod._public(state, project)["poster"])

    def test_single_shot_captions_only_splits_into_beats(self):
        from unittest import mock
        from tara import production_timing
        project = {
            "id": "x", "frame_rate": 24, "target_duration": 10.0,
            "aspect_ratio": "9:16",
            "prompt": "Steady daily steps beat a fast start",
            "manifest": {"visual_style": "stick_figure",
                         "stick_render_mode": "growth",
                         "stick_caption_format": "captions_only",
                         "narration_requested": True,
                         "story_plan": {
                             "shots": [{"start_seconds": 0,
                                        "end_seconds": 10,
                                        "action": "climb stairs"}],
                             "narration": [{
                                 "time_seconds": 0.3,
                                 "text": "Steady daily steps beat "
                                         "a fast start"}],
                             "dialogues": []}}}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("tara.scene_speech._synthesize_cue",
                           side_effect=AssertionError("TTS must not run")):
            prepared, timeline, measured = production_timing.prepare_timing(
                project, Path(tmp), settings=None,
                stop=__import__('threading').Event())
            self.assertTrue(measured)
            self.assertGreaterEqual(len(timeline), 3)
            self.assertAlmostEqual(prepared["target_duration"], 10.0)
            cues = prepared["manifest"]["production_timing"]["narration"]
            # One whole cue spanning the scenes, never fragments.
            self.assertEqual(len(cues), 1)
            self.assertEqual(cues[0]["text"],
                             "Steady daily steps beat a fast start")
            self.assertGreaterEqual(cues[0]["scene_span"], 3)

    def test_stick_scene_soundscape_verdict_recorded(self):
        # Ambience on but no cues in scene: mixed (score bed), never
        # a missing status that export reads as a warning.
        import inspect
        from tara.video_production import VideoProduction
        source = inspect.getsource(VideoProduction._stick_clips)
        self.assertIn('scene["soundscape"]', source)
        self.assertIn("no scene sound cues", source)
        self.assertIn('"not_requested"', source)


class StoryOutcomeTests(unittest.TestCase):
    """Planned payoff must happen on screen (Raj: hero left behind)."""

    def _scene(self, index, count=3):
        cast, scenes = plan_scenes(
            "Steady daily steps beat a fast start. He climbs the "
            "staircase.", "multiple", count=2, names=["English"])
        scene = scenes[0]
        scene.render_style = "growth"
        scene.caption_format = "captions_only"
        scene.captions = True
        scene.scene_index = index
        scene.scene_count = count
        scene.duration = 3.3
        scene.action = "run"
        scene.figures = [0, 1]
        scene.outcome = "hero_wins"
        scene.narration = "Steady daily steps beat a fast start."
        return cast, scene

    def test_hero_overtakes_and_finishes_ahead(self):
        from tara.stick_growth import outcome_record, race_layout
        _cast, scene = self._scene(0)
        early = outcome_record(scene, 0, 3, progress=0.2)
        self.assertGreater(early["rival_m"], early["hero_m"], early)
        mid = outcome_record(scene, 1, 3, progress=0.5)
        self.assertTrue(mid["rival_ahead"], mid)
        final = outcome_record(scene, 2, 3, progress=1.0)
        self.assertTrue(final["hero_ahead"], final)
        self.assertGreater(final["hero_x"], final["rival_x"] + 120)
        positions, _h, _g, _lanes = race_layout(
            2, 0.8, "run", 1, "hero_wins", 1.0)
        self.assertGreater(positions[0], positions[1])

    def test_export_gate_rejects_unshown_payoff(self):
        from tara.stick_growth import outcome_issues
        self.assertTrue(outcome_issues("hero_wins", None))
        self.assertTrue(outcome_issues(
            "hero_wins", {"hero_ahead": False, "rival_ahead": True}))
        self.assertEqual(outcome_issues(
            "hero_wins", {"hero_ahead": True}), [])
        self.assertEqual(outcome_issues("", None), [])

    def test_final_frame_hero_right_and_higher_step(self):
        cast, scene = self._scene(2)
        self.assertEqual([f.name for f in cast], ["Hero", "Rival"])
        img = render_frame(cast, scene, 1.0, 360, 640, progress=0.9)
        # White hero pixels concentrate on the right half at payoff.
        left = right = 0
        for x in range(360):
            for y in range(150, 560):
                r, g, b = img.getpixel((x, y))
                if r > 230 and g > 230 and b > 230:
                    if x < 180:
                        left += 1
                    else:
                        right += 1
        self.assertGreater(right, left)


class MinorSmokeDefectTests(unittest.TestCase):
    """HUD gap, overtake overlap/seated, caption lag, payoff overlap,
    frame-review note, outcome/poster metadata, build script mode."""

    def test_hud_gap_matches_displayed_counters(self):
        from tara.stick_growth import hud_counter_values, hud_gap_label
        _cast, scenes = growth_scenes()
        scene = scenes[0]
        scene.outcome = "hero_wins"
        scene.place = "stairs"
        scene.action = "run"
        scene.narration = "Steady steps beat a fast start on the stairs."
        for index in range(5):
            for prog in (0.0, 0.25, 0.5, 0.75, 1.0):
                scene._hud_progress = prog
                scene.counter_start = index * 3
                vals, unit = hud_counter_values(scene, prog * 2, index, 5)
                label = hud_gap_label(["HERO", "RIVAL"], vals, unit)
                diff = vals[0] - vals[1]
                if diff == 0:
                    self.assertEqual(label, "LEVEL", (vals, label))
                elif diff > 0:
                    self.assertEqual(label, f"HERO +{diff} STEPS")
                else:
                    self.assertEqual(label, f"RIVAL +{-diff} STEPS")
        # The exact smoke readings can no longer occur.
        self.assertEqual(hud_gap_label(["HERO", "RIVAL"], [0, 2], "STEP"),
                         "RIVAL +2 STEPS")
        self.assertEqual(hud_gap_label(["HERO", "RIVAL"], [13, 14], "STEP"),
                         "RIVAL +1 STEPS")

    def test_overtake_never_overlaps(self):
        from tara.stick_growth import race_layout, race_state
        for outcome in ("hero_wins", "hero_loses"):
            prev = None
            for k in range(201):
                pos, _h, _g, lanes = race_layout(
                    2, 0.8, "run", 1, outcome, k / 200)
                if prev is not None:
                    # Continuous: no teleport/swap between frames.
                    self.assertLess(abs(pos[0] - prev[0]), 12, (outcome, k))
                    self.assertLess(abs(pos[1] - prev[1]), 12, (outcome, k))
                # Lane depth separation while passing.
                if abs(pos[0] - pos[1]) < 120:
                    self.assertGreater(abs(lanes[0] - lanes[1]), 90)
                prev = pos
            state = race_state(1.0, outcome)
            self.assertGreater(state["hero_v"], 0)
            self.assertGreater(state["rival_v"], 0)

    def test_race_scene_never_seated_and_climb_is_run(self):
        cast, scenes = plan_scenes(
            "Hero climbs the stairs. Rival climbs the stairs. "
            "Hero wins the race.", "multiple", count=2,
            names=["Hero", "Rival"])
        self.assertIn(scenes[0].action, ("run", "walk"))
        # Even a sit-planned beat renders as a race gait mid-story.
        _cast, _scenes = growth_scenes()
        scene = _scenes[1]
        scene.outcome = "hero_wins"
        scene.figures = [0, 1]
        scene.action = "sit"
        img = render_frame(_cast, scene, 1.0, 360, 640, progress=0.5)
        self.assertEqual(img.size, (360, 640))
        from tara.stick_growth import action_pose
        # Gait itself: never both feet grounded forward (seated read).
        for k in range(80):
            pose = action_pose("run", k / 20, 0.8)
            grounded_forward = [f for f in pose.feet
                                if f[0] > 0.05 and f[1] > pose.hip_h - 0.02]
            self.assertLessEqual(len(grounded_forward), 1, (k, pose.feet))

    def test_caption_no_lag_and_tableau_reveal_complete(self):
        from tara.stick_growth import tableau_layout, tableau_shown, _Ctx, INK, INK2
        text = ("But speed fades when energy runs low. "
                "Steady steps keep you moving. He wins!")
        words = text.split()
        self.assertEqual(tableau_shown(len(words), 0.85), len(words))
        self.assertEqual(tableau_shown(len(words), 1.0), len(words))
        self.assertGreater(tableau_shown(len(words), 0.5), len(words) // 2)
        ctx = _Ctx(0.533, INK, INK2)
        lines, size, _y, bottom = tableau_layout(ctx, text)
        self.assertEqual(" ".join(lines), text)      # nothing truncated
        self.assertLessEqual(bottom, 540)            # above label zone
        for line in lines:
            self.assertLessEqual(ctx.text_w(line, size), 940, line)
        # Caption phrases: last phrase reached before scene end.
        chunk = caption_chunk("One two three four. Five six seven eight.",
                              0.9)
        self.assertIn("eight", chunk)

    def test_frame_review_deterministic_is_pass(self):
        from tara.video_service import scene_review_passed
        self.assertTrue(scene_review_passed(
            "Passed: drawn growth frame (deterministic)."))
        self.assertTrue(scene_review_passed(
            "Drawn Growth frame (deterministic)."))
        self.assertFalse(scene_review_passed("Review suggested: blurry"))
        self.assertFalse(scene_review_passed(""))

    def test_literal_vs_metaphor_varied_prompts(self):
        from tara.stick_growth import literal_place, scene_is_stairs
        cases = [
            ("Steady steps beat a fast start", ""),
            ("Small daily steps keep you moving", ""),
            ("Step by step, she grew stronger", ""),
            ("He wanted to climb to success", ""),
            ("A race against time to finish homework", ""),
            ("She climbs the staircase to the terrace", "stairs"),
            ("Steps up to the temple door", "stairs"),
            ("He ran up the steps", "stairs"),
            ("The rival sprinted on the track to win", "track"),
            ("Steady steps in the race, he beats his rival", "track"),
            ("A quiet morning in the village", ""),
        ]
        for text, expected in cases:
            self.assertEqual(literal_place(text), expected, text)
        # Plan-level: metaphor brief gets no staircase place.
        _c, scenes = plan_scenes(
            "Steady steps beat a fast start. He keeps moving and wins.",
            "multiple", count=2, names=["Hero", "Rival"])
        self.assertTrue(all(not scene_is_stairs(sc) for sc in scenes))
        self.assertTrue(all(sc.place != "stairs" for sc in scenes))

    def test_continuous_race_speed_differential(self):
        from tara.stick_growth import race_distances, race_speeds
        prev = (0.0, 0.0)
        for k in range(21):
            dist = race_distances(k / 20, "hero_wins")
            self.assertGreaterEqual(dist[0], prev[0])   # always forward
            self.assertGreaterEqual(dist[1], prev[1])
            prev = dist
        hero0, rival0 = race_speeds(0.0, "hero_wins")
        hero1, rival1 = race_speeds(1.0, "hero_wins")
        self.assertGreater(rival0, hero0)        # fast start leads
        self.assertGreater(hero1, hero0)         # hero accelerates
        self.assertLess(rival1, rival0)          # rival slows...
        self.assertGreater(rival1, 3.0)          # ...but keeps running
        self.assertGreater(prev[0], prev[1])     # hero finishes ahead
        # Mirror outcome is equally continuous.
        dist = race_distances(1.0, "hero_loses")
        self.assertGreater(dist[1], dist[0])

    def test_timeline_progress_and_hard_cut_assembly(self):
        from tara.stick_growth import scene_story_progress
        _c, scenes = growth_scenes()
        scene = scenes[-1]
        scene.timeline_start, scene.timeline_end = 0.867, 1.0
        self.assertAlmostEqual(
            scene_story_progress(scene, 4, 5, 1.0), 1.0)
        self.assertAlmostEqual(
            scene_story_progress(scene, 4, 5, 0.0), 0.867)
        import inspect
        from tara.video_production import VideoProduction
        source = inspect.getsource(VideoProduction.assemble)
        self.assertIn("Hard cuts for stick", source)
        self.assertIn("concat=n=", source)
        from tara.still_narration import crossfade_filter
        graph, total = crossfade_filter(3, [3.0, 4.0, 3.0])
        self.assertEqual(total, 10.0)
        self.assertIn("offset=2.650000", graph)

    def test_captions_sequential_and_exact_scene_seconds(self):
        import inspect
        from tara import production_timing
        source = inspect.getsource(production_timing.prepare_timing)
        self.assertIn("caption_cue_schedule", source)
        from tara.stick_figure import Scene, scene_seconds
        scene = Scene(narration="x", action="run")
        scene.duration = 0.6
        scene.exact_seconds = 1.5
        self.assertEqual(scene_seconds(scene), 1.5)

    def test_build_script_executable(self):
        import os, stat
        path = Path(__file__).resolve().parent.parent / "build_tauri_macos.sh"
        self.assertTrue(os.access(path, os.X_OK), path)
        self.assertTrue(path.stat().st_mode & stat.S_IXUSR)


if __name__ == "__main__":
    unittest.main()
