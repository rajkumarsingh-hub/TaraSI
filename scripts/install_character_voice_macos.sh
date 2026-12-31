#!/bin/sh
set -eu

# Install the local Apple Silicon voice cloning runtime and model.
root="${TARA_DATA_DIR:-$HOME/.tara}"
runtime="$root/runtime/character-voice"
# 1.7B 8-bit is markedly clearer than 0.6B 4-bit and fits 24 GB.
model="$root/models/qwen3-tts-1.7b-base-8bit"
command -v uv >/dev/null || { echo "Install uv first." >&2; exit 1; }
[ "$(uname -m)" = arm64 ] || { echo "Apple Silicon is required." >&2; exit 1; }
uv venv --python 3.11 --allow-existing "$runtime"
uv pip install --python "$runtime/bin/python" "mlx-audio==0.6.12"
"$runtime/bin/hf" download mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit --local-dir "$model"
echo "Character voice runtime and model installed."
