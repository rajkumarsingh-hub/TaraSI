import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tara.object_continuity import _inventory_conflict, assess_object_path
from tara.video_key_review import _object_repair_windows, _prop_windows
from tara.video import _ltx_scene_description, _normalize_video_story_plan
from scripts.calibrate_object_review import calibration_report, fit_score_calibration, metrics
from tara.video_speech_review import aligned_subtitles, evaluate_speech
from tara.video_review import summarize_review


class ObjectContinuityTests(unittest.TestCase):
    def test_story_plan_defaults_only_production_details(self):
        raw = {"characters": [], "shots": [{"start_seconds": 0, "end_seconds": 10,
                                             "characters": [], "action": "The sun rises.", "dialogue": []}]}
        plan = _normalize_video_story_plan(raw, 10, [])
        self.assertTrue(plan["shots"][0]["camera"])
        self.assertTrue(plan["shots"][0]["staging"])
        raw["shots"][0]["action"] = ""
        with self.assertRaises(RuntimeError):
            _normalize_video_story_plan(raw, 10, [])

    def test_speech_alignment_checks_words_and_times(self):
        manifest = {"lip_synced_requested": True, "story_plan": {"dialogues": [
            {"time_seconds": 6, "speaker": "Gardener", "text": "The flower grows."}]}}
        words = [{"text": text, "start": 2 + i / 2, "duration": 0.4}
                 for i, text in enumerate(["The", "flower", "grows."])]
        review = evaluate_speech(manifest, words, 10)
        self.assertEqual(review["status"], "timing_mismatch")
        self.assertIn("00:00:02,000", aligned_subtitles(manifest, review, 10))
        self.assertEqual(evaluate_speech(manifest, words + [words[0]], 10)["status"], "extraneous")
        self.assertEqual(evaluate_speech(manifest, [], 10)["status"], "unavailable")

    def test_inventory_confirms_repeated_duplicate_candidates(self):
        duplicate = {"objects": [{"name": "ball", "location": "table"},
                                 {"name": "ball", "location": "basket"}]}
        single = {"objects": [{"name": "ball", "location": "table"}]}
        self.assertIsNone(_inventory_conflict([single, duplicate, single], [0, 10, 20]))
        result = _inventory_conflict([duplicate, duplicate, single], [0, 10, 20])
        self.assertEqual(result["verdict"], "violation")
        self.assertEqual(result["first_visible_frame"], 10)

    def test_renderer_uses_scene_prose_without_planner_document(self):
        manifest = {"source_brief": "A gardener waters a flower.", "lip_synced_requested": True,
                    "story_plan": {"characters": [{"name": "Gardener", "visual_identity": "yellow coat"}],
                                   "shots": [{"start_seconds": 0, "end_seconds": 10, "action": "Water the flower"}],
                                   "dialogues": [{"time_seconds": 6, "speaker": "Gardener", "text": "It grows."}]}}
        prompt = _ltx_scene_description({"prompt": "MANDATORY RULES: planner document"}, manifest)
        self.assertIn("Water the flower", prompt)
        self.assertIn("It grows.", prompt)
        self.assertNotIn("MANDATORY RULES", prompt)
        self.assertNotIn("A gardener waters a flower.", prompt)
        self.assertIsNone(_ltx_scene_description({}, {**manifest, "story_plan_text_edited": True}))

    def test_windows_stay_in_shots_and_retake_ranges(self):
        story = {"shots": [{"start_seconds": 0, "end_seconds": 3},
                           {"start_seconds": 3, "end_seconds": 5}]}
        windows = _prop_windows(story, 24, 120, [(72, 120)])
        self.assertTrue(windows)
        for shot, indices in windows:
            self.assertGreaterEqual(indices[0], round(shot["start_seconds"] * 24))
            self.assertLess(indices[-1], round(shot["end_seconds"] * 24))
            self.assertLess(indices[0], 120)
            self.assertGreaterEqual(indices[-1], 72)

    def test_object_repair_covers_remainder_of_affected_shot(self):
        story = {"shots": [{"start_seconds": 0, "end_seconds": 5},
                           {"start_seconds": 5, "end_seconds": 10},
                           {"start_seconds": 10, "end_seconds": 15}]}
        rows = [{"frame": 130, "object_source_violation": True, "evidence": "Extra ball"}]
        windows = _object_repair_windows(rows, story, 24, 360)
        self.assertEqual(len(windows), 1)
        self.assertGreaterEqual(windows[0]["end_pixel_frame"], 239)
        self.assertLess(windows[0]["end_pixel_frame"], 249)

    def test_uncertain_object_review_cannot_pass(self):
        template = {"frame_rate": 24, "frame_count": 24, "frames_checked": 2,
                    "object_provenance_checks": [{"verdict": "uncertain", "confirmed": False}]}
        rows = [{"frame": 0, "score": 100, "prompt_match_score": 100,
                 "burned_subtitles": False, "cast_violation": False}]
        result = summarize_review(template, rows, 90)
        self.assertEqual(result["status"], "attention")
        self.assertEqual(result["object_provenance_status"], "unverified")

    def test_invalid_or_unavailable_review_is_uncertain(self):
        with tempfile.TemporaryDirectory() as directory:
            images = [Path(directory) / str(i) for i in range(3)]
            for image in images:
                image.write_bytes(b"frame")
            with patch("tara.object_continuity.OllamaProvider") as provider:
                provider.return_value.chat.return_value = {"message": {"content": json.dumps({
                    "verdict": "violation", "object": "ball", "first_visible_frame": 99,
                    "source_frame": 0, "evidence": "Ball appears."})}}
                self.assertEqual(assess_object_path("host", "model", "", [0, 1, 2], images)["verdict"], "uncertain")
                provider.return_value.chat.side_effect = OSError()
                self.assertEqual(assess_object_path("host", "model", "", [0, 1, 2], images)["verdict"], "uncertain")

    def test_inferred_offscreen_pickup_cannot_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            images = [Path(directory) / str(i) for i in range(3)]
            for image in images:
                image.write_bytes(b"frame")
            with patch("tara.object_continuity.OllamaProvider") as provider:
                provider.return_value.chat.return_value = {"message": {"content": json.dumps({
                    "verdict": "coherent", "continuity_score": 100,
                    "evidence": "The ball was picked up from an unseen location."})}}
                result = assess_object_path("host", "model", "", [0, 1, 2], images)
                self.assertEqual(result["verdict"], "uncertain")
                self.assertLessEqual(result["continuity_score"], 50)

    def test_metrics_keep_uncertainty_separate(self):
        rows = [{"label": "violation", "context": "uncertain"},
                {"label": "coherent", "context": "violation"}]
        result = metrics(rows, "context")
        self.assertEqual(result["uncertain"], 1)
        self.assertEqual(result["false_positive"], 1)
        self.assertEqual(result["false_negative"], 0)

    def test_calibration_excludes_weak_labels_and_holds_out_clips(self):
        rows = [{"clip_id": "a", "origin": "human", "label": "violation", "continuity_score": 20},
                {"clip_id": "b", "origin": "human", "label": "coherent", "continuity_score": 90},
                {"clip_id": "c", "origin": "human weak", "label": "coherent", "continuity_score": 100}]
        self.assertEqual(len(fit_score_calibration(rows[:2])), 2)
        report = calibration_report(rows)
        self.assertEqual(report["status"], "insufficient_human_labels")
        self.assertEqual(report["coherent_clips"], 1)
        self.assertEqual(report["mapping"], [])


if __name__ == "__main__":
    unittest.main()
