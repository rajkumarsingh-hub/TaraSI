"""Generic stick-video quality scoring: rubric, verdicts, trend, gate."""
import copy
import tempfile
import time
import unittest
from pathlib import Path

from tara.stick_quality_score import (
    CATEGORIES, append_score_history, baseline_record, compare_to_baseline,
    load_score_history, score_stick_video, trend_report,
)
from tara.video_export_gate import ExportGateError, evaluate_export_gate


def good_evidence():
    """Race-like evidence: hero behind -> level -> ahead -> wins."""
    return {
        "outcome_expected": "hero_wins",
        "outcome_observed": "hero wins",
        "payoff_visible": True,
        "caption_cues": [
            {"text": "He was far behind.", "start": 0.0, "end": 2.0,
             "state": "behind"},
            {"text": "Step by step, he caught up.", "start": 2.0,
             "end": 4.5, "state": "level"},
            {"text": "And then he pulled ahead.", "start": 4.5,
             "end": 7.0, "state": "ahead"},
        ],
        "state_times": {"behind": 0.0, "level": 2.1, "ahead": 4.4},
        "anatomy": {
            "neck_gap_ratio": 0.05,
            "shoulder_sides_opposite": True,
            "hands_visible": True,
            "near_arm_visible": True,
            "joints_within_limits": True,
            "proportions_ok": True,
            "character_not_weird": True,
            "accessory_proportion_ok": True,
            "overlap_depth_ok": True,
        },
        "gait": {
            "knee_forward": True,
            "arm_opposite_phase": True,
            "feet_contact": True,
            "skating": False,
            "pose_matches_action": True,
            "hands_not_crossing": True,
            "no_moonwalk": True,
            "hips_proportionate": True,
        },
        "continuity": {
            "anchored_objects_moved": [],
            "ground_colour_delta": 0.02,
            "entrance_opaque": True,
            "background_stable": True,
        },
        "props": {
            "sudden_appear_disappear": False,
            "overlap_clipping": False,
            "prop_count_ok": True,
            "prop_scale_ok": True,
        },
        "camera": {
            "movement_smooth": True,
            "subject_fraction": 0.62,
            "framing_ok": True,
        },
        "captions": {
            "hud_gap_matches": True,
            "captions_readable": True,
        },
        "audio": {
            "narration_present": True,
            "lufs": -15.5,
            "true_peak": -1.8,
            "music_activeness_match": True,
            "narration_to_music_db": 12.0,
        },
        "poster": {
            "exists": True,
            "size": [1080, 1920],
            "hero_ahead": True,
            "text_readable": True,
        },
    }


def clear_review(**overrides):
    review = {"status": "passed",
              "pixel_text_check": {"status": "clear",
                                   "stream_check": {"status": "clear"}},
              "burned_subtitles_detected": False,
              "single_file_export": "/exports/stick.mp4",
              "checked_at": time.time()}
    review.update(overrides)
    return review


