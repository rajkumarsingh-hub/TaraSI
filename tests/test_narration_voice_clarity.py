import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tara.audio_mix import clarity_filter
from tara.character_references import qwen_lang_code, speech_language, verify_spoken_dialogue


class ClarityChainTests(unittest.TestCase):
    def test_chain_has_presence_deess_compression_no_pitch(self):
        for style in ("deep_narrator", "energetic_hindi", "neutral"):
            graph = clarity_filter(style)
            for part in ("highpass=f=70", "equalizer=f=3200", "highshelf",
                         "deesser", "acompressor"):
                self.assertIn(part, graph)
            self.assertNotIn("asetrate", graph)
            self.assertNotIn("loudnorm", graph)  # final export stage

    def test_deep_gets_stronger_presence_than_energetic(self):
        self.assertIn("g=4", clarity_filter("deep_narrator"))
        self.assertIn("g=3", clarity_filter("energetic_hindi"))


class LanguageCodeTests(unittest.TestCase):
    def test_hindi_is_auto_not_english(self):
        # Qwen3-TTS base has no Hindi token; "english" muffled Hindi.
        self.assertEqual(qwen_lang_code("नमस्ते दोस्तों"), "auto")
        self.assertEqual(qwen_lang_code("hello", "hi"), "auto")
        self.assertEqual(qwen_lang_code("hello", "en"), "english")
        self.assertEqual(speech_language("नमस्ते", "en"), "hi")


class NarrationReferenceTests(unittest.TestCase):
    def test_missing_reference_fails_clearly_no_system_fallback(self):
        from tara import narration_reference
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(narration_reference, "DATA_DIR", Path(tmp)):
            with self.assertRaisesRegex(ValueError, "not imported"):
                narration_reference.synthesize_preset_narration(
                    "deep_narrator", "नमस्ते", Path(tmp) / "x.wav", lambda c: None)

    def test_import_requires_exact_transcript(self):
        from tara import narration_reference
        with self.assertRaisesRegex(ValueError, "exact transcript"):
            narration_reference.import_reference(
                "deep_narrator", __file__, "too short")


class VerifySpokenDialogueTests(unittest.TestCase):
    def _verify(self, heard_text, diagnostics):
        segment = mock.Mock(text=heard_text)
        model = mock.Mock()
        model.transcribe.return_value = ([segment], None)
        completed = mock.Mock(stdout=b"\x00\x00\x80?")
        with mock.patch("tara.video_speech_review.speech_model", return_value=model), \
                mock.patch("tara.character_references.ffmpeg_executable", return_value="ffmpeg"), \
                mock.patch("tara.character_references.subprocess.run", return_value=completed):
            return verify_spoken_dialogue(
                Path("sample.wav"), "every small seed carries a big dream",
                diagnostics=diagnostics)

    def test_asr_verification_with_diagnostics(self):
        diagnostics = []
        self.assertTrue(self._verify("every small seed carries a big dream", diagnostics))
        self.assertEqual(diagnostics[0]["wer"], 0.0)

    def test_near_match_without_diagnostics(self):
        # Regression: ratio was only assigned inside diagnostics branch.
        self.assertTrue(self._verify("every small seed carries big dream", None))


if __name__ == "__main__":
    unittest.main()
