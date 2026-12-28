import unittest
from pathlib import Path

from tara.song_performance import (
    _SingWorker, _best_alignment, _budget_seconds, _cache_read,
    _cache_write, _failed_lines, _generation_seconds, _line_cache_key,
    _pronunciation_variants, _respell_line, _song_tempo, align_lyrics,
    align_lyrics_scored)


def cues(lines, speaker="Krish"):
    return [({"text": line, "time_seconds": 0.5 + i * 1.5,
              "speaker": speaker}, True)
            for i, line in enumerate(lines)]


def words(text, start=0.5, step=0.35):
    return [{"text": w, "start": start + i * step, "duration": 0.3}
            for i, w in enumerate(text.split())]


RAIN = ["Rain, Rain, Go Away,", "Come Again Another Day,",
        "Little Krish Wants To Play,", "Rain, Rain, Go Away!"]
RAIN_SUNG = ("rain rain go away come again another day "
             "little krish wants to play rain rain go away")
TWINKLE = ["Twinkle twinkle little star", "How I wonder what you are",
           "Up above the world so high", "Like a diamond in the sky"]


class AlignLyricsTests(unittest.TestCase):
    def test_exact(self):
        result = align_lyrics_scored(cues(RAIN), words(RAIN_SUNG))
        self.assertTrue(result["accepted"])
        self.assertEqual(result["score"], 1.0)
        self.assertEqual(len(align_lyrics(cues(RAIN), words(RAIN_SUNG))), 4)

    def test_repeat_after_is_trimmed_not_failed(self):
        result = align_lyrics_scored(
            cues(RAIN), words(RAIN_SUNG + " rain rain go away come again"))
        self.assertTrue(result["accepted"])
        self.assertGreater(result["extra_after"], 0)

    def test_intro_adlib_is_trimmed_not_failed(self):
        result = align_lyrics_scored(cues(RAIN), words("oh yeah " + RAIN_SUNG))
        self.assertTrue(result["accepted"])
        self.assertEqual(result["extra_before"], 2)

    def test_homophone_and_name_mishearing(self):
        sung = RAIN_SUNG.replace("rain rain", "reign reign", 1).replace("krish", "chris")
        self.assertTrue(align_lyrics_scored(cues(RAIN), words(sung))["accepted"])

    def test_missing_line_rejected(self):
        sung = "rain rain go away come again another day rain rain go away"
        result = align_lyrics_scored(cues(RAIN), words(sung))
        self.assertFalse(result["accepted"])
        self.assertEqual(result["line_scores"][2], 0.0)
        with self.assertRaises(ValueError):
            align_lyrics(cues(RAIN), words(sung))

    def test_wrong_line_rejected(self):
        sung = ("rain rain go away come again another day "
                "the purple elephant dances tonight rain rain go away")
        self.assertFalse(align_lyrics_scored(cues(RAIN), words(sung))["accepted"])

    def test_other_lyrics_and_missing_half(self):
        sung = ("twinkle twinkle little star how i wonder what you are "
                "up above the world so high like a diamond in the sky")
        self.assertTrue(align_lyrics_scored(cues(TWINKLE), words(sung))["accepted"])
        half = "twinkle twinkle little star how i wonder what you are"
        self.assertFalse(align_lyrics_scored(cues(TWINKLE), words(half))["accepted"])

    def test_inserted_words_inside_line_rejected(self):
        result = align_lyrics_scored(
            cues(["Rain Rain Go Away"]), words("rain rain do not go away"))
        self.assertFalse(result["accepted"])

    def test_contraction_and_number_normalisation(self):
        result = align_lyrics_scored(
            cues(["Do not stop two times now"]), words("don't stop 2 times now"))
        self.assertTrue(result["accepted"])


class TempoAndDurationTests(unittest.TestCase):
    def test_tempo_not_rushed(self):
        # 1.5 s line spacing was 160 BPM under the old formula.
        self.assertEqual(_song_tempo({}, cues(RAIN)), 95)

    def test_tempo_floor_for_wide_scene_spacing(self):
        wide = [({"text": "line", "time_seconds": t}, True) for t in (0, 4, 8, 12)]
        self.assertEqual(_song_tempo({}, wide), 95)

    def test_generation_is_lyric_span_not_whole_video(self):
        self.assertEqual(_generation_seconds(cues(RAIN), 16.0), 10.0)
        long_cues = [({"text": "one two three four five six seven eight", "time_seconds": t}, True)
                     for t in (0, 5, 10, 15, 20)]
        self.assertGreater(_generation_seconds(long_cues, 30.0), 20.0)



