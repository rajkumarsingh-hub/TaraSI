import inspect
import unittest

from tara.production_contract import (
    Progress, elapsed_eta, guard_model_route, preflight, retake_plan)
from tara.video_production import (
    PIPELINE_STAGE_IDS, pipeline_requirements, record_pipeline_stage,
    scene_pipeline)
from tara.voice_presets import manifest_preset, narration_profile, preset_id


class ProductionContractTests(unittest.TestCase):
    def test_preflight_estimates_and_draft(self):
        result = preflight(
            [{"start": 0, "end": 240}, {"duration": 5}],
            576, 1024, fps=24)
        self.assertEqual(result["scenes"], 2)
        self.assertEqual(result["frames"], 240 + 120)
        self.assertGreater(result["estimated_seconds"], 0)
        self.assertEqual(result["draft"]["width"], 320)
        heavy = preflight([{"duration": 10}], 1080, 1920, fps=24)
        self.assertTrue(heavy["warnings"])
        self.assertFalse(heavy["fits"])

    def test_preflight_duration_mismatch_warning(self):
        result = preflight([{"duration": 31.13}], 576, 1024, fps=24,
                           planned_duration=10)
        self.assertIsNotNone(result["duration_warning"])
        self.assertIn("31.1s", result["duration_warning"])
        close = preflight([{"duration": 10.5}], 576, 1024, fps=24,
                          planned_duration=10)
        self.assertIsNone(close["duration_warning"])

    def test_progress_elapsed_eta(self):
        progress = Progress(10, stage="animations", started=0)
        report = progress.update(5)
        self.assertEqual(report["percent"], 50.0)
        self.assertIsNotNone(report["eta_seconds"])
        elapsed, eta = elapsed_eta(100.0, 0.5, now=110.0)
        self.assertEqual((elapsed, eta), (10.0, 10.0))
        self.assertEqual(elapsed_eta(None, 0.5), (None, None))

    def test_retake_keeps_other_scenes_and_extend_validates(self):
        scenes = [{"duration": 3}, {"duration": 4}, {"duration": 5}]
        plan = retake_plan(scenes, 1, extend_seconds=2)
        self.assertEqual(plan["retake"], [1])
        self.assertEqual(plan["keep"], [0, 2])
        self.assertEqual(plan["scenes"][1]["duration"], 6)
        self.assertEqual(scenes[1]["duration"], 4)  # original untouched
        with self.assertRaises(ValueError):
            retake_plan(scenes, 9)
        with self.assertRaises(ValueError):
            retake_plan(scenes, 0, extend_seconds=-1)

    def test_stick_never_routes_to_model_work(self):
        for route in ("ltx", "lipdub", "load_model", "character_video"):
            with self.assertRaises(ValueError):
                guard_model_route({"visual_style": "stick_figure"}, route)
            with self.assertRaises(ValueError):
                guard_model_route("stick_figure", route)
        self.assertTrue(guard_model_route(
            {"visual_style": "comic_book"}, "ltx"))
        self.assertTrue(guard_model_route(
            {"visual_style": "stick_figure"}, "stick_render"))

    def test_stick_stage_guard_and_elapsed_eta_in_pipeline(self):
        project = {"manifest": {"visual_style": "stick_figure",
                                "narration_requested": True}}
        state = {"status": "working", "scenes": [{"shot": {}}]}
        state["pipeline_requirements"] = pipeline_requirements(project, state)
        for stage in ("model", "lipdub", "sync", "images", "references"):
            self.assertIsNone(
                record_pipeline_stage(state, stage, "must not appear"))
        record_pipeline_stage(state, "voice", "Preparing narration voice…",
                              progress=0.5)
        pipe = scene_pipeline(state, project)
        labels = [s["label"] for s in pipe["steps"]]
        self.assertIn("Prepare Voice", labels)
        self.assertIn("Measure Narration", labels)
        self.assertNotIn("Load video model", labels)
        self.assertFalse(any("character" in label.lower()
                             for label in labels))
        active = [s for s in pipe["steps"] if s["status"] == "active"]
        self.assertEqual(active[0]["id"], "voice")
        self.assertIsNotNone(active[0]["elapsed_seconds"])

    def test_voice_stage_before_timing(self):
        # Synthesis (voice) is the long work; measuring comes after.
        self.assertLess(PIPELINE_STAGE_IDS.index("voice"),
                        PIPELINE_STAGE_IDS.index("timing"))
        from tara import production_timing
        src = inspect.getsource(production_timing.prepare_timing)
        self.assertIn('stage="voice"', src)
        self.assertIn('stage="timing"', src)


class VoicePresetTests(unittest.TestCase):
    def test_deep_narrator_is_approved_default(self):
        self.assertEqual(preset_id("deep_narrator"), "deep_narrator")
        self.assertEqual(preset_id("energetic_hindi"), "energetic_hindi")
        self.assertEqual(preset_id(""), "deep_narrator")
        self.assertEqual(preset_id("bogus"), "deep_narrator")
        self.assertEqual(manifest_preset({})["rate_wpm"], 140)
        self.assertEqual(manifest_preset({"voice_preset": "bogus"})["rate_wpm"], 140)

    def test_preset_rates_and_profile(self):
        deep = manifest_preset({"voice_preset": "deep_narrator"})
        energetic = manifest_preset({"voice_preset": "energetic_hindi"})
        self.assertLess(deep["rate_wpm"], energetic["rate_wpm"])
        # No pitch shift: asetrate drags formants down and muffles.
        self.assertEqual(deep["pitch_semitones"], 0)
        self.assertLess(deep["target_f0_hz"], energetic["target_f0_hz"])
        profile = narration_profile(
            {"voice_preset": "deep_narrator"}, {"name": "Narrator"})
        self.assertIn("Deep", profile["voice_description"])
        self.assertEqual(
            narration_profile({}, {"name": "Narrator"})["voice_preset"],
            "deep_narrator")

    def test_preset_wired_into_scene_speech(self):
        from tara import scene_speech
        src = inspect.getsource(scene_speech)
        self.assertIn("manifest_preset", src)
        self.assertIn("synthesize_preset_narration", src)
        self.assertIn("clarity_filter", src)
        self.assertNotIn("asetrate", src)


if __name__ == "__main__":
    unittest.main()
