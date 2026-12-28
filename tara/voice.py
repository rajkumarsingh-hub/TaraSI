"""Microphone input and a young male speaking voice."""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

from tara.config import DATA_DIR
from tara.diagnostics import log_event, log_exception
from tara.speech_providers import SpeechRecognitionProvider, SpeechSynthesisProvider

MARKDOWN = re.compile(r"[`*_#>]")
SPEECH_COMMAND = re.compile(r"\[\[.*?\]\]")


class _MacOSSpeechRecognitionProvider:
    """Apple Speech/SFSpeechRecognizer adapter, retaining its on-device setup."""

    def __init__(self, owner: "Voice"):
        self.owner = owner

    def transcribe(self, wav: Path, locale: str = "en-US") -> str:
        return self.owner._transcribe_macos(wav, locale)


class _MacOSSpeechSynthesisProvider:
    """macOS `say` adapter."""

    def __init__(self, owner: "Voice"):
        self.owner = owner

    def speak(self, text: str, cancel_event: threading.Event | None = None) -> None:
        self.owner._speak_macos(text, cancel_event)


class Voice:
    def __init__(
        self,
        voice: str,
        rate: int,
        *,
        recognizer: SpeechRecognitionProvider | None = None,
        synthesizer: SpeechSynthesisProvider | None = None,
    ):
        self.voice = voice
        self.rate = rate
        self._transcriber: Path | None = None
        self.last_error = ""
        self.recognizer = recognizer or _MacOSSpeechRecognitionProvider(self)
        self.synthesizer = synthesizer or _MacOSSpeechSynthesisProvider(self)

    def speak(self, text: str, cancel_event: threading.Event | None = None) -> None:
        self.synthesizer.speak(text, cancel_event)

    def _speak_macos(self, text: str, cancel_event: threading.Event | None = None) -> None:
        spoken = for_speech(text)
        if not spoken:
            return
        say = say_executable()
        if not say:
            print(spoken)
            return
        process = subprocess.Popen(
            [say, "-v", self.voice, "-r", str(self.rate), spoken],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
        )
        if cancel_event is None:
            _stdout, stderr = process.communicate()
        else:
            while process.poll() is None:
                if cancel_event.wait(0.05):
                    process.terminate()
                    try:
                        process.wait(timeout=1)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                    process.communicate()
                    return
            _stdout, stderr = process.communicate()
        if process.returncode:
            detail = (stderr or "").strip()
            raise RuntimeError(detail or f"macOS speech synthesis exited with code {process.returncode}.")

    def listen(
        self,
        verify: Callable[[Path], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> str:
        """Record one utterance, stopping after speech is followed by silence.

        Audio goes to a unique 0600 temp file (never a fixed, predictable
        path) and is unlinked as soon as transcription returns, so mic
        recordings do not persist on disk.
        """
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
            fd, name = tempfile.mkstemp(prefix="tara-utterance-", suffix=".wav", dir=DATA_DIR)
        except OSError as exc:
            log_exception("voice", "listen", exc)
            print("I couldn't create a temporary recording file.")
            return ""
        wav = Path(name)
        try:
            os.close(fd)
            return self._listen_to(wav, verify, cancel_event)
        finally:
            wav.unlink(missing_ok=True)
            wav.with_suffix(".transcript.txt").unlink(missing_ok=True)

    def _listen_to(
        self,
        wav: Path,
        verify: Callable[[Path], None] | None = None,
        cancel_event: threading.Event | None = None,
    ) -> str:
        ffmpeg = ffmpeg_executable()
        if not ffmpeg:
            print("ffmpeg is not installed, so I can't hear the microphone.")
            return ""
        device = audio_device_index(ffmpeg)
        if device is None:
            print("No microphone showed up in ffmpeg.")
            return ""
        print("Listening. Speak naturally; pause when you're done.")
        proc = subprocess.Popen(
            [
                ffmpeg,
                "-nostats",
                "-loglevel",
                "info",
                "-y",
                "-f",
                "avfoundation",
                "-i",
                f":{device}",
                "-af",
                "silencedetect=noise=-35dB:d=1.1",
                "-ac",
                "1",
                "-ar",
                "16000",
                str(wav),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        speech_detected = threading.Event()

        def watch_silence() -> None:
            if proc.stderr is None:
                return
            for line in proc.stderr:
                match = re.search(r"silence_start:\s*([0-9.]+)", line)
                if not match:
                    continue
                # Ignore the initial room silence. The first later silence means
                # speech has ended, so finalize the recording for transcription.
                if float(match.group(1)) > 0.15:
                    speech_detected.set()
                    try:
                        proc.send_signal(signal.SIGINT)
                    except ProcessLookupError:
                        pass
                    return

        watcher = threading.Thread(target=watch_silence, daemon=True)
        watcher.start()
        try:
            deadline = time.monotonic() + 30
            while proc.poll() is None and time.monotonic() < deadline:
                if cancel_event and cancel_event.is_set():
                    proc.send_signal(signal.SIGINT)
                    break
                try:
                    proc.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    pass
            if proc.poll() is None:
                try:
                    proc.send_signal(signal.SIGINT)
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
            watcher.join(timeout=1)
        except KeyboardInterrupt:
            proc.send_signal(signal.SIGINT)
            proc.wait(timeout=5)
            raise
        if not speech_detected.is_set():
            if not (cancel_event and cancel_event.is_set()):
                print("I didn't hear speech before the 30-second listening limit.")
            return ""
        if not wav.exists() or wav.stat().st_size < 1000:
            print("I didn't get any audio.")
            return ""
        if cancel_event and cancel_event.is_set():
            return ""
        if verify:
            verify(wav)
        return self.transcribe(wav)

    def transcribe(self, wav: Path, locale: str = "en-US") -> str:
        return self.recognizer.transcribe(wav, locale)

    def _transcribe_macos(self, wav: Path, locale: str = "en-US") -> str:
        self.last_error = ""
        binary = self._ensure_transcriber()
        if binary is None:
            if not self.last_error:
                self.last_error = "Local macOS speech recognition could not start."
            return ""
        app = binary.parents[2]
        transcript_file = wav.with_suffix(".transcript.txt")
        transcript_file.unlink(missing_ok=True)
        try:
            result = subprocess.run(
                ["open", "-W", "-n", str(app), "--args", str(wav), str(transcript_file), locale],
                capture_output=True,
                text=True,
                timeout=40,
            )
        except subprocess.TimeoutExpired as exc:
            self.last_error = "macOS speech recognition timed out."
            log_exception("voice", "transcribe", exc)
            print(self.last_error, file=sys.stderr)
            return ""
        if not transcript_file.exists():
            message = (result.stderr or result.stdout or "macOS did not return a transcription.").strip()
            self.last_error = message
            log_event("voice", "transcribe", "exception", exception_message=message)
            print(message, file=sys.stderr)
            return ""
        transcript = transcript_file.read_text(errors="replace").strip()
        transcript_file.unlink(missing_ok=True)
        if transcript.startswith("ERROR:"):
            self.last_error = transcript.removeprefix("ERROR:").strip()
            log_event("voice", "transcribe", "exception", exception_message=self.last_error)
            print(self.last_error, file=sys.stderr)
            return ""
        if not transcript:
            self.last_error = "macOS returned an empty transcription."
            log_event("voice", "transcribe", "exception", exception_message=self.last_error)
            print(self.last_error, file=sys.stderr)
            return ""
        self.last_error = ""
        return transcript

    def _ensure_transcriber(self) -> Path | None:
        if self._transcriber and self._transcriber.exists():
            return self._transcriber
        if getattr(sys, "frozen", False):
            base = Path(getattr(sys, "_MEIPASS", Path(__file__)))
            scripts = base / "scripts"
            if not scripts.is_dir():
                scripts = base.parent / "Resources" / "scripts"
        else:
            scripts = Path(__file__).resolve().parent.parent / "scripts"
        source = scripts / "transcribe.swift"
        if not source.exists() or not shutil.which("swiftc"):
            self.last_error = "Speech transcription isn't available (missing swiftc or scripts/transcribe.swift)."
            log_event("voice", "ensure_transcriber", "exception", exception_message=self.last_error)
            print(self.last_error)
            return None
        info_plist = source.with_name("tara-transcribe-Info.plist")
        if not info_plist.exists():
            self.last_error = "Speech transcription isn't available (missing tara-transcribe-Info.plist)."
            log_event("voice", "ensure_transcriber", "exception", exception_message=self.last_error)
            print(self.last_error)
            return None
        app_contents = DATA_DIR / "bin" / "TaraTranscriber.app" / "Contents"
        executable_dir = app_contents / "MacOS"
        executable_dir.mkdir(parents=True, exist_ok=True)
        bundle_info = app_contents / "Info.plist"
        binary = executable_dir / "transcribe"
        if (
            not binary.exists()
            or source.stat().st_mtime > binary.stat().st_mtime
            or info_plist.stat().st_mtime > binary.stat().st_mtime
            or not bundle_info.exists()
            or info_plist.stat().st_mtime > bundle_info.stat().st_mtime
        ):
            print("Preparing speech recognition. This happens once.", file=sys.stderr)
            try:
                build = subprocess.run(
                    [
                        "swiftc",
                        "-O",
                        "-o",
                        str(binary),
                        str(source),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=120,
                )
            except subprocess.TimeoutExpired as exc:
                self.last_error = "Compiling speech recognition timed out."
                log_exception("voice", "compile_transcriber", exc)
                print(self.last_error, file=sys.stderr)
                return None
            if build.returncode != 0:
                self.last_error = build.stderr.strip() or "Could not compile speech recognition."
                log_event("voice", "compile_transcriber", "exception", exception_message=self.last_error)
                print(self.last_error, file=sys.stderr)
                return None
            shutil.copy2(info_plist, bundle_info)
            try:
                signature = subprocess.run(
                    [
                        "codesign",
                        "--force",
                        "--deep",
                        "--sign",
                        "-",
                        "--identifier",
                        "com.tara.speech-transcriber",
                        "--timestamp=none",
                        str(binary),
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
            except subprocess.TimeoutExpired as exc:
                self.last_error = "Signing the speech transcriber app timed out."
                log_exception("voice", "sign_transcriber", exc)
                print(self.last_error, file=sys.stderr)
                return None
            if signature.returncode != 0:
                self.last_error = signature.stderr.strip() or "Could not sign the speech transcriber app."
                log_event("voice", "sign_transcriber", "exception", exception_message=self.last_error)
                print(self.last_error, file=sys.stderr)
                return None
        self._transcriber = binary
        return binary


def for_speech(text: str) -> str:
    cleaned = SPEECH_COMMAND.sub("", text)
    cleaned = MARKDOWN.sub("", cleaned)
    cleaned = re.sub(r"\s+\n", "\n", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip()


def audio_device_index(ffmpeg: str | None = None) -> str | None:
    ffmpeg = ffmpeg or ffmpeg_executable()
    if not ffmpeg:
        return None
    try:
        probe = subprocess.run(
            [ffmpeg, "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
            capture_output=True,
            text=True,
            timeout=10,
        )
    except subprocess.TimeoutExpired as exc:
        log_exception("voice", "audio_device_index", exc)
        return None
    listing = probe.stderr
    audio = listing.split("audio devices:", 1)
    section = audio[1] if len(audio) == 2 else listing
    for line in section.splitlines():
        match = re.search(r"\[(\d+)\]\s+(.+)$", line)
        if not match:
            continue
        name = match.group(2).lower()
        if "blackhole" in name or "aggregate" in name:
            continue
        return match.group(1)
    return None


def ffmpeg_executable() -> str | None:
    candidate = shutil.which("ffmpeg")
    if candidate:
        return candidate
    return next((path for path in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg") if Path(path).is_file()), None)


_installed_voices_cache: list[dict] | None = None


def installed_macos_voices() -> list[dict]:
    """Return voices installed in macOS's local `say` speech engine.

    Cached per process: this shells out to `say -v ?` and was called per
    dialogue cue. Newly downloaded voices appear after an app restart.
    """
    global _installed_voices_cache
    if _installed_voices_cache is not None:
        return [dict(v) for v in _installed_voices_cache]
    say = say_executable()
    if not say:
        return []
    try:
        result = subprocess.run([say, "-v", "?"], capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired as exc:
        log_exception("voice", "installed_macos_voices", exc)
        return []
    voices: dict[str, dict] = {}
    for line in result.stdout.splitlines():
        # Localized voice labels can contain spaces and parentheses, and some
        # macOS versions use only one separator space before the locale code.
        match = re.match(r"^(.+)\s+(\S+)\s+#\s*(.*)$", line)
        if not match:
            continue
        name, locale, sample = (part.strip() for part in match.groups())
        voices.setdefault(name, {"id": name, "name": name, "locale": locale, "sample": sample,
                                 "type": "macos_tts", "source": "Installed on this Mac"})
    _installed_voices_cache = sorted(voices.values(), key=lambda item: (item["locale"], item["name"].lower()))
    return [dict(v) for v in _installed_voices_cache]


def say_executable() -> str | None:
    """Find macOS speech synthesis even when the app was launched from Finder."""
    return shutil.which("say") or ("/usr/bin/say" if Path("/usr/bin/say").is_file() else None)
