#!/bin/sh
set -eu
cd "$(dirname "$0")"
exec ./build_tauri_macos.sh "$@"
