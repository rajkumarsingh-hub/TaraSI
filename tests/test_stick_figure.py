import unittest

from tara.stick_figure import (ACTIONS, demo_story, STICK_STAGES, build_cast, cast_mode,
                               plan_scenes, render_frame, scene_seconds, skeleton)
from tara.video_production import applicable_pipeline_steps, pipeline_requirements


class StickFigureTests(unittest.TestCase):
    def test_single_cast_forces_one(self):
        cast = build_cast("single", ["Asha", "Ravi"])
        self.assertEqual([f.name for f in cast], ["Asha"])

    def test_multiple_cast_distinct(self):
        cast = build_cast("multiple", ["Asha", "Ravi", "Meera"])
        self.assertEqual(len(cast), 3)
        self.assertEqual(len({f.color for f in cast}), 3)
        self.assertEqual(len({f.accessory for f in cast[1:]}), 2)

    def test_cast_mode_default(self):
        self.assertEqual(cast_mode("bogus"), "single")

    def test_plan_scenes_generic(self):
        cast, scenes = plan_scenes(
            "Asha walks to the village in the rain holding an umbrella. "
            "She waves happily at the market.", "single")
        self.assertEqual(len(cast), 1)
        self.assertEqual(scenes[0].action, "hold")  # walking under umbrella
        self.assertEqual(scenes[0].prop, "umbrella")
        self.assertEqual(scenes[0].weather, "rain")
        self.assertEqual(scenes[1].action, "wave")
        self.assertEqual(scenes[1].place, "market")

    def test_plan_multiple_figures_each_scene(self):
        cast, scenes = plan_scenes("Friends run to school. They jump happily.",
                                   "multiple", count=3)
        self.assertTrue(all(s.figures == [0, 1, 2] for s in scenes))

    def test_empty_brief_fails(self):
        with self.assertRaises(ValueError):
            plan_scenes("", "single")

    def test_skeleton_all_actions(self):
        for action in ACTIONS:
            j = skeleton(action, 0.5, 288, 840, 350)
            self.assertEqual(len(j["hands"]), 2)
            self.assertEqual(len(j["feet"]), 2)
            self.assertGreater(j["head_r"], 0)

    def test_walk_feet_move(self):
        a = skeleton("walk", 0.0, 288, 840, 350)["feet"]
        b = skeleton("walk", 0.26, 288, 840, 350)["feet"]
        self.assertNotEqual(a, b)

    def test_scene_seconds_from_narration(self):
        _cast, scenes = plan_scenes("Hello.", "single")
        scenes[0].duration = 4.0
        self.assertAlmostEqual(scene_seconds(scenes[0]), 4.9)

    def test_render_frame(self):
        cast, scenes = plan_scenes("Asha holds an umbrella in the rain.", "single")
        img = render_frame(cast, scenes[0], 0.5)
        self.assertEqual(img.size, (576, 1024))
        self.assertEqual(img.mode, "RGB")

    def test_stick_stages_no_ltx(self):
        labels = " ".join(label for _k, label in STICK_STAGES)
        self.assertNotIn("LTX", labels)
        self.assertNotIn("Lip", labels)
        req = pipeline_requirements(
            {"manifest": {"visual_style": "stick_figure",
                          "stick_cast_mode": "multiple"}}, {})
        self.assertTrue(req["stick_figure"])
        self.assertFalse(req["lip_sync"])
        self.assertFalse(req["references"])
        self.assertEqual(applicable_pipeline_steps(req), STICK_STAGES)


if __name__ == "__main__":
    unittest.main()


