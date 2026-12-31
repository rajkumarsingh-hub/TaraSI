#!/bin/sh
set -eu
cd "$(dirname "$0")"

case "$(rustc -vV | sed -n 's/^host: //p')" in
  aarch64-apple-darwin|x86_64-apple-darwin) target="$(rustc -vV | sed -n 's/^host: //p')" ;;
  *) echo "Run this script on a supported macOS host." >&2; exit 1 ;;
esac

# Prefer the persistent local signing identity when it is installed. Keep the
# identity configurable so a future Developer ID certificate can override it.
if [ -z "${APPLE_SIGNING_IDENTITY:-}" ] && \
  security find-identity -v -p codesigning 2>/dev/null | grep -Fq '"Tara Local Code Signing"'; then
  export APPLE_SIGNING_IDENTITY="Tara Local Code Signing"
fi

mkdir -p src-tauri/binaries
swiftc -O scripts/tara-text-check.swift -o src-tauri/binaries/tara-text-check
swiftc -O scripts/tara-cutout.swift -o src-tauri/binaries/tara-cutout
swiftc -O scripts/tara-image-focus.swift -o src-tauri/binaries/tara-image-focus
swiftc -O scripts/tara-skin-tone.swift -o src-tauri/binaries/tara-skin-tone
swiftc -O scripts/tara-face-guide.swift -o src-tauri/binaries/tara-face-guide
swiftc -O scripts/tara-caption-render.swift -o src-tauri/binaries/tara-caption-render
node scripts/update-csp.mjs
PYTHON=${TARA_PYTHON:-.venv/bin/python}
"$PYTHON" -m compileall -q tara scripts/tara-mlx-story-planner.py scripts/tara-worker.py
"$PYTHON" scripts/fetch_llama_runtime.py
"$PYTHON" scripts/fetch_speech_model.py
"$PYTHON" -m PyInstaller --noconfirm --clean --onefile --console \
  --add-data "../config.example.json:." \
  --add-data "../scripts:scripts" \
  --add-data "../tara/model_adapters:tara/model_adapters" \
  --add-data "../tara/video_rules_data:tara/video_rules_data" \
  --add-data "../tara/fonts:tara/fonts" \
  --add-binary "../src-tauri/binaries/tara-text-check:tara_tools" \
  --add-binary "../src-tauri/binaries/tara-cutout:tara_tools" \
  --add-binary "../src-tauri/binaries/tara-image-focus:tara_tools" \
  --add-binary "../src-tauri/binaries/tara-skin-tone:tara_tools" \
  --add-binary "../src-tauri/binaries/tara-face-guide:tara_tools" \
  --add-binary "../src-tauri/binaries/tara-caption-render:tara_tools" \
  --collect-data certifi \
  --collect-data faster_whisper \
  --collect-binaries PIL \
  --collect-binaries ctranslate2 \
  --collect-binaries av \
  --collect-binaries onnxruntime \
  --specpath src-tauri \
  --workpath src-tauri/target/pyinstaller \
  --name "tara-worker-$target" scripts/tara-worker.py \
  --distpath src-tauri/binaries
cd frontend
npm ci --no-audit --no-fund
cd ../src-tauri
../frontend/node_modules/.bin/tauri build

# PyInstaller's one-file macOS worker extracts and loads the Python framework
# at runtime. Hardened Runtime's default library validation rejects that
# framework when it is signed by a different team than Tara's local signing
# identity. Grant only the worker this narrowly scoped entitlement, then
# reseal the app bundle so the nested worker signature is covered.
if [ -n "${APPLE_SIGNING_IDENTITY:-}" ]; then
  app_bundle="target/release/bundle/macos/Tara.app"
  worker_binary="$app_bundle/Contents/MacOS/tara-worker"
  codesign --force --options runtime \
    --entitlements worker-entitlements.plist \
    --sign "$APPLE_SIGNING_IDENTITY" "$worker_binary"
  codesign --verify --strict "$worker_binary"
  worker_hello=$(printf '' | TARA_TAURI_WORKER=1 "$worker_binary")
  printf '%s\n' "$worker_hello" | grep -Fq '"worker":"tara-python"' || {
    echo "Signed Tara Python worker failed its startup check." >&2
    exit 1
  }
  worker_imports=$("$worker_binary" --check-imports)
  printf '%s\n' "$worker_imports" | grep -Fq 'tara-worker-imports-ready' || {
    echo "Signed Tara Python worker could not import the desktop services." >&2
    exit 1
  }
  codesign --force --options runtime \
    --sign "$APPLE_SIGNING_IDENTITY" "$app_bundle"
  codesign --verify --deep --strict --verbose=2 "$app_bundle"
fi

cd ..
if [ -n "${TARA_DEPLOY_AT:-}" ]; then
  "$PYTHON" scripts/wait_for_video_deployment.py "$TARA_DEPLOY_AT"
fi
./deploy_tauri_macos.sh
