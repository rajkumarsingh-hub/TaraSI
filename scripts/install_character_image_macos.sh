#!/bin/sh
set -eu

case "$(uname -s):$(uname -m)" in
  Darwin:arm64) ;;
  *) echo "This image runtime requires an Apple Silicon Mac." >&2; exit 1 ;;
esac

command -v uv >/dev/null || { echo "Install uv before running this installer." >&2; exit 1; }
tara_data="${TARA_DATA_DIR:-$HOME/.tara}"
runtime="$tara_data/runtime/character-image"
weights="$tara_data/models/flux2-klein-4b-8bit"

uv venv --allow-existing --python 3.11 "$runtime"
uv pip install --python "$runtime/bin/python" 'mflux==0.25.0'
"$runtime/bin/python" "$(dirname "$0")/download_flux_image.py" "$weights"
echo "Tara's local image renderer is ready."
