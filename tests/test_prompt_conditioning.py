import unittest

from tara.prompt_conditioning import (
    PITCH_BOUNDS, RATE_BOUNDS, build_audio_prompt, build_image_prompt,
    build_video_prompt, decide_voice,
)

VOICES = [
    {"name": "Samantha", "locale": "en_US"},
    {"name": "Samantha (Premium)", "locale": "en_US"},
    {"name": "Alex (Enhanced)", "locale": "en_US"},
    {"name": "Rishi", "locale": "en_IN"},
    {"name": "Aman", "locale": "en_IN"},
    {"name": "Lekha", "locale": "hi_IN"},
    {"name": "Junior", "locale": "en_US"},
    {"name": "Princess", "locale": "en_US"},
]


def character(age, gender, **extra):
    return {"name": "Test", "description": f"{age}-year-old",
            "voice_profile": {"age_years": age, "gender": gender}, **extra}


class VoiceDecisionMatrixTests(unittest.TestCase):
    def test_matrix_stays_human(self):
        for age in (2, 8, 15, 30, 70):
            for gender in ("male", "female"):
                d = decide_voice(character(age, gender), "en", VOICES)
                self.assertTrue(PITCH_BOUNDS[0] <= d["pitch_semitones"] <= PITCH_BOUNDS[1], d)
                self.assertTrue(RATE_BOUNDS[0] <= d["rate_wpm"] <= RATE_BOUNDS[1], d)
                self.assertTrue(d["voice_name"], d)
                self.assertTrue(d["rationale"], d)

    def test_child_pitch_and_adult_zero(self):
        # Child base voice (Junior) needs no shift; adult fallback caps +2.
        self.assertEqual(decide_voice(character(8, "male"), "en", VOICES)["pitch_semitones"], 0)
        self.assertEqual(decide_voice(character(8, "male"), "hi", VOICES)["pitch_semitones"], 2)
        self.assertEqual(decide_voice(character(30, "female"), "en", VOICES)["pitch_semitones"], 0)
        self.assertEqual(decide_voice(character(70, "male"), "en", VOICES)["pitch_semitones"], -1)

    def test_gender_and_language_voice_choice(self):
        self.assertEqual(decide_voice(character(30, "male"), "en-in", VOICES)["voice_name"], "Rishi")
        self.assertEqual(decide_voice(character(30, "female"), "hi", VOICES)["voice_name"], "Lekha")
        self.assertEqual(decide_voice(character(30, "female"), "en", VOICES)["voice_name"],
                         "Samantha (Premium)")

    def test_11yo_male_english_is_junior_not_adult(self):
        for lang in ("en", "en-in"):
            d = decide_voice(character(11, "male"), lang, VOICES)
            self.assertEqual(d["voice_name"], "Junior", d)
            self.assertNotIn(d["voice_name"].split(" (")[0],
                             {"Rishi", "Aman", "Alex", "Daniel"})
            self.assertEqual(d["pitch_semitones"], 0, d)
            self.assertEqual(d["limitation"], "", d)

    def test_11yo_male_hindi_records_no_child_voice_limitation(self):
        d = decide_voice(character(11, "male"), "hi", VOICES)
        # No Hindi child male voice on macOS: Indian adult fallback, stated.
        self.assertIn(d["voice_name"], {"Rishi", "Aman"})
        self.assertEqual(d["pitch_semitones"], 2, d)
        self.assertIn("reference recording", d["limitation"])
        self.assertIn("limitation", d["rationale"])

    def test_saved_voice_language_flows_when_language_omitted(self):
        aryan = character(11, "male", voice_language="hi")
        self.assertIn(decide_voice(aryan, None, VOICES)["voice_name"], {"Rishi", "Aman"})
        aryan = character(11, "male")
        aryan["voice_profile"]["language"] = "hi"
        self.assertIn(decide_voice(aryan, None, VOICES)["voice_name"], {"Rishi", "Aman"})

    def test_reference_clone_outranks_tts(self):
        d = decide_voice(character(8, "male", voice_reference_video_id="abc"), "en", VOICES)
        self.assertEqual(d["provider"], "reference_clone")


class PromptBuilderTests(unittest.TestCase):
    def test_video_prompt_has_no_dialogue_text(self):
        prompt = build_video_prompt(
            character(8, "male"), action='walks and says: "Hello friends, welcome!"')
        self.assertNotIn("Hello friends", prompt)
        self.assertIn("8-year-old male", prompt)
        self.assertIn("Clean cinematic frame", prompt)
        self.assertIn("heard only", prompt)

    def test_image_prompt_consistency_and_clean_frame(self):
        prompt = build_image_prompt(character(8, "female"), scene="in a garden")
        self.assertIn("8-year-old female", prompt)
        self.assertIn("Same face", prompt)
        self.assertIn("Clean cinematic frame", prompt)

    def test_audio_prompt_direction(self):
        prompt = build_audio_prompt(character(8, "female"))
        self.assertIn("child female voice", prompt)
        self.assertIn("words per minute", prompt)


if __name__ == "__main__":
    unittest.main()
