#!/bin/sh
set -eu
cd "$(dirname "$0")"

case "$(rustc -vV | sed -n 's/^host: //p')" in
  aarch64-apple-darwin|x86_64-apple-darwin) target="$(rustc -vV | sed -n 's/^host: //p')" ;;
  *) echo "Run this script on a supported macOS host." >&2; exit 1 ;;
esac

mkdir -p src-tauri/binaries
PYTHON=${TARA_PYTHON:-.venv/bin/python}
"$PYTHON" scripts/fetch_llama_runtime.py
"$PYTHON" -m PyInstaller --noconfirm --clean --onefile --console \
  --add-data "../config.example.json:." \
  --add-data "../scripts:scripts" \
  --add-data "../tara/model_adapters:tara/model_adapters" \
  --collect-data certifi \
  --specpath src-tauri \
  --workpath src-tauri/target/pyinstaller \
  --name "tara-worker-$target" scripts/tara-worker.py \
  --distpath src-tauri/binaries
cd frontend
npm ci --no-audit --no-fund
cd ../src-tauri
../frontend/node_modules/.bin/tauri build
