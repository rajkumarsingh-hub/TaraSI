import io
import json
import tempfile
import unittest
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

from tara.config import Settings
from tara.video import (
    VideoProjects, acknowledge_model_terms, available_ollama_models, capability_model_catalog, create_project, generate_video_prompt,
    model_registry, save_capability_models, save_video_settings, video_generation_command, video_section_update_command, video_retake_command,
    _ltx25_pack_sizes_match, CLEAN_FRAME_DIRECTIVE,
)


# Export gate fixture: review ran and burned-in text check clear.
CLEAR_REVIEW = {"status": "passed", "pixel_text_check": {"status": "clear"}, "burned_subtitles_detected": False}


def clear_review(path):
    """CLEAR_REVIEW bound to the output it describes (export gate)."""
    import time
    return {**CLEAR_REVIEW, "single_file_export": str(path),
            "checked_at": time.time()}

class ModelRegistryTests(unittest.TestCase):
    def test_ltx25_pack_rejects_truncated_nonempty_weight(self):
        with tempfile.TemporaryDirectory() as temporary:
            model = Path(temporary)
            (model / "transformer-dev.safetensors").write_bytes(b"x")
            with mock.patch("tara.video.LTX25_PACK_FILE_SIZES", {"transformer-dev.safetensors": 2}):
                self.assertFalse(_ltx25_pack_sizes_match(model))
                (model / "transformer-dev.safetensors").write_bytes(b"xx")
                self.assertTrue(_ltx25_pack_sizes_match(model))

    def registry(self, *, apple=True, runtime=False, weights=False, text_encoder=False, ffmpeg=False, accepted=False, validated=False):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        model, gemma, cli = root / "weights", root / "gemma", root / "ltx-2-mlx"
        required_model = ("config.json", "connector.safetensors", "transformer-distilled.safetensors", "vae_encoder.safetensors", "vae_decoder.safetensors", "spatial_upscaler_x2_v1_1.safetensors")
        required_gemma = ("config.json", "model.safetensors.index.json", "model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors")
        if weights:
            model.mkdir()
            for name in required_model: (model / name).touch()
        if text_encoder:
            gemma.mkdir()
            for name in required_gemma: (gemma / name).touch()
            (gemma / "model.safetensors.index.json").write_text(json.dumps({"weight_map": {
                "token.weight": "model-00001-of-00002.safetensors",
                "layer.weight": "model-00002-of-00002.safetensors",
            }}))
        if runtime:
            cli.touch()

        with (
            mock.patch("tara.video.platform.system", return_value="Darwin" if apple else "Linux"),
            mock.patch("tara.video.platform.machine", return_value="arm64" if apple else "x86_64"),
            mock.patch("tara.video.shutil.which", return_value="/usr/bin/ffmpeg" if ffmpeg else None),
        ):
            return model_registry({
                "ltx_model_path": str(model), "ltx_text_encoder_path": str(gemma), "ltx_runtime_path": str(cli),
                "ltx_terms_acknowledged": accepted, "video_generation_validated": validated,
            })

    def test_non_apple_silicon_is_incompatible(self):
        registry = self.registry(apple=False, runtime=True, weights=True, text_encoder=True, ffmpeg=True, accepted=True)
        self.assertEqual(registry[0]["status"], "incompatible")
        self.assertFalse(registry[0]["generation_enabled"])

    def test_missing_mlx_runtime_is_reported(self):
        self.assertEqual(self.registry()[0]["status"], "missing_runtime")

    def test_missing_weights_is_reported(self):
        self.assertEqual(self.registry(apple=True, runtime=True)[0]["status"], "missing_weights")

    def test_missing_ffmpeg_is_reported(self):
        registry = self.registry(apple=True, runtime=True, weights=True, text_encoder=True, accepted=True)
        self.assertEqual(registry[0]["status"], "missing_ffmpeg")
        self.assertFalse(registry[0]["ffmpeg_available"])

    def test_missing_text_encoder_is_reported(self):
        self.assertEqual(self.registry(apple=True, runtime=True, weights=True)[0]["status"], "missing_text_encoder")

    def test_model_terms_are_required_before_generation(self):
        registry = self.registry(apple=True, runtime=True, weights=True, text_encoder=True, ffmpeg=True)
        self.assertEqual(registry[0]["status"], "license_required")

    def test_mismatched_gemma_index_is_reported_as_incomplete(self):
        temporary = tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        root=Path(temporary.name); model=root/'weights'; gemma=root/'gemma'; cli=root/'cli'
        model.mkdir(); gemma.mkdir(); cli.touch()
        for name in ("config.json", "connector.safetensors", "transformer-distilled.safetensors", "vae_encoder.safetensors", "vae_decoder.safetensors", "spatial_upscaler_x2_v1_1.safetensors"):(model/name).touch()
        for name in ("config.json", "model.safetensors.index.json", "model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"):(gemma/name).touch()
        (gemma/'model.safetensors.index.json').write_text(json.dumps({"weight_map":{"x":"model-00001-of-00005.safetensors"}}))
        with mock.patch("tara.video.platform.system",return_value="Darwin"),mock.patch("tara.video.platform.machine",return_value="arm64"),mock.patch("tara.video.shutil.which",return_value="/usr/bin/ffmpeg"):
            status=model_registry({"ltx_model_path":str(model),"ltx_text_encoder_path":str(gemma),"ltx_runtime_path":str(cli)})[0]
        self.assertEqual(status["status"],"missing_text_encoder")
        self.assertFalse(status["text_encoder_available"])

    def test_invalid_gemma_index_json_is_reported_as_incomplete(self):
        with tempfile.TemporaryDirectory() as temporary:
            gemma=Path(temporary)
            for name in ("config.json","model.safetensors.index.json","model-00001-of-00002.safetensors","model-00002-of-00002.safetensors"):(gemma/name).touch()
            (gemma/"model.safetensors.index.json").write_text("{")
            from tara.video import _gemma_checkpoint_available
            self.assertFalse(_gemma_checkpoint_available(gemma))

    def test_empty_gemma_weight_map_is_incomplete(self):
        with tempfile.TemporaryDirectory() as temporary:
            gemma=Path(temporary)
            for name in ("config.json","model.safetensors.index.json","model-00001-of-00002.safetensors","model-00002-of-00002.safetensors"):(gemma/name).touch()
            (gemma/"model.safetensors.index.json").write_text(json.dumps({"weight_map":{}}))
            from tara.video import _gemma_checkpoint_available
            self.assertFalse(_gemma_checkpoint_available(gemma))


