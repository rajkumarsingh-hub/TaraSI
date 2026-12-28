"""Regression: planned 6s + 3.1s speech must export ~3.9s, never 6.000s.

The stored project is re-fetched after rendering and get() returns a
fresh dict, so the measured duration must be persisted and re-applied
before conform_video_length, which otherwise clones the last frame and
pads silence up to the planned frame budget.
"""
import json
import math
import unittest
from pathlib import Path
from unittest import mock

from tara import video_tracks
from tara.lip_sync import best_mouth_lag, mouth_offset_ms
from tara.lip_sync_timing import (LEAD_IN_SECONDS, MAX_TAIL_SECONDS,
                                  aligned_duration, apply_measured_duration,
                                  character_export_frame_count,
                                  character_segment_count)


class FakeProjectStore:
    """Mimics VideoProjects: get() returns a fresh copy every time."""

    def __init__(self, planned: float) -> None:
        self._row = {"id": "p1", "target_duration": planned,
                     "frame_rate": 24, "status": "generating"}

    def get(self, project_id: str) -> dict:
        return dict(self._row)

    def set_target_duration(self, project_id: str, seconds: float) -> dict:
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("positive")
        self._row["target_duration"] = float(seconds)
        return self.get(project_id)


class CharacterDurationExportTests(unittest.TestCase):
    def test_planned_6s_speech_3_1s_exports_with_short_tail(self):
        planned, speech, fps = 6.0, 3.1, 24
        measured = aligned_duration(planned, speech, fps)
        tail = measured - LEAD_IN_SECONDS - speech
        self.assertLessEqual(tail, MAX_TAIL_SECONDS)
        self.assertAlmostEqual(measured, 94 / 24)

        store = FakeProjectStore(planned)
        # duration_ready: persist + keep local authoritative.
        store.set_target_duration("p1", measured)
        # Export re-fetch: fresh dict, measured value survives.
        project = store.get("p1")
        apply_measured_duration(project, measured)
        frames = character_export_frame_count(
            float(project["target_duration"]), measured, fps)
        self.assertEqual(frames, 94)
        self.assertNotEqual(frames, round(planned * fps))

    def test_mutating_fetched_copy_alone_does_not_persist(self):
        # Documents the original bug: this is why set_target_duration exists.
        store = FakeProjectStore(6.0)
        store.get("p1")["target_duration"] = 3.917
        self.assertEqual(store.get("p1")["target_duration"], 6.0)

    def test_measured_longer_than_plan_still_wins(self):
        self.assertEqual(character_export_frame_count(4.0, 9.8, 24),
                         round(9.8 * 24))

    def test_conform_to_measured_frames_does_not_pad(self):
        # Source already has the measured 94 frames: conform must be a
        # no-op, with no tpad/apad command extending it to the 6s plan.
        probe = {"streams": [{"codec_type": "video", "nb_frames": "94",
                              "avg_frame_rate": "24/1",
                              "duration": str(94 / 24),
                              "width": 576, "height": 1024},
                             {"codec_type": "audio"}]}
        commands = []
        with mock.patch.object(video_tracks.shutil, "which",
                               side_effect=lambda name: name), \
             mock.patch.object(video_tracks.subprocess, "run",
                               return_value=mock.Mock(stdout=json.dumps(probe))):
            video_tracks.conform_video_length(
                Path("clip.mp4"), 94, 24,
                run_command=commands.append, width=576, height=1024)
        self.assertEqual(commands, [])

    def test_conform_to_planned_frames_would_pad(self):
        # The failure mode being guarded against: budgeting the planned
        # 144 frames for a 94-frame clip issues a clone-pad command.
        probe = {"streams": [{"codec_type": "video", "nb_frames": "94",
                              "avg_frame_rate": "24/1",
                              "duration": str(94 / 24),
                              "width": 576, "height": 1024},
                             {"codec_type": "audio"}]}
        commands = []

        def fake_run(command, **kwargs):
            return mock.Mock(stdout=json.dumps(probe))

        with mock.patch.object(video_tracks.shutil, "which",
                               side_effect=lambda name: name), \
             mock.patch.object(video_tracks.subprocess, "run",
                               side_effect=fake_run), \
             mock.patch.object(video_tracks.Path, "unlink",
                               lambda self, missing_ok=False: None):
            with self.assertRaises(video_tracks.VideoTrackError):
                video_tracks.conform_video_length(
                    Path("clip.mp4"), 144, 24,
                    run_command=commands.append, width=576, height=1024)
        joined = " ".join(" ".join(c) for c in commands)
        self.assertIn("tpad=stop_mode=clone", joined)
        self.assertIn("apad", joined)


class SegmentCountTests(unittest.TestCase):
    def test_four_second_clip_is_one_segment_on_every_tier(self):
        for gib in (16, 24, 32, 64):
            self.assertEqual(
                character_segment_count(3.958, gib * 1024 ** 3), 1)

    def test_longer_clips_split_by_ram_tier(self):
        self.assertEqual(character_segment_count(6.0, 24 * 1024 ** 3), 2)
        self.assertEqual(character_segment_count(6.0, 16 * 1024 ** 3), 3)
        self.assertEqual(character_segment_count(9.0, 32 * 1024 ** 3), 3)

    def test_invalid_duration_rejected(self):
        with self.assertRaises(ValueError):
            character_segment_count(0, 24 * 1024 ** 3)


class LipSyncOffsetSignTests(unittest.TestCase):
    def test_mouth_early_reports_negative_offset(self):
        # Mouth pattern leads the audio by 3 samples (375ms, the lead-in):
        # mouth[i] matches energy[i+3]. Positive offset must mean late,
        # so this is -375, not the previously reported +375.
        energy = [0.0] * 3 + [float((i * 7) % 13 + 1) for i in range(40)]
        mouth = energy[3:] + [0.0] * 3
        mouth = [float(v) for v in mouth[:len(energy)]]
        best = best_mouth_lag(mouth, energy)
        self.assertIsNotNone(best)
        _, lag = best
        self.assertEqual(lag, 3)
        self.assertEqual(mouth_offset_ms(lag), -375)

    def test_mouth_late_reports_positive_offset(self):
        energy = [float((i * 7) % 13 + 1) for i in range(43)]
        mouth = [0.0, 0.0] + energy[:-2]
        best = best_mouth_lag(mouth, energy)
        self.assertIsNotNone(best)
        self.assertEqual(mouth_offset_ms(best[1]), 250)


if __name__ == "__main__":
    unittest.main()
