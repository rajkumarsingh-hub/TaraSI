import math
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from tara.lip_sync_timing import (LEAD_IN_SECONDS, MAX_TAIL_SECONDS,
                                  TAIL_SECONDS, aligned_duration,
                                  segment_audio_filter,
                                  segment_speech_direction,
                                  snap_boundaries_to_pauses, speech_bounds,
                                  speech_pad_filter, window_energies)


class AlignedDurationTests(unittest.TestCase):
    def test_speech_fits_with_lead_in_and_tail(self):
        duration = aligned_duration(4, 9.2)
        self.assertGreaterEqual(duration, LEAD_IN_SECONDS + 9.2 + TAIL_SECONDS)

    def test_longer_plan_does_not_extend_silent_tail(self):
        # Regression: honouring a 20s plan for 5s of speech left ~14s of
        # silence in which the mouth kept moving after the voice ended.
        duration = aligned_duration(20, 5.0, fps=25)
        tail = duration - LEAD_IN_SECONDS - 5.0
        self.assertGreaterEqual(tail, TAIL_SECONDS)
        self.assertLessEqual(tail, MAX_TAIL_SECONDS)

    def test_no_whole_second_rounding_of_tail(self):
        # 5.9s speech: whole-second rounding gave a 0.75s tail.
        duration = aligned_duration(4, 5.9, fps=25)
        self.assertLessEqual(duration - LEAD_IN_SECONDS - 5.9,
                             MAX_TAIL_SECONDS)
        self.assertAlmostEqual(duration * 25, round(duration * 25))

    def test_pad_filter_delays_speech_by_lead_in(self):
        self.assertIn(f"adelay={round(LEAD_IN_SECONDS * 1000)}", speech_pad_filter(12))
        self.assertIn("atrim=end_sample=576000", speech_pad_filter(12))
        # Delay must be materialized as samples, not just timestamps.
        self.assertIn("adelay=350,asetpts=PTS-STARTPTS", speech_pad_filter(12))

    def test_pad_filter_trims_leading_file_silence(self):
        filt = speech_pad_filter(6.0, trim_start_seconds=0.4)
        self.assertTrue(filt.startswith("atrim=start=0.400000"))
        self.assertIn(f"adelay={round(LEAD_IN_SECONDS * 1000)}", filt)


class SegmentAudioFilterTests(unittest.TestCase):
    def test_slice_starts_at_overlap_frame(self):
        # Segment starts frame 100, overlap 5, 81 frames at 25fps, 48kHz:
        # start 95/25=3.8s -> sample 182400; length 81/25+0.5=3.74s.
        filt = segment_audio_filter(100, 5, 81, 25)
        self.assertIn("atrim=start_sample=182400", filt)
        self.assertIn("end_sample=361920", filt)
        self.assertIn("apad=whole_len=179520", filt)

    def test_first_segment_starts_at_zero(self):
        self.assertIn("atrim=start_sample=0:", segment_audio_filter(0, 0, 81, 25))

    def test_final_segment_tail_is_silence_padded_not_wrapped(self):
        # Slice past the timeline end pads with silence to exact length,
        # so the tail conditions on silence, never repeated speech.
        filt = segment_audio_filter(140, 5, 81, 25)
        self.assertIn("apad=whole_len=", filt)


class SpeechBoundsTests(unittest.TestCase):
    def test_bounds_ignore_leading_and_trailing_silence(self):
        energies = [0.0] * 25 + [2000.0] * 100 + [10.0] * 50
        start, end = speech_bounds(energies, 0.02)
        self.assertAlmostEqual(start, 0.5)
        self.assertAlmostEqual(end, 2.5)

    def test_silence_has_no_bounds(self):
        self.assertIsNone(speech_bounds([0.0] * 10, 0.02))
        self.assertIsNone(speech_bounds([], 0.02))


class SegmentSpeechDirectionTests(unittest.TestCase):
    def test_final_segment_stops_speaking_after_voice_ends(self):
        text = segment_speech_direction(4.0, 6.0, 0.35, 5.35)
        self.assertIn("mouth closes and stays closed", text)
        self.assertIn("no further talking", text)

    def test_silent_tail_segment_never_speaks(self):
        text = segment_speech_direction(5.5, 6.0, 0.35, 5.35)
        self.assertIn("mouth closed", text)
        self.assertNotIn("speaks in sync", text)

    def test_lead_in_segment_waits_for_voice(self):
        text = segment_speech_direction(0.0, 3.0, 0.35, 5.35)
        self.assertIn("silent at first", text)
        self.assertIn("speaks in sync", text)
        self.assertNotIn("voice finishes", text)

    def test_middle_segment_speaks_and_mouth_visible(self):
        text = segment_speech_direction(3.0, 5.0, 0.35, 5.35)
        self.assertIn("speaks in sync", text)
        self.assertIn("mouth is clearly visible", text)


class SnapBoundariesTests(unittest.TestCase):
    def test_cut_moves_to_pause(self):
        fps, window = 25, 0.02
        # 12s timeline, loud everywhere except a pause at 5.8-6.2s.
        energies = [1000.0] * int(12 / window)
        for index in range(int(5.8 / window), int(6.2 / window)):
            energies[index] = 1.0
        boundaries = [(0, 150), (150, 300)]  # ideal cut at 6.0s already in pause
        snapped = snap_boundaries_to_pauses(boundaries, fps, energies, window)
        self.assertEqual(snapped[0][0], 0)
        self.assertEqual(snapped[-1][1], 300)
        self.assertTrue(5.8 * fps <= snapped[0][1] <= 6.2 * fps)

    def test_cut_snaps_from_mid_word_to_nearby_pause(self):
        fps, window = 25, 0.02
        energies = [1000.0] * int(12 / window)
        for index in range(int(6.4 / window), int(6.8 / window)):
            energies[index] = 1.0
        snapped = snap_boundaries_to_pauses([(0, 150), (150, 300)], fps, energies, window)
        self.assertTrue(6.4 * fps <= snapped[0][1] <= 6.8 * fps)

    def test_no_energies_keeps_boundaries(self):
        boundaries = [(0, 150), (150, 300)]
        self.assertEqual(snap_boundaries_to_pauses(boundaries, 25, []), boundaries)

    def test_segments_stay_long_enough_and_monotonic(self):
        fps, window = 25, 0.02
        energies = [1.0] * int(12 / window)  # silence everywhere
        snapped = snap_boundaries_to_pauses(
            [(0, 100), (100, 200), (200, 300)], fps, energies, window)
        for start, end in snapped:
            self.assertGreaterEqual(end - start, round(1.2 * fps))
        self.assertEqual([s for s, _ in snapped], [0, snapped[0][1], snapped[1][1]])


class WindowEnergiesTests(unittest.TestCase):
    def test_reads_wav_energy(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tone.wav"
            with wave.open(str(path), "wb") as audio:
                audio.setnchannels(1)
                audio.setsampwidth(2)
                audio.setframerate(48000)
                frames = b"".join(struct.pack("<h", int(8000 * math.sin(i / 10)))
                                   for i in range(48000))
                audio.writeframes(frames)
            energies, window = window_energies(path)
            self.assertTrue(energies)
            self.assertAlmostEqual(window, 0.02, places=3)
            self.assertGreater(max(energies), 1000)

    def test_missing_file_returns_empty(self):
        energies, _ = window_energies("/nonexistent/nope.wav")
        self.assertEqual(energies, [])


if __name__ == "__main__":
    unittest.main()
