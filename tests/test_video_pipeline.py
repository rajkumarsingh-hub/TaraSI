import unittest

from tara.video_production import (
    PIPELINE_STAGE_IDS, PIPELINE_STEPS, pipeline_requirements,
    record_pipeline_stage, scene_pipeline)


class UnifiedPipelineTests(unittest.TestCase):
    def test_all_new_video_stages_kept(self):
        for stage in ("planning", "timing", "references", "reference_review",
                      "images", "image_review", "animations", "video_review",
                      "assembly", "sound", "quality", "export", "complete"):
            self.assertIn(stage, PIPELINE_STAGE_IDS)

    def test_character_stages_mixed_in_order(self):
        ids = PIPELINE_STAGE_IDS
        self.assertLess(ids.index("voice"), ids.index("timing"))  # synthesize, then measure
        self.assertLess(ids.index("timing"), ids.index("references"))
        self.assertLess(ids.index("image_review"), ids.index("model"))
        self.assertLess(ids.index("model"), ids.index("animations"))
        self.assertLess(ids.index("sound"), ids.index("sync"))
        self.assertLess(ids.index("sync"), ids.index("lipdub"))
        self.assertLess(ids.index("lipdub"), ids.index("lip_check"))
        self.assertLess(ids.index("lip_check"), ids.index("quality"))

    def test_stage_progress_and_log(self):
        state = {"status": "working", "scenes": [
            {"image_status": "approved", "video_status": "ready"}]}
        record_pipeline_stage(state, "model", "Load video model…")
        record_pipeline_stage(state, "animations", "Animate scenes · Animation stage 1 of 1")
        pipeline = scene_pipeline(state)
        self.assertEqual(pipeline["stage"], "animations")
        self.assertEqual(len(pipeline["steps"]), len(PIPELINE_STEPS) - 2)  # still-only stages hidden
        by_id = {s["id"]: s["status"] for s in pipeline["steps"]}
        self.assertEqual(by_id["model"], "complete")
        self.assertEqual(by_id["animations"], "active")
        self.assertEqual(by_id["lipdub"], "waiting")
        self.assertEqual([e["stage"] for e in pipeline["log"]],
                         ["model", "animations"])

    def test_review_and_complete_states(self):
        state = {"status": "video_review", "pipeline_stage": "animations",
                 "scenes": []}
        by_id = {s["id"]: s["status"] for s in scene_pipeline(state)["steps"]}
        self.assertEqual(by_id["video_review"], "review")
        state = {"status": "complete", "pipeline_stage": "complete", "scenes": []}
        self.assertTrue(all(s["status"] == "complete"
                            for s in scene_pipeline(state)["steps"]))

    def test_conditional_stages_only_when_applicable(self):
        def ids(project, state):
            return [s["id"] for s in scene_pipeline(state, project)["steps"]]

        # Silent abstract video: no voice/audio/sync/LipDub/references.
        silent = ids({"manifest": {"story_plan": {"shots": [{"action": "shapes"}]}}},
                     {"status": "working", "scenes": [{"shot": {"action": "shapes"}}]})
        for stage in ("voice", "references", "reference_review", "sound",
                      "sync", "lipdub", "lip_check"):
            self.assertNotIn(stage, silent)
        self.assertIn("image_review", silent)  # approval gates stay

        # Narration without lip-sync: voice/sound/sync, but no LipDub.
        narrated = ids({"manifest": {"narration_requested": True,
                                     "story_plan": {"narration": [{"text": "Once"}]}}},
                       {"status": "working", "scenes": [{"shot": {}}]})
        for stage in ("voice", "sound", "sync"):
            self.assertIn(stage, narrated)
        self.assertNotIn("lipdub", narrated)
        self.assertNotIn("lip_check", narrated)

        # Ambience only: sound, but no voice/sync.
        ambient = ids({"manifest": {"ambience_requested": True}},
                      {"status": "working", "scenes": [{"shot": {}}]})
        self.assertIn("sound", ambient)
        self.assertNotIn("voice", ambient)

        # Speaking character with lip-sync requested: every stage.
        speaking = ids({"manifest": {"lip_synced_requested": True,
                                     "character_profiles": [{"name": "Krish"}],
                                     "story_plan": {"dialogues": [
                                         {"speaker": "Krish", "text": "Hello"}]}}},
                       {"status": "working",
                        "scenes": [{"shot": {"characters": ["Krish"]}}]})
        self.assertEqual(len(speaking), len(PIPELINE_STEPS) - 2)
        self.assertNotIn("narration_script", speaking)
        self.assertNotIn("zoom", speaking)

    def test_inapplicable_stage_not_logged_or_counted(self):
        project = {"manifest": {}}
        state = {"status": "working", "scenes": [{"shot": {}}],
                 "pipeline_stage": "lipdub",
                 "pipeline_log": [{"stage": "lipdub", "message": "x"},
                                  {"stage": "images", "message": "y"}]}
        pipeline = scene_pipeline(state, project)
        self.assertEqual([e["stage"] for e in pipeline["log"]], ["images"])
        self.assertEqual(pipeline["stage_total"], len(pipeline["steps"]))
        self.assertFalse(pipeline["requirements"]["lip_sync"])
        guarded = {"pipeline_requirements": pipeline_requirements(
            project, {"scenes": [{"shot": {}}]})}
        self.assertIsNone(record_pipeline_stage(guarded, "lipdub", "no"))
        self.assertNotIn("pipeline_stage", guarded)

    def test_no_designs_removes_reference_stages(self):
        project = {"manifest": {"character_profiles": [{"name": "Krish"}]}}
        state = {"status": "working", "scenes": [{"shot": {"characters": ["Krish"]}}],
                 "designs": [], "designs_ready": True}
        ids = [s["id"] for s in scene_pipeline(state, project)["steps"]]
        self.assertNotIn("references", ids)
        self.assertNotIn("reference_review", ids)


if __name__ == "__main__":
    unittest.main()


class StickPipelineRegressionTests(unittest.TestCase):
    def test_activity_poll_keeps_stick_stages_no_ltx(self):
        # video_service polls scene_pipeline(state) with no project; the
        # stored requirements must retain stick_figure or the UI falls
        # back to Load video model / Animate and check scenes.
        project = {"manifest": {"visual_style": "stick_figure",
                                "narration_requested": True,
                                "ambience_requested": True}}
        state = {"status": "working", "scenes": [{"shot": {}}] * 7}
        state["pipeline_requirements"] = pipeline_requirements(project, state)
        self.assertFalse(state["pipeline_requirements"]["animated"])
        record_pipeline_stage(state, "animations",
                              "Render Stick Animation · Scene 1 of 7",
                              progress=0.01)
        pipe = scene_pipeline(state)  # no project: activity poll path
        labels = [s["label"] for s in pipe["steps"]]
        self.assertIn("Render Stick Animation", labels)
        self.assertNotIn("Load video model", labels)
        self.assertNotIn("Animate and check scenes", labels)
        active = [s for s in pipe["steps"] if s["status"] == "active"]
        self.assertEqual(active[0]["id"], "animations")
        self.assertEqual(active[0]["progress"], 0.01)
