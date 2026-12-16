"""Optional on-device speaker verification using a local sherpa-onnx model."""

from __future__ import annotations

import array
import math
import sys
import wave
from pathlib import Path

from tara.config import DATA_DIR
from tara.speech_providers import SpeakerEmbeddingProvider


def _add_user_runtime_to_path() -> None:
    """Expose explicitly installed optional voice packages to frozen workers."""
    runtime = DATA_DIR / "runtime"
    if runtime.is_dir():
        runtime_path = str(runtime.resolve())
        if runtime_path not in sys.path:
            sys.path.insert(0, runtime_path)


def model_status(model_path: str) -> dict:
    path = Path(model_path).expanduser() if model_path else None
    _add_user_runtime_to_path()
    try:
        import sherpa_onnx  # noqa: F401
        runtime = True
    except ImportError:
        runtime = False
    try:
        import numpy  # noqa: F401
        numpy_available = True
    except ImportError:
        numpy_available = False
    return {
        "runtime_available": runtime,
        "numpy_available": numpy_available,
        "model_available": bool(path and path.is_file() and path.suffix.lower() == ".onnx"),
        "model_path": str(path) if path else "",
    }


def embedding_from_wav(wav_path: Path, model_path: str) -> list[float]:
    _add_user_runtime_to_path()
    try:
        import sherpa_onnx
        import numpy as np
    except ImportError as exc:
        raise RuntimeError("The local speaker runtime sherpa-onnx and its NumPy dependency are not installed.") from exc
    model = Path(model_path).expanduser()
    if not model.is_file() or model.suffix.lower() != ".onnx":
        raise RuntimeError("Choose an installed ONNX speaker embedding model in Settings.")
    with wave.open(str(wav_path), "rb") as source:
        if source.getnchannels() != 1 or source.getframerate() != 16_000 or source.getsampwidth() != 2:
            raise ValueError("Speaker samples must be 16 kHz, mono, 16-bit PCM.")
        frames = source.readframes(source.getnframes())
    if len(frames) < 16_000 * 2 * 2:
        raise ValueError("Please speak for at least two seconds for each voice sample.")
    pcm = array.array("h")
    pcm.frombytes(frames)
    import sys
    if sys.byteorder != "little":
        pcm.byteswap()
    samples = np.asarray(pcm, dtype=np.float32) / 32768.0
    config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(model), num_threads=1, provider="cpu")
    if not config.validate():
        raise RuntimeError("The speaker model could not be loaded.")
    extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)
    stream = extractor.create_stream()
    stream.accept_waveform(sample_rate=16_000, waveform=samples)
    stream.input_finished()
    if not extractor.is_ready(stream):
        raise ValueError("Tara could not extract a voice sample. Record a longer phrase and try again.")
    vector = [float(value) for value in extractor.compute(stream)]
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


class SherpaOnnxSpeakerEmbeddingProvider:
    """Current local CPU speaker engine, exposed through the provider contract."""

    def model_status(self, model_path: str) -> dict:
        return model_status(model_path)

    def embedding_from_wav(self, wav_path: Path, model_path: str) -> list[float]:
        return embedding_from_wav(wav_path, model_path)