class ScoreStickVideoTests(unittest.TestCase):
    def test_good_evidence_passes_above_eight(self):
        result = score_stick_video(good_evidence())
        self.assertEqual(result["verdict"], "pass", result["reasons"])
        self.assertGreater(result["overall"], 8.0)
        self.assertEqual(set(result["categories"]), set(CATEGORIES))
        self.assertEqual(result["critical_failures"], [])
        for category in result["categories"].values():
            self.assertGreaterEqual(category["score"], 5.0)
            for check in category["checks"]:
                self.assertIn("name", check)
                self.assertIn("pass", check)
                self.assertIn("detail", check)

    def test_flat_keys_also_work(self):
        evidence = good_evidence()
        flat = {key: value for key, value in evidence.items()
                if not isinstance(value, dict)}
        for section in ("anatomy", "gait", "continuity", "props",
                        "camera", "captions", "audio", "poster"):
            flat.update(evidence[section])
        # Poster "exists"/"size" flat are ambiguous; nested is the
        # documented shape for those, so keep the section too.
        flat["poster"] = evidence["poster"]
        result = score_stick_video(flat)
        self.assertEqual(result["verdict"], "pass", result["reasons"])

    def test_hands_same_side_rejects_anatomy(self):
        evidence = good_evidence()
        evidence["anatomy"]["shoulder_sides_opposite"] = False
        result = score_stick_video(evidence)
        self.assertEqual(result["verdict"], "reject")
        self.assertLess(result["categories"]["anatomy_profile"]["score"],
                        5.0)
        self.assertIn("anatomy_profile.shoulder_sides_opposite",
                      result["critical_failures"])

    def test_outcome_wrong_rejects(self):
        evidence = good_evidence()
        evidence["outcome_observed"] = "rival_wins"
        result = score_stick_video(evidence)
        self.assertEqual(result["verdict"], "reject")
        self.assertLess(result["categories"]["story_outcome"]["score"], 5.0)
        self.assertIn("story_outcome.outcome_matches",
                      result["critical_failures"])

    def test_anchored_moved_and_caption_misaligned_are_critical(self):
        evidence = good_evidence()
        evidence["continuity"]["anchored_objects_moved"] = ["finish_line"]
        result = score_stick_video(evidence)
        self.assertEqual(result["verdict"], "reject")
        self.assertIn("continuity_anchored.anchored_objects_unmoved",
                      result["critical_failures"])

        evidence = good_evidence()
        evidence["captions"]["aligned"] = False
        result = score_stick_video(evidence)
        self.assertEqual(result["verdict"], "reject")
        self.assertIn("captions_hud.captions_aligned",
                      result["critical_failures"])
        self.assertLess(result["categories"]["captions_hud"]["score"], 5.0)

    def test_missing_evidence_is_capped_not_passed(self):
        result = score_stick_video({})
        self.assertEqual(result["verdict"], "reject")
        self.assertEqual(set(result["unverified_categories"]),
                         set(CATEGORIES))
        for category in result["categories"].values():
            self.assertLessEqual(category["score"], 4.0)
            self.assertTrue(all(check["pass"] is None
                                for check in category["checks"]))
        self.assertLess(result["overall"], 7.0)

        # One unverified category caps that category and rejects overall
        # via the category floor, even if everything else is perfect.
        evidence = good_evidence()
        del evidence["audio"]
        result = score_stick_video(evidence)
        self.assertEqual(result["verdict"], "reject")
        self.assertLessEqual(result["categories"]["audio_music"]["score"],
                             4.0)
        self.assertIn("audio_music", result["unverified_categories"])

    def test_partial_evidence_caps_category(self):
        evidence = good_evidence()
        # Only two anatomy checks verified (both pass), critical
        # character/accessory/depth evidence missing: fail-closed,
        # category stays below the floor.
        evidence["anatomy"] = {"neck_gap_ratio": 0.05,
                               "hands_visible": True}
        result = score_stick_video(evidence)
        score = result["categories"]["anatomy_profile"]["score"]
        self.assertLess(score, 5.0)

    def test_bad_measurements_score_down(self):
        evidence = good_evidence()
        evidence["audio"]["lufs"] = -30.0
        evidence["audio"]["true_peak"] = 0.5
        evidence["camera"]["subject_fraction"] = 0.10
        evidence["anatomy"]["neck_gap_ratio"] = 0.60
        result = score_stick_video(evidence)
        checks = {check["name"]: check["pass"]
                  for category in result["categories"].values()
                  for check in category["checks"]}
        self.assertFalse(checks["loudness_lufs"])
        self.assertFalse(checks["true_peak"])
        self.assertFalse(checks["subject_fraction"])
        self.assertFalse(checks["neck_gap_ratio"])