class CapabilityModelTests(unittest.TestCase):
    def registry(self, **kwargs):
        return ModelRegistryTests.registry(self, **kwargs)

    def settings(self, data=None):
        temporary=tempfile.TemporaryDirectory(); self.addCleanup(temporary.cleanup)
        root=Path(temporary.name)
        settings=Settings(root/'config.json',{"model":"qwen3:8b","folders":[],"output_directories":{},**(data or {})})
        return settings

    def test_capability_catalog_lists_compatible_models_and_missing_hints(self):
        settings=self.settings()
        catalog=capability_model_catalog(settings,["qwen3:8b","llama3.2:3b"])
        text=next(item for item in catalog["capabilities"] if item["id"]=="text_generation")
        video=next(item for item in catalog["capabilities"] if item["id"]=="video_generation")
        ambient=next(item for item in catalog["capabilities"] if item["id"]=="ambient_audio")
        self.assertEqual({item["id"] for item in text["compatible_models"]},{"ollama:qwen3:8b","ollama:llama3.2:3b"})
        self.assertEqual(video["status"],"missing")
        self.assertIn("LTX",video["hint"])
        self.assertEqual(ambient["status"],"missing")
        self.assertIn("ambient-audio",ambient["hint"])

    def test_vision_model_is_selected_for_frame_review_and_missing_vision_has_hint(self):
        settings=self.settings()
        catalog=capability_model_catalog(settings,[{"name":"qwen3.5:4b","capabilities":["completion","vision"]},{"name":"llama3.2:3b","capabilities":["completion"]}])
        review=next(item for item in catalog["capabilities"] if item["id"]=="video_quality_review")
        self.assertEqual(review["selected"],"ollama:qwen3.5:4b")
        self.assertEqual([item["id"] for item in review["compatible_models"]],["ollama:qwen3.5:4b"])
        missing=capability_model_catalog(settings,[{"name":"llama3.2:3b","capabilities":["completion"]}])
        review=next(item for item in missing["capabilities"] if item["id"]=="video_quality_review")
        self.assertEqual(review["status"],"missing")
        self.assertIn("vision capability",review["hint"])

    def test_review_approval_percentage_is_exposed_validated_and_restored(self):
        settings=self.settings({"video_review_approval_percent":88})
        catalog=capability_model_catalog(settings,[])
        self.assertEqual(catalog["review_approval_percent"],88)
        self.assertEqual(catalog["review_max_iterations"],3)
        save_capability_models(settings,{"review_approval_percent":97},[])
        self.assertEqual(capability_model_catalog(settings,[])["review_approval_percent"],97)
        with self.assertRaisesRegex(ValueError,"whole number from 0 to 100"):
            save_capability_models(settings,{"review_approval_percent":101},[])
        with self.assertRaisesRegex(ValueError,"whole number from 0 to 100"):
            save_capability_models(settings,{"review_approval_percent":95.5},[])
        save_capability_models(settings,{"review_max_iterations":2},[])
        self.assertEqual(capability_model_catalog(settings,[])["review_max_iterations"],2)
        with self.assertRaisesRegex(ValueError,"whole number from 1 to 3"):
            save_capability_models(settings,{"review_max_iterations":0},[])
        with self.assertRaisesRegex(ValueError,"whole number from 1 to 3"):
            save_capability_models(settings,{"review_max_iterations":True},[])
        save_capability_models(settings,{"restore_defaults":True},[])
        self.assertEqual(settings.data["video_review_approval_percent"],95)
        self.assertEqual(settings.data["video_review_max_iterations"],3)

    def test_retake_command_targets_a_bounded_temporal_window(self):
        settings=self.settings()
        fake_registry=[{"id":"ltx23_mlx_q4","generation_enabled":True,"model_path":"/local/model"}]
        with mock.patch("tara.video.model_registry",return_value=fake_registry):
            command=video_retake_command({"ltx_runtime_path":"/local/ltx"},Path("source.mp4"),3,8,"repair prompt",Path("retake.mp4"))
        self.assertEqual(command[1],"retake")
        self.assertEqual(command[command.index("--start")+1],"3")
        self.assertEqual(command[command.index("--end")+1],"8")
        self.assertIn("--no-regen-audio",command)

    def test_ollama_discovery_reads_installed_models_and_handles_connection_failure(self):
        settings=self.settings()
        response=mock.MagicMock();response.__enter__.return_value.read.return_value=json.dumps({"models":[{"name":"zeta"},{"model":"alpha"},{"name":"zeta"}]}).encode()
        with mock.patch("tara.model_providers.urllib.request.urlopen",return_value=response):
            self.assertEqual(available_ollama_models(settings),["alpha","zeta"])
        with mock.patch("tara.model_providers.urllib.request.urlopen",side_effect=urllib.error.URLError("offline")):
            self.assertEqual(available_ollama_models(settings),[])

    def test_save_capability_assignments_and_restore_only_installed_defaults(self):
        settings=self.settings()
        saved=save_capability_models(settings,{"assignments":{"text_generation":"ollama:llama3.2:3b"}},["qwen3:8b","llama3.2:3b"])
        self.assertEqual(saved["text_generation"],"ollama:llama3.2:3b")
        self.assertEqual(settings.model,"llama3.2:3b")
        restored=save_capability_models(settings,{"restore_defaults":True},["qwen3:8b"])
        self.assertEqual(restored["text_generation"],"ollama:qwen3:8b")
        self.assertEqual(settings.model,"qwen3:8b")

    def test_save_rejects_uninstalled_or_incompatible_model(self):
        settings=self.settings()
        with self.assertRaisesRegex(ValueError,"compatible model"):
            save_capability_models(settings,{"assignments":{"video_generation":"wan21_mlx"}},[])
        with self.assertRaisesRegex(ValueError,"Provide model assignments"):
            save_capability_models(settings,None,[])
        with self.assertRaisesRegex(ValueError,"Provide a model for each"):
            save_capability_models(settings,{"assignments":None},[])
        with self.assertRaisesRegex(ValueError,"capability names"):
            save_capability_models(settings,{"assignments":{"bogus":"x"}},[])
        with self.assertRaisesRegex(ValueError,"not recognized"):
            save_capability_models(settings,{"assignments":{"unknown":None}},[])

    def test_registered_llama_model_is_discoverable_and_can_be_selected(self):
        settings = self.settings({"llama_cpp_models": [{
            "id": "gemma-vision-q4", "name": "Gemma Vision Q4", "context_length": 8192,
            "capabilities": ["text_generation", "vision"],
        }]})
        catalog = capability_model_catalog(settings, [])
        text = next(item for item in catalog["capabilities"] if item["id"] == "text_generation")
        review = next(item for item in catalog["capabilities"] if item["id"] == "video_quality_review")
        self.assertIn("llama.cpp:gemma-vision-q4", [item["id"] for item in text["compatible_models"]])
        self.assertIn("llama.cpp:gemma-vision-q4", [item["id"] for item in review["compatible_models"]])

        saved = save_capability_models(settings, {"assignments": {
            "text_generation": "llama.cpp:gemma-vision-q4",
            "video_quality_review": "llama.cpp:gemma-vision-q4",
        }}, [])
        self.assertEqual(saved["text_generation"], "llama.cpp:gemma-vision-q4")
        self.assertEqual(settings.model, "llama.cpp:gemma-vision-q4")

    def test_restore_with_no_ollama_model_does_not_set_an_empty_text_model(self):
        settings=self.settings()
        assignments=save_capability_models(settings,{"restore_defaults":True},[])
        self.assertNotIn("text_generation",assignments)
        self.assertEqual(settings.model,"qwen3:8b")

    def test_complete_prerequisites_allow_only_validation_render(self):
        registry = self.registry(apple=True, runtime=True, weights=True, text_encoder=True, ffmpeg=True, accepted=True)
        self.assertEqual(registry[0]["status"], "ready_for_test")
        self.assertTrue(registry[0]["generation_enabled"])

    def test_successful_sample_marks_model_available(self):
        registry = self.registry(apple=True, runtime=True, weights=True, text_encoder=True, ffmpeg=True, accepted=True, validated=True)
        self.assertEqual(registry[0]["status"], "available")

    def test_macos_voice_is_not_misrepresented_as_narration_export(self):
        speech = self.registry()[2]
        self.assertIn("speech_synthesis", speech["tasks"])
        self.assertFalse(speech["generation_enabled"])
        self.assertIn("not yet connected", speech["message"])

    def test_terms_acknowledgement_requires_both_explicit_acceptances(self):
        settings = Settings(Path(tempfile.mkdtemp()) / "config.json", {})
        with self.assertRaisesRegex(ValueError, "accept both"):
            acknowledge_model_terms(settings, {"ltx": True})
        result = acknowledge_model_terms(settings, {"ltx": True, "gemma": True})
        self.assertTrue(result["acknowledged"])
        self.assertGreater(settings.data["ltx_terms_acknowledged"], 0)

    def test_generation_command_is_local_low_ram_and_constrained(self):
        with self.assertRaisesRegex(ValueError, "weights are missing|MLX runtime"):
            video_generation_command({"ltx_model_path":"/missing/ltx","ltx_runtime_path":"/missing/cli"}, {"status": "draft", "prompt": "x", "target_duration": 1, "aspect_ratio": "16:9", "frame_rate": 24}, Path("out.mp4"))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            model, gemma = root / "model", root / "gemma"
            model.mkdir(); gemma.mkdir()
            for name in ("config.json", "connector.safetensors", "transformer-distilled-1.1.safetensors", "vae_encoder.safetensors", "vae_decoder.safetensors", "spatial_upscaler_x2_v1_1.safetensors"):
                (model / name).touch()
            for name in ("config.json", "model.safetensors.index.json", "model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"):
                (gemma / name).touch()
            (gemma / "model.safetensors.index.json").write_text(json.dumps({"weight_map":{"a":"model-00001-of-00002.safetensors","b":"model-00002-of-00002.safetensors"}}))
            cli = root / "ltx-2-mlx"; cli.touch()
            settings = {"ltx_model_path": str(model), "ltx_text_encoder_path": str(gemma), "ltx_runtime_path": str(cli), "ltx_terms_acknowledged": True}
            project = {"status": "draft", "prompt": "A fox in snow", "target_duration": 4, "aspect_ratio": "16:9", "frame_rate": 24}
            with mock.patch("tara.video.platform.system", return_value="Darwin"), mock.patch("tara.video.platform.machine", return_value="arm64"), mock.patch("tara.video.shutil.which", return_value="/usr/bin/ffmpeg"):
                command = video_generation_command(settings, project, root / "out.mp4")
            self.assertIn("--low-ram", command)
            self.assertIn("--distilled", command)
            self.assertIn("--no-audio", command)
            self.assertEqual(command[command.index("--frames") + 1], "97")
            self.assertEqual((command[command.index("--width") + 1], command[command.index("--height") + 1]), ("576", "320"))
            command_15s = video_generation_command(settings, {**project, "target_duration": 15}, root / "out-15s.mp4")
            self.assertEqual(command_15s[command_15s.index("--frames") + 1], "361")
            command_30s = video_generation_command(settings, {**project, "target_duration": 30}, root / "out-30s.mp4")
            self.assertEqual(command_30s[command_30s.index("--frames") + 1], "721")
            with self.assertRaisesRegex(ValueError, "saved draft"):
                video_generation_command(settings, {**project, "status": "generated"}, root / "out.mp4")
            with self.assertRaisesRegex(ValueError, "up to 30 seconds"):
                video_generation_command(settings, {**project, "target_duration": 30.1}, root / "out.mp4")

    def test_ltx25_always_requests_audio_for_the_single_file_track_contract(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            model = root / "model"
            cli = root / "ltx-2-mlx"
            model.mkdir()
            cli.touch()
            settings = {"ltx25_model_path": str(model), "ltx_runtime_path": str(cli)}
            project = {"status": "draft", "prompt": "A bird at dawn", "target_duration": 4,
                       "aspect_ratio": "16:9", "frame_rate": 24, "manifest": {}}
            ltx25 = {"id": "ltx25_mlx_q8", "generation_enabled": True, "model_path": str(model)}
            with mock.patch("tara.video.selected_video_model", return_value=ltx25):
                silent = video_generation_command(settings, project, root / "silent.mp4")
                narrated = video_generation_command(
                    settings, {**project, "manifest": {"narration_requested": True}}, root / "narrated.mp4"
                )
                dialogue = video_generation_command(
                    settings,
                    {**project, "manifest": {"story_plan": {"dialogues": [{"text": "Fly home"}]}}},
                    root / "dialogue.mp4",
                )
                french = video_generation_command(
                    settings,
                    {**project, "manifest": {"video_languages": [{"code": "fr", "name": "French"}]}},
                    root / "french.mp4",
                )
            self.assertIn("--no-audio", silent)
            self.assertIn(CLEAN_FRAME_DIRECTIVE, silent[silent.index("--prompt") + 1])
            self.assertNotIn("--no-audio", narrated)
            self.assertNotIn("--no-audio", dialogue)
            self.assertIn("--no-audio", french)
            for command in (narrated, dialogue, french):
                self.assertIn(CLEAN_FRAME_DIRECTIVE, command[command.index("--prompt") + 1])

    def test_section_update_command_uses_reference_frame_and_rejects_long_sections(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary); model=root/'model'; gemma=root/'gemma'; model.mkdir();gemma.mkdir()
            for name in ("config.json","connector.safetensors","transformer-distilled-1.1.safetensors","vae_encoder.safetensors","vae_decoder.safetensors","spatial_upscaler_x2_v1_1.safetensors"):(model/name).touch()
            for name in ("config.json","model.safetensors.index.json","model-00001-of-00002.safetensors","model-00002-of-00002.safetensors"):(gemma/name).touch()
            (gemma/'model.safetensors.index.json').write_text(json.dumps({"weight_map":{"a":"model-00001-of-00002.safetensors","b":"model-00002-of-00002.safetensors"}}))
            cli=root/'ltx';cli.touch()
            settings={"ltx_model_path":str(model),"ltx_text_encoder_path":str(gemma),"ltx_runtime_path":str(cli),"ltx_terms_acknowledged":True}
            with mock.patch("tara.video.platform.system",return_value="Darwin"),mock.patch("tara.video.platform.machine",return_value="arm64"),mock.patch("tara.video.shutil.which",return_value="/usr/bin/ffmpeg"):
                command=video_section_update_command(settings,{"frame_rate":24,"aspect_ratio":"16:9"},root/'source.mp4',1,3,"A fox",root/'frame.png',root/'out.mp4')
            self.assertIn("--image",command)
            self.assertEqual(command[command.index("--image")+1],str(root/'frame.png'))
            self.assertIn("A fox", command[command.index("--prompt")+1])
            self.assertIn(CLEAN_FRAME_DIRECTIVE,command[command.index("--prompt")+1])
            self.assertEqual((command[command.index("--width")+1],command[command.index("--height")+1]),("576","320"))
            source_sized=video_section_update_command(settings,{"frame_rate":24,"aspect_ratio":"16:9","width":512,"height":256},root/'source.mp4',1,3,"A fox",root/'frame.png',root/'out.mp4')
            self.assertEqual((source_sized[source_sized.index("--width")+1],source_sized[source_sized.index("--height")+1]),("512","256"))
            with self.assertRaisesRegex(ValueError,"between 0 and 5 seconds"):
                video_section_update_command(settings,{"frame_rate":24,"aspect_ratio":"16:9"},root/'source.mp4',1,7,"A fox",root/'frame.png',root/'out.mp4')
            with self.assertRaisesRegex(ValueError,"dimensions"):
                video_section_update_command(settings,{"frame_rate":24,"aspect_ratio":"16:9","width":512,"height":288},root/'source.mp4',1,3,"A fox",root/'frame.png',root/'out.mp4')

    def test_section_update_command_requires_complete_local_models(self):
        with self.assertRaisesRegex(ValueError,"weights are missing|MLX runtime"):
            video_section_update_command({"ltx_model_path":"/missing/model","ltx_runtime_path":"/missing/runtime"},{"frame_rate":24,"aspect_ratio":"16:9"},Path("in.mp4"),1,2,"Shot",Path("frame.png"),Path("out.mp4"))


class VideoProjectsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "nested" / "projects.sqlite"
        self.projects = VideoProjects(self.path)
        self.addCleanup(self.projects.close)

    def valid_data(self, **overrides):
        return {
            "mode": "script", "title": "Morning", "prompt": "A calm sunrise.",
            "target_duration": 30, "aspect_ratio": "16:9", "frame_rate": 24,
            "narration": True, "ambience": False, **overrides,
        }

    def test_create_stores_project_and_manifest(self):
        self.assertTrue(self.path.parent.is_dir())
        project = self.projects.create(self.valid_data(subtitles=True), "/exports/videos")
        self.assertEqual(project["title"], "Morning")
        self.assertEqual(project["output_path"], "/exports/videos")
        self.assertEqual(project["status"], "draft")
        self.assertEqual(project["manifest"]["prompt_or_script"], "A calm sunrise.")
        self.assertTrue(project["manifest"]["narration_requested"])
        self.assertFalse(project["manifest"]["ambience_requested"])
        self.assertEqual(project["manifest"]["video_languages"], [])
        self.assertTrue(project["manifest"]["subtitles_requested"])
        for collection in ("scenes", "shots", "assets", "jobs", "exports", "models"):
            self.assertEqual(project["manifest"][collection], [])

    def test_stick_depth_and_captions_persist_in_manifest(self):
        project = self.projects.create(self.valid_data(
            visual_style="stick_figure", stick_cast_mode="single",
            stick_palette="colour", stick_render_mode="depth",
            stick_captions=True), "/exports")
        manifest = project["manifest"]
        self.assertEqual(manifest["stick_render_mode"], "depth")
        self.assertTrue(manifest["stick_captions"])
        updated = self.projects.update(
            project["id"], self.valid_data(
                visual_style="stick_figure", stick_render_mode="doodle",
                stick_captions=False), "/exports")
        self.assertEqual(updated["manifest"]["stick_render_mode"], "doodle")
        self.assertFalse(updated["manifest"]["stick_captions"])

    def test_record_video_segment_update_creates_new_version_and_keeps_original(self):
        project=self.projects.create(self.valid_data(),"/exports")
        self.projects.record_video_export(project["id"], "/exports/original.mp4", clear_review("/exports/original.mp4"))
        updated=self.projects.record_video_segment_update(project["id"],0,"/exports/updated.mp4",1.0,3.0,"New shot", quality_review=clear_review("/exports/updated.mp4"))
        exports=updated["manifest"]["exports"]
        self.assertEqual(exports[0]["path"],"/exports/original.mp4")
        self.assertEqual(exports[1]["version_of"],0)
        self.assertEqual(exports[1]["updated_section"],{"start":1.0,"end":3.0,"prompt":"New shot"})

    def test_record_video_segment_update_rejects_missing_project_and_non_tara_export(self):
        with self.assertRaisesRegex(ValueError,"Saved projects"):
            self.projects.record_video_segment_update("missing",0,"/out.mp4",0,1,"Edit")
        project=self.projects.create(self.valid_data(),"/exports")
        self.projects.record_video_export(project["id"], "/exports/source.mp4", clear_review("/exports/source.mp4"))
        self.projects.db.execute("UPDATE video_projects SET manifest=? WHERE id=?",(json.dumps({**project["manifest"],"exports":[{"path":"/external.mp4","created_by":"external"}]}),project["id"]))
        self.projects.db.commit()
        with self.assertRaisesRegex(ValueError,"recorded by Tara"):
            self.projects.record_video_segment_update(project["id"],0,"/out.mp4",0,1,"Edit")

    def test_record_video_segment_update_accepts_legacy_renderer_export(self):
        project=self.projects.create(self.valid_data(),"/exports")
        self.projects.db.execute("UPDATE video_projects SET status='generated', manifest=? WHERE id=?",(json.dumps({**project["manifest"],"exports":[{"path":"/exports/legacy.mp4"}]}),project["id"]))
        self.projects.db.commit()
        updated=self.projects.record_video_segment_update(project["id"],0,"/exports/legacy-v2.mp4",0,1,"Edit", quality_review=clear_review("/exports/legacy-v2.mp4"))
        self.assertEqual(updated["manifest"]["exports"][1]["version_of"],0)

    def test_mode_validation(self):
        with self.assertRaisesRegex(ValueError, "Choose Script"):
            self.projects.create(self.valid_data(mode="other"), "")

    def test_prompt_validation(self):
        with self.assertRaisesRegex(ValueError, "Enter a script"):
            self.projects.create(self.valid_data(prompt="  "), "")
        with self.assertRaisesRegex(ValueError, "20,000"):
            self.projects.create(self.valid_data(prompt="x" * 20_001), "")

    def test_aspect_ratio_validation(self):
        with self.assertRaisesRegex(ValueError, "16:9 or 9:16"):
            self.projects.create(self.valid_data(aspect_ratio="1:1"), "")

    def test_duration_validation(self):
        for value, message in (("nope", "seconds"), (0, "between"), (601, "between")):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, message):
                self.projects.create(self.valid_data(target_duration=value), "")

    def test_frame_rate_validation(self):
        for value, message in (("fast", "frame rate"), (23, "supported frame rate")):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, message):
                self.projects.create(self.valid_data(frame_rate=value), "")

    def test_title_default_and_limit(self):
        defaulted = self.projects.create(self.valid_data(title=" "), "")
        self.assertEqual(defaulted["title"], "Untitled video project")
        long_title = self.projects.create(self.valid_data(title="T" * 130), "")
        self.assertEqual(len(long_title["title"]), 120)

    def test_get_missing_list_and_restart_persistence(self):
        self.assertIsNone(self.projects.get("missing"))
        created = self.projects.create(self.valid_data(), "")
        self.assertEqual([row["id"] for row in self.projects.list()], [created["id"]])
        self.projects.close()
        reopened = VideoProjects(self.path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.get(created["id"])["prompt"], "A calm sunrise.")

    def test_update_replaces_editable_fields_and_manifest(self):
        created = self.projects.create(self.valid_data(), "/old")
        updated = self.projects.update(created["id"], self.valid_data(
            mode="prompt", title="Updated", prompt="Soft rain", target_duration=12,
            aspect_ratio="9:16", frame_rate=30, narration=False, ambience=True,
        ), "/new")
        self.assertEqual(updated["id"], created["id"])
        self.assertEqual((updated["title"], updated["prompt"], updated["output_path"]), ("Updated", "Soft rain", "/new"))
        self.assertEqual(updated["manifest"]["mode"], "prompt")
        self.assertFalse(updated["manifest"]["narration_requested"])
        self.assertTrue(updated["manifest"]["ambience_requested"])
        self.assertEqual(len(self.projects.list()), 1)

    def test_update_rejects_missing_project(self):
        with self.assertRaisesRegex(ValueError, "not found"):
            self.projects.update("missing", self.valid_data(), "")

    def test_update_rejects_project_that_is_not_a_draft(self):
        project = self.projects.create(self.valid_data(), "")
        with self.projects.lock:
            self.projects.db.execute("UPDATE video_projects SET status='complete' WHERE id=?", (project["id"],))
            self.projects.db.commit()
        with self.assertRaisesRegex(ValueError, "Only saved drafts"):
            self.projects.update(project["id"], self.valid_data(), "")

    def test_delete_removes_draft_from_saved_list(self):
        project = self.projects.create(self.valid_data(), "")
        self.projects.delete(project["id"])
        self.assertIsNone(self.projects.get(project["id"]))
        self.assertEqual(self.projects.list(), [])

    def test_delete_rejects_missing_or_non_draft_projects(self):
        with self.assertRaisesRegex(ValueError, "not found"):
            self.projects.delete("missing")
        project = self.projects.create(self.valid_data(), "")
        with self.projects.lock:
            self.projects.db.execute("UPDATE video_projects SET status='complete' WHERE id=?", (project["id"],))
            self.projects.db.commit()
        with self.assertRaisesRegex(ValueError, "active video job"):
            self.projects.delete(project["id"])

    def test_video_export_and_generation_state_reject_unknown_or_ineligible_projects(self):
        with self.assertRaisesRegex(ValueError, "not found"):
            self.projects.record_video_export("missing", "/exports/no.mp4")
        project = self.projects.create(self.valid_data(), "")
        self.projects.mark_video_generating(project["id"])
        with self.assertRaisesRegex(ValueError, "saved project"):
            self.projects.mark_video_generating(project["id"])
        self.projects.mark_video_generation_failed(project["id"])
        self.assertEqual(self.projects.get(project["id"])["status"], "draft")

    def test_connection_supports_serialized_access_from_http_worker_threads(self):
        def create(number):
            return self.projects.create(self.valid_data(title=f"Project {number}"), "")

        with ThreadPoolExecutor(max_workers=6) as pool:
            created = list(pool.map(create, range(12)))
        self.assertEqual(len({item["id"] for item in created}), 12)
        self.assertEqual(len(self.projects.list()), 12)

    def test_database_permission_error_does_not_prevent_open(self):
        self.projects.close()
        path = Path(self.temporary.name) / "readonly.sqlite"
        original_chmod = Path.chmod

        def fail_target(self_path, mode):
            if self_path == path:
                raise OSError("permission denied")
            return original_chmod(self_path, mode)

        with mock.patch.object(Path, "chmod", fail_target):
            db = VideoProjects(path)
        db.close()


class VideoSettingsHelperTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.data = self.root / "tara-data"
        self.granted = self.root / "granted"
        self.granted.mkdir()
        self.settings = Settings(self.root / "config.json", {
            "folders": [
                {"path": str(self.granted), "access": "read-write"},
                {"path": str(self.root / "readonly"), "access": "read-only"},
            ],
            "output_directories": {"videos": str(self.granted / "exports")},
        })

    def test_create_project_uses_configured_output(self):
        path = self.root / "projects.sqlite"
        projects = VideoProjects(path)
        self.addCleanup(projects.close)
        project = create_project(projects, self.settings, {"prompt": "Sunrise"})
        self.assertEqual(project["output_path"], str(self.granted / "exports"))

    def test_default_video_language_is_applied_and_persisted_for_generation(self):
        self.settings.data["video_supported_languages"] = ["en", "hi"]
        self.settings.data["video_default_language"] = "hi"
        projects = VideoProjects(self.root / "projects.sqlite")
        self.addCleanup(projects.close)
        project = create_project(projects, self.settings, {"prompt": "A sunrise"})
        self.assertEqual(project["manifest"]["video_languages"], [{"code": "hi", "name": "Hindi"}])

    def test_selected_video_languages_are_stored_in_project_manifest(self):
        self.settings.data["video_supported_languages"] = ["en", "hi"]
        projects = VideoProjects(self.root / "projects.sqlite")
        self.addCleanup(projects.close)
        project = create_project(projects, self.settings, {"prompt": "A sunrise", "video_languages": [{"code": "en", "name": "English"}]})
        self.assertEqual(project["manifest"]["video_languages"], [{"code": "en", "name": "English"}])

    def test_video_language_toggle_can_set_and_clear_default(self):
        from tara.service import ChatService
        from tara.languages import LANGUAGES
        service = ChatService.__new__(ChatService)
        service.settings = self.settings
        with mock.patch("tara.service.installed_macos_voices", side_effect=AssertionError("video languages must not depend on installed TTS voices")):
            available = service.video_language_settings()["available_languages"]
            self.assertEqual(available, list(LANGUAGES))
            result = service.set_video_supported_language({"language": "hi", "enabled": True})
            self.assertEqual(result["default_language"], "hi")
            result = service.set_video_supported_language({"language": "en", "enabled": True, "default": True})
            self.assertEqual(result["default_language"], "en")
            self.assertIn("hi", result["supported_languages"])
            self.assertIn("en", result["supported_languages"])
            result = service.set_video_supported_language({"language": "en", "enabled": False})
            self.assertEqual(result["default_language"], "hi")
            self.assertNotIn("en", result["supported_languages"])

    def test_create_project_rejects_non_mapping(self):
        projects = VideoProjects(self.root / "projects.sqlite")
        self.addCleanup(projects.close)
        with self.assertRaisesRegex(ValueError, "project details"):
            create_project(projects, self.settings, [])

    def test_save_settings_default_path_and_empty_model(self):
        result = save_video_settings(self.settings, {}, self.data)
        self.assertEqual(result, {
            "video_working_directory": str((self.data / "video-work").resolve()), "ltx_model_path": "",
        })

    def test_save_settings_accepts_granted_path_and_existing_weights(self):
        weights = self.root / "weights"
        weights.mkdir()
        result = save_video_settings(self.settings, {
            "working_directory": str(self.granted / "work"), "ltx_model_path": str(weights),
        }, self.data)
        self.assertEqual(result["video_working_directory"], str((self.granted / "work").resolve()))
        self.assertEqual(result["ltx_model_path"], str(weights.resolve()))

    def test_read_only_folder_is_not_accepted_as_working_root(self):
        with self.assertRaisesRegex(ValueError, "read-write access"):
            save_video_settings(self.settings, {"working_directory": str(self.root / "readonly" / "work")}, self.data)

    def test_outside_folder_and_missing_model_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "read-write access"):
            save_video_settings(self.settings, {"working_directory": str(self.root / "other")}, self.data)
        with self.assertRaisesRegex(ValueError, "existing local LTX"):
            save_video_settings(self.settings, {"ltx_model_path": str(self.root / "missing")}, self.data)

    def test_save_settings_rejects_non_mapping(self):
        with self.assertRaisesRegex(ValueError, "local video settings"):
            save_video_settings(self.settings, "bad", self.data)


class VideoPromptGenerationTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(Path(tempfile.mkdtemp()) / "config.json", {"model": "local-test:latest", "ollama_host": "http://127.0.0.1:11434"})

    def test_generate_video_prompt_uses_configured_local_model_and_all_video_options(self):
        plan = {"rule_conflicts": [], "characters": [], "shots": [{"scene_id":"sunrise","scene_title":"Sunrise","start_seconds":0,"end_seconds":18,"characters":[],"action":"The sun rises over the sea.","staging":"The horizon remains in view.","camera":"A slow wide shot.","lighting":"Warm dawn light.","dialogue":[]}],"generation_prompt":"Cinematic shots of a sunrise."}
        plan["environments"] = [{"scene_id": "sunrise", "description": "Open sea and a clear dawn horizon."}]
        response = io.BytesIO(json.dumps({"message": {"content": json.dumps(plan)}}).encode())
        data = {"prompt": "Sunrise over the sea", "target_duration": 18, "aspect_ratio": "9:16", "frame_rate": 30, "narration": True, "ambience": False}
        with mock.patch("tara.model_providers.urllib.request.urlopen", side_effect=lambda *a, **k: io.BytesIO(response.getvalue())) as open_url:
            result = generate_video_prompt(self.settings, data)
        self.assertIn("Cinematic shots of a sunrise.", result)
        self.assertIn("TIMELINE", result)
        request = open_url.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(request.full_url, "http://127.0.0.1:11434/api/chat")
        self.assertEqual(payload["model"], "local-test:latest")
        user_message = "\n".join(message["content"] for message in payload["messages"])
        self.assertIn("Sunrise over the sea", user_message)
        for value in ("18", "9:16", "30", "narration_requested", "ambience_requested"):
            self.assertIn(value, user_message)
        self.assertFalse(payload["stream"])

    def test_generate_video_prompt_validates_brief_and_rejects_empty_response(self):
        with self.assertRaisesRegex(ValueError, "topic or short brief"):
            generate_video_prompt(self.settings, [])
        with self.assertRaisesRegex(ValueError, "Enter a topic"):
            generate_video_prompt(self.settings, {"prompt": " "})
        response = io.BytesIO(json.dumps({"message": {"content": " "}}).encode())
        with mock.patch("tara.model_providers.urllib.request.urlopen", side_effect=lambda *a, **k: io.BytesIO(response.getvalue())):
            with self.assertRaisesRegex(RuntimeError, "story plan"):
                generate_video_prompt(self.settings, {"prompt": "Waves at night"})

    def test_generate_video_prompt_reports_local_model_connection_and_response_errors(self):
        with mock.patch("tara.model_providers.urllib.request.urlopen", side_effect=urllib.error.URLError("offline")):
            with self.assertRaisesRegex(RuntimeError, "could not reach local Ollama"):
                generate_video_prompt(self.settings, {"prompt": "Waves"})
        with mock.patch("tara.model_providers.urllib.request.urlopen", side_effect=lambda *a, **k: io.BytesIO(b"not json")):
            with self.assertRaisesRegex(RuntimeError, "response.*read"):
                generate_video_prompt(self.settings, {"prompt": "Waves"})


if __name__ == "__main__":
    unittest.main()
