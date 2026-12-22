#!/bin/sh
set -eu

# Install the local Apple Silicon voice cloning runtime and model.
root="${TARA_DATA_DIR:-$HOME/.tara}"
runtime="$root/runtime/character-voice"
model="$root/models/qwen3-tts-0.6b-base-4bit"
command -v uv >/dev/null || { echo "Install uv first." >&2; exit 1; }
[ "$(uname -m)" = arm64 ] || { echo "Apple Silicon is required." >&2; exit 1; }
uv venv --python 3.11 --allow-existing "$runtime"
uv pip install --python "$runtime/bin/python" "mlx-audio==0.6.12"
"$runtime/bin/hf" download mlx-community/Qwen3-TTS-12Hz-0.6B-Base-4bit --local-dir "$model"
echo "Character voice runtime and model installed."
