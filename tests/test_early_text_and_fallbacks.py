"""Early text check, fallback policy and production robustness (batch B).

Behavioural tests for: per-scene/per-clip early pixel-text decisions,
apparel text through require_text_free_video, export-gate timestamp +
output binding, the parallel export gate calling the real gate,
webapp Content-Length validation, production review exceptions not
passing, the scene OOM ladder, and degraded-subsystem recording.
"""
import json
import subprocess
import time
import unittest
from pathlib import Path
from unittest import mock

from tara.parallel_video import _parallel_degraded, _parallel_export_gate
from tara.video_export_gate import (
    ExportGateError, bind_review_to_output, evaluate_export_gate)
from tara.video_production import (
    command_with_dimensions, render_with_oom_ladder,
    review_exception_result, scene_render_ladder)
from tara.video_service import clean_frame_retry_command, degraded_subsystems
from tara.video_text_check import (
    VideoTextCheckError, _allowed_apparel_detection, early_text_action,
    _adjudicate, inspect_video_text, require_text_free_video,
    text_check_policy)
from tara.webapp import _validated_content_length


def bound_review(**overrides):
    review = {"status": "passed",
              "pixel_text_check": {"status": "clear",
                                   "stream_check": {"status": "clear"}},
              "burned_subtitles_detected": False,
              "single_file_export": "/exports/a.mp4",
              "checked_at": time.time()}
    review.update(overrides)
    return review


class EarlyTextActionTests(unittest.TestCase):
    def test_clear_proceeds(self):
        self.assertEqual(early_text_action({"status": "clear"}, 0), "proceed")

    def test_detected_retries_only_while_retry_remains(self):
        detected = {"status": "text_detected", "seconds": 4.7}
        self.assertEqual(early_text_action(detected, 2), "retry")
        self.assertEqual(early_text_action(detected, 0), "fail")

    def test_unavailable_never_proceeds(self):
        for result in ({"status": "unavailable"}, {}, None,
                       {"status": "something_else"}):
            self.assertEqual(early_text_action(result, 2), "fail")


class ApparelTextTests(unittest.TestCase):
    def test_no_box_ocr_exact_apparel_allowed(self):
        result = {"status": "text_detected", "reason": "temporal_ocr",
                  "text": "ENJOY"}
        self.assertEqual(_allowed_apparel_detection(result, ("ENJOY",)),
                         "ENJOY")

    def test_no_box_caption_layout_never_apparel(self):
        result = {"status": "text_detected",
                  "reason": "temporal_caption_layout", "text": "ENJOY"}
        self.assertIsNone(_allowed_apparel_detection(result, ("ENJOY",)))

    def test_no_box_unknown_detector_not_allowed(self):
        result = {"status": "text_detected", "text": "ENJOY"}
        self.assertIsNone(_allowed_apparel_detection(result, ("ENJOY",)))

    def test_caption_band_box_not_apparel_even_when_exact(self):
        result = {"status": "text_detected", "reason": "temporal_ocr",
                  "text": "ENJOY",
                  "box": {"x": 0.19, "y": 0.68, "width": 0.6,
                          "height": 0.04}}
        self.assertIsNone(_allowed_apparel_detection(result, ("ENJOY",)))

    def test_require_text_free_video_passes_apparel_through(self):
        with mock.patch("tara.video_text_check.inspect_video_text",
                        return_value={"status": "clear"}) as inspect:
            result = require_text_free_video(
                Path("/tmp/clip.mp4"), lambda: None, ("ENJOY",))
        self.assertEqual(result["status"], "clear")
        inspect.assert_called_once()
        self.assertEqual(inspect.call_args.args[2], ("ENJOY",))

    def test_require_text_free_video_still_fails_closed(self):
        with mock.patch("tara.video_text_check.inspect_video_text",
                        return_value={"status": "unavailable"}):
            with self.assertRaises(VideoTextCheckError):
                require_text_free_video(Path("/tmp/clip.mp4"))


class InspectDrainTests(unittest.TestCase):
    def test_pipes_drained_via_communicate_timeout(self):
        process = mock.Mock()
        process.returncode = 0
        process.poll.return_value = 0
        process.communicate.side_effect = [
            subprocess.TimeoutExpired(cmd="checker", timeout=0.25),
            (json.dumps({"status": "clear", "frames": 12}).encode(), b""),
        ]
        with mock.patch("tara.video_text_check.Path.is_file",
                        return_value=True), \
                mock.patch("tara.video_text_check.subprocess.Popen",
                           return_value=process):
            result = inspect_video_text(Path("/tmp/clip.mp4"))
        self.assertEqual(result["status"], "clear")
        self.assertEqual(process.communicate.call_count, 2)
        for call in process.communicate.call_args_list:
            self.assertIn("timeout", call.kwargs)