class HistoryAndTrendTests(unittest.TestCase):
    def test_baseline_record_shapes(self):
        from_result = baseline_record("reference",
                                      score_stick_video(good_evidence()))
        self.assertEqual(from_result["name"], "reference")
        self.assertGreater(from_result["overall"], 8.0)
        self.assertEqual(set(from_result["categories"]), set(CATEGORIES))

        from_kwargs = baseline_record("ref", story_outcome=9.0,
                                      anatomy_profile=8.0)
        self.assertEqual(from_kwargs["categories"]["story_outcome"], 9.0)
        self.assertIsNotNone(from_kwargs["overall"])

        explicit = baseline_record("ref", overall=8.7,
                                   categories={"camera": 8.0})
        self.assertEqual(explicit["overall"], 8.7)

    def test_regression_detection(self):
        baseline = baseline_record("reference", overall=8.7,
                                   categories={name: 8.7
                                               for name in CATEGORIES})
        small_drop = {"overall": 8.5,
                      "categories": {name: 8.5 for name in CATEGORIES}}
        comparison = compare_to_baseline(small_drop, baseline)
        self.assertFalse(comparison["regression"])
        self.assertAlmostEqual(comparison["overall_delta"], -0.2)

        big_drop = {"overall": 8.2,
                    "categories": {name: 8.2 for name in CATEGORIES}}
        comparison = compare_to_baseline(big_drop, baseline)
        self.assertTrue(comparison["regression"])
        self.assertAlmostEqual(comparison["overall_delta"], -0.5)

        # Category-only regression: overall barely moves, one category
        # falls off a cliff.
        category_drop = {"overall": 8.6,
                         "categories": {name: 8.6 for name in CATEGORIES}}
        category_drop["categories"]["gait_pose"] = 7.4
        comparison = compare_to_baseline(category_drop, baseline)
        self.assertTrue(comparison["regression"])
        self.assertEqual(comparison["regressed_categories"], ["gait_pose"])
        self.assertAlmostEqual(
            comparison["category_deltas"]["gait_pose"], -1.3)

        improvement = compare_to_baseline(
            score_stick_video(good_evidence()), baseline)
        self.assertFalse(improvement["regression"])
        self.assertGreater(improvement["overall_delta"], 0)

    def test_history_roundtrip_and_trend_report(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "nested" / "history.jsonl"
            self.assertEqual(load_score_history(path), [])
            first = baseline_record("cycle-1", overall=7.2,
                                    categories={name: 7.2
                                                for name in CATEGORIES})
            first["verdict"] = "pass"
            append_score_history(path, first)
            good = score_stick_video(good_evidence())
            good["name"] = "cycle-2"
            stored = append_score_history(path, good)
            self.assertIn("recorded_at", stored)
            bad = copy.deepcopy(good)
            bad["name"] = "cycle-3"
            bad["overall"] = 6.0
            bad["verdict"] = "reject"
            append_score_history(path, bad)

            records = load_score_history(path)
            self.assertEqual([r["name"] for r in records],
                             ["cycle-1", "cycle-2", "cycle-3"])

            report = trend_report(records)
            self.assertIn("| Record | Overall |", report)
            self.assertIn("cycle-1", report)
            self.assertIn("cycle-2", report)
            self.assertIn("story_outcome", report)
            # cycle-3 regressed hard vs cycle-2.
            cycle3_line = [line for line in report.splitlines()
                           if "cycle-3" in line][0]
            self.assertIn("YES", cycle3_line)

        self.assertIn("No records", trend_report([]))


class ExportGateIntegrationTests(unittest.TestCase):
    def test_stick_score_reject_blocks_even_with_override(self):
        evidence = good_evidence()
        evidence["outcome_observed"] = "rival_wins"
        review = clear_review(stick_score=score_stick_video(evidence))
        with self.assertRaisesRegex(ExportGateError, "stick quality"):
            evaluate_export_gate(review, output_path="/exports/stick.mp4")
        with self.assertRaisesRegex(ExportGateError, "stick quality"):
            evaluate_export_gate(review, output_path="/exports/stick.mp4",
                                 user_override=True)
        fast = clear_review(status="not_requested",
                            stick_score=score_stick_video(evidence))
        with self.assertRaisesRegex(ExportGateError, "stick quality"):
            evaluate_export_gate(fast, output_path="/exports/stick.mp4",
                                 execution_mode="fast")

    def test_stick_score_pass_allows_and_is_recorded(self):
        review = clear_review(
            stick_score=score_stick_video(good_evidence()))
        decision = evaluate_export_gate(
            review, output_path="/exports/stick.mp4")
        self.assertEqual(decision["decision"], "allowed")
        self.assertEqual(decision["stick_score"]["verdict"], "pass")
        self.assertGreater(decision["stick_score"]["overall"], 8.0)
        self.assertIn("stick quality score passed",
                      " ".join(decision["reasons"]))

    def test_absent_stick_score_unaffected_and_malformed_blocks(self):
        decision = evaluate_export_gate(
            clear_review(), output_path="/exports/stick.mp4")
        self.assertEqual(decision["decision"], "allowed")
        self.assertIsNone(decision["stick_score"])

        with self.assertRaisesRegex(ExportGateError, "stick quality"):
            evaluate_export_gate(clear_review(stick_score=5.5),
                                 output_path="/exports/stick.mp4")
        with self.assertRaisesRegex(ExportGateError, "unverifiable"):
            evaluate_export_gate(clear_review(stick_score={}),
                                 output_path="/exports/stick.mp4")


if __name__ == "__main__":
    unittest.main()


class WeirdCharacterGateTests(unittest.TestCase):
    def test_weird_character_rejects_despite_good_scores(self):
        evidence = good_evidence()
        evidence["anatomy"]["character_not_weird"] = False
        result = score_stick_video(evidence)
        self.assertEqual(result["verdict"], "reject")
        self.assertLess(result["categories"]["anatomy_profile"]["score"], 5.0)

    def test_accessory_and_depth_are_critical(self):
        for key in ("accessory_proportion_ok", "overlap_depth_ok"):
            evidence = good_evidence()
            evidence["anatomy"][key] = False
            self.assertEqual(score_stick_video(evidence)["verdict"],
                             "reject", key)
