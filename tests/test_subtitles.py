import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tara.subtitles import validate_srt, write_srt_sidecar
from tara.video import _without_caption_instructions, build_subtitle_track, subtitle_track_score
from tara.video_tracks import ensure_selectable_tracks, probe_tracks


class SubtitleTests(unittest.TestCase):
    def test_legacy_vtt_normalizes_to_srt(self):
        vtt = "WEBVTT\n\n00:00:01.000 --> 00:00:02.500\nHello.\n"
        expected = "1\n00:00:01,000 --> 00:00:02,500\nHello.\n"
        self.assertEqual(validate_srt(vtt), expected)
        self.assertEqual(validate_srt(expected), expected)
        self.assertEqual(validate_srt("WEBVTT\n\n"), "")
        for invalid in ("not subtitles", "1\n00:00:02,000 --> 00:00:01,000\nHi",
                        "1\n00:00:00,000 --> 00:00:01,000\n"):
            with self.assertRaises(ValueError):
                validate_srt(invalid)

    def test_build_and_score_srt_and_remove_caption_instructions(self):
        project = {"target_duration": 5, "manifest": {"narration_requested": True,
                   "story_plan": {"narration": [{"time_seconds": 1, "text": "A crow drank."}]}}}
        track = build_subtitle_track(project)
        self.assertTrue(track.startswith("1\n00:00:01,000"))
        self.assertEqual(subtitle_track_score(project, track), 100)
        prompt = _without_caption_instructions("A crow flies. Burn subtitles on screen.\n\nSubtitles:\nHello\n\nCamera: wide")
        self.assertIn("A crow flies.", prompt)
        self.assertNotIn("Hello", prompt)
        self.assertNotIn("Burn subtitles", prompt)
        self.assertIn("Camera: wide", prompt)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_mp4_mux_preserves_pixels_and_sidecar_is_switchable(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "clip.mp4"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=64x64:r=24",
                            "-frames:v", "24", "-c:v", "libx264", str(video)], check=True)
            def pixels():
                return subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-map", "0:v:0",
                                       "-f", "framemd5", "-"], capture_output=True, check=True).stdout
            before = pixels()
            track = "1\n00:00:00,000 --> 00:00:00,800\nHello there.\n"
            result = ensure_selectable_tracks(video, track)
            sidecar = Path(write_srt_sidecar(video, track))
            self.assertEqual(sidecar.suffix, ".srt")
            self.assertEqual(sidecar.read_text(), track)
            self.assertEqual(result["subtitle_source"], "embedded")
            self.assertEqual(pixels(), before)
            probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s:0",
                                    "-show_entries", "stream=codec_name:stream_disposition=default",
                                    "-of", "json", str(video)], capture_output=True, text=True, check=True)
            import json
            stream = json.loads(probe.stdout)["streams"][0]
            self.assertEqual(stream["codec_name"], "mov_text")
            self.assertEqual(stream["disposition"]["default"], 0)
            ensure_selectable_tracks(video, None)
            self.assertFalse(any(s["codec_type"] == "subtitle" for s in probe_tracks(video)))
            self.assertEqual(pixels(), before)


if __name__ == "__main__":
    unittest.main()
