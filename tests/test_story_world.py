import unittest

from tara.story_world import (STYLE_RENDERERS, CharacterBible, WorldBible,
                              arc_roles, plan_arc, proportion_prompt,
                              quality_issues, world_prompt)


class StoryWorldTests(unittest.TestCase):
    def test_arc_roles_lengths(self):
        self.assertEqual(arc_roles(1), ["hook"])
        self.assertEqual(arc_roles(6),
                         ["hook", "problem", "effort", "turn",
                          "resolution", "moral"])
        self.assertEqual(len(arc_roles(9)), 9)
        self.assertEqual(arc_roles(9)[-1], "moral")

    def test_plan_arc_emotions_and_camera(self):
        beats = plan_arc(["Asha leaves home.", "Rain falls.", "She waits.",
                          "Sun returns.", "She shares mangoes.",
                          "Kindness wins."])
        self.assertEqual(beats[1].emotion, "sad")
        self.assertIn("parallax", beats[0].composition())
        self.assertEqual(quality_issues(beats, ["Asha"]), [])

    def test_quality_gate_catches_missing_narration(self):
        beats = plan_arc(["One.", "", "Three.", "Four."])
        self.assertTrue(any("no narration" in i
                            for i in quality_issues(beats, ["Asha"])))

    def test_world_prompt_proportions_and_locks(self):
        beat = plan_arc(["Rain."] * 6)[1]
        beat.prop = "umbrella"
        text = world_prompt(WorldBible(place="village", weather="rain"),
                            [CharacterBible("Asha", "young woman, dark curls",
                                            "red dress")], beat)
        self.assertIn("door 1.16", text)
        self.assertIn("exactly one umbrella", text)
        self.assertIn("Asha", text)
        self.assertIn("weather outdoors only", text)
        self.assertIn("1.16", proportion_prompt())

    def test_only_comic_and_stick_implemented_now(self):
        implemented = {k for k, v in STYLE_RENDERERS.items() if v.implemented}
        self.assertEqual(implemented, {"comic_book", "stick_figure"})

    def test_stick_uses_shared_world_sizes(self):
        from tara.stick_figure import WORLD, demo_story
        from tara.story_world import OBJECT_SIZES
        self.assertEqual(WORLD, OBJECT_SIZES)
        _cast, scenes = demo_story()
        self.assertEqual([s.arc_role for s in scenes],
                         ["hook", "problem", "effort", "turn",
                          "resolution", "moral"])


if __name__ == "__main__":
    unittest.main()
