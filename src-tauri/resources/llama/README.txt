The pinned llama.cpp server and its runtime libraries are staged here by
scripts/fetch_llama_runtime.py during macOS and Windows packaging.

Storage-only test builds include this marker so Tauri's configured resource
glob remains valid without downloading or bundling a model runtime.
