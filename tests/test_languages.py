import unittest

from tara.languages import LANGUAGES, detect_language_switch, language


class LanguageTests(unittest.TestCase):
    def test_language_catalog_has_complete_enrollment_copy(self):
        for code,record in LANGUAGES.items():
            with self.subTest(code=code):
                self.assertEqual(language(code),record)
                self.assertTrue(record["locale"])
                self.assertTrue(record["tts"])
                self.assertTrue(record["aliases"])
                self.assertTrue(record["paragraph"])

    def test_unknown_language_is_actionable(self):
        with self.assertRaisesRegex(ValueError,"supported enrollment language"):
            language("xx")

    def test_explicit_english_and_native_switch_requests(self):
        self.assertEqual(detect_language_switch("Please switch to Hindi",["hi"]),"hi")
        self.assertEqual(detect_language_switch("hindi mein baat karo",["hi"]),"hi")
        self.assertEqual(detect_language_switch("हिंदी में बोलिए",["hi"]),"hi")

    def test_mentions_without_intent_or_unsupported_enrollment_do_not_switch(self):
        self.assertIsNone(detect_language_switch("I like Hindi",["hi"]))
        self.assertIsNone(detect_language_switch("Switch to Gujarati",["hi"]))
        self.assertIsNone(detect_language_switch("   ",["hi"]))
        self.assertIsNone(detect_language_switch("change to Hindi",["invalid"]))


if __name__=="__main__":unittest.main()
