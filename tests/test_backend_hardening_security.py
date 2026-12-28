"""Backend hardening: loopback endpoints, generic 500s, log rotation, voice temp files."""

import json
import os
import stat
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tara import diagnostics, voice as voice_module
from tara.config import Settings
from tara.voice import Voice, audio_device_index


def _settings(data):
    return Settings(Path("config.json"), data)


class LoopbackValidationTests(unittest.TestCase):
    def test_loopback_endpoints_accepted(self):
        for url in (
            "http://127.0.0.1:11434",
            "http://127.0.0.1:11434/",
            "http://localhost:11434",
            "http://[::1]:11434",
            "http://127.0.0.2:11434",
        ):
            with self.subTest(url=url):
                self.assertEqual(_settings({"ollama_host": url}).ollama_host, url.rstrip("/"))
                self.assertEqual(_settings({"image_generation_url": url}).image_generation_url, url.rstrip("/"))

    def test_defaults_are_loopback(self):
        settings = _settings({})
        self.assertEqual(settings.ollama_host, "http://127.0.0.1:11434")
        self.assertEqual(settings.image_generation_url, "http://127.0.0.1:7860")

    def test_non_loopback_endpoints_rejected(self):
        for url in (
            "http://example.com:11434",
            "http://192.168.1.5:11434",
            "http://10.0.0.5:7860",
            "http://0.0.0.0:11434",
            "https://127.0.0.1:11434",
            "http://user:password@127.0.0.1:11434",
            "http://127.0.0.1:11434/api",
            "127.0.0.1:11434",
            "http://127.0.0.1:notaport",
            "http://localhost.evil.example:11434",
        ):
            with self.subTest(url=url):
                with self.assertRaisesRegex(ValueError, "loopback"):
                    _ = _settings({"ollama_host": url}).ollama_host
                with self.assertRaisesRegex(ValueError, "loopback"):
                    _ = _settings({"image_generation_url": url}).image_generation_url


class DiagnosticsRotationTests(unittest.TestCase):
    def test_rotation_keeps_one_backup_with_private_permissions_and_redaction(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with mock.patch.object(diagnostics, "DATA_DIR", root), \
                    mock.patch.object(diagnostics, "_MAX_DIAGNOSTICS_BYTES", 400):
                diagnostics.log_event("test", "op", "first", detail="x" * 200)
                diagnostics.log_event("test", "op", "second", detail="token=supersecretvalue")
                diagnostics.log_event("test", "op", "third", detail="y" * 200)
            live = root / "diagnostics.jsonl"
            backup = root / "diagnostics.jsonl.1"
            self.assertTrue(live.exists())
            self.assertTrue(backup.exists())
            for path in (live, backup):
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                for line in path.read_text().splitlines():
                    json.loads(line)  # every retained line is intact JSON
            combined = live.read_text() + backup.read_text()
            self.assertNotIn("supersecretvalue", combined)
            self.assertIn("[redacted]", combined)

    def test_concurrent_writes_do_not_corrupt_lines(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with mock.patch.object(diagnostics, "DATA_DIR", root):
                threads = [
                    threading.Thread(target=diagnostics.log_event, args=("test", "op", f"event-{i}"))
                    for i in range(20)
                ]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
            lines = (root / "diagnostics.jsonl").read_text().splitlines()
            self.assertEqual(len(lines), 20)
            for line in lines:
                json.loads(line)


class WebappInternalErrorTests(unittest.TestCase):
    def test_internal_error_payload_is_generic_and_logged(self):
        try:
            from tara import webapp
        except Exception as exc:  # heavy optional deps unavailable in some envs
            self.skipTest(f"webapp not importable here: {exc}")
        secret = "sensitive /Users/example/private detail"
        with mock.patch.object(webapp, "log_exception") as logged:
            payload = webapp._internal_error(RuntimeError(secret), "unit")
        self.assertEqual(payload, {"error": webapp.GENERIC_INTERNAL_ERROR})
        self.assertNotIn(secret, json.dumps(payload))
        logged.assert_called_once()
        self.assertEqual(logged.call_args.args[:2], ("webapp", "unit"))

    def test_no_500_response_leaks_exception_text_and_handler_has_timeout(self):
        source = (Path(voice_module.__file__).with_name("webapp.py")).read_text()
        self.assertNotIn('_json(500, {"error": str(exc)})', source)
        self.assertNotIn('_json(500, {"error": detail})', source)
        self.assertIn("timeout = 60", source)


class VoiceHardeningTests(unittest.TestCase):
    def test_listen_uses_unique_temp_file_and_unlinks_it(self):
        captured = {}

        class FakeProcess:
            def __init__(self, command, **_kwargs):
                captured["wav"] = Path(command[-1])
                captured["wav"].write_bytes(b"x" * 2048)
                self.stderr = iter(["silence_start: 1.0\n"])
                self._polls = iter([None, 0, 0, 0])

            def poll(self):
                return next(self._polls, 0)

            def wait(self, timeout=None):
                time.sleep(0.05)  # let the silence watcher run
                return 0

            def send_signal(self, _signal):
                pass

        voice = Voice("Tara", 178)
        with tempfile.TemporaryDirectory() as temp:
            with mock.patch.object(voice_module, "DATA_DIR", Path(temp)), \
                    mock.patch.object(voice_module, "ffmpeg_executable", return_value="ffmpeg"), \
                    mock.patch.object(voice_module, "audio_device_index", return_value="0"), \
                    mock.patch.object(voice_module.subprocess, "Popen", FakeProcess), \
                    mock.patch.object(Voice, "transcribe", return_value="hello") as transcribe, \
                    mock.patch("builtins.print"):
                self.assertEqual(voice.listen(), "hello")
            transcribe.assert_called_once()
            self.assertNotEqual(captured["wav"].name, "last-utterance.wav")
            self.assertTrue(captured["wav"].name.startswith("tara-utterance-"))
            self.assertFalse(captured["wav"].exists())

    def test_audio_device_probe_timeout_returns_none(self):
        with mock.patch.object(
            voice_module.subprocess, "run",
            side_effect=subprocess.TimeoutExpired("ffmpeg", 10),
        ):
            self.assertIsNone(audio_device_index("ffmpeg"))

    def test_swiftc_timeout_is_reported_not_raised(self):
        scripts = Path(voice_module.__file__).resolve().parent.parent / "scripts"
        if not (scripts / "transcribe.swift").exists():
            self.skipTest("transcribe.swift not present in this checkout")
        voice = Voice("Tara", 178)
        with tempfile.TemporaryDirectory() as temp:
            with mock.patch.object(voice_module, "DATA_DIR", Path(temp)), \
                    mock.patch.object(voice_module.shutil, "which", return_value="/usr/bin/swiftc"), \
                    mock.patch.object(
                        voice_module.subprocess, "run",
                        side_effect=subprocess.TimeoutExpired("swiftc", 120),
                    ) as run, \
                    mock.patch("builtins.print"):
                self.assertIsNone(voice._ensure_transcriber())
            self.assertIn("timed out", voice.last_error)
            self.assertEqual(run.call_args.kwargs.get("timeout"), 120)


if __name__ == "__main__":
    unittest.main()