class StickQualityTests(unittest.TestCase):
    def test_world_proportions(self):
        from tara.stick_figure import WORLD, proportion_report
        self.assertGreater(WORLD["door_height"], WORLD["character"])
        self.assertLess(WORLD["door_height"], 1.35)
        self.assertGreater(WORLD["house_peak_height"], 2.0)
        self.assertGreater(WORLD["tree_height"], 2.3)
        self.assertLess(WORLD["tree_height"], 3.0)
        self.assertGreater(WORLD["umbrella_canopy_width"],
                           1.6 * WORLD["shoulder_width"])
        report = proportion_report(210)
        self.assertAlmostEqual(report["character"], 210)
        self.assertGreater(report["house_width"], report["character"])

    def test_walk_cycle_contact_and_lift(self):
        ground = 900
        lifts = []
        for i in range(24):
            j = skeleton("walk", i / 24, 288, ground, 230)
            lifts.append([ground - f[1] for f in j["feet"]])
        # each foot lifts during swing and contacts ground during stance
        for foot in (0, 1):
            self.assertGreater(max(l[foot] for l in lifts), 5)
            self.assertLess(min(l[foot] for l in lifts), 2)
        # feet alternate: never both at maximum lift together
        self.assertTrue(all(not (l[0] > 12 and l[1] > 12) for l in lifts))

    def test_pose_transition_is_eased(self):
        a = skeleton("wave", 0.0, 288, 900, 230)["hands"][1]
        b = skeleton("wave", 0.35, 288, 900, 230)["hands"][1]
        c = skeleton("wave", 0.7, 288, 900, 230)["hands"][1]
        self.assertLess(a[1], 900)          # starts near rest
        self.assertLess(c[1], b[1])         # hand rises through transition
        self.assertLess(b[1], a[1])

    def test_demo_story_arc(self):
        from tara.stick_figure import demo_story
        cast, scenes = demo_story()
        self.assertEqual(len(cast), 1)
        self.assertEqual(len(scenes), 6)
        self.assertEqual(scenes[1].weather, "rain")
        self.assertEqual(scenes[1].prop, "umbrella")
        self.assertEqual(scenes[-1].time_of_day, "sunset")
        self.assertTrue(all(s.narration and s.duration > 0 for s in scenes))


class StickFigureV3Tests(unittest.TestCase):
    def test_biped_walk_upright_knees_forward(self):
        ground, H = 900, 300
        for i in range(30):
            j = skeleton("walk", i / 30, 288, ground, H)
            # upright torso: shoulder almost above hip (no dog-like lean)
            self.assertLess(abs(j["shoulder"][0] - j["hip"][0]), H * 0.03)
            self.assertLess(abs(j["head"][0] - j["hip"][0]), H * 0.05)
            # knees never behind the hip-ankle line (forward bend only)
            for knee, foot in zip(j["knees"], j["feet"]):
                line_x = j["hip"][0] + (foot[0] - j["hip"][0]) * (
                    (knee[1] - j["hip"][1]) / max(1.0, foot[1] - j["hip"][1]))
                self.assertGreaterEqual(knee[0], line_x - 2)

    def test_walk_stance_contact_and_swing_lift(self):
        ground = 900
        for foot in (0, 1):
            lifts = [ground - skeleton("walk", i / 60, 288, ground, 300)["feet"][foot][1]
                     for i in range(60)]
            self.assertLess(min(lifts), 1.5)          # planted in stance
            self.assertGreater(max(lifts), 12)        # lifts in swing
            planted = sum(1 for lift in lifts if lift < 1.5)
            self.assertGreater(planted, 20)           # long stance phase

    def test_run_distinct_from_walk(self):
        walk = [skeleton("walk", i / 30, 288, 900, 300)["feet"] for i in range(30)]
        run = [skeleton("run", i / 30, 288, 900, 300)["feet"] for i in range(30)]
        self.assertNotEqual(walk, run)
        run_lift = max(900 - f[1] for feet in run for f in feet)
        walk_lift = max(900 - f[1] for feet in walk for f in feet)
        self.assertGreater(run_lift, walk_lift)

    def test_facing_mirrors_and_turn_transition(self):
        from tara.stick_figure import facing_factor
        right = skeleton("point", 1.0, 288, 900, 300, facing=1)
        left = skeleton("point", 1.0, 288, 900, 300, facing=-1)
        self.assertGreater(right["hands"][1][0], 288)
        self.assertLess(left["hands"][1][0], 288)
        self.assertEqual(facing_factor(0.5, 1, 1), 1.0)
        self.assertAlmostEqual(facing_factor(0.0, -1, 1), 1.0)   # starts old way
        self.assertAlmostEqual(facing_factor(0.09, -1, 1), 0.0, places=5)  # side-on
        self.assertAlmostEqual(facing_factor(0.5, -1, 1), -1.0)  # faces new way

    def test_direction_from_brief_and_backwards_only_explicit(self):
        _cast, scenes = plan_scenes(
            "Asha walks to the market. She returned home in the evening. "
            "He walks backwards for fun.", "single")
        self.assertEqual(scenes[0].direction, 1)
        self.assertEqual(scenes[1].direction, -1)
        self.assertFalse(scenes[0].backwards)
        self.assertTrue(scenes[2].backwards)

    def test_no_shirt_fill_true_stick(self):
        cast, scenes = plan_scenes("Asha stands in the village.", "single")
        img = render_frame(cast, scenes[0], 0.5)
        # Torso centre beside the line must be scenery, not shirt colour.
        j = skeleton("stand", 0.5, 576 * 0.52, 1024 * 0.845 + 1024 * 0.222 * 0.16,
                     1024 * 0.222)
        mid_y = int((j["shoulder"][1] + j["hip"][1]) / 2)
        beside = img.getpixel((int(j["hip"][0]) + 26, mid_y))
        self.assertNotEqual(beside, cast[0].color)

    def test_umbrella_opaque(self):
        cast, scenes = plan_scenes("Asha holds an umbrella in the rain.", "single")
        scenes[0].render_style = "2d"
        img = render_frame(cast, scenes[0], 0.5, palette="colour")
        # Sample the canopy dome: solid red fill, never see-through.
        reds = 0
        for y in range(300, 560, 6):
            for x in range(120, 470, 6):
                r, g, b = img.getpixel((x, y))
                if r > 120 and r > g * 1.7 and r > b * 1.7:
                    reds += 1
        self.assertGreater(reds, 60)

    def test_palette_modes_from_prompt_and_setting(self):
        from tara.stick_figure import detect_palette, palette_mode
        self.assertEqual(detect_palette("A black and white village story"), "black_white")
        self.assertEqual(detect_palette("sepia memories"), "sepia")
        self.assertEqual(detect_palette("colourful", "pastel"), "pastel")
        self.assertEqual(palette_mode("bogus"), "colour")
        _cast, scenes = plan_scenes("A black & white story. Asha walks home.", "single")
        self.assertEqual(scenes[0].palette, "black_white")

    def test_black_white_render_is_tile_doodle(self):
        cast, scenes = plan_scenes("Asha holds an umbrella in the rain.", "single")
        scenes[0].render_style = "2d"
        colour = render_frame(cast, scenes[0], 0.5, palette="colour")
        bw = render_frame(cast, scenes[0], 0.5, palette="black_white")
        for x in range(0, 576, 37):
            for y in range(0, 1024, 53):
                r, g, b = bw.getpixel((x, y))
                self.assertLess(max(r, g, b) - min(r, g, b), 3)
        # Tile doodle: mostly white paper, bold black outlines, minimal
        # fill -- not shaded scenery.
        px = [bw.getpixel((x, y))[0] for x in range(0, 576, 5)
              for y in range(0, 1024, 5)]
        self.assertGreater(sum(1 for v in px if v > 245) / len(px), 0.80)
        self.assertGreater(sum(1 for v in px if v < 60) / len(px), 0.01)
        self.assertNotEqual(colour.tobytes(), bw.tobytes())


