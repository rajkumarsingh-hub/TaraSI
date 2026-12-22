import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

from tara.ltx_session import GiB, resident_budget
from tara.ltx_speed import measured_dtype
from tara.ltx_parallel import render_independent
from tara.scene_assembly import assemble_scene_clips
from tara.video_segments import relay_video_segments


class LtxOptimizationTests(unittest.TestCase):
    def test_resident_budget_requires_real_weights_and_headroom(self):
        with tempfile.TemporaryDirectory() as directory:
            model = Path(directory)
            command = ["/bin/ltx-2-mlx", "generate", "--distilled", "--model", str(model)]
            self.assertFalse(resident_budget(command, (64 * GiB, 60 * GiB)))
            (model / "transformer-distilled.safetensors").write_bytes(b"x" * 1024)
            self.assertFalse(resident_budget(command, (24 * GiB, 12 * GiB)))
            self.assertTrue(resident_budget(command, (64 * GiB, 56 * GiB)))

    def test_precision_needs_matching_approved_faster_profile(self):
        with tempfile.TemporaryDirectory() as directory, patch("tara.ltx_speed.speed_key", return_value="key"):
            path = Path(directory) / "ltx-speed-profile.json"
            profile = dict(key="key", approved=True, dtype="float16", speed_gain_percent=-4)
            path.write_text(json.dumps(profile))
            self.assertIsNone(measured_dtype("cli", "model", directory))
            profile["speed_gain_percent"] = 8
            path.write_text(json.dumps(profile))
            self.assertEqual(measured_dtype("cli", "model", directory), "float16")
            profile["key"] = "old"
            path.write_text(json.dumps(profile))
            self.assertIsNone(measured_dtype("cli", "model", directory))

    def test_relay_groups_only_silent_planned_scenes(self):
        shots = [{"id": str(i), "scene_id": str(i), "start_seconds": i * 4,
                  "end_seconds": (i + 1) * 4, "action": f"Action {i}",
                  "environment": f"Room {i}"} for i in range(2)]
        project = {"prompt": "story", "target_duration": 8, "frame_rate": 24,
                   "manifest": {"story_plan": {"shots": shots}}}
        grouped = list(relay_video_segments(project, True))
        self.assertEqual(len(grouped), 1)
        self.assertEqual(len(grouped[0][2]["relay_segments"]), 2)
        project["manifest"]["lip_synced_requested"] = True
        self.assertEqual(len(list(relay_video_segments(project, True))), 2)

    def test_compatible_assembly_copies_video(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            paths = [root / f"{i}.mp4" for i in range(2)]
            for path in paths:
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi",
                    "-i", "color=c=red:s=64x64:r=24", "-frames:v", "24", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(path)], check=True)
            result = assemble_scene_clips(
                [{"path": p, "start_frame": i * 24, "end_frame_exclusive": (i + 1) * 24}
                 for i, p in enumerate(paths)], root / "out.mp4", 48, 24, 64, 64)
            self.assertEqual(result["assembly"], "stream_copy")

    def test_parallel_requires_measured_headroom(self):
        with tempfile.TemporaryDirectory() as directory:
            commands = [["ltx-2-mlx", "generate", "--output", str(Path(directory) / f"{i}.mp4")]
                        for i in range(3)]
            class Process:
                def __init__(self, command, **kwargs):
                    Path(command[-1]).write_bytes(b"video")
                def poll(self):
                    return 0
            class Telemetry:
                def __enter__(self): return self
                def __exit__(self, *args): pass
                def wrap(self, command): return command, None
                def sample(self, *args, **kwargs): return None
            with patch("tara.ltx_parallel.MlxTelemetry", Telemetry), \
                 patch("tara.ltx_parallel.subprocess.Popen", Process), \
                 patch("tara.ltx_parallel.time.sleep"):
                self.assertEqual(render_independent(commands, ".", lambda: None, lambda *args: None), {0})

    def test_parallel_admits_second_only_with_measurements(self):
        with tempfile.TemporaryDirectory() as directory:
            commands = [["ltx-2-mlx", "generate", "--output", str(Path(directory) / f"{i}.mp4")]
                        for i in range(3)]
            processes = []
            class Process:
                def __init__(self, command, **kwargs):
                    self.polls = 0
                    self.index = len(processes)
                    self.was_concurrent = any(p.polls < 2 for p in processes)
                    processes.append(self)
                    Path(command[-1]).write_bytes(b"video")
                def poll(self):
                    self.polls += 1
                    return 0 if self.index == 0 or self.polls >= 2 else None
            class Telemetry:
                def __enter__(self): return self
                def __exit__(self, *args): pass
                def wrap(self, command): return command, "sample"
                def sample(self, *args, **kwargs):
                    return dict(active_bytes=GiB, peak_bytes=GiB, cache_bytes=0,
                                recommended_bytes=64 * GiB)
            with patch("tara.ltx_parallel.MlxTelemetry", Telemetry), \
                 patch("tara.ltx_parallel.subprocess.Popen", Process), \
                 patch("tara.ltx_parallel._review_memory_snapshot", return_value=(128 * GiB, 100 * GiB)), \
                 patch("tara.ltx_parallel.time.sleep"):
                self.assertEqual(render_independent(commands, ".", lambda: None, lambda *args: None), {0, 1, 2})
            self.assertTrue(processes[2].was_concurrent)

    def test_resident_worker_reuses_pipeline_and_releases_decoders(self):
        spec = importlib.util.spec_from_file_location("resident", Path(__file__).resolve().parents[1] /
                                                     "scripts/ltx_resident_worker.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        calls = []
        class FakePipe:
            def __init__(self, **kwargs):
                self.low_memory = True
                self.dit = object()
                calls.append(("init", kwargs))
            def generate_two_stage(self, **kwargs):
                calls.append(("generate", self.dit))
                return "video", "audio"
            def _load_decoders(self):
                pass
            def _decode_and_save_video(self, *args, **kwargs):
                self.assert_resident = not self.low_memory and self.dit is not None
                calls.append(("decode", self.assert_resident))
        args = types.SimpleNamespace(command="generate", distilled=True, dfr=False, lora=None,
            negative_prompt=None, num_generated_keyframes=0, enable_teacache=False, model="m",
            gemma="g", no_audio=True, prompt="p", height=320, width=320, frame_rate=24,
            seed=1, images=None, output="out", segments=None)
        cli = types.SimpleNamespace(_build_parser=lambda: types.SimpleNamespace(parse_args=lambda _: args),
            _build_stepwise=lambda _: None, _resolve_num_frames_arg=lambda _: 17)
        mods = {"ltx_pipelines_mlx": types.SimpleNamespace(cli=cli),
                "ltx_pipelines_mlx.distilled": types.SimpleNamespace(DistilledPipeline=FakePipe),
                "ltx_core_mlx.utils.memory": types.SimpleNamespace(aggressive_cleanup=lambda: None)}
        with patch.dict(sys.modules, mods):
            worker = module.ResidentRenderer()
            worker.render([])
            worker.render([])
        self.assertEqual(sum(c[0] == "init" for c in calls), 1)
        self.assertIs(calls[1][1], calls[3][1])
        self.assertTrue(all(c[1] for c in calls if c[0] == "decode"))
        self.assertTrue(worker.pipe.low_memory)


if __name__ == "__main__":
    unittest.main()
