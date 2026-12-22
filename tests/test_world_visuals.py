import contextlib
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image
from tara.audio_scene_review import qwen_audio_model
from tara.storyboard import StoryboardService
from tara.world_visuals import conditioned_references, expects_motion, reference_description, scene_layout_guide, world_direction


class WorldVisualTests(unittest.TestCase):
    def test_visual_categories_keep_ui_keys_and_model_directions(self):
        from tara.video_styles import STYLE_CATEGORIES, style_direction, video_style
        for key, name in (("cartoon", "Cartoon 3D"), ("cinematic", "Cinematic Stylized 3D"),
                          ("realistic", "Photorealistic 3D")):
            with self.subTest(style=key):
                self.assertEqual(video_style(key), STYLE_CATEGORIES[key])
                self.assertIn(name, style_direction(key))
                self.assertIn("high quality", style_direction(key))
                self.assertIn("every visible element", style_direction(key))

    def test_directions_are_specific_and_do_not_leak_style_examples(self):
        from tara.video_styles import style_direction
        text = world_direction(style_direction("cinematic") + " A bird flies over a stream.")
        self.assertIn("wing beats", text)
        self.assertIn("gravity", text)
        self.assertNotIn("wheels rotate", text)
        self.assertIn("vehicle", world_direction("A bus drives past."))
        self.assertIn("imagined world", world_direction("A dragon casts magic."))
        self.assertTrue(expects_motion("Water pours from the can."))
        self.assertTrue(expects_motion("A bird flies over the trees."))
        self.assertFalse(expects_motion("A quiet garden at dawn."))

    def test_each_world_category_has_distinct_physical_guidance(self):
        cases = {
            "A garden with trees": "planting positions",
            "A horse runs past a bird": "species appropriate gait",
            "A stream flows over rocks": "visible source",
            "A cyclist rides a bicycle": "wheels rotate",
            "A hand picks up a pen": "grasp, contact",
            "A magical floating island": "imagined world's stated rules",
            "A gardener is watering plants": "intended plants",
        }
        for scene, expected in cases.items():
            with self.subTest(scene=scene):
                self.assertIn(expected.casefold(), world_direction(scene).casefold())
        self.assertNotIn("intended plants", world_direction("Water pours into a cup"))
        held = world_direction("A child holds a watering can in a garden.", action="The child waves.")
        self.assertNotIn("liquid transfer", held)
        self.assertFalse(expects_motion("A watering can rests beside the door."))
        pouring = world_direction("A watering can in a garden.", action="Water pours onto the flowers.")
        self.assertIn("source opening", pouring)
        self.assertIn("source opening", world_direction("A chef pours oil into a pan."))
        self.assertNotIn("intended plants", world_direction("A plant beside a stream.", action="The camera pans."))
        self.assertIn("continuous or repeated movement", world_direction("A child walks continuously"))

    def test_reference_groups_include_every_design(self):
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for i in range(9):
                path = Path(d) / f"{i}.png"
                Image.new("RGB", (40, 80), (i * 20, 40, 80)).save(path)
                paths.append(path)
            labels = [f"Object {i}" for i in range(9)]
            with conditioned_references(paths, labels) as guides:
                self.assertEqual(len(guides), 4)
                self.assertTrue(all(p.is_file() for p in guides))
                self.assertIn("Object 8", reference_description(labels))
            self.assertTrue(all(not p.exists() for p in guides))
            with self.assertRaises(ValueError):
                with conditioned_references([Path(d) / "missing.png"]):
                    pass

    def test_flux_failure_falls_back_with_direct_ltx_references(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "assets").mkdir()
            ref = root / "ref.png"
            Image.new("RGB", (40, 80), "red").save(ref)
            service = StoryboardService(SimpleNamespace(settings=SimpleNamespace(data={})), None)
            service.event = lambda *a, **k: None
            commands = []
            def run(command, callback=None):
                commands.append(command)
                if command[0] == "ffmpeg":
                    Path(command[-1]).write_bytes(b"rendered")
            service.run_cmd = run
            model = {"id": "ltx25_mlx_q8", "generation_enabled": True,
                     "runtime_path": "ltx", "model_path": "weights"}
            with patch("tara.storyboard.ROOT", root), \
                 patch("tara.image_model.image_model_status", return_value={"ready": True}), \
                 patch("tara.image_model.render_local_image", return_value=SimpleNamespace(returncode=1, stderr="failed")), \
                 patch("tara.storyboard.selected_video_model", return_value=model), \
                 patch("tara.storyboard.try_acquire_video_slot", side_effect=contextlib.nullcontext):
                path, key = service.image({"style": "cinematic", "aspect": "16:9", "resolution": "320p"},
                    "images", "scene", "A garden", refs=[ref], reference_labels=["Garden"])
                self.assertEqual(service.assets()[key]["image_backend"], "ltx")
            self.assertTrue(Path(path).is_file())
            self.assertIn("--image", commands[0])
            image_option = commands[0].index("--image")
            self.assertGreater(int(commands[0][image_option + 2]), 0)

    def test_ltx_layout_combines_assets_in_one_guide(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            location, prop = root / "location.png", root / "prop.png"
            Image.new("RGB", (160, 90), "green").save(location)
            from PIL import ImageDraw
            source = Image.new("RGB", (80, 80), "white")
            ImageDraw.Draw(source).rectangle((20, 20, 60, 60), fill="blue")
            source.save(prop)
            with scene_layout_guide([location, prop], ["Location: Garden", "Object: Can"], 160, 90) as guides:
                self.assertEqual(len(guides), 1)
                with Image.open(guides[0]) as result:
                    self.assertEqual(result.size, (160, 90))
                    self.assertGreater(result.getpixel((125, 65))[2], 100)
            with scene_layout_guide([location, prop], ["Location: Garden", "Object: Can"], 160, 90,
                                    {"Can": {"x": .25, "y": .5, "h": .2}}) as guides:
                with Image.open(guides[0]) as result:
                    self.assertGreater(result.getpixel((40, 35))[2], 100)

    def test_layout_preserves_references_when_cutout_fails(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            location, prop = root / "location.png", root / "prop.png"
            Image.new("RGB", (80, 80), "green").save(location)
            source = Image.new("RGB", (80, 80), "white")
            source.putpixel((0, 0), (0, 0, 0))
            source.save(prop)
            with patch("tara.cutout.make_cutout", side_effect=ValueError("No subject")):
                with scene_layout_guide([location, prop], ["Location: Garden", "Object: Can"], 160, 90) as guides:
                    self.assertEqual(len(guides), 2)
                    self.assertTrue(all(path.is_file() for path in guides))

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_animation_review_samples_real_frames_and_handles_unavailable_vision(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            video, image = root / "clip.mp4", root / "scene.png"
            Image.new("RGB", (100, 100), "green").save(image)
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                "testsrc2=size=160x120:rate=24:duration=1", "-c:v", "libx264", str(video)], check=True)
            service = StoryboardService(SimpleNamespace(settings=SimpleNamespace(model="test")), None)
            p = {"style": "cinematic", "fps": 24, "plan": {"shots": [{"action": "A bird flies"}]},
                 "shots": [{"image": str(image), "staging": {"motion": "Wing beats"}}]}
            def review(payload, timeout):
                self.assertEqual(len(payload["messages"][0]["images"]), 6)
                checks = {key: True for key in ("style", "identity", "continuity", "action", "physical_motion")}
                return {"message": {"content": json.dumps({**checks, "passed": True, "reason": "Bird moves its wings"})}}
            service.vision_chat = review
            self.assertEqual(service.review_scene_animation(p, 0, video, root)["status"], "passed")
            service.vision_chat = lambda *a, **k: {"message": {"content": "invalid"}}
            result = service.review_scene_animation(p, 0, video, root)
            self.assertTrue(result["unavailable"])
            self.assertEqual(result["status"], "needs_review")

    def test_audio_model_requires_complete_local_weights(self):
        with tempfile.TemporaryDirectory() as d, patch("tara.audio_scene_review.DATA_DIR", Path(d)):
            path = Path(d) / "models/qwen2-audio-7b-instruct-4bit"
            path.mkdir(parents=True)
            (path / "config.json").write_text('{"model_type":"qwen2_audio"}')
            self.assertIsNone(qwen_audio_model())
            (path / "model.safetensors").write_bytes(b"weights")
            self.assertEqual(qwen_audio_model(), path)

    def test_audio_review_flags_missing_and_unavailable_sounds(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            service = StoryboardService(SimpleNamespace(settings=SimpleNamespace()), None)
            service.cached = lambda key: "/tmp/audio.wav"
            service.event = lambda *args: None
            service.save = lambda *args: None
            def run(command):
                Path(command[command.index("--output") + 1]).write_text(json.dumps([
                    {"index": 0, "present": False, "evidence": "No water"},
                    {"index": 1, "unavailable": True, "evidence": "Unclear"}]))
            service.run_cmd = run
            p = {"shots": [{"audio_key": "a", "animation_review": {"status": "passed"}},
                           {"audio_key": "b", "animation_review": {"status": "passed"}}],
                 "plan": {"shots": [{"sound": "Water"}, {"sound": "Birds"}]}}
            with patch("tara.audio_scene_review.review_runtime", return_value=("python", "script", "model")), \
                 patch("tara.storyboard.try_acquire_video_slot", side_effect=contextlib.nullcontext):
                service.review_scene_audio(p, root)
            self.assertEqual([s["animation_review"]["status"] for s in p["shots"]],
                             ["needs_review", "needs_review"])


class DownloadTests(unittest.TestCase):
    def test_range_download_resumes_partial_transfer(self):
        script = Path(__file__).resolve().parents[1] / "scripts/download_flux_image.py"
        spec = importlib.util.spec_from_file_location("flux_download_resume", script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as d, patch.object(module, "CHUNK", 4):
            parts = Path(d)
            (parts / "00000.tmp").write_bytes(b"ab")
            def curl(command, **kwargs):
                self.assertEqual(command[command.index("--range") + 1], "2-3")
                Path(command[command.index("--output") + 1]).write_bytes(b"cd")
                return SimpleNamespace(returncode=0, stdout="206")
            with patch.object(module.subprocess, "run", side_effect=curl):
                result = module.fetch_part({"path": "test", "size": 4}, 0, parts, None)
            self.assertEqual(result.read_bytes(), b"abcd")

    def test_checksum_and_range_resume(self):
        script = Path(__file__).resolve().parents[1] / "scripts/download_flux_image.py"
        spec = importlib.util.spec_from_file_location("flux_download", script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as d, patch.object(module, "CHUNK", 4):
            root = Path(d)
            old = root / "old"
            old.write_bytes(b"abcdefgh")
            item = {"path": "file", "size": 8, "sha256": hashlib.sha256(b"abcdefgh").hexdigest(), "git_blob": ""}
            parts = root / "parts"
            first = module.fetch_part(item, 0, parts, old)
            self.assertEqual(first.read_bytes(), b"abcd")
            self.assertEqual(module.fetch_part(item, 0, parts, None), first)
            self.assertTrue(module.valid(old, item))
            old.write_bytes(b"abcdxxxx")
            self.assertFalse(module.valid(old, item))


if __name__ == "__main__":
    unittest.main()
