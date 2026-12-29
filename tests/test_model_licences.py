import json
import tempfile
import unittest
from pathlib import Path

from tara.model_licences import (
    ALLOWED, CONDITIONAL, NOT_ALLOWED, UNKNOWN, acceptance_state,
    commercial_safe_defaults, licence_catalog, licence_for, register_byom,
    require_acceptance,
)


class ModelLicenceTests(unittest.TestCase):
    def test_registry_completeness_for_installable_models(self):
        catalog = json.loads(
            (Path(__file__).parent.parent / "tara" / "model_adapters"
             / "catalog.json").read_text())
        ids = [item["id"] for section in ("models", "text_models", "audio_models")
               for item in catalog[section]]
        for model_id in ids:
            entry = licence_for(model_id)
            self.assertNotEqual(entry["commercial_use"], UNKNOWN, model_id)
            self.assertTrue(entry["licence_name"], model_id)
            self.assertTrue(entry["licence_url"], model_id)

    def test_defaults_are_commercial_safe_only(self):
        defaults = commercial_safe_defaults()
        self.assertTrue(defaults)
        for entry in defaults:
            self.assertEqual(entry["commercial_use"], ALLOWED, entry["id"])
            self.assertEqual(entry["commercial_outputs"], ALLOWED, entry["id"])
            self.assertFalse(entry["gated"], entry["id"])
        ids = {entry["id"] for entry in defaults}
        self.assertTrue({"flux2-klein-4b", "z-image-turbo",
                         "qwen-image-edit-2511"} <= ids)
        self.assertNotIn("flux2-klein-9b", ids)
        self.assertNotIn("qwen-image-2.1", ids)
        self.assertNotIn("macos_say", ids)

    def test_restricted_models_never_auto_install_or_recommended(self):
        for entry in licence_catalog({})["models"]:
            if entry["commercial_use"] != ALLOWED:
                self.assertFalse(entry["auto_install"], entry["id"])
                self.assertFalse(entry["recommended"], entry["id"])

    def test_unknown_licence_is_restricted(self):
        entry = licence_for("some-unknown-model")
        self.assertEqual(entry["commercial_use"], UNKNOWN)
        self.assertEqual(entry["badge"] if "badge" in entry else "Licence unknown",
                         "Licence unknown")
        with self.assertRaises(ValueError):
            require_acceptance({}, "some-unknown-model")

    def test_conditional_acceptance_gating_and_change_reprompt(self):
        settings = {}
        with self.assertRaises(ValueError):
            require_acceptance(settings, "ltx23_mlx_q4")
        from tara.model_licences import record_acceptance
        record_acceptance(settings, licence_for("ltx23_mlx_q4"), now=123.0)
        require_acceptance(settings, "ltx23_mlx_q4")
        state = acceptance_state(settings, licence_for("ltx23_mlx_q4"))
        self.assertTrue(state["accepted"])
        self.assertEqual(state["accepted_at"], 123.0)
        # Simulate licence change: stored hash no longer matches.
        settings["model_licence_acceptances"]["ltx23_mlx_q4"]["licence_hash"] = "old"
        state = acceptance_state(settings, licence_for("ltx23_mlx_q4"))
        self.assertTrue(state["licence_changed"])
        with self.assertRaises(ValueError):
            require_acceptance(settings, "ltx23_mlx_q4")

    def test_byom_needs_declaration_then_acceptance(self):
        settings = {}
        result = register_byom(settings, {"source": "acme/secret-model"})
        self.assertFalse(result["registered"])
        self.assertTrue(result["needs_declaration"])
        result = register_byom(settings, {
            "source": "acme/secret-model",
            "licence_name": "Non-commercial research licence"})
        self.assertFalse(result["registered"])
        self.assertTrue(result["needs_acceptance"])
        self.assertEqual(result["licence"]["badge"], "Non-commercial")
        result = register_byom(settings, {
            "source": "acme/secret-model",
            "licence_name": "Non-commercial research licence",
            "accepted_terms": True})
        self.assertTrue(result["registered"])
        catalog = licence_catalog(settings)
        byom = [m for m in catalog["models"] if m.get("byom")]
        self.assertEqual(len(byom), 1)
        self.assertTrue(byom[0]["acceptance"]["accepted"])
        self.assertIn("NOT allowed", byom[0]["notice"])

    def test_byom_detects_local_licence(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "README.md").write_text(
                "---\nlicense: apache-2.0\n---\n# Model\n")
            settings = {}
            result = register_byom(settings, {"source": tmp, "name": "Local Model"})
            self.assertTrue(result["registered"], result)
            self.assertEqual(result["licence"]["badge"], "Commercial OK")

    def test_byom_unknown_confirmed_is_restricted(self):
        settings = {}
        result = register_byom(settings, {
            "source": "acme/mystery", "confirm_unknown_licence": True})
        self.assertFalse(result["registered"])
        self.assertTrue(result["needs_acceptance"])
        result = register_byom(settings, {
            "source": "acme/mystery", "confirm_unknown_licence": True,
            "accepted_terms": True})
        self.assertTrue(result["registered"])
        self.assertEqual(result["licence"]["commercial_use"], UNKNOWN)

    def test_macos_voices_not_for_monetised_outputs(self):
        self.assertEqual(licence_for("macos_say")["commercial_outputs"],
                         NOT_ALLOWED)
        self.assertEqual(licence_for("stable_audio_3_small_sfx")["commercial_use"],
                         CONDITIONAL)


if __name__ == "__main__":
    unittest.main()
