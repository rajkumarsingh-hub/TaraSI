"""Export gate, generation records, lip-sync harness, calibration harness.

The fake-reviewer tests prove the 2026-12-13 failure mode is closed:
export blocks when the reviewer is down, when burned-in text is detected,
and when the review result is missing or stale; it is allowed when the
review ran and the pixel-text check is clear.
"""
import hashlib
import json
import math
import tempfile
import time
import unittest
from pathlib import Path

from tara.generation_record import (
    append_generation_record, build_generation_record, generation_records,
    prompt_sha256,
)
from tara.lip_sync_verification import (
    score_mouth_speech_alignment, score_transcript_timing,
)
from tara.review_calibration import (
    best_threshold, calibration_report, confusion_at_threshold,
    threshold_sweep, validate_fixture,
)
from tara.video_export_gate import (
    ExportGateError, evaluate_export_gate, run_export_gate,
)


def clear_review(**overrides):
    # A legitimate review record is bound to its output file with a
    # fresh timestamp; the gate blocks unbound records.
    review = {"status": "passed", "score": 98,
              "pixel_text_check": {"status": "clear",
                                   "stream_check": {"status": "clear"}},
              "burned_subtitles_detected": False,
              "single_file_export": "/exports/a.mp4",
              "checked_at": time.time()}
    review.update(overrides)
    return review


class FakeReviewerGateTests(unittest.TestCase):
    def test_blocks_when_reviewer_down(self):
        def down():
            raise ConnectionError("vision model not responding")
        with self.assertRaisesRegex(ExportGateError, "reviewer unavailable"):
            run_export_gate(down, output_path="/exports/a.mp4")

    def test_blocks_when_reviewer_returns_unavailable(self):
        review = clear_review(status="unavailable")
        with self.assertRaisesRegex(ExportGateError, "visual review was unavailable"):
            run_export_gate(lambda: review, output_path="/exports/a.mp4")

    def test_blocks_when_text_detected(self):
        review = clear_review(
            pixel_text_check={"status": "text_detected", "seconds": 1.2},
            burned_subtitles_detected=True)
        with self.assertRaisesRegex(ExportGateError, "burned-in text"):
            run_export_gate(lambda: review, output_path="/exports/a.mp4")

    def test_blocks_when_text_check_unavailable_or_missing(self):
        for review in (clear_review(pixel_text_check={"status": "unavailable"}),
                       clear_review(pixel_text_check=None),
                       {k: v for k, v in clear_review().items()
                        if k != "pixel_text_check"}):
            with self.assertRaises(ExportGateError):
                run_export_gate(lambda r=review: r, output_path="/exports/a.mp4")

    def test_blocks_when_review_missing(self):
        for review in (None, {}, {"pixel_text_check": {"status": "clear"}}):
            with self.assertRaises(ExportGateError):
                run_export_gate(lambda r=review: r, output_path="/exports/a.mp4")

    def test_blocks_when_review_stale(self):
        stale = clear_review(reviewed_at=time.time() - 25 * 60 * 60)
        with self.assertRaisesRegex(ExportGateError, "stale"):
            run_export_gate(lambda: stale, output_path="/exports/a.mp4")
        other_file = clear_review(single_file_export="/exports/old.mp4")
        with self.assertRaisesRegex(ExportGateError, "different file"):
            run_export_gate(lambda: other_file, output_path="/exports/a.mp4")

    def test_allows_when_review_ran_and_text_clear(self):
        for status in ("passed", "repaired", "attention"):
            review, decision = run_export_gate(
                lambda s=status: clear_review(status=s),
                output_path="/exports/a.mp4")
            self.assertEqual(decision["decision"], "allowed")
            self.assertFalse(decision["override_used"])
            self.assertEqual(review["status"], status)

    def test_fast_mode_skips_visual_review_but_never_text_check(self):
        review = clear_review(status="not_requested")
        _, decision = run_export_gate(lambda: review,
                                      output_path="/exports/a.mp4",
                                      execution_mode="fast")
        self.assertTrue(decision["override_used"])
        blocked = clear_review(status="not_requested",
                               pixel_text_check={"status": "unavailable"})
        with self.assertRaises(ExportGateError):
            run_export_gate(lambda: blocked, output_path="/exports/a.mp4",
                            execution_mode="fast")
        with self.assertRaises(ExportGateError):
            evaluate_export_gate(review, output_path="/exports/a.mp4")

    def test_explicit_override_is_recorded_and_cannot_bypass_text(self):
        review = clear_review(status="unavailable")
        _, decision = run_export_gate(lambda: review,
                                      output_path="/exports/a.mp4",
                                      user_override=True)
        self.assertTrue(decision["override_used"])
        self.assertIn("explicit user override", " ".join(decision["reasons"]))
        detected = clear_review(status="unavailable",
                                pixel_text_check={"status": "text_detected"})
        with self.assertRaises(ExportGateError):
            run_export_gate(lambda: detected, output_path="/exports/a.mp4",
                            user_override=True)