class ExportGateBindingTests(unittest.TestCase):
    def test_missing_timestamp_blocks(self):
        review = bound_review()
        del review["checked_at"]
        with self.assertRaisesRegex(ExportGateError, "no timestamp"):
            evaluate_export_gate(review, output_path="/exports/a.mp4")

    def test_missing_output_binding_blocks(self):
        review = bound_review()
        del review["single_file_export"]
        with self.assertRaisesRegex(ExportGateError, "not bound"):
            evaluate_export_gate(review, output_path="/exports/a.mp4")

    def test_wrong_output_blocks(self):
        with self.assertRaisesRegex(ExportGateError, "different file"):
            evaluate_export_gate(bound_review(),
                                 output_path="/exports/other.mp4")

    def test_fast_and_override_cannot_bypass_text_or_binding(self):
        detected = bound_review(
            status="not_requested",
            pixel_text_check={"status": "text_detected"})
        with self.assertRaises(ExportGateError):
            evaluate_export_gate(detected, output_path="/exports/a.mp4",
                                 execution_mode="fast")
        unbound = bound_review(status="unavailable")
        del unbound["checked_at"]
        with self.assertRaises(ExportGateError):
            evaluate_export_gate(unbound, output_path="/exports/a.mp4",
                                 user_override=True)

    def test_bind_helper_and_degraded_recorded_on_decision(self):
        review = bind_review_to_output(
            {"status": "attention",
             "pixel_text_check": {"status": "clear"},
             "burned_subtitles_detected": False,
             "degraded": ["soundscape:unavailable"]},
            "/exports/a.mp4")
        decision = evaluate_export_gate(review,
                                        output_path="/exports/a.mp4")
        self.assertEqual(decision["decision"], "allowed")
        self.assertEqual(decision["degraded"], ["soundscape:unavailable"])
        self.assertEqual(decision["output_path"], "/exports/a.mp4")
        self.assertIn("degraded subsystems recorded",
                      " ".join(decision["reasons"]))


class ParallelGateTests(unittest.TestCase):
    def test_real_gate_is_called_with_bound_review(self):
        with mock.patch("tara.video_export_gate.evaluate_export_gate",
                        return_value={"decision": "allowed"}) as gate:
            decision = _parallel_export_gate(
                {"status": "passed", "score": 97,
                 "review_available": True},
                {"status": "clear",
                 "stream_check": {"status": "clear"}},
                "/exports/parallel.mp4", ["soundscape:unavailable"])
        self.assertEqual(decision["decision"], "allowed")
        gate.assert_called_once()
        review = gate.call_args.args[0]
        self.assertEqual(review["single_file_export"],
                         "/exports/parallel.mp4")
        self.assertIsInstance(review["checked_at"], float)
        self.assertEqual(review["degraded"], ["soundscape:unavailable"])

    def test_unavailable_or_missing_candidate_blocks(self):
        clear = {"status": "clear", "stream_check": {"status": "clear"}}
        for candidate in (None, {}, {"status": "unavailable"},
                          {"status": "passed", "review_available": False}):
            with self.assertRaises(ExportGateError):
                _parallel_export_gate(candidate, clear,
                                      "/exports/parallel.mp4", [])

    def test_text_detected_blocks_parallel_gate(self):
        with self.assertRaises(ExportGateError):
            _parallel_export_gate(
                {"status": "passed", "review_available": True},
                {"status": "text_detected"},
                "/exports/parallel.mp4", [])

    def test_degraded_names_soundscape_and_speech(self):
        self.assertEqual(
            _parallel_degraded({"status": "timing_mismatch"},
                               {"status": "unavailable"}),
            ["soundscape:unavailable", "speech_review:timing_mismatch"])
        self.assertEqual(
            _parallel_degraded({"status": "verified"},
                               {"status": "mixed"}), [])


class ContentLengthTests(unittest.TestCase):
    def test_valid_lengths(self):
        self.assertEqual(_validated_content_length("0", 10), 0)
        self.assertEqual(_validated_content_length(" 10 ", 10), 10)

    def test_missing_invalid_negative_and_over_limit_are_client_errors(self):
        for raw in (None, "", "abc", "-1", "11", "1.5"):
            with self.assertRaises(ValueError, msg=repr(raw)):
                _validated_content_length(raw, 10)


