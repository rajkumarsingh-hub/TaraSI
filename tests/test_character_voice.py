import unittest

from unittest import mock

import tara.character_voice as character_voice
from tara.character_voice import (
    best_named_voice,
    installed_voice_for_character,
    modulation_filter,
    preferred_voice_names,
    voice_modulation,
)


def voice(name, locale="en_US"):
    return {"name": name, "locale": locale}


CANDIDATES = [
    voice("Samantha"), voice("Samantha (Premium)"), voice("Alex"),
    voice("Alex (Enhanced)"), voice("Rishi", "en_IN"), voice("Aman", "en_IN"),
    voice("Lekha", "hi_IN"), voice("Karen", "en_AU"),
    voice("Junior"), voice("Princess"), voice("Kathy"),
]
ADULT_MALE = {"Rishi", "Aman", "Alex", "Alex (Enhanced)", "Daniel"}


class CharacterVoiceTests(unittest.TestCase):
    def test_11yo_male_english_gets_junior_not_adult(self):
        # Aryan, 11: adult Rishi/Alex are wrong however natural they sound.
        for lang in ("en", "en-in"):
            profile = {"gender": "male", "age_years": 11}
            chosen = best_named_voice(CANDIDATES, preferred_voice_names(profile, lang))
            self.assertEqual(chosen, "Junior", lang)
            self.assertNotIn(chosen, ADULT_MALE)

    def test_11yo_male_hindi_falls_back_to_indian_adult(self):
        # No Hindi child voice exists on macOS; documented fallback only.
        profile = {"gender": "male", "age_years": 11}
        self.assertEqual(preferred_voice_names(profile, "hi")[0], "Rishi")
        self.assertNotIn("Junior", preferred_voice_names(profile, "hi"))

    def test_adult_male_indian_context_prefers_rishi(self):
        profile = {"gender": "male", "age_years": 30}
        self.assertEqual(
            best_named_voice(CANDIDATES, preferred_voice_names(profile, "en-in")), "Rishi")

    def test_adult_male_english_prefers_enhanced_alex_over_compact(self):
        profile = {"gender": "male", "age_years": 30}
        self.assertEqual(
            best_named_voice(CANDIDATES, preferred_voice_names(profile, "en")), "Alex (Enhanced)")

    def test_female_hindi_prefers_lekha(self):
        profile = {"gender": "female", "age_years": 30}
        self.assertEqual(
            best_named_voice(CANDIDATES, preferred_voice_names(profile, "hi")), "Lekha")

    def test_child_female_english_gets_princess_not_samantha(self):
        profile = {"gender": "female", "age_years": 8}
        self.assertEqual(
            best_named_voice(CANDIDATES, preferred_voice_names(profile, "en")), "Princess")

    def test_adult_female_english_prefers_premium_samantha(self):
        profile = {"gender": "female", "age_years": 30}
        self.assertEqual(
            best_named_voice(CANDIDATES, preferred_voice_names(profile, "en")), "Samantha (Premium)")

    def test_stale_saved_adult_voice_overridden_for_11yo(self):
        aryan = {"name": "Aryan", "description": "11-year-old boy",
                 "voice_name": "Rishi", "voice_language": "en",
                 "voice_profile": {"age_years": 11, "gender": "male"}}
        with mock.patch.object(character_voice, "installed_macos_voices",
                               return_value=CANDIDATES):
            self.assertEqual(installed_voice_for_character(aryan), "Junior")

    def test_child_base_voice_gets_no_pitch_shift(self):
        aryan = {"description": "11-year-old boy", "voice_name": "Junior",
                 "voice_profile": {"age_years": 11, "gender": "male"}}
        self.assertEqual(voice_modulation(aryan)[0], 0)
        self.assertEqual(modulation_filter(aryan), "aresample=48000")
        # Adult fallback base for a child is capped at +2, never +3.
        aryan["voice_name"] = "Rishi"
        aryan["voice_description"] = "bright energetic"
        self.assertEqual(voice_modulation(aryan)[0], 2)

    def test_pitch_shifts_are_capped(self):
        self.assertEqual(voice_modulation({"description": "3-year-old boy"})[0], 3)
        self.assertEqual(voice_modulation({"description": "8-year-old girl"})[0], 2)
        self.assertEqual(voice_modulation({"description": "adult man"})[0], 0)
        self.assertEqual(voice_modulation({"description": "adult woman"})[0], 0)

    def test_unshifted_voice_has_no_pitch_filter(self):
        self.assertEqual(modulation_filter({"description": "adult man"}), "aresample=48000")


if __name__ == "__main__":
    unittest.main()
