import io
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tara.voice import Voice, audio_device_index, ffmpeg_executable, for_speech, installed_macos_voices, say_executable


class VoiceTests(unittest.TestCase):
    def test_voice_facade_delegates_to_injected_speech_providers(self):
        class Recognizer:
            def __init__(self): self.calls = []
            def transcribe(self, wav, locale="en-US"):
                self.calls.append((wav, locale)); return "recognized"
        class Synthesizer:
            def __init__(self): self.calls = []
            def speak(self, text, cancel_event=None): self.calls.append((text, cancel_event))
        recognizer, synthesizer = Recognizer(), Synthesizer()
        voice = Voice("test", 170, recognizer=recognizer, synthesizer=synthesizer)
        cancel = threading.Event()
        wav = Path("sample.wav")
        self.assertEqual(voice.transcribe(wav, "fr-FR"), "recognized")
        voice.speak("hello", cancel)
        self.assertEqual(recognizer.calls, [(wav, "fr-FR")])
        self.assertEqual(synthesizer.calls, [("hello", cancel)])

    def test_for_speech_removes_markdown_and_hidden_commands(self):
        self.assertEqual(for_speech(" **Hello**  there [[tool: secret]]\n next"),"Hello there\n next")
        self.assertEqual(for_speech("   "),"")

    def test_audio_device_picker_skips_virtual_devices_and_handles_missing_tools(self):
        with mock.patch("tara.voice.subprocess.run",return_value=mock.Mock(stderr="audio devices:\n[0] BlackHole\n[1] Aggregate Device\n[2] MacBook Pro Microphone")):
            self.assertEqual(audio_device_index("ffmpeg"),"2")
        with mock.patch("tara.voice.ffmpeg_executable",return_value=None):
            self.assertIsNone(audio_device_index())
        with mock.patch("tara.voice.subprocess.run",return_value=mock.Mock(stderr="audio devices:\n[0] BlackHole")):
            self.assertIsNone(audio_device_index("ffmpeg"))

    def test_ffmpeg_and_say_resolution_use_path_then_macos_fallback(self):
        with mock.patch("tara.voice.shutil.which",return_value="/custom/ffmpeg"):
            self.assertEqual(ffmpeg_executable(),"/custom/ffmpeg")
        with mock.patch("tara.voice.shutil.which",return_value=None), mock.patch("tara.voice.Path.is_file",return_value=True):
            self.assertEqual(ffmpeg_executable(),"/opt/homebrew/bin/ffmpeg")
            self.assertEqual(say_executable(),"/usr/bin/say")
        with mock.patch("tara.voice.shutil.which",return_value=None), mock.patch("tara.voice.Path.is_file",return_value=False):
            self.assertIsNone(ffmpeg_executable())
            self.assertIsNone(say_executable())

    def test_installed_voice_parser_accepts_localized_names_and_sorts(self):
        with mock.patch("tara.voice.say_executable",return_value="say"), mock.patch("tara.voice.subprocess.run",return_value=mock.Mock(stdout="Zara en-IN # Hello\nAlex (Enhanced) en-US # Hi\ninvalid line\nZara en-GB # Duplicate")):
            voices=installed_macos_voices()
        self.assertEqual([voice["name"] for voice in voices],["Zara","Alex (Enhanced)"])
        self.assertEqual(voices[0]["type"],"macos_tts")
        with mock.patch("tara.voice.say_executable",return_value=None):
            self.assertEqual(installed_macos_voices(),[])

    def test_speak_skips_empty_text_and_waits_for_platform_speech(self):
        voice=Voice("Tara",178)
        with mock.patch("tara.voice.say_executable",return_value=None), mock.patch("builtins.print") as output:
            voice.speak("**hello**")
            voice.speak("[[tool]]")
        output.assert_called_once_with("hello")
        process=mock.Mock();process.poll.return_value=0;process.returncode=0;process.communicate.return_value=(b"",b"")
        with mock.patch("tara.voice.say_executable",return_value="say"), mock.patch("tara.voice.subprocess.Popen",return_value=process) as popen:
            voice.speak("Hello")
        popen.assert_called_once()
        process.communicate.assert_called_once()
        process.wait.assert_not_called()

    def test_speak_cancel_terminates_then_kills_timed_out_process(self):
        cancel=threading.Event();cancel.set();process=mock.Mock();process.poll.return_value=None
        process.wait.side_effect=[__import__("subprocess").TimeoutExpired("say",1),None]
        with mock.patch("tara.voice.say_executable",return_value="say"), mock.patch("tara.voice.subprocess.Popen",return_value=process):
            Voice("Tara",178).speak("Hello",cancel)
        process.terminate.assert_called_once();process.kill.assert_called_once()

    def test_transcribe_reads_and_cleans_success_error_and_empty_results(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);app=root/"TaraTranscriber.app";binary=app/"Contents"/"MacOS"/"transcribe";binary.parent.mkdir(parents=True);binary.touch()
            wav=root/"input.wav";wav.touch();voice=Voice("Tara",178);voice._transcriber=binary
            def run(command,**_kwargs):Path(command[command.index("--args")+2]).write_text("Recognized words")
            with mock.patch("tara.voice.subprocess.run",side_effect=run):
                self.assertEqual(voice.transcribe(wav),"Recognized words")
            self.assertFalse(wav.with_suffix(".transcript.txt").exists())
            def error_run(command,**_kwargs):Path(command[command.index("--args")+2]).write_text("ERROR: not recognized")
            with mock.patch("tara.voice.subprocess.run",side_effect=error_run),mock.patch("builtins.print") as output:
                self.assertEqual(voice.transcribe(wav),"")
                output.assert_called_once_with("not recognized", file=__import__("sys").stderr)
            with mock.patch("tara.voice.subprocess.run",return_value=mock.Mock(stderr="failed")),mock.patch("builtins.print") as output:
                self.assertEqual(voice.transcribe(wav),"")
                output.assert_called_once_with("failed", file=__import__("sys").stderr)

    def test_transcriber_reports_unavailable_compiler_or_resources(self):
        voice=Voice("Tara",178)
        with mock.patch("tara.voice.shutil.which",return_value=None),mock.patch("builtins.print"):
            self.assertIsNone(voice._ensure_transcriber())


if __name__=="__main__":unittest.main()
