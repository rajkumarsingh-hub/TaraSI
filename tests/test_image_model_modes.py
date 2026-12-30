import unittest
from unittest import mock

from tara import image_model


class ImageModeTests(unittest.TestCase):
    def test_normalize_defaults_to_klein(self):
        self.assertEqual(image_model.normalize_image_mode(None), "klein")
        self.assertEqual(image_model.normalize_image_mode("bogus"), "klein")
        self.assertEqual(image_model.normalize_image_mode("Hybrid"), "hybrid")
        self.assertEqual(image_model.normalize_image_mode("z"), "z")

    def test_z_status_is_apache_and_not_multi_reference(self):
        status = image_model.z_image_status()
        self.assertEqual(status["licence"], "Apache-2.0")
        self.assertFalse(status["multi_reference"])

    def test_hybrid_master_uses_z_and_fails_directly_when_missing(self):
        with mock.patch.object(image_model, "render_z_image",
                               side_effect=ValueError("not installed")) as z, \
             mock.patch.object(image_model, "render_local_image") as klein:
            with self.assertRaises(ValueError):
                image_model.render_master_reference(
                    "place", "out.png", 1024, 576, None, None, mode="hybrid")
            z.assert_called_once()
            klein.assert_not_called()  # no silent substitute

    def test_hybrid_scenes_are_klein_multi_reference(self):
        with mock.patch.object(image_model, "render_local_image",
                               return_value="ok") as klein:
            name, result = image_model.render_scene_image(
                "hybrid", "scene", ["ref1", "ref2"], "out.png",
                576, 1024, None, None)
            self.assertEqual((name, result), ("flux2-klein-4b", "ok"))
            klein.assert_called_once()

    def test_z_scene_is_text_to_image_never_reference_copy(self):
        # Img2img from the character sheet copied its pose and black
        # background into scenes; Z scenes must not use it as a base.
        import base64
        ref = base64.b64encode(b"\x89PNG\r\n\x1a\nrest").decode()
        with mock.patch.object(image_model, "render_z_image",
                               return_value="ok") as z:
            name, _ = image_model.render_scene_image(
                "z", "scene", [ref, ref], "out.png", 576, 1024, None, None)
            self.assertEqual(name, "z-image-turbo")
            self.assertIsNone(z.call_args.kwargs["reference"])
            self.assertIn("NOT A REFERENCE COPY", z.call_args.args[0])

    def test_reference_copy_pixel_check(self):
        import tempfile
        from pathlib import Path
        from PIL import Image
        from tara.visual_quality import reference_copy_reason
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            ref = root / "ref.png"; scene = root / "scene.png"
            other = root / "other.png"
            Image.new("RGB", (64, 64), (0, 0, 0)).save(ref)
            Image.new("RGB", (64, 64), (4, 4, 4)).save(scene)
            Image.new("RGB", (64, 64), (240, 240, 240)).save(other)
            self.assertIn("reference-copy", reference_copy_reason(scene, [ref]))
            self.assertEqual("", reference_copy_reason(other, [ref]))


if __name__ == "__main__":
    unittest.main()