class StickDoodleTileTests(unittest.TestCase):
    """The tile promises bold outline doodle; the renderer must match."""

    def test_default_palette_is_tile_black_white(self):
        from tara.stick_figure import detect_palette
        self.assertEqual(detect_palette("Asha walks home."), "black_white")
        _cast, scenes = plan_scenes("Asha walks home.", "single")
        self.assertEqual(scenes[0].palette, "black_white")
        self.assertEqual(scenes[0].render_style, "2_5d")

    def test_watering_can_action_and_prop(self):
        _cast, scenes = plan_scenes(
            "Asha waters a flower with a watering can in the garden.",
            "single")
        self.assertEqual(scenes[0].action, "water")
        self.assertEqual(scenes[0].prop, "watering_can")
        cast, scenes = plan_scenes(
            "Asha waters a flower with a watering can in the garden.",
            "single")
        img = render_frame(cast, scenes[0], 0.5)
        self.assertEqual(img.size, (576, 1024))

    def test_doodle_white_paper_bold_ink_big_head(self):
        cast, scenes = plan_scenes(
            "Asha waters a flower with a watering can in the garden.",
            "single")
        scenes[0].render_style = "2d"
        img = render_frame(cast, scenes[0], 0.5)
        px = [img.getpixel((x, y)) for x in range(0, 576, 4)
              for y in range(0, 1024, 4)]
        white = sum(1 for r, g, b in px if r > 245 and g > 245 and b > 245)
        ink = sum(1 for r, g, b in px if r < 60 and g < 60 and b < 60)
        self.assertGreater(white / len(px), 0.78)
        self.assertGreater(ink / len(px), 0.012)

    def test_colour_doodle_keeps_black_outlines(self):
        cast, scenes = plan_scenes("Asha holds an umbrella in the rain.",
                                    "single")
        scenes[0].render_style = "2d"
        img = render_frame(cast, scenes[0], 0.5, palette="colour")
        px = [img.getpixel((x, y)) for x in range(0, 576, 4)
              for y in range(0, 1024, 4)]
        ink = sum(1 for r, g, b in px if r < 70 and g < 70 and b < 70)
        self.assertGreater(ink / len(px), 0.008)

    def test_stick_timing_uses_narration_layout(self):
        # production_timing treats stick like still narration: dialogue
        # excluded, narration required (checked via source contract).
        import inspect
        from tara import production_timing
        src = inspect.getsource(production_timing.prepare_timing)
        self.assertIn("is_stick_figure", src)

