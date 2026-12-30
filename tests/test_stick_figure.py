import unittest

from tara.stick_figure import (ACTIONS, STICK_STAGES, build_cast, cast_mode,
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
        self.assertEqual(scenes[0].action, "walk")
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
