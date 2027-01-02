import unittest

from tara.soundscape import music_present
from tara.stick_2_5d import REFERENCE_CHARACTER, character_audit
from tara.stick_figure import Scene, build_cast, render_frame, render_mode, render_mode_label
from tara.stick_growth import render_poster
from tara.video_text_check import _adjudicate, text_check_policy


class DimensionModeTests(unittest.TestCase):
    def test_only_2d_and_2_5d_are_user_modes_default_2_5d(self):
        self.assertEqual(render_mode(None), "2_5d")
        self.assertEqual(render_mode("2d"), "2d")
        self.assertEqual(render_mode("doodle"), "2d")
        for legacy in ("growth", "depth", "depth3d", "3d", "bogus"):
            self.assertEqual(render_mode(legacy), "2_5d", legacy)
        self.assertEqual(render_mode_label("2d"), "2D stick figure")
        self.assertEqual(render_mode_label("2_5d"), "2.5D clean stick figure")

    def test_exact_reference_character_contract(self):
        audit = character_audit()
        self.assertTrue(audit["ok"], audit)
        self.assertAlmostEqual(REFERENCE_CHARACTER["head_width"], 1 / 7.5)
        self.assertEqual(REFERENCE_CHARACTER["torso_diameter"],
                         REFERENCE_CHARACTER["limb_diameter"])
        self.assertFalse(REFERENCE_CHARACTER["clothing"])
        self.assertFalse(REFERENCE_CHARACTER["accessories"])
        self.assertFalse(REFERENCE_CHARACTER["face"])

    def test_both_modes_render_and_2_5d_poster(self):
        cast = build_cast("multiple", ["Hero", "Rival"], brief="race")
        for mode in ("2d", "2_5d"):
            scene = Scene(narration="Steady steps win.", action="run",
                          place="track", figures=[0, 1], duration=10,
                          render_style=mode, caption_format="captions_only",
                          captions=True, outcome="hero_wins")
            img = render_frame(cast, scene, 5, 360, 640, progress=0.55,
                               palette="colour" if mode == "2_5d" else "black_white")
            self.assertEqual(img.size, (360, 640))
        poster_scene = Scene(action="run", place="track", figures=[0, 1],
                             duration=10, render_style="2_5d",
                             outcome="hero_wins")
        self.assertEqual(render_poster(cast, poster_scene, "Steady Steps").size,
                         (1080, 1920))

    def test_2_5d_music_ambience_and_hud_policy_honoured(self):
        manifest = {"visual_style": "stick_figure",
                    "stick_render_mode": "2_5d",
                    "stick_caption_format": "captions_only",
                    "stick_captions": True, "stick_hud": True,
                    "stick_music": True, "ambience_requested": True,
                    "story_plan": {"characters": [{"name": "Hero"}],
                                   "narration": [{"text": "Steady steps"}]}}
        self.assertTrue(music_present(manifest, [], {"present": True},
                                      "captions_only"))
        policy = text_check_policy(manifest)
        self.assertTrue(policy["intentional_captions"])
        self.assertTrue(policy["intentional_hud"])

    def test_2d_hud_start_finish_not_blocked_by_ocr_gate(self):
        manifest = {"visual_style": "stick_figure",
                    "stick_render_mode": "2d", "stick_hud": True,
                    "stick_captions": True,
                    "story_plan": {"characters": [{"name": "Hero"}],
                                   "narration": [{"text": "Steady steps"}]}}
        policy = text_check_policy(manifest)
        self.assertTrue(policy["intentional_hud"])
        for text in ("START", "FINISH 75", "75 TO GO"):
            result = _adjudicate(
                {"status": "text_detected", "text": text,
                 "reason": "temporal_ocr"}, policy)
            self.assertEqual(result["status"], "clear", text)


if __name__ == "__main__":
    unittest.main()
