# Model runtime adapters

## Provider compatibility

Chat and model runtime calls use `tara/model_providers.py`. `ModelProvider` defines chat (streaming and non-streaming), model discovery/details, running state, context limits, install/remove, progress, and cancellation. `OllamaProvider` preserves existing Ollama behavior and stored model IDs/settings. `LlamaCppProvider` uses a supervised local `llama-server` with an OpenAI-compatible loopback API. Provider selection is explicit; automatic failover is not implemented.

Vision requests use the provider chat interface with image input; Tara validates structured review output separately. Model weights are not bundled in the app. The catalog in `tara/model_adapters/catalog.json` records supported source, pinned revision, capability, runtime requirements, approximate size, license, and hardware limits.

## Install flow

1. Detect platform, processor, memory, free disk, FFmpeg, and installed runtimes.
2. Report compatibility and missing requirements for each catalog entry.
3. Show the user source, license, size, and device-fit information before download.
4. Download/sync only after the user confirms. Verify files and hashes before registering under `~/.tara/models`.
5. Fail with an actionable reason if any check or verification fails.

Supported installers are `ollama_pull`, `huggingface_snapshot`, and `huggingface_bucket_sync`. The bucket installer uses the authenticated Hugging Face CLI and a configured `namespace/bucket`. Cancellation retains resumable partial data; incomplete or hash-mismatched files are not registered.

The llama.cpp package uses pinned runtime archives and verified SHA-256 digests, and includes the runtime license. GGUF models and vision projectors are verified before launch. The Mac’s documented test used llama.cpp b13098 with `ggml-org/SmolVLM-256M-Instruct-GGUF` Q8_0. It is a transport-validation model, not a quality recommendation.

The LTX-2.3 MLX Q4 path and LTX-2.5 MLX int8 pack are distinct. The last documented Mac setup used the user’s Hugging Face bucket `RajKumarSingh2002/ltx-2.5-mlx-q8-bucket`; availability, terms acceptance, and model readiness must be read from Tara rather than assumed from this note.

## Adding an adapter

A model listing does not make a model executable. A new adapter must implement a reviewed, versioned interface to probe hardware, declare capabilities/requirements, install into an isolated runtime, verify the result, invoke bounded local jobs, and report/cancel progress. Pin code and dependency versions, disclose license/source, and prevent downloaded metadata from supplying executable commands. Arbitrary third-party adapter code is not enabled.
