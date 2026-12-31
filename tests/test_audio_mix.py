import unittest
from pathlib import Path
from unittest import mock

from tara import soundscape
from tara.audio_mix import ambience_volume, manifest_volume, narration_volume, normalize_volume


class VolumeNormalizationTests(unittest.TestCase):
    def test_defaults_preserve_historical_levels(self):
        self.assertEqual(normalize_volume(None), 1.0)
        self.assertEqual(narration_volume({}), 1.0)
        self.assertEqual(ambience_volume({}), 1.0)
        self.assertEqual(manifest_volume(None, "narration_volume"), 1.0)

    def test_mute_and_boost_bounds(self):
        self.assertEqual(normalize_volume(0), 0.0)
        self.assertEqual(normalize_volume(1.5), 1.5)
        for bad in (-0.1, 1.51, True, "loud", float("nan")):
            with self.assertRaises(ValueError):
                normalize_volume(bad)

    def test_corrupt_persisted_gain_falls_back_to_default(self):
        self.assertEqual(narration_volume({"narration_volume": "loud"}), 1.0)
        self.assertEqual(ambience_volume({"ambience_volume": 99}), 1.0)


class SoundscapeGainTests(unittest.TestCase):
    def _mix(self, manifest):
        commands = []

        def run_command(command):
            commands.append(command)
            Path(command[-1]).write_bytes(b"mp4")

        cue = {"sound": "rain", "start_seconds": 0.0, "end_seconds": 2.0, "level": "medium"}
        probe = mock.Mock(stdout="audio\n")
        with mock.patch.object(soundscape, "planned_cues", return_value=[cue]), \
             mock.patch.object(soundscape, "render_soundscape", return_value=[cue]), \
             mock.patch.object(soundscape.shutil, "which", side_effect=lambda name: f"/usr/bin/{name}"), \
             mock.patch.object(soundscape.subprocess, "run", return_value=probe):
            result = soundscape.mix_soundscape(
                Path("/tmp/tara-test-video.mp4"), manifest, 2.0, run_command=run_command)
        return result, commands

    def test_default_gain_keeps_historical_bed_level(self):
        result, commands = self._mix({"ambience_requested": True})
        self.assertEqual(result["status"], "mixed")
        self.assertIn("volume=0.700", " ".join(commands[0]))

    def test_ambience_volume_scales_bed(self):
        result, commands = self._mix({"ambience_requested": True, "ambience_volume": 0.5})
        self.assertEqual(result["ambience_volume"], 0.5)
        self.assertIn("volume=0.350", " ".join(commands[0]))

    def test_zero_ambience_volume_mutes_without_mixing(self):
        result = soundscape.mix_soundscape(
            Path("/tmp/tara-test-video.mp4"),
            {"ambience_requested": True, "ambience_volume": 0}, 2.0)
        self.assertEqual(result, {"status": "muted", "ambience_volume": 0.0})


class SceneSpeechGainTests(unittest.TestCase):
    def test_narration_gain_applies_to_narration_not_dialogue(self):
        from tara import scene_speech
        manifest = {
            "lip_synced_requested": True, "narration_requested": True,
            "narration_volume": 0.4,
            "story_plan": {
                "dialogues": [{"time_seconds": 0.0, "speaker": "A", "text": "Hi"}],
                "narration": [{"time_seconds": 2.0, "text": "Later"}],
            },
        }
        graphs = []

        def run(command):
            graphs.append(" ".join(command))
            target = Path(command[-1])
            seconds = float(command[command.index("-t") + 1])
            target.write_bytes(b"\0" * int(seconds * 48000 * 2))

        with mock.patch.object(scene_speech, "_synthesize_cue",
                               return_value=(Path("/tmp/cue.wav"), None)), \
             mock.patch.object(scene_speech, "_speech_seconds", return_value=0.5):
            scene_speech.scene_speech(manifest, 4.0, Path("/tmp/tara-speech-test"), run, None)
        mix_graph = graphs[0]
        self.assertIn("volume=0.400", mix_graph)
        self.assertEqual(mix_graph.count("volume="), 1)


if __name__ == "__main__":
    unittest.main()


class LoudnormTargetTests(unittest.TestCase):
    def test_filter_targets_minus14_lufs_and_peak_ceiling(self):
        from tara.audio_mix import loudnorm_filter, parse_loudnorm_measurement
        measured = parse_loudnorm_measurement(
            'noise {"input_i": "-20.0", "input_tp": "-0.9", '
            '"input_lra": "5.0", "input_thresh": "-30.0", '
            '"target_offset": "0.1"} tail')
        self.assertEqual(measured["input_tp"], "-0.9")
        graph = loudnorm_filter(measured)
        self.assertIn("loudnorm=I=-14:TP=-1.5", graph)
        self.assertIn("measured_I=-20.00", graph)
        # Limiter must not auto-level (that boosted exports by ~1.5dB).
        self.assertIn("alimiter=limit=0.841:level=false", graph)
        self.assertIsNone(parse_loudnorm_measurement("no json"))