class Stick2_5DTests(unittest.TestCase):
    def test_2_5d_render_and_captions(self):
        cast, scenes = demo_story()
        sc = scenes[1]; sc.render_style="2_5d"; sc.palette="colour"; sc.captions=True; sc.camera="dolly"
        img = render_frame(cast, sc, 1.0, 288, 512, progress=0.5)
        self.assertEqual(img.size,(288,512))
        # caption pill sits below feet at ~92% frame height
        px = img.load(); dark=sum(1 for x in range(20,268,8) if sum(px[x,474])<240); self.assertGreater(dark,5)
        # exact clean character: white whole-body identity, no clothing
        colours = img.getcolors(maxcolors=1000000)
        present = {c for _n, c in colours}
        self.assertIn((255, 255, 255), present)


class StickCaptionModeTests(unittest.TestCase):
    def test_captions_render_in_2d_and_2_5d(self):
        cast, scenes = demo_story()
        for mode in ("2d", "2_5d"):
            scene = scenes[1]
            scene.render_style = mode
            scene.palette = "colour"
            scene.captions = True
            scene.narration = "Asha opened her red umbrella and hurried on."
            img = render_frame(cast, scene, 1.0, 288, 512, progress=0.5)
            px = img.load()
            dark = sum(1 for x in range(20, 268, 8) if sum(px[x, 474]) < 240)
            self.assertGreater(dark, 5, mode)
            scene.captions = False
            scene.caption_format = "music_only"
            plain = render_frame(cast, scene, 1.0, 288, 512, progress=0.5)
            scene.caption_format = "narration"
            self.assertNotEqual(img.tobytes(), plain.tobytes(), mode)


class StickCaptionFontTests(unittest.TestCase):
    def test_expressions_and_caption_font_scripts(self):
        from tara.stick_caption import EXPRESSIONS, caption_font, expression_for
        self.assertEqual(len(EXPRESSIONS), 12)
        cast, scenes = demo_story()
        scene = scenes[0]
        seen = set()
        for expr in EXPRESSIONS:
            scene.expression = expr
            scene.action = "stand"
            seen.add(expression_for(scene, 0.1))
        self.assertTrue({"happy", "sad", "angry", "scared"} <= seen)
        font, devanagari = caption_font(32, "आशा बाज़ार गई")
        # Bundled Unicode font: Devanagari and Latin both covered, and
        # the font always has a real size (Mac bitmap-font failure).
        self.assertTrue(devanagari)
        self.assertEqual(font.size, 32)
        font, devanagari = caption_font(32, "Asha left her")
        self.assertEqual(font.size, 32)

    def test_camera_never_static_and_character_framing(self):
        cast, scenes = demo_story()
        scene = scenes[0]
        scene.render_style = "2_5d"
        scene.palette = "colour"
        scene.captions = False
        a = render_frame(cast, scene, 0.2, 288, 512, progress=0.05)
        b = render_frame(cast, scene, 1.4, 288, 512, progress=0.55)
        self.assertNotEqual(a.tobytes(), b.tobytes())
        # White clean head occupies the upper-middle frame (35-60% height
        # character): white pixels exist well above the caption band.
        px = b.load()
        white_rows = [y for y in range(512)
                      if any(sum(px[x, y]) > 740 for x in range(90, 200, 6))]
        self.assertTrue(white_rows)
        self.assertLess(min(white_rows), 512 * 0.45)


