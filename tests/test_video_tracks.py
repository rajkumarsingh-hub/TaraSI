import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tara import video_tracks
from tara.video_tracks import VideoTrackError, ensure_selectable_tracks, probe_tracks


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is required")
class EmbeddedVideoTrackTests(unittest.TestCase):
    def make_video(self, path: Path, with_audio: bool = False) -> None:
        command = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=blue:s=320x240:d=1:r=24"]
        if with_audio:
            command.extend(["-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-map", "0:v:0", "-map", "1:a:0"])
        else:
            command.append("-an")
        command.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p"])
        if with_audio:
            command.extend(["-c:a", "aac"])
        command.extend(["-y", str(path)])
        subprocess.run(command, check=True, capture_output=True)

    def test_muxes_all_three_selectable_tracks_into_one_mp4_with_silent_fallback(self):
        with tempfile.TemporaryDirectory() as temporary:
            video = Path(temporary) / "clip.mp4"
            self.make_video(video)
            result = ensure_selectable_tracks(video, "1\n00:00:00,000 --> 00:00:00,800\nHello.\n")
            self.assertEqual(result["audio_source"], "silent_fallback")
            self.assertEqual({row["codec_type"] for row in probe_tracks(video)}, {"video", "audio", "subtitle"})
            self.assertFalse(video.with_suffix(".vtt").exists())
            self.assertEqual(sorted(path.name for path in Path(temporary).iterdir()), ["clip.mp4"])

    def test_preserves_rendered_audio_and_embeds_caption_cues(self):
        with tempfile.TemporaryDirectory() as temporary:
            video = Path(temporary) / "clip.mp4"
            self.make_video(video, with_audio=True)
            result = ensure_selectable_tracks(video, "WEBVTT\n\n00:00:00.000 --> 00:00:00.800\nHello there.\n")
            self.assertEqual(result["audio_source"], "rendered")
            tracks = probe_tracks(video)
            self.assertEqual([row["codec_type"] for row in tracks].count("audio"), 1)
            self.assertEqual([row["codec_type"] for row in tracks].count("subtitle"), 1)

    def test_invalid_vtt_or_video_fails_without_replacing_original(self):
        with tempfile.TemporaryDirectory() as temporary:
            video = Path(temporary) / "clip.mp4"
            self.make_video(video)
            original = video.read_bytes()
            with self.assertRaisesRegex(VideoTrackError, "SRT"):
                ensure_selectable_tracks(video, "not a subtitle file")
            self.assertEqual(video.read_bytes(), original)

    def test_track_verification_rejects_missing_tools_malformed_media_and_incomplete_outputs(self):
        with tempfile.TemporaryDirectory() as temporary:
            video=Path(temporary)/"clip.mp4";video.write_bytes(b"source")
            with mock.patch("tara.video_tracks.shutil.which",return_value=None):
                with self.assertRaisesRegex(VideoTrackError,"FFprobe is required"):
                    probe_tracks(video)
                with self.assertRaisesRegex(VideoTrackError,"FFmpeg and a rendered video"):
                    ensure_selectable_tracks(video,"WEBVTT\\n")
            with mock.patch("tara.video_tracks.shutil.which",return_value="ffprobe"), mock.patch("tara.video_tracks.subprocess.run",return_value=mock.Mock(stdout="bad json")):
                with self.assertRaisesRegex(VideoTrackError,"Unable to inspect MP4"):
                    probe_tracks(video)
            with mock.patch("tara.video_tracks.shutil.which",return_value="ffmpeg"), mock.patch("tara.video_tracks.probe_tracks",return_value=[]):
                with self.assertRaisesRegex(VideoTrackError,"no video track"):
                    ensure_selectable_tracks(video,"WEBVTT\\n")
            with mock.patch("tara.video_tracks.shutil.which",return_value="ffmpeg"), mock.patch("tara.video_tracks.probe_tracks",return_value=[{"codec_type":"video"}]), mock.patch("tara.video_tracks.subprocess.run",return_value=mock.Mock(stdout='{"format":{"duration":"0"}}')):
                with self.assertRaisesRegex(VideoTrackError,"no measurable duration"):
                    ensure_selectable_tracks(video,"WEBVTT\\n")
            probe_results=[[{"codec_type":"video"}],[{"codec_type":"video"}]]
            def fake_run(args,**kwargs):
                if args[0]=="ffprobe":return mock.Mock(stdout='{"format":{"duration":"1"}}')
                return mock.Mock(stdout="")
            with mock.patch("tara.video_tracks.shutil.which",side_effect=lambda name: "ffmpeg" if name=="ffmpeg" else "ffprobe"), mock.patch("tara.video_tracks.probe_tracks",side_effect=probe_results), mock.patch("tara.video_tracks.subprocess.run",side_effect=fake_run):
                with self.assertRaisesRegex(VideoTrackError,"missing required selectable"):
                    ensure_selectable_tracks(video,"WEBVTT\\n")

