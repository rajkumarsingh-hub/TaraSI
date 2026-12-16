"""Provider contracts for the speech engines used by Tara's macOS app."""

from __future__ import annotations

from pathlib import Path
from threading import Event
from typing import Protocol


class SpeechRecognitionProvider(Protocol):
    def transcribe(self, wav: Path, locale: str = "en-US") -> str: ...


class SpeechSynthesisProvider(Protocol):
    def speak(self, text: str, cancel_event: Event | None = None) -> None: ...


class SpeakerEmbeddingProvider(Protocol):
    def model_status(self, model_path: str) -> dict: ...

    def embedding_from_wav(self, wav_path: Path, model_path: str) -> list[float]: ...