class NameAwareScoringTests(unittest.TestCase):
    def test_name_merged_into_next_word_accepted(self):
        # Whisper slurs "<name> wants" into one English word; every other
        # word exact. This was previously scored 0.6 for the name line.
        sung = RAIN_SUNG.replace("little krish wants", "little christmas")
        result = align_lyrics_scored(cues(RAIN), words(sung))
        self.assertTrue(result["accepted"], result)
        self.assertGreater(result["line_scores"][2], 0.8)
        self.assertEqual(result["unmatched"], [])

    def test_missing_repeated_word_rejected_and_isolated(self):
        # Name merge tolerated, but the dropped second "rain" in the last
        # line is a missing word: reject, and only that line needs repair.
        sung = ("rain rain go away come again another day "
                "little christmas to play rain go away")
        result = align_lyrics_scored(cues(RAIN), words(sung))
        self.assertFalse(result["accepted"])
        self.assertEqual(result["unmatched"], ["rain"])
        self.assertEqual(_failed_lines(result, cues(RAIN)), [3])

    def test_other_names_misheard_and_split(self):
        cases = [
            ("Navya", "Little Navya Wants To Dance",
             "little navy wants to dance"),
            ("Aryan", "Aryan Runs To School Today",
             "a ryan runs to school today"),
            ("Zara", "Zara Sings A Happy Song", "sara sings a happy song"),
        ]
        for name, line, heard in cases:
            cue = [({"text": line, "time_seconds": 0.5, "speaker": name}, True)]
            result = align_lyrics_scored(cue, words(heard))
            self.assertTrue(result["accepted"], (name, result))

    def test_wrong_name_word_not_credited(self):
        cue = [({"text": "Little Krish Wants To Play", "time_seconds": 0.5,
                 "speaker": "Krish"}, True)]
        result = align_lyrics_scored(cue, words("little elephant wants to play"))
        self.assertFalse(result["accepted"])

    def test_respelling_variants_generic(self):
        self.assertEqual(_pronunciation_variants("Krish"),
                         ["Krish", "Kreesh", "Kree-sh"])
        self.assertEqual(_pronunciation_variants("Navya")[1], "Nahvya")
        self.assertEqual(_pronunciation_variants("Aryan")[1], "Ahryan")
        text, hints = _respell_line("Little Krish Wants To Play",
                                    {"krish"}, 1)
        self.assertIn("Kreesh", text)
        self.assertEqual(hints, [("krish", "Kreesh")])
        text, _ = _respell_line("Rain Rain Go Away", {"krish"}, 1)
        self.assertEqual(text, "Rain Rain Go Away")