class ProductionRobustnessTests(unittest.TestCase):
    def test_review_exception_is_not_a_pass(self):
        passed, reason = review_exception_result(RuntimeError("model down"))
        self.assertFalse(passed)
        self.assertTrue(reason.startswith("Manual review needed:"))

    def test_scene_ladder_short_sides(self):
        ladder = scene_render_ladder(576, 1024)
        self.assertEqual([min(w, h) for w, h in ladder],
                         [576, 448, 384, 320])
        self.assertEqual(scene_render_ladder(320, 576), [(320, 576)])
        landscape = scene_render_ladder(1024, 576)
        self.assertEqual([min(w, h) for w, h in landscape],
                         [576, 448, 384, 320])

    def test_oom_ladder_shrinks_only_on_gpu_memory_error(self):
        seen = []

        def runner(command):
            seen.append(command)
            if len(seen) < 3:
                raise RuntimeError("kIOGPUCommandBufferCallbackErrorOutOfMemory")

        width, height, attempts = render_with_oom_ladder(
            ["ltx", "--width", "576", "--height", "1024",
             "--negative-prompt", "subtitles"],
            576, 1024, runner)
        self.assertEqual((width, height), scene_render_ladder(576, 1024)[2])
        self.assertEqual(len(attempts), 3)
        self.assertIn("--negative-prompt", seen[0])

    def test_non_memory_error_fails_directly(self):
        calls = []

        def runner(command):
            calls.append(command)
            raise RuntimeError("prompt file missing")

        with self.assertRaisesRegex(RuntimeError, "prompt file missing"):
            render_with_oom_ladder(
                ["ltx", "--width", "576", "--height", "1024"],
                576, 1024, runner)
        self.assertEqual(len(calls), 1)

    def test_command_with_dimensions_requires_flags(self):
        with self.assertRaises(ValueError):
            command_with_dimensions(["ltx"], 320, 576)


class DirectPathHelperTests(unittest.TestCase):
    def test_degraded_subsystems_named(self):
        self.assertEqual(
            degraded_subsystems({"status": "unverified"},
                                {"status": "duplicate"}),
            ["soundscape:unverified", "speech_review:duplicate"])
        self.assertEqual(degraded_subsystems({"status": "mixed"},
                                             {"status": "verified"}), [])

    def test_clean_frame_retry_changes_seed_and_prompt(self):
        command = ["ltx", "generate", "--prompt", "a scene",
                   "--seed", "4100"]
        updated = clean_frame_retry_command(command)
        self.assertEqual(updated[updated.index("--seed") + 1], "12019")
        self.assertIn("Clean frame correction",
                      updated[updated.index("--prompt") + 1])
        self.assertEqual(command[command.index("--seed") + 1], "4100")

    def test_clean_frame_retry_refuses_opaque_command(self):
        self.assertIsNone(clean_frame_retry_command(["runtime", "render"]))
        self.assertIsNone(clean_frame_retry_command(None))


if __name__ == "__main__":
    unittest.main()


class DeterministicStickTextPolicyTests(unittest.TestCase):
    def _policy(self, captions=False):
        return text_check_policy(
            {"visual_style": "stick_figure", "stick_captions": captions})

    def test_policy_only_for_stick(self):
        self.assertIsNone(text_check_policy({"visual_style": "comic_book"}))
        self.assertTrue(self._policy()["deterministic_stick"])
        self.assertFalse(self._policy()["intentional_captions"])
        self.assertTrue(self._policy(True)["intentional_captions"])

    def test_layout_only_false_positive_clears_for_stick(self):
        result = {"status": "text_detected",
                  "reason": "temporal_caption_layout", "seconds": 1.0}
        self.assertEqual(_adjudicate(result, self._policy())["status"],
                         "clear")
        # Model video: same layout hit still blocks.
        self.assertEqual(_adjudicate(result, None)["status"],
                         "text_detected")

    def test_ocr_text_outside_caption_band_still_fails(self):
        result = {"status": "text_detected", "reason": "temporal_ocr",
                  "text": "GARBLED", "seconds": 1.0,
                  "box": {"x": 0.2, "y": 0.85, "width": 0.4, "height": 0.05}}
        self.assertEqual(
            _adjudicate(result, self._policy(True))["status"],
            "text_detected")

    def test_intentional_caption_band_ocr_clears(self):
        # Vision bottom-left origin: pill at ~92.5% from top -> y ~0.05.
        result = {"status": "text_detected", "reason": "temporal_ocr",
                  "text": "आशा", "seconds": 1.0,
                  "box": {"x": 0.3, "y": 0.04, "width": 0.4, "height": 0.06}}
        self.assertEqual(
            _adjudicate(result, self._policy(True))["status"], "clear")
        self.assertEqual(
            _adjudicate(result, self._policy(False))["status"],
            "text_detected")
