# Tara model setup and adapter contract

## Runtime provider contract

Chat and model-runtime calls use `tara/model_providers.py`. `ModelProvider` defines streaming and non-streaming chat, model discovery/details, running-model and context-limit queries, and install/remove operations with progress callbacks. `OllamaProvider` implements that interface using Ollama's local API and CLI. Vision requests use the same chat methods with Ollama image inputs; structured frame review remains validated by Tara's review layer. `ChatService` turns provider lifecycle progress into durable job status, cancellation, and restart recovery.

Persisted provider settings and model references remain compatible: existing names such as `qwen3.5:9b`, IDs such as `ollama:qwen3.5:9b`, `model`, `model_default`, and `model_capabilities` keep their current shape. Adding a provider must not rewrite these values unless a separately reviewed migration is added.

Tara’s application package does not bundle model weights. Its bundled catalog at `tara/model_adapters/catalog.json` describes supported adapters, model revisions, capabilities, software/runtime requirements, approximate download sizes, licenses, and hardware limits.

## Setup flow

1. Tara detects the processor, operating system, unified memory, free disk, FFmpeg, local model runner, and adapter runtime.
2. Each catalog entry is checked against those detected facts. Tara labels the result compatible, compatible with limits, or blocked and explains missing dependencies.
3. The user reviews the source, license, system report, and download size, then confirms the download.
4. Tara downloads a pinned model revision or syncs a compatible Hugging Face bucket, verifies the expected model files, stores them outside the app bundle under `~/.tara/models`, and adds the model to capability selection.
5. If a required check fails, Tara refuses installation or generation and shows the reason.

The current supported installers are `ollama_pull`, `huggingface_snapshot`, and `huggingface_bucket_sync`. The bucket adapter uses the authenticated Hugging Face CLI and accepts a configurable `namespace/bucket` source. LTX‑2.3 remains at its existing path; LTX‑2.5 uses a separate MLX int8 pack and the runtime that already supports both versions. This Mac has 24 GB unified memory, so LTX‑2.5 runs in low-memory mode below its 32 GB recommendation. The active model pack is synced from the user’s Hugging Face bucket because the equivalent public MLX repo still requires approval.

## Adding future adapters

Model metadata alone cannot make an unrelated model executable. A future adapter package must provide a versioned implementation that can report capabilities and requirements, check the local environment, install dependencies into an isolated runtime, verify the installed model, build bounded invocation commands, and report or cancel installation progress. Tara must not execute arbitrary post-install commands from a downloaded model card or manifest.

For a production plugin system, adapters should be signed or come from a curated source, pin their versions and dependency locks, declare supported hardware and model licenses, and expose a stable interface such as:

```text
probe(system) -> compatibility report
install(model, destination, progress, cancel) -> installation record
verify(installation) -> readiness report
invoke(capability, request) -> local job
```

The catalog and isolated-runtime boundaries are in place. The bucket adapter can install an already-compatible pack; it does not make an unrelated model executable. Installing arbitrary third-party adapter code without a Tara update is not enabled. A new model family still needs a reviewed adapter implementation before Tara can safely run it.
