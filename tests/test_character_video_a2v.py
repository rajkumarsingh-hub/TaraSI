"""Character lip-sync must use native dev a2v + CFG, not experimental distilled.

Regression for garbled sync: the old command passed --distilled (no CFG,
no audio CFG), a locked wide full-body walking prompt that shrank the
mouth to a few pixels, and a weak -1/0.65 pre-shot image guide.
"""
import tempfile
import unittest
from pathlib import Path

from tara.character_video import (A2V_CACHE_VERSION, A2V_CFG_SCALE,
                                  A2V_PREFER_DEV, A2V_STAGE1_STEPS, A2V_STAGE2_STEPS,
                                  build_a2v_command, build_character_prompt,
                                  dev_a2v_available)

MODEL = {"id": "ltx25_mlx_q8", "model_path": "/models/ltx-2.5-mlx-q8"}
CHARACTER = {"name": "Aryan", "description": "short black hair, blue shirt"}


def command(use_dev=True):
    return build_a2v_command(
        "/runtime/python", MODEL, seed=4100, width=576, height=1024,
        frames=95, fps=24, output="raw.mp4", prompt="talks to the camera",
        audio="audio.wav", images=[("canvas.png", -1, "0.65", "guide")],
        use_dev=use_dev)


class DevA2vCommandTests(unittest.TestCase):
    def test_dev_command_uses_cfg_and_no_distilled(self):
        cmd = command(use_dev=True)
        self.assertNotIn("--distilled", cmd)
        self.assertIn("--low-ram", cmd)
        for flag, value in (("--stage1-steps", str(A2V_STAGE1_STEPS)),
                            ("--stage2-steps", str(A2V_STAGE2_STEPS)),
                            ("--cfg-scale", str(A2V_CFG_SCALE))):
            self.assertEqual(cmd[cmd.index(flag) + 1], value)

    def test_distilled_fallback_passes_no_cfg_flags(self):
        # --cfg-scale/--stage*-steps are rejected with --distilled.
        cmd = command(use_dev=False)
        self.assertIn("--distilled", cmd)
        for flag in ("--cfg-scale", "--stage1-steps", "--stage2-steps",
                     "--negative-prompt", "--stg-scale"):
            self.assertNotIn(flag, cmd)

    def test_first_segment_anchor_is_preshot_guide(self):
        # Frame-0 guide pinned the portrait smile (measured worse); the
        # pre-shot -1 guide must not regress to a frame-0 anchor.
        cmd = command()
        i = cmd.index("--image")
        self.assertEqual(cmd[i + 1:i + 5], ["canvas.png", "-1", "0.65", "guide"])

    def test_audio_context_patch_covers_dev_module(self):
        wrapper = command()[2]
        self.assertIn("a2vid_two_stage.encode_source_audio", wrapper)
        self.assertIn("a2vid_distilled.encode_source_audio", wrapper)

    def test_dev_availability_checks_pack(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(dev_a2v_available({"model_path": folder}))
            Path(folder, "transformer-dev.safetensors").touch()
            self.assertTrue(dev_a2v_available({"model_path": folder}))
        self.assertFalse(dev_a2v_available({}))

    def test_cache_version_bumped_past_distilled_segments(self):
        self.assertGreaterEqual(A2V_CACHE_VERSION, 7)

    def test_dev_not_default_after_measured_regression(self):
        # Dev a2v measured -500ms/0.265 in 2640s vs distilled -125ms/0.561
        # in 558s on the Aryan test; it must not silently become default.
        self.assertFalse(A2V_PREFER_DEV)


class CharacterPromptTests(unittest.TestCase):
    """Guidance (saved UI text) drives action/setting; nothing hardcoded."""

    def test_no_guidance_no_invented_walking_or_studio(self):
        prompt = build_character_prompt("Photorealistic.", CHARACTER)
        self.assertNotIn("walking", prompt.casefold())
        self.assertNotIn("studio backdrop", prompt.casefold())
        self.assertIn("same face, skin complexion", prompt)

    def test_saved_guidance_is_authoritative(self):
        prompt = build_character_prompt("", CHARACTER, "Sits in a garden and waves. Dialogue: Hello there.")
        self.assertIn("Sits in a garden and waves", prompt)
        self.assertNotIn("walking", prompt.casefold())
        self.assertNotIn("Hello there", prompt)

    def test_walking_only_when_guidance_requests_it(self):
        prompt = build_character_prompt("", CHARACTER, "Walk toward the camera. Dialogue: Hi.")
        self.assertIn("Walk toward the camera", prompt)

    def test_prompt_has_no_dialogue_text(self):
        prompt = build_character_prompt("", CHARACTER)
        self.assertNotIn("Dialogue:", prompt)


if __name__ == "__main__":
    unittest.main()