class FastPathTests(unittest.TestCase):
    def test_adaptive_whisper_stops_after_accepted_pass(self):
        calls = []

        def segments(wav, include_low_confidence=False):
            calls.append(str(wav))
            return words(RAIN_SUNG)

        available, best, _result, stats = _best_alignment(
            cues(RAIN), [Path("a.wav"), Path("b.wav")], Path("/tmp"),
            lambda *a: None, None, segments, "test")
        self.assertTrue(available)
        self.assertTrue(best["accepted"])
        # Raw pass over both takes only; no bandpass/loudnorm passes.
        self.assertEqual(stats["whisper_passes"], 2)

    def test_adaptive_whisper_escalates_only_until_accepted(self):
        state = {"calls": 0}

        def segments(wav, include_low_confidence=False):
            state["calls"] += 1
            if "bandpass" in str(wav):
                return words(RAIN_SUNG)
            return words("mmm mmm mmm")

        _available, best, _result, stats = _best_alignment(
            cues(RAIN), [Path("a.wav"), Path("b.wav")], Path("/tmp"),
            lambda *a: None, None, segments, "test")
        self.assertTrue(best["accepted"])
        self.assertEqual(stats["whisper_passes"], 4)

    def test_budget_from_settings(self):
        self.assertEqual(_budget_seconds(None), 600.0)
        self.assertEqual(_budget_seconds({"song_time_budget_seconds": 300}), 300.0)
        self.assertEqual(_budget_seconds({"song_time_budget_seconds": 10}), 120.0)

    def test_line_cache_roundtrip_and_key_sensitivity(self):
        import tempfile
        from tara import song_performance
        with tempfile.TemporaryDirectory() as tmp:
            original = song_performance.DATA_DIR
            song_performance.DATA_DIR = Path(tmp)
            try:
                clip = Path(tmp) / "clip.wav"
                clip.write_bytes(b"wav")
                key = _line_cache_key("Rain Rain Go Away", "caption", 95, "Krish")
                self.assertIsNone(_cache_read(key))
                _cache_write(key, clip, 0.25, 2.0, 1.0, "rain rain go away")
                cached = _cache_read(key)
                self.assertEqual(cached["score"], 1.0)
                self.assertEqual(cached["end"], 2.0)
                other = _line_cache_key("Rain Rain Go Away", "caption", 95, "Navya")
                self.assertNotEqual(key, other)
            finally:
                song_performance.DATA_DIR = original

    def test_worker_reuses_one_process(self):
        import sys
        import tempfile
        import threading
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "fake-ace.py"
            script.write_text(
                "import json, sys\n"
                "for line in sys.stdin:\n"
                "    print(json.dumps({'paths': ['/tmp/take.wav']}), flush=True)\n")
            worker = _SingWorker(sys.executable, script, Path(tmp), Path(tmp),
                                 lambda *a: None, threading.Event())
            try:
                self.assertEqual(worker.generate({"seed": 1}),
                                 [Path("/tmp/take.wav")])
                pid = worker.process.pid
                self.assertEqual(worker.generate({"seed": 2}),
                                 [Path("/tmp/take.wav")])
                self.assertEqual(worker.process.pid, pid)
            finally:
                worker.close()
            self.assertIsNone(worker.process)


class ExportSpeechReviewTests(unittest.TestCase):
    """Final export gate must use the same name-aware scoring as singing."""

    def _manifest(self):
        return {"lip_synced_requested": True,
                "character_profiles": [{"name": "Krish"}],
                "story_plan": {"dialogues": [
                    {"text": line, "time_seconds": 1.5 + i * 3.0,
                     "speaker": "Krish"} for i, line in enumerate(RAIN)]}}

    def _segments(self, text):
        return [{"text": word, "start": 1.5 + i * 0.7, "duration": 0.6}
                for i, word in enumerate(text.split())]

    def test_name_misheard_as_chris_passes_export(self):
        from tara.video_speech_review import evaluate_speech
        heard = RAIN_SUNG.replace("krish", "chris")
        result = evaluate_speech(self._manifest(), self._segments(heard), 16.0)
        self.assertIn(result["status"], ("verified", "timing_mismatch"), result)

    def test_name_merged_into_next_word_passes_export(self):
        from tara.video_speech_review import evaluate_speech
        heard = RAIN_SUNG.replace("little krish wants", "little christmas")
        result = evaluate_speech(self._manifest(), self._segments(heard), 16.0)
        self.assertIn(result["status"], ("verified", "timing_mismatch"), result)

    def test_missing_line_still_blocks_export(self):
        from tara.video_speech_review import evaluate_speech
        heard = "rain rain go away come again another day rain rain go away"
        result = evaluate_speech(self._manifest(), self._segments(heard), 16.0)
        self.assertEqual(result["status"], "mismatch")
        self.assertTrue(any("Krish" in line
                            for line in result["missing_lines"]), result)

    def test_missing_repeated_word_still_blocks_export(self):
        from tara.video_speech_review import evaluate_speech
        heard = RAIN_SUNG.rsplit("rain rain", 1)[0] + "rain go away"
        result = evaluate_speech(self._manifest(), self._segments(heard), 16.0)
        self.assertEqual(result["status"], "mismatch", result)


if __name__ == "__main__":
    unittest.main()
