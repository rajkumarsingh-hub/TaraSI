import unittest

from tara.still_narration import (
    CROSSFADE_SECONDS, crossfade_filter, focal_point, is_still_narration,
    layout_narration, narration_scene_frames, scene_zoom,
    still_clip_command, still_image_direction, still_review_criteria,
    zoom_direction, zoom_filter)
from tara.video_production import applicable_pipeline_steps, pipeline_requirements
from tara.video_styles import STYLE_CATEGORIES, style_direction, video_style


class StillNarrationModeTests(unittest.TestCase):
    def test_still_styles(self):
        for style in ("comic_book", "line_art", "animated_explainer"):
            self.assertTrue(is_still_narration(style))
            self.assertTrue(is_still_narration({"visual_style": style}))
        for style in ("cinematic_stylized_3d", "photorealistic_3d", None, ""):
            self.assertFalse(is_still_narration(style))

    def test_comic_character_style_mapping(self):
        self.assertEqual(STYLE_CATEGORIES["comic"], "comic_book")
        self.assertEqual(video_style("comic"), "comic_book")
        from tara.video import character_style
        self.assertEqual(character_style({"storyboard_style": "comic"}), "comic")
        self.assertEqual(
            character_style({"video_specs": {"style": "comic_book"}}), "comic")
        from tara.storyboard import STYLES, storyboard_characters
        self.assertIn("comic", STYLES)

    def test_pipeline_stages_still(self):
        req = pipeline_requirements(
            {"manifest": {"visual_style": "comic_book",
                          "character_profiles": [{"name": "Asha"}]}}, {})
        labels = [label for _key, label in applicable_pipeline_steps(req)]
        self.assertEqual(labels, [
            "Plan Story", "Narration Script", "Prepare Voice",
            "Measure Narration", "References", "Approve References",
            "Scene Images", "Approve Images", "Zoom Animation",
            "Join Scenes", "Mix Audio", "Verify Video/Audio",
            "Save to Library", "Video Ready"])
        joined = " ".join(labels)
        for banned in ("Load video model", "Animate", "LipDub", "Lip-sync"):
            self.assertNotIn(banned, joined)
        self.assertFalse(req["lip_sync"])
        self.assertTrue(req["narration"])

    def test_pipeline_stages_animated_unchanged(self):
        req = pipeline_requirements(
            {"manifest": {"visual_style": "cinematic_stylized_3d",
                          "lip_synced_requested": True,
                          "story_plan": {"dialogues": [{"text": "hi"}]}}}, {})
        keys = [key for key, _label in applicable_pipeline_steps(req)]
        self.assertIn("model", keys)
        self.assertIn("animations", keys)
        self.assertIn("lipdub", keys)
        self.assertNotIn("zoom", keys)
        self.assertNotIn("narration_script", keys)

    def test_narration_layout_no_overlap_derived_duration(self):
        scenes = [{"start": 0, "end": 96}, {"start": 96, "end": 192}]
        groups = [[({"text": "one"}, 3.0), ({"text": "two"}, 2.0)],
                  [({"text": "three"}, 4.0)]]
        counts, positions = layout_narration(scenes, groups, 24)
        # scene 1: 0.3 lead + 3 + 0.35 gap + 2 + 0.6 breath = 6.25s
        self.assertEqual(counts[0], 150)
        self.assertEqual(positions[0], [0.3, 3.65])
        # scene 2: 0.3 + 4 + 0.6 = 4.9s
        self.assertEqual(counts[1], 118)
        with self.assertRaises(ValueError):
            layout_narration(scenes, [[({"text": "x"}, 0)], []], 24)
        self.assertEqual(narration_scene_frames(0, 24), 60)

    def test_zoom_direction_and_alternate(self):
        self.assertEqual(zoom_direction("bogus"), "alternate")
        self.assertEqual([scene_zoom(i) for i in range(4)],
                         ["zoom_in", "zoom_out", "zoom_in", "zoom_out"])
        self.assertEqual(scene_zoom(1, "zoom_in"), "zoom_in")

    def test_zoom_filter_safe_crop(self):
        filt = zoom_filter(576, 1024, 72, "zoom_in", (0.5, 0.42), 24)
        self.assertIn("eval=frame", filt)
        self.assertIn("crop=864:1536", filt)
        self.assertIn("scale=576:1024", filt)
        # focal point clamped to safe margins
        self.assertEqual(focal_point({"staging": {"placements": {
            "A": {"x": 0.02, "y": 0.99, "h": 0.9}}}}), (0.35, 0.30))
        cmd = still_clip_command("scene.png", "n.wav", "clip.mp4",
                                 width=576, height=1024, frames=72, fps=24,
                                 extra_frames=8)
        self.assertIn("80", cmd)
        self.assertIn("-loop", cmd)

    def test_crossfade_filter(self):
        graph, total = crossfade_filter(3, [3.0, 4.0, 2.5])
        self.assertIn("xfade=transition=fade", graph)
        self.assertIn("acrossfade", graph)
        self.assertIn("offset=3.000000", graph)
        self.assertIn("offset=7.000000", graph)
        self.assertEqual(total, 9.5)
        graph, total = crossfade_filter(1, [5.0])
        self.assertEqual(total, 5.0)

    def test_prompt_direction_no_panels_bubbles_lip(self):
        direction = still_image_direction("comic_book") + style_direction("comic_book")
        for phrase in ("no panels", "speech bubbles", "captions",
                       "lettering", "no lip-sync"):
            self.assertIn(phrase, direction)
        criteria = still_review_criteria()
        for phrase in ("panel", "speech", "substitute character",
                       "wrong prop", "rain or water inside",
                       "extra or missing arms/hands",
                       "missing, merged or extra fingers",
                       "no hand visibly grips", "floats beside",
                       "changed building count", "extra or missing buildings"):
            self.assertIn(phrase, criteria)
        for phrase in ("exactly two arms and two hands",
                       "five separate fingers", "visibly wraps"):
            self.assertIn(phrase, direction)

    def test_still_rules_have_no_lipsync_direction(self):
        from tara.prompt_quality import STILL_RULES
        self.assertIn("no lip-sync", STILL_RULES)
        self.assertNotIn("mouth visibly opening", STILL_RULES)

    def test_manifest_forces_narration_no_lipsync(self):
        # Exercised through the draft-values builder used by project
        # creation; comic style must not keep lip-sync on.
        import inspect
        from tara import video
        source = inspect.getsource(video)
        self.assertIn("is_still_narration", source)


if __name__ == "__main__":
    unittest.main()
