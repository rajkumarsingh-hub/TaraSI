#!/bin/sh
set -eu
runtime="${HOME}/.tara/runtime/ace-step-1.5"
commit=2e59c9d00d62c86ddb3d3b779203a20663f001f7
command -v uv >/dev/null
if [ ! -d "$runtime/.git" ]; then
  git clone https://github.com/ACE-Music/ACE-Step-1.5.git "$runtime"
fi
git -C "$runtime" checkout --detach "$commit"
uv sync --frozen --no-dev --directory "$runtime"
"$runtime/.venv/bin/python" - "$runtime" <<'PY'
from pathlib import Path
import sys
from acestep.model_downloader import ensure_main_model
ok, message = ensure_main_model(Path(sys.argv[1]) / "checkpoints", prefer_source="modelscope")
if not ok:
    raise SystemExit(message)
print(message)
PY
echo "ACE-Step runtime and model weights installed."
