import tempfile
import unittest
import io
import hashlib
import json
import shutil
import subprocess
from pathlib import Path
from unittest import mock

import tara.video
from tara.config import Settings
from tara.service import ChatService, _require_subtitle_free_review
from tara.video import system_specifications


class VideoServiceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.data_dir = self.root / "tara-data"
        self.granted = self.root / "granted"
        self.granted.mkdir()
        self.config = self.root / "config.json"
        self.settings = Settings(self.config, {
            "folders": [{"path": str(self.granted), "access": "read-write"}],
            "output_directories": {"videos": str(self.granted / "exports")},
        })
        self.data_patch = mock.patch("tara.service.DATA_DIR", self.data_dir)
        self.data_patch.start()
        self.addCleanup(self.data_patch.stop)
        self.service = ChatService(self.settings)
        self.addCleanup(self.service.video_projects.close)

    def test_windows_system_specifications_read_physical_memory(self):
        def report_memory(pointer):
            pointer._obj.ullTotalPhys = 8 * 1024 ** 3
            return 1

        fake_kernel32 = type("Kernel32", (), {"GlobalMemoryStatusEx": staticmethod(report_memory)})()
        with mock.patch("tara.video.platform.system", return_value="Windows"), \
             mock.patch("tara.video.os.sysconf", side_effect=AttributeError), \
             mock.patch.object(tara.video.ctypes, "windll", type("Windll", (), {"kernel32": fake_kernel32})(), create=True), \
             mock.patch("tara.video.shutil.disk_usage", return_value=type("Disk", (), {"free": 10 * 1024 ** 3})()), \
             mock.patch("tara.video.TARA_HOME", Path(self.temporary.name) / "missing-home"):
            specs = system_specifications()

        self.assertEqual(specs["memory_gb"], 8.0)
        self.assertEqual(specs["free_disk_gb"], 10.0)

    def test_video_export_requires_reviewer_to_confirm_every_frame_is_subtitle_free(self):
        passing={"status":"passed","transitions":[{"frame":0,"burned_subtitles":False,"text_overlay_evidence":"none visible"}]}
        _require_subtitle_free_review(passing)
        with self.assertRaisesRegex(RuntimeError,"reviewer could not verify"):
            _require_subtitle_free_review({"status":"unavailable","transitions":[]})
        with self.assertRaisesRegex(RuntimeError,"did not explicitly check"):
            _require_subtitle_free_review({"status":"passed","transitions":[{"frame":0}]})
        with self.assertRaisesRegex(RuntimeError,"burned-in subtitles remain"):
            _require_subtitle_free_review({"status":"attention","transitions":[{"frame":0,"burned_subtitles":True,"text_overlay_evidence":"caption across lower frame"}]})

    def test_context_window_tracks_active_model_limit_and_restores_user_preference(self):
        self.settings.data["context_window"] = 262144
        self.settings.data["context_window_preference"] = 262144
        with mock.patch("tara.service.ollama_model_context_limit",side_effect=[65536,262144]):
            self.assertEqual(self.service._adapt_context_window_to_active_model(),65536)
            self.assertEqual(self.settings.context_window,65536)
            self.assertEqual(self.settings.data["context_window_preference"],262144)

    def test_llama_cpp_registration_verifies_paths_and_hashes_before_selecting_model(self):
        model_root = self.data_dir / "models" / "llama_cpp"
        model_dir = model_root / "demo-q4_k_m"
        model_dir.mkdir(parents=True)
        model_path = model_dir / "model.gguf"
        model_path.write_bytes(b"small test GGUF payload")
        digest = hashlib.sha256(model_path.read_bytes()).hexdigest()
        payload = {
            "id": "demo-q4_k_m", "name": "owner/demo · Q4_K_M",
            "model_dir": str(model_dir), "path": str(model_path), "sha256": digest,
            "files": [{"path": str(model_path), "sha256": digest}],
        }
        original_model = self.settings.model
        with mock.patch.dict("os.environ", {"TARA_DATA_DIR": str(self.data_dir)}):
            registered = self.service.register_llama_gguf_model(payload)
            self.assertTrue(registered["registered"])
            self.assertEqual(self.settings.model, "llama.cpp:demo-q4_k_m")
            self.assertEqual(self.settings.data["model_default"], original_model)
            self.assertEqual(self.service.model_provider.provider_id, "llama.cpp")
            with mock.patch.object(self.service.model_provider, "running_models", return_value={"demo-q4_k_m"}):
                self.assertTrue(self.service.health()["llama_cpp_ready"])

            payload["sha256"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "checksum"):
                self.service.register_llama_gguf_model(payload)

    def test_image_text_gguf_install_plan_requires_verified_model_and_projector_hashes(self):
        repo = "ggml-org/SmolVLM-256M-Instruct-GGUF"
        model_hash = "a" * 64
        projector_hash = "b" * 64
        self.settings.data["model_discovery_report"] = {"candidates": [{
            "id": repo, "task": "Image-text-to-text", "license": "apache-2.0",
            "gguf_variants": [{"quant": "Q8_0", "size_bytes": 175_000_000,
                                "files": [{"filename": "SmolVLM-Q8_0.gguf", "sha256": model_hash}]}],
            "vision_projectors": [{"filename": "mmproj.gguf", "sha256": projector_hash,
                                   "size_bytes": 103_000_000}],
        }]}
        runtime = self.root / "llama-server"
        runtime.write_text("test runtime", encoding="utf-8")
        with mock.patch.dict("os.environ", {"TARA_LLAMA_SERVER": str(runtime), "TARA_DATA_DIR": str(self.data_dir)}), \
             mock.patch("tara.service.system_specifications", return_value={"memory_gb": 24, "free_disk_gb": 40}), \
             mock.patch("tara.service.llama_cpp_models", return_value=[]):
            plan = self.service.model_gguf_install_plan({"repo": repo, "quant": "Q8_0", "vision": True, "accepted_terms": True})
        self.assertEqual(plan["files"][0]["sha256"], model_hash)
        self.assertEqual(plan["vision_projector"]["sha256"], projector_hash)
        self.assertEqual(plan["id"], "ggml-org--SmolVLM-256M-Instruct-GGUF-q8_0")

    def test_llama_cpp_removal_rejects_assigned_model(self):
        self.settings.data["llama_cpp_models"] = [{"id": "assigned", "path": "/tmp/model.gguf"}]
        self.settings.data["model"] = "llama.cpp:assigned"
        with self.assertRaisesRegex(ValueError, "assigned to a Tara capability"):
            self.service.llama_gguf_removal_plan({"model_id": "assigned"})
            self.assertEqual(self.service._adapt_context_window_to_active_model(),262144)
            self.assertEqual(self.settings.context_window,262144)

    def test_context_window_setting_rejects_values_above_active_model_and_saves_valid_choice(self):
        with mock.patch("tara.service.ollama_model_context_limit",return_value=65536):
            with self.assertRaisesRegex(ValueError,"maximum 65,536 tokens"):
                self.service.set_context_settings({"context_window":131072,"conversation_history_limit":"all"})
            saved=self.service.set_context_settings({"context_window":32768,"conversation_history_limit":"12"})
        self.assertEqual(saved["context_window"],32768)
        self.assertEqual(saved["context_window_model_limit"],65536)
        self.assertEqual(self.settings.data["context_window_preference"],32768)

    def test_selecting_a_smaller_chat_model_adapts_the_effective_context_window(self):
        self.settings.data.update(model="large-model",context_window=262144,context_window_preference=262144)
        def select_small_model(settings,data,models):
            settings.data["model"]="small-model"
            settings.data.setdefault("model_capabilities",{})["text_generation"]="ollama:small-model"
            return settings.data["model_capabilities"]
        with mock.patch("tara.service.save_capability_models",side_effect=select_small_model), mock.patch("tara.service.ollama_model_context_limit",return_value=32768):
            self.service.set_model_capabilities({"assignments":{"text_generation":"ollama:small-model"}})
        self.assertEqual(self.settings.model,"small-model")
        self.assertEqual(self.settings.context_window,32768)
        self.assertEqual(self.settings.data["context_window_preference"],262144)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is required")
    def test_saving_subtitles_embeds_them_into_the_existing_mp4(self):
        export_dir=self.granted/"exports";export_dir.mkdir()
        video=export_dir/"generated.mp4"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=blue:s=320x240:d=1:r=24","-an","-c:v","libx264","-pix_fmt","yuv420p","-y",str(video)],check=True,capture_output=True)
        project=self.service.create_video_project({"mode":"script","prompt":"A blue screen"})
        self.service.video_projects.record_video_export(project["id"],str(video))
        result=self.service.save_video_subtitles(project["id"],0,"WEBVTT\n\n00:00:00.000 --> 00:00:00.800\nHello.\n")
        self.assertEqual(result["export"]["subtitle_path"],str(video))
        self.assertTrue(video.is_file())
        self.assertFalse(video.with_suffix(".vtt").exists())
        probed=subprocess.run(["ffprobe","-v","error","-show_entries","stream=codec_type","-of","json",str(video)],capture_output=True,text=True,check=True)
        self.assertEqual({row["codec_type"] for row in json.loads(probed.stdout)["streams"]},{"video","audio","subtitle"})

    def test_project_list_and_create_uses_configured_video_export_path(self):
        self.assertEqual(self.service.video_project_list()["projects"], [])
        result = self.service.create_video_project({"mode": "script", "prompt": "A calm sunrise"})
        self.assertEqual(result["output_path"], str(self.granted / "exports"))
        self.assertEqual(len(self.service.video_project_list()["projects"]), 1)
        self.assertEqual(self.service.video_project_list()["models"][0]["id"], "ltx23_mlx_q4")

    def test_project_create_requires_a_mapping(self):
        with self.assertRaisesRegex(ValueError, "project details"):
            self.service.create_video_project("invalid")

    def test_character_specs_voice_and_image_guidance_persist_and_attach_to_video_projects(self):
        character = self.service.save_video_character({
            "name": "Mina", "description": "Short black hair and a red coat.",
            "dialogue_style": "Warm and curious", "voice_name": "Ava",
            "voice_description": "Low, calm, lightly breathy voice.",
            "image_guidance": "Use soft window light and a close portrait.",
            "video_specs": {"aspect_ratio": "9:16", "frame_rate": "30", "resolution": "448p", "style": "Handheld naturalism"},
        })
        self.assertEqual(character["voice_name"], "Ava")
        self.assertEqual(character["image_guidance"], "Use soft window light and a close portrait.")
        self.assertEqual(character["video_specs"]["aspect_ratio"], "9:16")
        updated = self.service.save_video_character({
            "id": character["id"], "name": "Mina", "description": "Short hair, now wearing a blue coat.",
            "voice_name": "Maya", "voice_description": "Bright and measured.",
            "image_guidance": "Soft daylight, waist-up framing.",
            "video_specs": {"aspect_ratio": "16:9", "frame_rate": "24", "resolution": "576p", "style": "Slow dolly"},
        })
        self.assertEqual(updated["id"], character["id"])
        self.assertEqual(updated["description"], "Short hair, now wearing a blue coat.")
        self.assertEqual(updated["voice_name"], "Maya")
        self.assertEqual(updated["video_specs"]["resolution"], "576p")
        project = self.service.create_video_project({"mode": "script", "prompt": "Mina walks through a market.", "character_ids": [character["id"]]})
        stored = self.service.video_projects.get(project["id"])
        self.assertEqual(stored["manifest"]["character_profiles"][0]["voice_description"], "Bright and measured.")

    def test_character_specs_reject_invalid_options_and_duplicate_names(self):
        self.service.save_video_character({"name": "Mina", "description": "Stable design"})
        with self.assertRaisesRegex(ValueError, "unique"):
            self.service.save_video_character({"name": "mina", "description": "Another design"})
        with self.assertRaisesRegex(ValueError, "aspect ratio"):
            self.service.save_video_character({"name": "Nope", "description": "Design", "video_specs": {"aspect_ratio": "4:3"}})
        with self.assertRaisesRegex(ValueError, "settings object"):
            self.service.save_video_character({"name": "Nope", "description": "Design", "video_specs": []})

    def test_character_can_be_renamed_exported_from_bin_and_restored_or_purged(self):
        character = self.service.save_video_character({"name":"Mina","description":"Stable design","voice_name":"Ava"})
        renamed = self.service.save_video_character({"id":character["id"],"name":"Mina Renamed","description":character["description"],"voice_name":character["voice_name"]})
        self.assertEqual(renamed["id"], character["id"])
        self.assertEqual(renamed["name"], "Mina Renamed")
        self.service.move_video_character_to_bin(character["id"])
        self.assertEqual(self.service.video_character_list()["characters"], [])
        trashed = self.service.video_character_bin()["characters"][0]
        self.assertEqual(trashed["name"], "Mina Renamed")
        restored = self.service.restore_video_character(character["id"])["character"]
        self.assertEqual(restored["name"], "Mina Renamed")
        self.service.move_video_character_to_bin(character["id"])
        self.service.permanently_delete_video_character(character["id"])
        self.assertEqual(self.service.video_character_bin()["characters"], [])

    def test_update_delete_and_prompt_service_methods(self):
        project = self.service.create_video_project({"mode": "script", "prompt": "Original"})
        updated = self.service.update_video_project(project["id"], {"prompt": "Revised"})
        self.assertEqual(updated["prompt"], "Revised")
        with mock.patch("tara.service.generate_video_prompt", return_value="Expanded comet prompt"):
            self.assertEqual(self.service.generate_video_prompt({"prompt": "A comet"}), "Expanded comet prompt")
        with self.assertRaisesRegex(ValueError, "project details"):
            self.service.update_video_project(project["id"], None)
        self.service.delete_video_project(project["id"])
        self.assertEqual(self.service.video_project_list()["projects"], [])

    def test_deleting_project_keeps_associated_media_when_option_is_unchecked(self):
        export_dir=self.granted/'exports';export_dir.mkdir()
        media=export_dir/'generated.mp4';media.write_bytes(b'video')
        project=self.service.create_video_project({'mode':'script','prompt':'Scene'})
        self.service.video_projects.record_video_export(project['id'],str(media))
        result=self.service.delete_video_project(project['id'])
        self.assertTrue(result['deleted'])
        self.assertEqual(result['deleted_media_files'],[])
        self.assertTrue(media.is_file())
        self.assertIsNone(self.service.video_projects.get(project['id']))

    def test_deleting_project_with_media_option_removes_manifest_video_and_working_asset(self):
        export_dir=self.granted/'exports';export_dir.mkdir()
        work_dir=self.data_dir/'video-work';work_dir.mkdir(parents=True)
        video=export_dir/'generated.mp4';video.write_bytes(b'video')
        image=work_dir/'reference.png';image.write_bytes(b'image')
        project=self.service.create_video_project({'mode':'script','prompt':'Scene'})
        self.service.video_projects.record_video_export(project['id'],str(video))
        saved=self.service.video_projects.get(project['id'])
        saved['manifest']['assets'].append({'path':str(image),'type':'image'})
        self.service.video_projects.db.execute('UPDATE video_projects SET manifest=? WHERE id=?',(json.dumps(saved['manifest']),project['id']))
        self.service.video_projects.db.commit()
        result=self.service.delete_video_project(project['id'],delete_media_files=True)
        self.assertEqual(set(result['deleted_media_files']),{str(video.resolve()),str(image.resolve())})
        self.assertFalse(video.exists())
        self.assertFalse(image.exists())
        self.assertEqual(result['kept_media_files'],[])

    def test_media_delete_skips_paths_outside_tara_video_roots(self):
        export_dir=self.granted/'exports';export_dir.mkdir()
        outside=self.root/'outside.mp4';outside.write_bytes(b'video')
        project=self.service.create_video_project({'mode':'script','prompt':'Scene'})
        self.service.video_projects.record_video_export(project['id'],str(outside))
        result=self.service.delete_video_project(project['id'],delete_media_files=True)
        self.assertTrue(outside.is_file())
        self.assertEqual(result['kept_media_files'],[str(outside)])
        self.assertEqual(result['deleted_media_files'],[])

    def test_media_delete_does_not_follow_manifest_symlinks(self):
        export_dir=self.granted/'exports';export_dir.mkdir()
        outside=self.root/'outside.mp4';outside.write_bytes(b'video')
        link=export_dir/'linked.mp4';link.symlink_to(outside)
        project=self.service.create_video_project({'mode':'script','prompt':'Scene'})
        self.service.video_projects.record_video_export(project['id'],str(link))
        result=self.service.delete_video_project(project['id'],delete_media_files=True)
        self.assertTrue(outside.is_file())
        self.assertTrue(link.is_symlink())
        self.assertEqual(result['kept_media_files'],[str(link)])

    def test_delete_project_reports_unknown_and_active_projects(self):
        with self.assertRaisesRegex(ValueError,'not found'):
            self.service.delete_video_project('missing')
        project=self.service.create_video_project({'mode':'script','prompt':'Scene'})
        self.service.video_projects.mark_video_generating(project['id'])
        with self.assertRaisesRegex(ValueError,'active video job'):
            self.service.delete_video_project(project['id'],delete_media_files=True)

    def test_settings_require_a_mapping(self):
        with self.assertRaisesRegex(ValueError, "local video settings"):
            self.service.set_video_settings(None)

    def test_default_working_folder_is_inside_tara_data(self):
        saved = self.service.set_video_settings({"ltx_model_path": ""})
        self.assertEqual(saved["video_working_directory"], str((self.data_dir / "video-work").resolve()))
        self.assertEqual(saved["ltx_model_path"], "")
        self.assertEqual(self.settings.data["video_working_directory"], saved["video_working_directory"])

    def test_granted_working_folder_and_existing_weights_are_saved(self):
        weights = self.root / "ltx-q4"
        weights.mkdir()
        saved = self.service.set_video_settings({"working_directory": str(self.granted / "work"), "ltx_model_path": str(weights)})
        self.assertEqual(saved["video_working_directory"], str((self.granted / "work").resolve()))
        self.assertEqual(saved["ltx_model_path"], str(weights.resolve()))
        self.assertEqual(self.settings.data["ltx_model_path"], str(weights.resolve()))
        self.assertTrue(self.config.exists())

    def test_working_folder_outside_granted_roots_is_rejected(self):
        outside = self.root / "private" / "work"
        with self.assertRaisesRegex(ValueError, "read-write access"):
            self.service.set_video_settings({"working_directory": str(outside)})

    def test_missing_weights_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "existing local LTX"):
            self.service.set_video_settings({"ltx_model_path": str(self.root / "missing")})

    def test_existing_weights_file_is_accepted(self):
        weights = self.root / "weights.safetensors"
        weights.write_text("local placeholder")
        result = self.service.set_video_settings({"ltx_model_path": str(weights)})
        self.assertEqual(result["ltx_model_path"], str(weights.resolve()))

    def test_terms_acknowledgement_requires_explicit_ltx_and_gemma_acceptance(self):
        with self.assertRaisesRegex(ValueError, "accept both"):
            self.service.acknowledge_video_model_terms({"ltx": True})
        result = self.service.acknowledge_video_model_terms({"ltx": True, "gemma": True})
        self.assertTrue(result["acknowledged"])
        self.assertTrue(self.service.settings_snapshot()["ltx_terms_acknowledged"])

    def test_model_capability_assignments_are_saved_against_discovered_ollama_models(self):
        with mock.patch("tara.service.available_ollama_model_info", return_value=[{"name": "qwen3.5:9b", "capabilities": []}, {"name": "llama3.2:3b", "capabilities": []}]):
            saved=self.service.set_model_capabilities({"assignments":{"text_generation":"ollama:llama3.2:3b"}})
            restored=self.service.set_model_capabilities({"restore_defaults":True})
        self.assertEqual(saved["text_generation"],"ollama:llama3.2:3b")
        self.assertEqual(restored["text_generation"],"ollama:qwen3.5:9b")
        self.assertEqual(self.settings.model,"qwen3.5:9b")

    def test_video_review_threshold_is_saved_through_model_capability_settings(self):
        saved=self.service.set_model_capabilities({"review_approval_percent":91,"review_max_iterations":6})
        self.assertEqual(saved,{})
        self.assertEqual(self.settings.data["video_review_approval_percent"],91)
        self.assertEqual(self.settings.data["video_review_max_iterations"],6)

    def test_video_generation_starts_local_job_and_marks_project_generating(self):
        project = self.service.create_video_project({"mode": "script", "prompt": "Short motion", "target_duration": 4})
        started = []

        class ImmediateThread:
            def __init__(self, target, args, daemon): self.target, self.args = target, args
            def start(self): started.append((self.target, self.args))

        with mock.patch("tara.service.video_generation_command", return_value=["ltx-2-mlx", "--width", "576", "--height", "320", str(self.root / "out.mp4")]), mock.patch("tara.service.selected_video_model",return_value={"name":"LTX"}), mock.patch("tara.service.threading.Thread", ImmediateThread):
            result = self.service.start_video_generation(project["id"])
        self.assertEqual(result["status"], "queued")
        self.assertEqual(len(started), 1)
        self.assertEqual(self.service.video_projects.get(project["id"])["status"], "generating")
        self.assertEqual(self.service.video_job(result["job_id"])["status"], "queued")

    def test_cancel_video_job_returns_immediately_and_marks_generation_cancelled(self):
        export_dir=self.granted/"exports";export_dir.mkdir()
        project=self.service.create_video_project({"mode":"script","prompt":"A dog"})
        self.service.video_projects.mark_video_generating(project["id"])
        partial=export_dir/"partial.mp4";partial.write_bytes(b"partial")
        job_id="cancel-generation"
        self.service.video_jobs[job_id]={"job_id":job_id,"project_id":project["id"],"kind":"generation","status":"running","output_path":str(partial)}
        accepted=self.service.cancel_video_job(job_id)
        self.assertEqual(accepted["status"],"cancelling")
        self.assertTrue(self.service.video_jobs[job_id]["cancel_requested"])
        self.assertEqual(self.service.video_projects.get(project["id"])["status"],"generating")
        self.service._finish_video_cancel(job_id)
        self.assertEqual(self.service.video_job(job_id)["status"],"cancelled")
        self.assertEqual(self.service.video_projects.get(project["id"])["status"],"draft")
        self.assertFalse(partial.exists())

    def test_cancel_section_update_preserves_original_generated_project_and_media(self):
        export_dir=self.granted/"exports";export_dir.mkdir()
        original=export_dir/"original.mp4";original.write_bytes(b"original")
        partial=export_dir/"replacement.mp4";partial.write_bytes(b"partial")
        project=self.service.create_video_project({"mode":"script","prompt":"A dog"})
        self.service.video_projects.record_video_export(project["id"],str(original))
        job_id="cancel-section"
        self.service.video_jobs[job_id]={"job_id":job_id,"project_id":project["id"],"kind":"section_update","status":"running","output_path":str(partial)}
        self.service.cancel_video_job(job_id)
        self.service._finish_video_cancel(job_id)
        self.assertEqual(self.service.video_job(job_id)["status"],"cancelled")
        self.assertEqual(self.service.video_projects.get(project["id"])["status"],"generated")
        self.assertEqual(original.read_bytes(),b"original")
        self.assertFalse(partial.exists())

    def test_cancel_running_process_terminates_its_process_group_in_background(self):
        project=self.service.create_video_project({"mode":"script","prompt":"A dog"})
        job_id="cancel-process"
        process=mock.Mock(pid=1234);process.poll.return_value=None
        self.service.video_jobs[job_id]={"job_id":job_id,"project_id":project["id"],"kind":"generation","status":"running","output_path":str(self.root/"partial.mp4")}
        self.service._video_processes[job_id]=process
        class InlineThread:
            def __init__(self,target,args=(),**_kwargs):self.target,self.args=target,args
            def start(self):self.target(*self.args)
        with mock.patch("tara.service.threading.Thread",InlineThread),mock.patch("tara.service.os.killpg") as killpg:
            result=self.service.cancel_video_job(job_id)
        self.assertEqual(result["status"],"cancelling")
        killpg.assert_called_once_with(1234, __import__("signal").SIGTERM)
        process.wait.assert_called_once_with(timeout=3)
        self.assertNotIn(job_id,self.service._video_processes)

    def test_queued_generation_cancellation_skips_renderer_and_restores_draft(self):
        project=self.service.create_video_project({"mode":"script","prompt":"A dog"})
        self.service.video_projects.mark_video_generating(project["id"])
        job_id="cancel-queued"
        path=self.root/"partial.mp4"
        self.service.video_jobs[job_id]={"job_id":job_id,"project_id":project["id"],"kind":"generation","status":"queued","cancel_requested":True,"output_path":str(path)}
        with mock.patch("tara.service.subprocess.Popen") as popen:
            self.service._run_video_generation(job_id,["ltx"],path)
        popen.assert_not_called()
        self.assertEqual(self.service.video_job(job_id)["status"],"cancelled")
        self.assertEqual(self.service.video_projects.get(project["id"])["status"],"draft")

    def test_finalizing_job_closes_cancellation_window(self):
        project=self.service.create_video_project({"mode":"script","prompt":"A dog"})
        job_id="finalizing-job"
        self.service.video_jobs[job_id]={"job_id":job_id,"project_id":project["id"],"kind":"generation","status":"running","cancel_requested":False,"output_path":str(self.root/"done.mp4")}
        self.service._begin_video_commit(job_id)
        self.assertEqual(self.service.video_job(job_id)["status"],"finalizing")
        with self.assertRaisesRegex(ValueError,"Only a queued or running"):
            self.service.cancel_video_job(job_id)

    def test_video_generation_rejects_missing_project_and_export_directory(self):
        with self.assertRaisesRegex(ValueError, "saved project was not found"):
            self.service.start_video_generation("missing")
        project = self.service.create_video_project({"mode": "script", "prompt": "Short motion"})
        self.settings.data["folders"] = []
        self.settings.data["output_directories"]["videos"] = ""
        with self.assertRaisesRegex(ValueError, "writable Videos export location"):
            self.service.start_video_generation(project["id"])

    def test_video_generation_rejects_duplicate_job(self):
        project = self.service.create_video_project({"mode": "script", "prompt": "Short motion"})
        started = []

        class DeferredThread:
            def __init__(self, target, args, daemon): self.target, self.args = target, args
            def start(self): started.append((self.target, self.args))

        with mock.patch("tara.service.video_generation_command", return_value=["ltx-2-mlx", "--width", "576", "--height", "320", str(self.root / "out.mp4")]), mock.patch("tara.service.selected_video_model",return_value={"name":"LTX"}), mock.patch("tara.service.threading.Thread", DeferredThread):
            self.service.start_video_generation(project["id"])
            with self.assertRaisesRegex(ValueError, "already has a video generation job"):
                self.service.start_video_generation(project["id"])
        self.assertEqual(len(started), 1)

    def test_section_update_requires_tara_export_and_starts_background_job(self):
        export_dir = self.granted / "exports"
        export_dir.mkdir()
        source = export_dir / "generated.mp4"
        source.write_bytes(b"mp4")
        project = self.service.create_video_project({"mode": "script", "prompt": "A fox", "target_duration": 4})
        self.service.video_projects.record_video_export(project["id"], str(source))
        probe = mock.Mock(stdout=json.dumps({"format": {"duration": "4.0"}, "streams": [{"width": 512, "height": 288, "r_frame_rate": "24/1"}]}))
        started=[]

        class DeferredThread:
            def __init__(self,target,args,daemon): self.target,self.args=target,args
            def start(self): started.append((self.target,self.args))

        with mock.patch("tara.service.selected_video_model", return_value={"id":"ltx23_mlx_q4","name":"LTX","generation_enabled":True,"message":"Ready"}), mock.patch("tara.service.subprocess.run", return_value=probe), mock.patch("tara.service.threading.Thread", DeferredThread):
            result=self.service.start_video_section_update({"project_id":project["id"],"export_index":0,"start":1,"end":3,"prompt":"A fox runs through snow","story_plan":{"duration_seconds":2,"shots":[{"start_seconds":0,"end_seconds":2,"description":"A fox runs through snow"}]}})
        self.assertEqual(result["status"],"queued")
        self.assertEqual(len(started),1)
        self.assertEqual(self.service.video_job(result["job_id"])["status"],"queued")

    def test_section_update_rejects_arbitrary_outside_video(self):
        export_dir = self.granted / "exports"
        export_dir.mkdir()
        outside=self.root / "outside.mp4"; outside.write_bytes(b"mp4")
        project=self.service.create_video_project({"mode":"script","prompt":"Scene"})
        self.service.video_projects.record_video_export(project["id"],str(outside))
        with self.assertRaisesRegex(ValueError,"outside Tara's configured Videos library"):
            self.service.start_video_section_update({"project_id":project["id"],"export_index":0,"start":0,"end":2,"prompt":"new shot","story_plan":{"duration_seconds":2,"shots":[{"start_seconds":0,"end_seconds":2,"description":"new shot"}]}})

    def test_section_update_rejects_untracked_or_invalid_segments(self):
        project=self.service.create_video_project({"mode":"script","prompt":"Scene"})
        for payload,message in [({"project_id":project["id"],"export_index":0,"start":0,"end":2,"prompt":"new shot"},"generated")]:
            with self.assertRaisesRegex(ValueError,message): self.service.start_video_section_update(payload)
        export_dir=self.granted / "exports"; export_dir.mkdir()
        self.service.video_projects.record_video_export(project["id"],str(export_dir / "not-created-yet.mp4"))
        project=self.service.video_projects.get(project["id"])
        with self.assertRaisesRegex(ValueError,"valid section"):
            self.service.start_video_section_update({"project_id":project["id"],"export_index":0,"start":1,"end":7,"prompt":"new shot","story_plan":{"duration_seconds":6,"shots":[{"start_seconds":0,"end_seconds":6,"description":"new shot"}]}})

    def test_section_update_worker_creates_new_export_and_preserves_original(self):
        export_dir=self.granted / "exports"; export_dir.mkdir()
        source=export_dir / "original.mp4"; source.write_bytes(b"original")
        project=self.service.create_video_project({"mode":"script","prompt":"Scene"})
        self.service.video_projects.record_video_export(project["id"],str(source))
        project=self.service.video_projects.get(project["id"])
        output=export_dir / "updated.mp4"
        job_id="section-success"
        self.service.video_jobs[job_id]={"job_id":job_id,"project_id":project["id"],"status":"queued","progress":""}
        class Process:
            stdout=io.StringIO("rendering replacement frames\n")
            def __init__(self,command,**kwargs):
                Path(command[command.index("--output")+1]).write_bytes(b"replacement")
            def wait(self): return 0
        def fake_run(command,**kwargs):
            Path(command[-1]).write_bytes(b"processed")
            return mock.Mock(stdout="")
        command=lambda settings,project,source,start,end,prompt,frame,generated:["ltx","--output",str(generated)]
        passing_review={"status":"passed","transitions":[{"frame":0,"burned_subtitles":False,"text_overlay_evidence":"none visible"}],"anomalies":[]}
        track_result={"audio_source":"silent_fallback","tracks":[{"codec_type":"video"},{"codec_type":"audio"},{"codec_type":"subtitle"}]}
        with mock.patch("tara.service.video_section_update_command",side_effect=command), mock.patch("tara.service.subprocess.Popen",Process), mock.patch("tara.service.subprocess.run",side_effect=fake_run), mock.patch.object(self.service,"_review_updated_video",return_value=passing_review), mock.patch("tara.service.ensure_selectable_tracks",return_value=track_result) as mux:
            self.service._run_video_section_update(job_id,project,0,source,1,2,"new shot",output,4,512,288)
        self.assertEqual(self.service.video_job(job_id)["status"],"complete",self.service.video_job(job_id))
        self.assertEqual(source.read_bytes(),b"original")
        exports=self.service.video_projects.get(project["id"])["manifest"]["exports"]
        self.assertEqual([entry["path"] for entry in exports],[str(source),str(output)])
        self.assertEqual(exports[1]["subtitle_path"],str(output))
        self.assertEqual(exports[1]["quality_review"]["embedded_tracks"],["video","audio","subtitle"])
        mux.assert_called_once()
        self.assertTrue(output.is_file())

    def test_section_update_worker_reports_generation_failure_without_new_export(self):
        export_dir=self.granted / "exports"; export_dir.mkdir()
        source=export_dir / "original.mp4"; source.write_bytes(b"original")
        project=self.service.create_video_project({"mode":"script","prompt":"Scene"})
        self.service.video_projects.record_video_export(project["id"],str(source))
        job_id="section-fail"; output=export_dir / "updated.mp4"
        self.service.video_jobs[job_id]={"job_id":job_id,"project_id":project["id"],"status":"queued","progress":""}
        class FailedProcess:
            stdout=io.StringIO("model error\n")
            def __init__(self,*args,**kwargs): pass
            def wait(self): return 1
        command=lambda settings,project,source,start,end,prompt,frame,generated:["ltx","--output",str(generated)]
        with mock.patch("tara.service.video_section_update_command",side_effect=command), mock.patch("tara.service.subprocess.run"), mock.patch("tara.service.subprocess.Popen",FailedProcess):
            self.service._run_video_section_update(job_id,project,0,source,1,2,"new shot",output,4,512,288)
        self.assertEqual(self.service.video_job(job_id)["status"],"failed")
        self.assertEqual(len(self.service.video_projects.get(project["id"])["manifest"]["exports"]),1)

    def test_section_update_reviewer_retains_best_iteration_and_uses_configured_limit(self):
        video = self.granted / "updated.mp4"
        video.write_bytes(b"initial")
        job_id = "section-review-best"
        self.service.video_jobs[job_id] = {"job_id":job_id,"status":"running","progress":""}
        catalog = {"capabilities":[{"id":"video_quality_review","selected":"ollama:reviewer"}],"review_approval_percent":95,"review_max_iterations":3}
        def review(path, *args, **kwargs):
            name = Path(path).name
            score = 87 if name == "updated.mp4" else (93 if "retake-1" in name or "best-1" in name else 91)
            return {"status":"attention","score":score,"prompt_match_score":score,"frames_checked":32,"transitions_checked":1,"frame_rate":24,"resolution":{"width":64,"height":64},"transitions":[{"frame":16,"score":score,"prompt_match_score":score,"burned_subtitles":False,"text_overlay_evidence":"none visible"}],"repair_windows":[{"start_frame":0,"end_frame":3,"start_pixel_frame":8,"end_pixel_frame":24}],"anomalies":[{"evidence":"shape drift"}]}
        class Process:
            def __init__(self, command, **kwargs):
                Path(command[-1]).write_bytes(f"retake-{Path(command[-1]).stem[-1]}".encode())
                self.stdout = io.StringIO("")
            def wait(self): return 0
        def stitch(base, regions, output, *args): Path(output).write_bytes(Path(regions[0]["source_path"]).read_bytes())
        with mock.patch("tara.service.capability_model_catalog",return_value=catalog), mock.patch("tara.service.review_video_file",side_effect=review), mock.patch("tara.service.video_retake_command",side_effect=lambda settings,base,start,end,prompt,out:["ltx",str(out)]), mock.patch("tara.service.subprocess.Popen",Process), mock.patch("tara.service.stitch_best_regions",side_effect=stitch):
            result = self.service._review_updated_video(job_id,{"prompt":"fox"},video,"fox")
        self.assertEqual(result["max_iterations"],3)
        self.assertEqual(result["repair_attempts"],3)
        self.assertEqual(result["best_regions"][0]["iteration"],1)
        self.assertEqual(result["best_regions"][0]["score"],93)
        self.assertEqual(video.read_bytes(),b"retake-1")
        self.assertEqual(result["status"],"attention")

    def test_model_discovery_snapshot_starts_an_overdue_enabled_scan(self):
        with mock.patch.object(self.service,"_start_model_discovery",return_value=True) as start:
            snapshot=self.service.model_discovery_snapshot()
        start.assert_called_once_with()
        self.assertTrue(snapshot["enabled"])
        self.assertEqual(snapshot["interval_days"],30)

    def test_model_discovery_snapshot_respects_paused_state_and_interval_fallback(self):
        self.settings.data.update(model_discovery_enabled=False,model_discovery_interval_days=0)
        with mock.patch.object(self.service,"_start_model_discovery") as start:
            snapshot=self.service.model_discovery_snapshot()
        start.assert_not_called()
        self.assertFalse(snapshot["enabled"])
        self.assertEqual(snapshot["interval_days"],30)

    def test_packaged_llama_server_is_available_to_catalog_and_health(self):
        server = self.root / "llama-server"
        server.write_text("test runtime", encoding="utf-8")
        with mock.patch.dict("os.environ", {"TARA_LLAMA_SERVER": str(server)}), \
             mock.patch.object(self.service,"_start_model_discovery"), \
             mock.patch("tara.service.available_ollama_models",return_value=[self.settings.model]):
            self.assertTrue(self.service.model_discovery_snapshot()["llama_cpp_installed"])
            self.assertTrue(self.service.health()["llama_cpp_installed"])

    def test_llama_health_reports_provider_and_loaded_model_readiness(self):
        server = self.root / "llama-server"
        server.write_text("test runtime", encoding="utf-8")
        self.settings.data["model"] = "llama.cpp:smolvlm-q8"
        self.service.model_provider = mock.Mock()
        self.service.model_provider.running_models.return_value = {"smolvlm-q8"}
        with mock.patch.dict("os.environ", {"TARA_LLAMA_SERVER": str(server)}):
            health = self.service.health()
        self.assertEqual(health["model_provider"], "llama.cpp")
        self.assertTrue(health["llama_cpp_ready"])
        self.assertFalse(health["ollama_ready"])

    def test_model_discovery_actions_pause_resume_skip_and_set_interval(self):
        with mock.patch.object(self.service,"_start_model_discovery",return_value=False):
            self.assertFalse(self.service.set_model_discovery({"action":"pause"})["enabled"])
            self.assertTrue(self.service.set_model_discovery({"action":"resume"})["enabled"])
            self.assertEqual(self.service.set_model_discovery({"action":"set_interval","interval_days":90})["interval_days"],90)
            skipped=self.service.set_model_discovery({"action":"skip"})
        self.assertEqual(skipped["status"],"skipped")
        self.assertTrue(skipped["last_checked_at"])
        with self.assertRaisesRegex(ValueError,"1 to 365"):
            self.service.set_model_discovery({"action":"set_interval","interval_days":0})
        with self.assertRaisesRegex(ValueError,"Provide a monthly"):
            self.service.set_model_discovery(None)
        with self.assertRaisesRegex(ValueError,"Choose check_now"):
            self.service.set_model_discovery({"action":"unknown"})

    def test_model_discovery_worker_persists_report_and_partial_status(self):
        report={"candidates":[{"id":"org/model"}],"errors":[{"task":"text-generation"}]}
        with mock.patch("tara.service.discover_open_model_candidates",return_value=report):
            self.service._run_model_discovery()
        self.assertEqual(self.settings.data["model_discovery_report"],report)
        self.assertEqual(self.settings.data["model_discovery_status"],"partial")
        self.assertTrue(self.settings.data["model_discovery_last_checked_at"])
        self.assertFalse(self.service._model_discovery_running)

    def test_rust_fetched_model_report_is_persisted_with_safe_catalog_metadata(self):
        report = {"source_urls": [
            "https://huggingface.co/api/models?pipeline_tag=text-generation",
            "https://evil.example/payload",
        ], "candidates": [{"id": "owner/model", "task": "Text generation", "license": "apache-2.0",
                            "gguf_variants": [{"quant": "Q4_K_M", "size_bytes": 2 * 1024 ** 3}]}],
            "errors": [{"task": "text-generation", "error": "offline"}]}
        snapshot = self.service.store_model_discovery_report(report)
        saved = self.settings.data["model_discovery_report"]
        self.assertEqual(self.settings.data["model_discovery_schema"], 3)
        self.assertEqual(snapshot["status"], "partial")
        self.assertEqual(saved["candidates"][0]["gguf_variants"][0]["minimum_memory_gb"], 5)
        self.assertEqual(saved["source_urls"], ["https://huggingface.co/api/models?pipeline_tag=text-generation"])

    def test_model_report_rejects_invalid_shape(self):
        with self.assertRaisesRegex(ValueError, "invalid model catalog"):
            self.service.store_model_discovery_report({"candidates": "not-a-list"})

    def test_model_discovery_worker_records_failure_and_releases_guard(self):
        with mock.patch("tara.service.discover_open_model_candidates",side_effect=RuntimeError("offline")):
            self.service._run_model_discovery()
        self.assertEqual(self.settings.data["model_discovery_status"],"error")
        self.assertIn("offline",self.settings.data["model_discovery_error"])
        self.assertFalse(self.service._model_discovery_running)

    def test_discovered_gguf_install_requires_catalog_match_and_starts_resumable_pull(self):
        repo="community/qwen4-gguf";quant="Q4_K_M";model_name=f"hf.co/{repo}:{quant}"
        self.settings.data["model_discovery_report"]={"candidates":[{"id":repo,"task":"Text generation","license":"apache-2.0","gguf_variants":[{"quant":quant,"size_bytes":4_000_000_000}]}]}
        started=[]
        class DeferredThread:
            def __init__(self,target,args,daemon):self.target,self.args=target,args
            def start(self):started.append((self.target,self.args))
        catalog={"specifications":{"memory_gb":32,"free_disk_gb":100,"ollama_available":True}}
        with mock.patch("tara.service.model_setup_catalog",return_value=catalog), mock.patch("tara.service.available_ollama_models",return_value=[]), mock.patch("tara.service.shutil.which",return_value="/usr/bin/ollama"), mock.patch("tara.service.Path.is_file",return_value=True), mock.patch("tara.service.threading.Thread",DeferredThread):
            job=self.service.start_model_install({"model_id":"hf_gguf","repo":repo,"quant":quant,"accepted_terms":True})
            with self.assertRaisesRegex(ValueError,"not in Tara’s verified open-model catalog"):
                self.service.start_model_install({"model_id":"hf_gguf","repo":"unlisted/model","quant":quant,"accepted_terms":True})
        self.assertEqual(job["model_name"],model_name)
        self.assertEqual(len(started),1)
        saved=self.service.model_install_jobs[job["job_id"]]
        self.assertEqual(saved["retry_payload"],{"model_id":"hf_gguf","repo":repo,"quant":quant,"accepted_terms":True})
        self.assertTrue(self.service.model_install_state_path.is_file())

    def test_qwen4_low_memory_gguf_variant_is_available_on_24gb_and_caps_context(self):
        model_id="qwen4-35b-a3b-ud-iq4-xs"
        model_name="hf.co/unsloth/Qwen4-35B-A3B-GGUF:UD-IQ4_XS"
        choice={"id":model_id,"name":model_name,"size_gb":32,"memory_gb":24,"adapter_available":True,"recommended_context_window":8192,"warning":"Tight memory fit"}
        catalog={"specifications":{"memory_gb":24,"free_disk_gb":96,"ollama_available":True},"text_models":[choice]}
        started=[]
        class DeferredThread:
            def __init__(self,target,args,daemon):self.target,self.args=target,args
            def start(self):started.append((self.target,self.args))
        with mock.patch("tara.service.model_setup_catalog",return_value=catalog), mock.patch("tara.service.available_ollama_models",return_value=[]), mock.patch("tara.service.shutil.which",return_value="/usr/bin/ollama"), mock.patch("tara.service.Path.is_file",return_value=True), mock.patch("tara.service.threading.Thread",DeferredThread):
            job=self.service.start_model_install({"model_id":f"ollama:{model_id}","accepted_terms":True})
        self.assertEqual(job["model_name"],model_name)
        self.assertEqual(job["kind"],"ollama_pull")
        self.assertEqual(len(started),1)
        self.settings.data["context_window"]=262144
        self.settings.data["context_window_preference"]=262144
        class Process:
            stdout=io.StringIO("pulling layers 100%\nverifying sha256 digest\nwriting manifest\n")
            def __init__(self,*args,**kwargs):pass
            def wait(self):return 0
        with mock.patch("tara.service.model_setup_catalog",return_value=catalog), mock.patch("tara.service.available_ollama_models",return_value=[model_name]), mock.patch("tara.service.ollama_model_context_limit",return_value=1048576), mock.patch("tara.service.subprocess.Popen",Process):
            self.service._run_ollama_model_install(job["job_id"],Path("/usr/bin/ollama"),model_name)
        self.assertEqual(self.settings.model,model_name)
        self.assertEqual(self.settings.context_window,8192)

    def test_qwen4_catalog_offers_low_memory_variants_and_marks_default_as_too_large(self):
        catalog_path=Path(__file__).resolve().parents[1]/"tara"/"model_adapters"/"catalog.json"
        choices={item["id"]:item for item in json.loads(catalog_path.read_text(encoding="utf-8"))["text_models"]}
        standard=choices["qwen4:35b-a3b"]
        four_bit=choices["qwen4-35b-a3b-ud-iq4-xs"]
        three_bit=choices["qwen4-35b-a3b-ud-iq3-xxs"]
        self.assertEqual(standard["memory_gb"],48)
        self.assertEqual(four_bit["memory_gb"],24)
        self.assertEqual(three_bit["memory_gb"],18)
        self.assertTrue(four_bit["warning"])
        self.assertEqual(four_bit["recommended_context_window"],8192)

    def test_standard_qwen4_variant_is_blocked_when_memory_is_below_requirement(self):
        catalog={"specifications":{"memory_gb":24,"free_disk_gb":96,"ollama_available":True},"text_models":[{"id":"qwen4:35b-a3b","name":"qwen4:35b-a3b","size_gb":37,"memory_gb":48,"adapter_available":True}]}
        with mock.patch("tara.service.model_setup_catalog",return_value=catalog):
            with self.assertRaisesRegex(ValueError,"needs 48 GB memory"):
                self.service.start_model_install({"model_id":"ollama:qwen4:35b-a3b","accepted_terms":True})

    def test_ollama_pull_marks_ready_only_after_verification_and_selects_chat_without_restart(self):
        job_id="pull-ready";model_name="hf.co/community/qwen4-gguf:Q4_K_M"
        self.service.model_install_jobs[job_id]={"job_id":job_id,"model_id":f"hf_gguf:community/qwen4-gguf:Q4_K_M","model_name":model_name,"kind":"ollama_pull","status":"queued","progress_percent":2,"phase":"preflight"}
        class Process:
            stdout=io.StringIO("pulling layers 35%\nverifying sha256 digest\nwriting manifest\n")
            def __init__(self,*args,**kwargs):pass
            def wait(self):return 0
        with mock.patch("tara.service.subprocess.Popen",Process), mock.patch("tara.service.available_ollama_models",return_value=[model_name]), mock.patch("tara.service.ollama_model_context_limit",return_value=262144):
            self.service._run_ollama_model_install(job_id,Path("/usr/bin/ollama"),model_name)
        job=self.service.model_install_job(job_id)
        self.assertEqual(job["phase"],"ready")
        self.assertEqual(job["progress_percent"],100)
        self.assertIn("without restarting",job["progress"])
        self.assertEqual(self.settings.model,model_name)
        self.assertEqual(self.settings.data["model_capabilities"]["text_generation"],f"ollama:{model_name}")

    def test_model_install_state_survives_service_recreation_and_can_be_resumed(self):
        job_id="interrupted-pull"
        self.service.model_install_jobs[job_id]={"job_id":job_id,"kind":"ollama_pull","model_id":"ollama:qwen3.5:4b","model_name":"qwen3.5:4b","status":"running","phase":"download","progress_percent":54,"retry_payload":{"model_id":"ollama:qwen3.5:4b","accepted_terms":True}}
        self.service._persist_model_install_jobs()
        restored=ChatService(self.settings);self.addCleanup(restored.video_projects.close)
        self.assertEqual(restored.model_install_jobs[job_id]["status"],"interrupted")
        with mock.patch("tara.service.available_ollama_models",return_value=[]), mock.patch.object(restored,"start_model_install",return_value={"job_id":"resumed"}) as start:
            result=restored.resume_model_install(job_id)
        start.assert_called_once_with({"model_id":"ollama:qwen3.5:4b","accepted_terms":True})
        self.assertEqual(result["job_id"],"resumed")

    def test_uninstall_blocks_models_assigned_to_tara_or_loaded_by_ollama(self):
        name="qwen3.5:9b";self.settings.data["model"]=name
        with mock.patch("tara.service.available_ollama_models",return_value=[name]), mock.patch.object(self.service,"_running_ollama_models",return_value=set()):
            with self.assertRaisesRegex(ValueError,"assigned to an active Tara capability"):
                self.service.start_model_uninstall({"model_name":name})
        self.settings.data["model"]="qwen3.5:4b"
        with mock.patch("tara.service.available_ollama_models",return_value=[name]), mock.patch.object(self.service,"_running_ollama_models",return_value={name}):
            with self.assertRaisesRegex(ValueError,"currently using this model"):
                self.service.start_model_uninstall({"model_name":name})
        with mock.patch("tara.service.available_ollama_models",return_value=[name]), mock.patch.object(self.service,"_running_ollama_models",return_value=None):
            with self.assertRaisesRegex(ValueError,"could not verify whether Ollama is using"):
                self.service.start_model_uninstall({"model_name":name})

    def test_model_setup_snapshot_reports_loaded_model_and_unverified_usage(self):
        name="qwen3.5:9b"
        with mock.patch("tara.service.available_ollama_model_info",return_value=[{"name":name}]), mock.patch.object(self.service,"_running_ollama_models",return_value={name}):
            snapshot=self.service.model_setup_snapshot()
        self.assertEqual(snapshot["text_model"]["running_models"],[name])
        self.assertTrue(snapshot["text_model"]["usage_status_verified"])
        with mock.patch("tara.service.available_ollama_model_info",return_value=[]), mock.patch.object(self.service,"_running_ollama_models",return_value=None):
            snapshot=self.service.model_setup_snapshot()
        self.assertIsNone(snapshot["text_model"]["running_models"])
        self.assertFalse(snapshot["text_model"]["usage_status_verified"])

    def test_model_discovery_check_now_is_bounded_to_one_background_job(self):
        class Thread:
            def __init__(self,*_args,**_kwargs): pass
            def start(self): pass
        with mock.patch("tara.service.threading.Thread",Thread):
            self.assertTrue(self.service._start_model_discovery(force=True))
            self.assertFalse(self.service._start_model_discovery(force=True))
        with mock.patch("tara.service.threading.Thread",side_effect=RuntimeError("no thread")):
            self.service._model_discovery_running=False
            self.assertFalse(self.service._start_model_discovery(force=True))
        self.assertEqual(self.settings.data["model_discovery_status"],"error")

    def test_video_generation_thread_start_failure_returns_project_to_draft(self):
        project = self.service.create_video_project({"mode": "script", "prompt": "Short motion"})

        class BrokenThread:
            def __init__(self, **kwargs): pass
            def start(self): raise RuntimeError("thread unavailable")

        with mock.patch("tara.service.video_generation_command", return_value=["ltx-2-mlx", "--width", "576", "--height", "320", str(self.root/"out.mp4")]), mock.patch("tara.service.selected_video_model",return_value={"name":"LTX"}), mock.patch("tara.service.threading.Thread", BrokenThread):
            with self.assertRaisesRegex(RuntimeError, "thread unavailable"):
                self.service.start_video_generation(project["id"])
        self.assertEqual(self.service.video_projects.get(project["id"])["status"], "draft")
        job = next(iter(self.service.video_jobs.values()))
        self.assertEqual(job["status"], "failed")

    def test_missing_video_job_is_unknown_and_worker_ignores_expired_job(self):
        self.assertIsNone(self.service.video_job("missing"))
        self.service._run_video_generation("missing", [], self.root / "unused.mp4")

    def test_video_job_success_records_export_and_marks_validation_complete(self):
        project = self.service.create_video_project({"mode": "script", "prompt": "Short motion", "target_duration": 4})
        command = lambda settings, project, output: ["ltx-2-mlx", "--width", "576", "--height", "320", str(output)]

        class CompletedProcess:
            def __init__(self, args, **kwargs): self.stdout = io.StringIO("loading local model\nrendering frames\n")
            def wait(self):
                Path(command_output[0]).write_bytes(b"fake mp4 bytes")
                return 0

        command_output = []
        def command_for_project(settings, project, output):
            command_output.append(output)
            return command(settings, project, output)

        class ImmediateThread:
            def __init__(self, target, args, daemon): self.target, self.args = target, args
            def start(self): self.target(*self.args)

        with mock.patch("tara.service.available_ollama_model_info", return_value=[{"name":"qwen3.5:4b","capabilities":["vision"]}]), mock.patch("tara.service.capability_model_catalog",return_value={"capabilities":[{"id":"video_quality_review","selected":"ollama:qwen3.5:4b"}],"review_approval_percent":95,"review_max_iterations":3}), mock.patch("tara.service.review_video_file",return_value={"status":"passed","score":98,"prompt_match_score":98,"approval_percent":95,"max_iterations":3,"frames_checked":2,"transitions_checked":1,"transitions":[{"frame":1,"score":98,"prompt_match_score":98,"burned_subtitles":False,"text_overlay_evidence":"none visible"}],"anomalies":[],"repair_windows":[]}), mock.patch("tara.service.ensure_selectable_tracks",return_value={"audio_source":"silent_fallback","tracks":[{"codec_type":"video"},{"codec_type":"audio"},{"codec_type":"subtitle"}]}), mock.patch.object(self.service,"_score_video_audio",return_value=(None,{"status":"not_requested"})), mock.patch("tara.media_library.register_generated_file"), mock.patch("tara.service.video_generation_command", side_effect=command_for_project), mock.patch("tara.service.selected_video_model",return_value={"name":"LTX"}), mock.patch("tara.service.subprocess.run"), mock.patch("tara.service.subprocess.Popen", CompletedProcess), mock.patch("tara.service.threading.Thread", ImmediateThread):
            result = self.service.start_video_generation(project["id"])
        job = self.service.video_job(result["job_id"])
        self.assertEqual(job["status"], "complete", job)
        self.assertTrue(Path(job["output_path"]).is_file())
        self.assertEqual(self.service.video_projects.get(project["id"])["status"], "generated")
        self.assertEqual(len(self.service.video_projects.get(project["id"])["manifest"]["exports"]), 1)
        self.assertTrue(self.settings.data["video_generation_validated"])

    def test_video_job_retakes_and_rereviews_high_confidence_temporal_anomaly(self):
        project = self.service.create_video_project({"mode": "script", "prompt": "A fox walking beside a stream", "target_duration": 4})
        invocations=[]

        class CompletedProcess:
            def __init__(self,args,**kwargs):
                self.args=args
                self.stdout=io.StringIO("rendering\n")
                invocations.append(args)
            def wait(self):
                Path(self.args[-1]).write_bytes(b"candidate mp4")
                return 0

        class ImmediateThread:
            def __init__(self,target,args,daemon): self.target,self.args=target,args
            def start(self): self.target(*self.args)

        attention={"status":"attention","model":"qwen3.5:4b","score":72,"approval_percent":95,"frames_checked":97,"frame_count":97,"frame_rate":24,"resolution":{"width":576,"height":320},"transitions_checked":96,
                   "prompt_match_score":72,"transitions":[{"frame":40,"score":72,"prompt_match_score":72,"burned_subtitles":False,"text_overlay_evidence":"none visible","kind":"limb_loss","evidence":"A foreleg disappears."}],
                   "anomalies":[{"frame":40,"score":72,"kind":"limb_loss","evidence":"A foreleg disappears."}],
                   "repair_windows":[{"start_frame":4,"end_frame":8,"start_pixel_frame":31,"end_pixel_frame":63}]}
        passed={"status":"passed","model":"qwen3.5:4b","score":98,"prompt_match_score":98,"approval_percent":95,"frames_checked":97,"frame_count":97,"frame_rate":24,"resolution":{"width":576,"height":320},"transitions_checked":96,"transitions":[{"frame":40,"score":98,"prompt_match_score":98,"burned_subtitles":False,"text_overlay_evidence":"none visible"}],"anomalies":[],"repair_windows":[]}
        def stitch(base,regions,output,*args):
            Path(output).write_bytes(Path(regions[-1]["source_path"]).read_bytes())
        with mock.patch("tara.service.available_ollama_model_info",return_value=[{"name":"qwen3.5:4b","capabilities":["vision"]}]), \
             mock.patch("tara.service.video_generation_command",side_effect=lambda settings, project, output: ["ltx-2-mlx", "--width", "576", "--height", "320", str(output)]), \
             mock.patch("tara.service.selected_video_model",return_value={"name":"LTX"}), \
             mock.patch("tara.service.video_retake_command",side_effect=lambda settings, source, start, end, prompt, output: ["ltx-2-mlx","retake",str(output)]), \
             mock.patch("tara.service.review_video_file",side_effect=[attention,passed,passed]) as reviewer, \
             mock.patch("tara.service.stitch_best_regions",side_effect=stitch), \
             mock.patch("tara.service.ensure_selectable_tracks",return_value={"audio_source":"silent_fallback","tracks":[{"codec_type":"video"},{"codec_type":"audio"},{"codec_type":"subtitle"}]}), \
             mock.patch.object(self.service,"_score_video_audio",return_value=(None,{"status":"not_requested"})), \
             mock.patch("tara.media_library.register_generated_file"), \
             mock.patch("tara.service.subprocess.run"), \
             mock.patch("tara.service.subprocess.Popen",CompletedProcess), \
             mock.patch("tara.service.threading.Thread",ImmediateThread):
            result=self.service.start_video_generation(project["id"])

        job=self.service.video_job(result["job_id"])
        exports=self.service.video_projects.get(project["id"])["manifest"]["exports"]
        self.assertEqual(job["status"],"complete",job)
        self.assertEqual(job["quality_review"]["status"],"repaired")
        self.assertEqual(job["quality_review"]["score"],98)
        self.assertEqual(job["quality_review"]["approval_percent"],95)
        self.assertEqual(job["quality_review"]["max_iterations"],3)
        self.assertEqual(job["quality_review"]["repair_attempts"],1)
        self.assertEqual(job["quality_review"]["final_review"]["status"],"passed")
        self.assertEqual(reviewer.call_count,3)
        self.assertEqual(len(invocations),2)
        self.assertEqual(exports[-1]["quality_review"]["status"],"repaired")
        self.assertTrue(Path(job["output_path"]).is_file())

    def test_video_worker_retains_best_scoring_iteration_instead_of_last(self):
        project=self.service.create_video_project({"mode":"script","prompt":"A fox","target_duration":4})
        process_count=[]
        class SuccessfulProcess:
            def __init__(self,args,**kwargs): self.args=args;self.stdout=io.StringIO("");process_count.append(args)
            def wait(self):
                if "retake" in self.args:
                    Path(self.args[-1]).write_bytes(f"retake-{len(process_count)-1}".encode())
                else:Path(self.args[-1]).write_bytes(b"initial video")
                return 0
        class ImmediateThread:
            def __init__(self,target,args,daemon): self.target,self.args=target,args
            def start(self): self.target(*self.args)
        def assessment(score):
            besting={"frame":16,"score":score,"prompt_match_score":score,"character_score":score,"background_score":score,"burned_subtitles":False,"text_overlay_evidence":"none visible","evidence":"The foreleg changes shape."}
            still_low={"frame":45,"score":65,"prompt_match_score":65,"character_score":65,"background_score":65,"burned_subtitles":False,"text_overlay_evidence":"none visible","evidence":"The tail still merges with grass."}
            return {"status":"attention","model":"qwen3.5:4b","score":min(score,65),"prompt_match_score":score,"approval_percent":95,"frame_rate":24,
                    "frames_checked":97,"frame_count":97,"resolution":{"width":576,"height":320},
                    "transitions_checked":96,"transitions":[besting,still_low],"anomalies":[besting,still_low],
                    "repair_windows":[{"start_frame":1,"end_frame":8,"start_pixel_frame":8,"end_pixel_frame":60}]}
        reviews=[assessment(87),assessment(93),assessment(93),assessment(91),assessment(91)]
        stitched=[]
        def keep_candidate_segment(base,regions,output,*args):
            data=Path(regions[-1]["source_path"]).read_bytes();Path(output).write_bytes(data);stitched.append((str(output),data))
        with mock.patch("tara.service.available_ollama_model_info",return_value=[{"name":"qwen3.5:4b","capabilities":["vision"]}]), \
             mock.patch("tara.service.video_generation_command",side_effect=lambda settings,project,output:["ltx","--width","576","--height","320",str(output)]), \
             mock.patch("tara.service.selected_video_model",return_value={"name":"LTX"}), \
             mock.patch("tara.service.video_retake_command",side_effect=lambda settings,source,start,end,prompt,output:["ltx","retake",str(output)]) as retake, \
             mock.patch("tara.service.review_video_file",side_effect=reviews), \
             mock.patch("tara.service.stitch_best_regions",side_effect=keep_candidate_segment) as stitch, \
             mock.patch("tara.service.ensure_selectable_tracks",return_value={"audio_source":"silent_fallback","tracks":[{"codec_type":"video"},{"codec_type":"audio"},{"codec_type":"subtitle"}]}), \
             mock.patch.object(self.service,"_score_video_audio",return_value=(None,{"status":"not_requested"})), \
             mock.patch("tara.media_library.register_generated_file"), \
             mock.patch("tara.service.subprocess.run"), \
             mock.patch("tara.service.subprocess.Popen",SuccessfulProcess), \
             mock.patch("tara.service.threading.Thread",ImmediateThread):
            started=self.service.start_video_generation(project["id"])
        job=self.service.video_job(started["job_id"])
        self.assertEqual(job["status"],"complete",job)
        self.assertEqual(job["quality_review"]["status"],"attention")
        self.assertEqual(job["quality_review"]["score"],65)
        self.assertEqual(job["quality_review"]["repair_attempts"],3)
        self.assertEqual(len(job["quality_review"]["repair_history"]),3)
        self.assertEqual(retake.call_count,3)
        self.assertEqual(stitch.call_count,1)
        self.assertEqual(stitched[0][1],b"retake-1")
        self.assertEqual([
            next(item["candidate_quality"] for item in history["transition_scores"] if item["frame"]==16)
            for history in job["quality_review"]["repair_history"]
        ],[93,91,91])
        self.assertEqual(job["quality_review"]["best_regions"][0]["iteration"],1)
        self.assertEqual(job["quality_review"]["best_regions"][0]["improved_frames"],[16])
        self.assertEqual(job["quality_review"]["best_regions"][0]["score"],93)
        self.assertEqual(Path(job["output_path"]).read_bytes(),b"retake-1")

    def test_video_worker_obeys_configured_review_iteration_limit(self):
        project=self.service.create_video_project({"mode":"script","prompt":"A child walks away from a sofa","target_duration":4})
        self.settings.data["video_review_max_iterations"]=2
        self.settings.save()
        class SuccessfulProcess:
            def __init__(self,args,**kwargs): self.args=args;self.stdout=io.StringIO("")
            def wait(self): Path(self.args[-1]).write_bytes(b"rendered video");return 0
        class ImmediateThread:
            def __init__(self,target,args,daemon): self.target,self.args=target,args
            def start(self): self.target(*self.args)
        def assessment(score):
            item={"frame":16,"score":score,"prompt_match_score":score,"character_score":score,"background_score":score,"burned_subtitles":False,"text_overlay_evidence":"none visible","evidence":"The sofa moves with the child."}
            return {"status":"attention","model":"qwen3.5:4b","score":score,"prompt_match_score":score,"approval_percent":95,"frame_rate":24,"frames_checked":97,
                    "transitions_checked":96,"transitions":[item],"anomalies":[item],"repair_windows":[{"start_frame":1,"end_frame":5,"start_pixel_frame":8,"end_pixel_frame":40}]}
        with mock.patch("tara.service.available_ollama_model_info",return_value=[{"name":"qwen3.5:4b","capabilities":["vision"]}]), \
             mock.patch("tara.service.video_generation_command",side_effect=lambda settings,project,output:["ltx","--width","576","--height","320",str(output)]), \
             mock.patch("tara.service.selected_video_model",return_value={"name":"LTX"}), \
             mock.patch("tara.service.video_retake_command",side_effect=lambda settings,source,start,end,prompt,output:["ltx","retake",str(output)]) as retake, \
             mock.patch("tara.service.review_video_file",side_effect=[assessment(70),assessment(69),assessment(68)]), \
             mock.patch("tara.service.ensure_selectable_tracks",return_value={"audio_source":"silent_fallback","tracks":[{"codec_type":"video"},{"codec_type":"audio"},{"codec_type":"subtitle"}]}), \
             mock.patch.object(self.service,"_score_video_audio",return_value=(None,{"status":"not_requested"})), \
             mock.patch("tara.media_library.register_generated_file"), \
             mock.patch("tara.service.subprocess.run"), \
             mock.patch("tara.service.subprocess.Popen",SuccessfulProcess), \
             mock.patch("tara.service.threading.Thread",ImmediateThread):
            started=self.service.start_video_generation(project["id"])
        job=self.service.video_job(started["job_id"])
        self.assertIn("quality_review",job,job)
        review=job["quality_review"]
        self.assertEqual(review["max_iterations"],2)
        self.assertEqual(review["repair_attempts"],2)
        self.assertEqual(retake.call_count,2)
        self.assertEqual(review["score"],70)
        self.assertEqual(review["status"],"attention")

    def test_video_job_failure_returns_project_to_draft(self):
        project = self.service.create_video_project({"mode": "script", "prompt": "Short motion", "target_duration": 4})

        class FailedProcess:
            def __init__(self, args, **kwargs): self.stdout = io.StringIO("model failed to load\n")
            def wait(self): return 1

        class ImmediateThread:
            def __init__(self, target, args, daemon): self.target, self.args = target, args
            def start(self): self.target(*self.args)

        with mock.patch("tara.service.video_generation_command", return_value=["ltx-2-mlx", "--width", "576", "--height", "320", str(self.root/"out.mp4")]), mock.patch("tara.service.selected_video_model",return_value={"name":"LTX"}), mock.patch("tara.service.subprocess.Popen", FailedProcess), mock.patch("tara.service.threading.Thread", ImmediateThread):
            result = self.service.start_video_generation(project["id"])
        self.assertEqual(self.service.video_job(result["job_id"])["status"], "failed")
        self.assertEqual(self.service.video_projects.get(project["id"])["status"], "draft")

    def test_video_worker_reports_stdout_progress(self):
        project = self.service.create_video_project({"mode": "script", "prompt": "Short motion"})

        class CompletedProcess:
            stdout = io.StringIO("\nloading weights\n")
            def __init__(self, args, **kwargs): pass
            def wait(self):
                Path(output_path[0]).write_bytes(b"fake mp4")
                return 0

        output_path = []
        class ImmediateThread:
            def __init__(self, target, args, daemon): self.target, self.args = target, args
            def start(self):
                output_path.append(self.args[2])
                self.target(*self.args)

        with mock.patch("tara.service.video_generation_command", return_value=["ltx-2-mlx", "--width", "576", "--height", "320", str(self.root/"out.mp4")]), mock.patch("tara.service.selected_video_model",return_value={"name":"LTX"}), mock.patch("tara.service.available_ollama_model_info",return_value=[]), mock.patch("tara.service.subprocess.Popen", CompletedProcess), mock.patch("tara.service.threading.Thread", ImmediateThread):
            result = self.service.start_video_generation(project["id"])
        self.assertIn("progress", self.service.video_job(result["job_id"]))

    def test_video_worker_skips_updates_when_job_expires_during_stream(self):
        project = self.service.create_video_project({"mode": "script", "prompt": "Short motion"})

        class ExpiringJobs(dict):
            expired_id = ""
            hidden_checks = 0
            def __contains__(self, key):
                if key == self.expired_id and self.hidden_checks:
                    self.hidden_checks -= 1
                    return False
                return super().__contains__(key)

        jobs = ExpiringJobs()
        self.service.video_jobs = jobs

        class FailedProcess:
            def __init__(self, args, **kwargs): self.stdout = io.StringIO("render failed\n")
            def wait(self): return 1

        class ImmediateThread:
            def __init__(self, target, args, daemon): self.target, self.args = target, args
            def start(self):
                jobs.expired_id = next(iter(jobs))
                jobs.hidden_checks = 2
                self.target(*self.args)

        with mock.patch("tara.service.video_generation_command", return_value=["ltx-2-mlx", "--width", "576", "--height", "320", str(self.root/"out.mp4")]), mock.patch("tara.service.selected_video_model",return_value={"name":"LTX"}), mock.patch("tara.service.subprocess.Popen", FailedProcess), mock.patch("tara.service.threading.Thread", ImmediateThread):
            result = self.service.start_video_generation(project["id"])
        self.assertEqual(jobs[result["job_id"]]["status"], "running")
        self.assertEqual(self.service.video_projects.get(project["id"])["status"], "draft")


if __name__ == "__main__":
    unittest.main()