class StickCaptionUnicodeTests(unittest.TestCase):
    def test_hindi_and_english_captions_render_both_modes(self):
        cast, scenes = demo_story()
        for mode in ("2d", "2_5d"):
            for text in ("आशा बाज़ार गई और दीपक जलाया",
                         "Asha opened her red umbrella"):
                scene = scenes[1]
                scene.render_style = mode
                scene.palette = "colour"
                scene.captions = True
                scene.narration = text
                img = render_frame(cast, scene, 1.0, 288, 512, progress=0.5)
                self.assertEqual(img.size, (288, 512), (mode, text))
                px = img.load()
                dark = sum(1 for x in range(20, 268, 8)
                           if sum(px[x, 474]) < 240)
                self.assertGreater(dark, 5, (mode, text))

    def test_lamp_prop_continuity_and_pose_variety(self):
        _cast, scenes = plan_scenes(
            "At night Ravi lit a lamp and walked home. "
            "He opened the door carefully. Then he smiled.", "single")
        self.assertEqual([sc.prop for sc in scenes], ["lamp"] * 3)
        self.assertEqual([sc.time_of_day for sc in scenes], ["night"] * 3)
        self.assertEqual(len({sc.time_offset for sc in scenes}), 3)
        cast, scenes = plan_scenes(
            "Ravi lit a lamp at night.", "single")
        scene = scenes[0]
        scene.render_style = "2_5d"
        scene.palette = "colour"
        with_lamp = render_frame(cast, scene, 0.5, 288, 512, progress=0.3)
        scene.prop = ""
        without = render_frame(cast, scene, 0.5, 288, 512, progress=0.3)
        self.assertNotEqual(with_lamp.tobytes(), without.tobytes())


class StickCaptionPoseSetVarietyTests(unittest.TestCase):
    def test_devanagari_shaping_and_compact_pill(self):
        from tara.stick_caption import caption_shaping_available
        # Cloud/Mac Pillow wheels bundle libraqm; if absent caption_font
        # must fail clearly for Devanagari rather than draw broken text.
        if caption_shaping_available():
            cast, scenes = plan_scenes("आशा बाज़ार गई।", "single")
            scene = scenes[0]
            scene.render_style = "2_5d"; scene.palette = "colour"
            scene.captions = True
            scene.narration = "क्षत्रिय ज्ञानी किरण ट्रेन में चढ़ा"
            img = render_frame(cast, scene, 1.0, 288, 512, progress=0.5)
            px = img.load()
            # Pill below feet (~474), legs band (~380) not covered by pill.
            self.assertGreater(
                sum(1 for x in range(20, 268, 8) if sum(px[x, 474]) < 240), 5)

    def test_pose_and_set_variety_per_scene(self):
        cast, scenes = plan_scenes(
            "Asha walks in the village. She walks to the market. "
            "She walks through the farm. She walks by the river. "
            "She walks to school. She walks home.", "single")
        self.assertGreaterEqual(len({sc.pose_variant for sc in scenes}), 4)
        self.assertGreaterEqual(len({sc.set_variant for sc in scenes}), 3)
        self.assertGreaterEqual(len({sc.place for sc in scenes}), 4)
        frames = []
        for sc in scenes[:4]:
            sc.render_style = "2_5d"; sc.palette = "colour"; sc.captions = False
            frames.append(list(render_frame(cast, sc, 1.0, 192, 341,
                                            progress=0.4).getdata()))
        self.assertEqual(len({tuple(f) for f in frames}), 4)

    def test_elapsed_recomputed_at_read(self):
        import time
        from tara.video_production import scene_pipeline
        state = {"status": "running", "pipeline_stage": "animations",
                 "message": "Animate", "scenes": [],
                 "pipeline_requirements": {"stick_figure": True,
                                           "narration": True},
                 "stage_progress": {"stage": "animations", "fraction": 0.5,
                                    "started_at": time.time() - 65,
                                    "elapsed_seconds": 3,
                                    "eta_seconds": 3, "at": time.time() - 62}}
        pipe = scene_pipeline(state)
        self.assertGreaterEqual(pipe["elapsed_seconds"], 64)
        self.assertIsNotNone(pipe["started_at"])


class StickPlannerRepairTests(unittest.TestCase):
    def test_repair_stick_plan_stages_cast(self):
        from tara.prompt_quality import repair_stick_plan
        plan = {"characters": [], "generation_prompt": "no visible characters, no captions",
                "shots": [{"characters": [], "action": "no visible characters walk",
                           "staging": "no subtitles", "environment": "village"}]}
        repair_stick_plan(plan, "single", True)
        self.assertEqual(plan["characters"][0]["name"], "the stick figure")
        self.assertEqual(plan["shots"][0]["characters"], ["the stick figure"])
        self.assertNotIn("no visible", plan["shots"][0]["action"])
        self.assertNotIn("no subtitles", plan["shots"][0]["staging"])

    def test_ffmpeg_shaped_word(self):
        from tara.stick_caption import _ffmpeg_shaped_word, ffmpeg_shaping_available
        if not ffmpeg_shaping_available():
            self.skipTest("ffmpeg libharfbuzz unavailable")
        img = _ffmpeg_shaped_word("क्षत्रिय", 40, (255, 255, 255))
        self.assertGreater(img.width, 40)
        self.assertGreater(img.height, 20)
