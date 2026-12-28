import os, tempfile, unittest
from pathlib import Path
from unittest import mock
import tara.character_video as cv

class LipdubTests(unittest.TestCase):
    def test_command_shape(self):
        cmd = cv.build_lipdub_command("python", {"model_path": "/m25"}, 4100, 576, 1024,
                                      "out.mp4", "speaking", "ref.mp4", "/lora.safetensors",
                                      pack="/m23", gemma="/gemma")
        self.assertIn("lipdub", cmd)
        self.assertEqual(cmd[cmd.index("--model")+1], "/m23")
        self.assertEqual(cmd[cmd.index("--gemma")+1], "/gemma")
        self.assertEqual(cmd.count("--lora"), 1)
        self.assertNotIn("--frames", cmd); self.assertNotIn("--frame-rate", cmd)
        self.assertNotIn("--audio", cmd); self.assertNotIn("--distilled", cmd)
    def test_lora_discovery(self):
        with tempfile.TemporaryDirectory() as d:
            lora = Path(d)/"ltx-2.3-22b-ic-lora-lipdub-0.9.safetensors"; lora.write_bytes(b"x")
            self.assertEqual(cv.lipdub_lora_path({"model_path": d}), lora)
            self.assertIsNone(cv.lipdub_lora_path({"model_path": "/nonexistent-xyz"}))
    def test_pack_requires_23_and_gemma(self):
        with tempfile.TemporaryDirectory() as d:
            pack=Path(d)/"pack"; gemma=Path(d)/"gemma"; pack.mkdir(); gemma.mkdir()
            got=cv.lipdub_model_pack({"lipdub_model_path":str(pack),"lipdub_gemma_path":str(gemma)})
            self.assertEqual(got,(pack,gemma))
            self.assertEqual(cv.lipdub_model_pack({"lipdub_model_path":str(pack)}),(None,None)) if not (cv.DATA_DIR/"models"/"gemma-3-12b-it-4bit").is_dir() else None
    def test_prompt_no_dialogue(self):
        p=cv.build_lipdub_prompt({"name":"Aryan","age":11,"gender":"male"})
        self.assertIn("speaking",p); self.assertNotIn("Hi friends",p)
    def test_dimensions_capped_to_24gb_box(self):
        self.assertEqual(cv.lipdub_dimensions(576,1024),(448,768))
        self.assertEqual(cv.lipdub_dimensions(576,1024,384,640),(384,640))
        self.assertEqual(cv.lipdub_dimensions(320,576),(320,576))
        w,h=cv.lipdub_dimensions(1024,576); self.assertEqual((w%64,h%64),(0,0))
    def test_padded_frames_on_latent_grid(self):
        self.assertEqual(cv.lipdub_padded_frames(95),97)
        self.assertEqual(cv.lipdub_padded_frames(97),97)
        self.assertEqual(cv.lipdub_padded_frames(89),89)
        self.assertEqual(cv.lipdub_padded_frames(1),1)
    def test_error_summary_keeps_exception_line(self):
        exc=RuntimeError("  ^^^^^^\n  File \"x/block_streaming.py\", line 1\nRuntimeError: [METAL] GPU Timeout")
        self.assertEqual(cv.error_summary(exc),"RuntimeError: [METAL] GPU Timeout")
    def test_low_ram_flag_optional(self):
        cmd=cv.build_lipdub_command("python",{"model_path":"/m"},1,448,768,"o.mp4","p","r.mp4","/l.safetensors",low_ram=False)
        self.assertNotIn("--low-ram",cmd)
        cmd=cv.build_lipdub_command("python",{"model_path":"/m"},1,448,768,"o.mp4","p","r.mp4","/l.safetensors")
        self.assertIn("--low-ram",cmd)
if __name__=="__main__": unittest.main()

class GpuMemoryLadderTests(unittest.TestCase):
    def test_24gb_starts_capped_and_shrinks(self):
        self.assertEqual(cv.render_dimension_ladder(576, 1024, 24 * 1024**3),
                         [(448, 768), (384, 640), (320, 576)])
    def test_oom_error_detected(self):
        self.assertTrue(cv.is_gpu_memory_error(
            "METAL Command buffer execution failed: Insufficient Memory "
            "(00000008:kIOGPUCommandBufferCallbackErrorOutOfMemory)"))
