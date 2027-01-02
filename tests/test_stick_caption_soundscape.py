"""Caption pacing + soundscape verdict (2D/2.5D, no stick 3D)."""
import unittest

from tara.soundscape import verify_soundscape
from tara.stick_growth import caption_cue_schedule


class CaptionPacingTests(unittest.TestCase):
    TEXTS = ["He ran fast at the start",
             "Then he looked sideways and slowed down",
             "Steady steps kept going every day",
             "He passed his tired rival",
             "He wins the race today"]

    def test_one_per_scene_total_preserved_no_payoff_compression(self):
        for scene_count, total in ((5, 10.0), (5, 15.0), (3, 10.0),
                                   (7, 14.0), (2, 8.0), (1, 6.0),
                                   (5, 30.0), (4, 12.0)):
            schedule = caption_cue_schedule(self.TEXTS, scene_count, total)
            self.assertEqual(len(schedule), scene_count)
            self.assertAlmostEqual(schedule[-1]["end"], total, places=2)
            starts = [e["start"] for e in schedule]
            self.assertEqual(starts, sorted(starts))
            durations = [e["duration"] for e in schedule]
            # payoff cue is never the compressed runt of the schedule
            self.assertGreaterEqual(durations[-1],
                                    0.6 * max(durations),
                                    (scene_count, total, durations))
            if total / scene_count >= 2.0:
                self.assertTrue(all(d >= 1.2 for d in durations),
                                (scene_count, total, durations))

    def test_proportional_to_word_count(self):
        schedule = caption_cue_schedule(
            ["Short one", "A much longer caption line with many words "
                          "to read carefully today"], 2, 12.0)
        self.assertGreater(schedule[1]["duration"],
                           schedule[0]["duration"] * 1.4)

    def test_payoff_complete_before_end_with_hold(self):
        schedule = caption_cue_schedule(self.TEXTS, 5, 10.0)
        final = schedule[-1]
        self.assertGreaterEqual(final["duration"], 1.4)
        self.assertLess(final["start"], 10.0 - 1.4)


class SoundscapeVerdictTests(unittest.TestCase):
    def test_captions_only_music_verified_at_measured_lufs(self):
        verdict = verify_soundscape(
            "captions_only", True,
            {"present": True, "integrated_lufs": -14.39})
        self.assertEqual(verdict["status"], "verified")

    def test_music_only_verified_mean_peak(self):
        verdict = verify_soundscape(
            "music_only", True,
            {"present": True, "mean_volume_db": -18.0,
             "peak_volume_db": -1.5})
        self.assertEqual(verdict["status"], "verified")

    def test_wordless_missing_or_silent_flagged(self):
        self.assertEqual(verify_soundscape(
            "captions_only", False,
            {"present": True, "integrated_lufs": -14.0})["status"],
            "unverified")
        self.assertEqual(verify_soundscape(
            "captions_only", True, {"present": False})["status"],
            "unverified")
        self.assertEqual(verify_soundscape(
            "music_only", True,
            {"present": True, "mean_volume_db": -60.0,
             "peak_volume_db": -55.0})["status"], "unverified")
        self.assertEqual(verify_soundscape(
            "captions_only", True,
            {"present": True, "integrated_lufs": -30.0})["status"],
            "unverified")

    def test_narration_verifies_through_speech(self):
        audio = {"present": True, "mean_volume_db": -20.0,
                 "peak_volume_db": -2.0}
        self.assertEqual(verify_soundscape(
            "narration", False, audio,
            {"status": "verified"})["status"], "verified")
        self.assertEqual(verify_soundscape(
            "narration", False,
            {"present": True, "mean_volume_db": -60.0,
             "peak_volume_db": -55.0},
            {"status": "verified"})["status"], "unverified")
        self.assertEqual(verify_soundscape(
            "narration", False, audio,
            {"status": "mismatch"})["status"], "unverified")


if __name__ == "__main__":
    unittest.main()
