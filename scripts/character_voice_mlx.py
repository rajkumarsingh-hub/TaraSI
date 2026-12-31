"""Generate speech with the local Qwen3 Base voice model in its MLX environment."""
import argparse
import re
import wave
from pathlib import Path

import mlx.core as mx
import numpy as np
from mlx_audio.tts.utils import load_model


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--reference", required=True)
    parser.add_argument("--transcript", required=True)
    parser.add_argument("--text-file", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--seed", type=int, default=42)
    # Qwen3-TTS base has no Hindi token: Hindi arrives as "auto".
    parser.add_argument("--lang-code", default="english")
    args = parser.parse_args()
    model = load_model(args.model)
    mx.random.seed(args.seed)
    text = Path(args.text_file).read_text(encoding="utf-8").strip()
    sentences = [s.strip() for s in re.split(r"(?<=[.!?।])\s+", text) if s.strip()]
    chunks, rate = [], None
    for sentence in sentences:
        for result in model.generate(text=sentence, ref_audio=args.reference, ref_text=args.transcript,
                                     lang_code=args.lang_code, max_tokens=1024,
                                     temperature=0.55, top_k=30, top_p=0.85,
                                     repetition_penalty=1.05):
            samples = np.asarray(result.audio, dtype=np.float32).reshape(-1)
            rate = int(result.sample_rate)
            if chunks:
                chunks.append(np.zeros(int(rate * 0.18), dtype=np.float32))
            chunks.append(samples)
    if not chunks or not rate:
        raise RuntimeError("The voice model returned no speech.")
    joined = np.concatenate(chunks)
    peak = float(np.max(np.abs(joined))) if joined.size else 0.0
    if peak > 0.98:  # headroom only; loudness is set by the clarity/loudnorm chain
        joined = joined * (0.98 / peak)
    samples = (np.clip(joined, -1, 1) * 32767).astype("<i2")
    with wave.open(args.output, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(rate)
        output.writeframes(samples.tobytes())


if __name__ == "__main__":
    main()
