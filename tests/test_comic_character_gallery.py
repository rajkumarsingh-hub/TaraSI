"""Synthetic gallery-character tests for comic/still production.

All characters here are synthetic fixtures. Cloud tests prove cast,
identity and review wiring only; image quality is verified on the Mac.
"""
import json
import tempfile
from pathlib import Path
import unittest
from unittest import mock

from tara.prompt_quality import derive_cast, sanitize_visual_text
from tara import video_production


SYNTH_A = {
    "id": "synthetic-a",
    "name": "Synthetic Asha",
    "description": "Synthetic Asha, seven years old, short black bob, "
                   "teal dress, yellow shoes.",
    "dialogue_style": "bright synthetic voice",
}
SYNTH_B = {
    "id": "synthetic-b",
    "name": "Synthetic Bruno",
    "description": "Synthetic Bruno, ten years old, curly red hair, "
                   "green jacket, brown boots.",
    "dialogue_style": "calm synthetic voice",
}


class GalleryCastTests(unittest.TestCase):
    def test_sole_selected_character_recasts_brief_role(self):
        brief = "OldRole waters a plant. OldRole opens a red umbrella."
        cast, name_map = derive_cast(
            brief, [SYNTH_A],
            [{"name": "OldRole",
              "visual_identity": "adult man in a purple suit"}])
        self.assertEqual([c["name"] for c in cast], ["Synthetic Asha"])
        self.assertIn("teal dress", cast[0]["visual_identity"])
        self.assertNotIn("purple suit", cast[0]["visual_identity"])
        self.assertEqual(name_map["oldrole"], "Synthetic Asha")
        text = sanitize_visual_text(brief, cast, cast, name_map)
        self.assertIn("Synthetic Asha waters", text)
        self.assertNotIn("OldRole", text)

    def test_switching_selection_changes_cast_and_identity(self):
        brief = "OldRole waters a plant in a courtyard."
        cast_a, _ = derive_cast(brief, [SYNTH_A], [])
        cast_b, _ = derive_cast(brief, [SYNTH_B], [])
        self.assertEqual(cast_a[0]["name"], "Synthetic Asha")
        self.assertEqual(cast_b[0]["name"], "Synthetic Bruno")
        self.assertIn("teal dress", cast_a[0]["visual_identity"])
        self.assertIn("green jacket", cast_b[0]["visual_identity"])
        self.assertNotIn("Synthetic Asha", cast_b[0]["visual_identity"])

    def test_multiple_selected_characters_stay_distinct(self):
        cast, name_map = derive_cast(
            "Synthetic Asha and Synthetic Bruno share an umbrella.",
            [SYNTH_A, SYNTH_B],
            [{"name": "Synthetic Asha",
              "visual_identity": "adult substitute in orange"},
             {"name": "Synthetic Bruno",
              "visual_identity": "toddler substitute in pink"}])
        self.assertEqual([c["name"] for c in cast],
                         ["Synthetic Asha", "Synthetic Bruno"])
        self.assertIn("teal dress", cast[0]["visual_identity"])
        self.assertIn("green jacket", cast[1]["visual_identity"])
        self.assertNotIn("orange", cast[0]["visual_identity"])
        self.assertNotIn("pink", cast[1]["visual_identity"])
        self.assertEqual(name_map["synthetic asha"], "Synthetic Asha")
        self.assertEqual(name_map["synthetic bruno"], "Synthetic Bruno")

    def test_planner_cannot_overwrite_selected_identity(self):
        cast, _ = derive_cast(
            "Synthetic Asha in a courtyard.", [SYNTH_A],
            [{"name": "Synthetic Asha",
              "visual_identity": "grown adult, orange vest, purple trousers"}])
        self.assertIn("seven years old", cast[0]["visual_identity"])
        self.assertNotIn("orange vest", cast[0]["visual_identity"])


class IdentityReviewTests(unittest.TestCase):
    def _storyboards(self, verdict):
        boards = mock.Mock()
        boards.settings.model = "synthetic-vision"
        boards.vision_chat.return_value = {
            "message": {"content": json.dumps(verdict)}}
        return boards

    def test_identity_gate_rejects_adult_substitute(self):
        boards = self._storyboards({
            "passed": False, "identity": False,
            "reason": "Visible adult man in orange vest; expected "
                      "seven-year-old in teal dress."})
        from PIL import Image
        with tempfile.TemporaryDirectory() as folder:
            scene = Path(folder) / "scene.png"
            ref = Path(folder) / "ref.png"
            Image.new("RGB", (32, 32), (10, 20, 30)).save(scene)
            Image.new("RGB", (32, 32), (200, 210, 220)).save(ref)
            passed, reason = video_production.identity_review(
                boards, scene, [ref],
                ["Synthetic Asha: seven years old, teal dress"])
        self.assertFalse(passed)
        self.assertIn("adult", reason)
        payload = boards.vision_chat.call_args.args[0]
        instruction = payload["messages"][0]["content"]
        self.assertIn("adult/teen substitute", instruction)
        self.assertIn("Synthetic Asha", instruction)

    def test_identity_gate_error_is_not_a_pass(self):
        boards = mock.Mock()
        boards.settings.model = "synthetic-vision"
        boards.vision_chat.side_effect = RuntimeError("reviewer down")
        passed, reason = video_production.identity_review(
            boards, "scene.png", [], ["Synthetic Asha: teal dress"])
        self.assertFalse(passed)
        self.assertIn("unavailable", reason)


class ZOnlySavedCharacterTests(unittest.TestCase):
    def test_z_only_with_saved_character_fails_directly(self):
        production = object.__new__(video_production.VideoProduction)
        project = {"manifest": {"image_mode": "z",
                                "character_profiles": [SYNTH_A]}}
        with self.assertRaisesRegex(ValueError, "cannot preserve a saved character"):
            production._images(project, mock.Mock(), {"scenes": []},
                               [], mock.Mock())


if __name__ == "__main__":
    unittest.main()