class RecordExportGateTests(unittest.TestCase):
    """The gate is enforced at the recording choke point in video.py."""

    def setUp(self):
        from tara.video import VideoProjects
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.projects = VideoProjects(
            Path(self.temporary.name) / "projects.sqlite")
        self.addCleanup(self.projects.close)
        self.project = self.projects.create(
            {"mode": "script", "title": "Gate", "prompt": "A calm sunrise.",
             "target_duration": 10, "aspect_ratio": "16:9", "frame_rate": 24},
            "/exports")

    def test_record_export_blocks_unavailable_and_text_detected(self):
        with self.assertRaises(ExportGateError):
            self.projects.record_video_export(
                self.project["id"], "/exports/a.mp4",
                clear_review(status="unavailable"))
        with self.assertRaises(ExportGateError):
            self.projects.record_video_export(
                self.project["id"], "/exports/a.mp4",
                clear_review(pixel_text_check={"status": "text_detected"}))
        with self.assertRaises(ExportGateError):
            self.projects.record_video_export(self.project["id"], "/exports/a.mp4")
        exports = self.projects.get(self.project["id"])["manifest"]["exports"]
        self.assertEqual(exports, [])

    def test_record_export_allows_clear_and_stores_gate_and_record(self):
        record = build_generation_record(
            model={"id": "ltx25_mlx_q8", "name": "LTX-2.5 MLX Q8",
                   "model_path": "/models/ltx-2.5-mlx-q8"},
            seed=4100, prompt="final prompt",
            params={"width": 576, "height": 320, "api_token": "nope"})
        updated = self.projects.record_video_export(
            self.project["id"], "/exports/a.mp4", clear_review(),
            generation_record=record)
        export = updated["manifest"]["exports"][0]
        self.assertEqual(export["export_gate"]["decision"], "allowed")
        self.assertEqual(export["generation_record"]["seed"], 4100)
        records = generation_records(updated["manifest"])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["prompt_sha256"],
                         hashlib.sha256(b"final prompt").hexdigest())
        self.assertNotIn("api_token", records[0]["params"])


class GenerationRecordTests(unittest.TestCase):
    def test_record_fields_and_prompt_hash(self):
        record = build_generation_record(
            model={"id": "ltx25_mlx_q8", "name": "LTX-2.5", "version": "2.5",
                   "model_path": "/Users/x/models/ltx-2.5-mlx-q8"},
            seeds=[4100, 4237], prompt="hello",
            params={"frames": 121, "runtime_path": "/opt/bin/ltx",
                    "password": "nope"},
            started_at=100.0, finished_at=160.0)
        self.assertEqual(record["model"]["id"], "ltx25_mlx_q8")
        self.assertEqual(record["model"]["model_path_name"], "ltx-2.5-mlx-q8")
        self.assertEqual(record["seed"], 4100)
        self.assertEqual(record["seeds"], [4100, 4237])
        self.assertEqual(record["prompt_sha256"], prompt_sha256("hello"))
        self.assertEqual(record["params"]["runtime_path"], "ltx")
        self.assertNotIn("password", record["params"])
        self.assertEqual(record["started_at"], 100.0)
        json.dumps(record)  # must stay JSON-serialisable for the manifest

    def test_old_manifest_loads_and_appends(self):
        old = {"exports": [{"path": "/exports/old.mp4"}], "scenes": []}
        self.assertEqual(generation_records(old), [])
        self.assertEqual(generation_records(None), [])
        self.assertEqual(generation_records({"generation_records": "junk"}), [])
        append_generation_record(old, build_generation_record(prompt="p"))
        self.assertEqual(len(generation_records(old)), 1)
        self.assertEqual(old["exports"][0]["path"], "/exports/old.mp4")


