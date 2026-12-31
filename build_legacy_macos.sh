#!/bin/sh
set -eu
cd "$(dirname "$0")"
cd frontend
npm ci --no-audit --no-fund
npm run build
cd ..
TARA_PYTHON=${TARA_PYTHON:-.venv/bin/python}
"$TARA_PYTHON" -m PyInstaller --noconfirm --clean --windowed \
  --name Tara \
  --osx-bundle-identifier com.tarasi.desktop \
  --icon assets/tara-stars.icns \
  --collect-data certifi \
  --add-data "config.example.json:." \
  --add-data "scripts:scripts" \
  --add-data "tara/web:web" \
  --add-data "frontend/dist:web-react" \
  --add-data "tara/model_adapters:tara/model_adapters" \
  --add-data "tara/video_rules_data:tara/video_rules_data" \
  --add-data "tara/fonts:tara/fonts" \
  tara/__main__.py
APP_BUNDLE=dist/Tara.app
"$TARA_PYTHON" - "$APP_BUNDLE/Contents/Info.plist" <<'PY'
import plistlib
import sys
from pathlib import Path
plist_path = Path(sys.argv[1])
data = plistlib.loads(plist_path.read_bytes())
data["CFBundleDisplayName"] = "Tara"
data["CFBundleName"] = "Tara"
data["CFBundleIdentifier"] = "com.tarasi.desktop"
data["LSApplicationCategoryType"] = "public.app-category.productivity"
data["NSMicrophoneUsageDescription"] = "Tara records your voice locally so it can transcribe your message."
data["NSSpeechRecognitionUsageDescription"] = "Tara uses on-device macOS Speech Recognition to transcribe your microphone recording."
data["NSHighResolutionCapable"] = True
plist_path.write_bytes(plistlib.dumps(data))
PY
codesign --force --deep --sign - "$APP_BUNDLE"
codesign --verify --deep --strict "$APP_BUNDLE"