class LipSyncVerificationTests(unittest.TestCase):
    def test_aligned_synthetic_series_scores_high(self):
        # Speech 0-2s and 3-5s; mouth opens exactly then (8 samples/sec).
        speech = [(0.0, 2.0), (3.0, 5.0)]
        mouth = []
        for index in range(48):
            moment = index / 8
            active = any(start <= moment < end for start, end in speech)
            mouth.append((moment, 0.8 if active else 0.1))
        result = score_mouth_speech_alignment(speech, mouth)
        self.assertEqual(result["status"], "diagnostic_only")
        self.assertFalse(result["verified"])
        self.assertFalse(result["blocking"])
        self.assertGreater(result["correlation"], 0.9)
        self.assertEqual(result["offset_ms"], 0)
        self.assertGreater(result["activity_f1"], 0.9)

    def test_shifted_series_reports_offset(self):
        speech = [(0.0, 2.0), (3.0, 5.0)]
        mouth = []
        for index in range(48):
            moment = index / 8
            active = any(start + 0.25 <= moment < end + 0.25
                         for start, end in speech)
            mouth.append((moment, 0.8 if active else 0.1))
        result = score_mouth_speech_alignment(speech, mouth)
        self.assertEqual(result["status"], "diagnostic_only")
        # Mouth lags speech by 250ms, so best lag is -250ms in this
        # harness's convention (speech shifted back onto mouth).
        self.assertEqual(abs(result["offset_ms"]), 250)

    def test_insufficient_data_is_explicit(self):
        self.assertEqual(
            score_mouth_speech_alignment([(0, 1)], [(0, 0.5)])["status"],
            "insufficient_data")
        flat = [(index / 8, 0.5) for index in range(48)]
        self.assertEqual(
            score_mouth_speech_alignment([(0, 2)], flat)["status"],
            "insufficient_motion")

    def test_transcript_timing_alignment(self):
        result = score_transcript_timing([0.0, 2.0, 4.0], [0.1, 2.9, 4.2])
        self.assertEqual(result["status"], "diagnostic_only")
        self.assertAlmostEqual(result["mean_abs_offset_seconds"], 0.4)
        self.assertAlmostEqual(result["within_tolerance_fraction"], 2 / 3, places=3)
        self.assertEqual(score_transcript_timing([0.0], [])["status"],
                         "insufficient_data")


def synthetic_fixture():
    # SYNTHETIC labels for harness maths only; not reviewer accuracy.
    return {"version": 1,
            "score_meaning": "quality_0_100_higher_is_better",
            "examples": [
                {"id": "d1", "score": 30, "defect": True},
                {"id": "d2", "score": 55, "defect": True},
                {"id": "d3", "score": 80, "defect": True},
                {"id": "c1", "score": 70, "defect": False},
                {"id": "c2", "score": 90, "defect": False},
                {"id": "c3", "score": 98, "defect": False},
            ]}


class ReviewCalibrationTests(unittest.TestCase):
    def test_confusion_precision_recall(self):
        examples = validate_fixture(synthetic_fixture())
        row = confusion_at_threshold(examples, 75)
        # Predicted defect (score<75): d1,d2,c1 -> tp2 fp1; missed d3.
        self.assertEqual((row["tp"], row["fp"], row["fn"], row["tn"]),
                         (2, 1, 1, 2))
        self.assertAlmostEqual(row["precision"], 2 / 3, places=4)
        self.assertAlmostEqual(row["recall"], 2 / 3, places=4)

    def test_threshold_sweep_and_best(self):
        examples = validate_fixture(synthetic_fixture())
        sweep = threshold_sweep(examples, [0, 50, 100])
        self.assertEqual(sweep[0]["recall"], 0.0)
        self.assertEqual(sweep[-1]["recall"], 1.0)
        self.assertEqual(sweep[-1]["precision"], 0.5)
        best = best_threshold(examples)
        self.assertGreater(best["f1"], 0)
        report = calibration_report(examples)
        self.assertEqual((report["examples"], report["defects"]), (6, 3))
        self.assertTrue(math.isfinite(report["best"]["f1"]))

    def test_fixture_validation_rejects_malformed(self):
        for bad in ({}, {"version": 2}, {"version": 1, "examples": []}):
            with self.assertRaises(ValueError):
                validate_fixture(bad)
        fixture = synthetic_fixture()
        fixture["examples"][0]["score"] = 101
        with self.assertRaises(ValueError):
            validate_fixture(fixture)
        fixture = synthetic_fixture()
        fixture["examples"][1]["id"] = "d1"
        with self.assertRaises(ValueError):
            validate_fixture(fixture)


if __name__ == "__main__":
    unittest.main()
