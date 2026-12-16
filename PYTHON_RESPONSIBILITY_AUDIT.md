# Python responsibility audit

**Purpose:** track responsibilities to move out of Python as Tara’s React + Rust + Python migration continues. Update the status and evidence here when a work item changes. This is an ownership tracker, not a claim that every listed path is currently exposed in the packaged app.

**Last source review:** 2026-12-10. **Scope:** source-level review of the standard Tauri app, worker, legacy UI/API paths, and Python services. No code was changed for this audit and no runtime tests were run.

## Agreed boundary

- **React** owns the interface and communicates through typed commands/events. It may check inputs for usability, but it does not authorize actions.
- **Rust/Tauri** owns authorization, protected storage and credentials, settings authority, scoped filesystem/network access, application lifecycle, and worker supervision.
- **Python** performs bounded model, speech, attachment, and media work that Rust has authorized. It returns results/progress and cannot grant itself additional access, dispatch another tool, or choose a broader target.

## Open ownership items

| Status | Priority | Responsibility still in Python | Evidence and target |
|---|---|---|---|
| In progress (Step 11) | High | Agent orchestration, tool schemas/selection, and tool dispatch. `Agent.handle` assembles the model request and chooses available tools; `Toolbox.dispatch` executes them. | [agent.py](/Volumes/Projects/TaraSI/tara/agent.py:134), [tools.py](/Volumes/Projects/TaraSI/tara/tools.py:189). Move policy, schema selection, and dispatch authority to Rust. Python should receive one bounded operation to perform. |
| Open | High | Authorization policy still partly comes from Python. Python checks skill state, builds some confirmation prompts, then executes handlers after a generic Rust one-time confirmation. | [tools.py](/Volumes/Projects/TaraSI/tara/tools.py:202), [service.py](/Volumes/Projects/TaraSI/tara/service.py:2742), [lib.rs](/Volumes/Projects/TaraSI/src-tauri/src/lib.rs:2540). Rust should map a typed operation and its canonical resource/arguments to an explicit decision; Python should not define the scope of its own grant. |
| Open | High | Settings/config are read and persisted by Python even in the worker path. | [config.py](/Volumes/Projects/TaraSI/tara/config.py:76), [service.py](/Volumes/Projects/TaraSI/tara/service.py:200). Move typed settings reads/writes and validation to Rust so folder grants and runtime configuration share one authority. |
| Open | High | Durable media-library bytes and thumbnails are written/deleted by Python; Rust owns the media metadata database in Tauri mode. | [media_library.py](/Volumes/Projects/TaraSI/tara/media_library.py:180). Rust should own file grants and lifecycle, passing Python only scoped handles needed for transformation. |
| Open | Medium | Python owns long-running chat, video, and model-install job registries, threads, process launch/termination, and parts of cancellation/restart state. | [service.py](/Volumes/Projects/TaraSI/tara/service.py:2618), [service.py](/Volumes/Projects/TaraSI/tara/service.py:1578). Rust should own request identity, deadlines, authorization, and app-level lifecycle; Python may report progress and stop its delegated task. |
| Open | Medium | Model install policy and execution remain split. Rust handles llama.cpp GGUF downloads, but Python validates and runs Ollama and LTX/Hugging Face installs, persists some terms/source/settings, and manages their jobs. | [service.py](/Volumes/Projects/TaraSI/tara/service.py:843). Rust should own source/license acceptance, hardware/destination checks, install records, and job lifecycle. Python adapters may execute the approved provider-specific transfer or setup operation. |
| In progress (Steps 4/14) | Medium | React and the legacy UI share the same iframe document. React mounts into legacy DOM nodes; legacy JavaScript still owns unmigrated screens/controllers and calls the compatibility API. | [App.tsx](/Volumes/Projects/TaraSI/frontend/src/App.tsx:113), [tauriBridge.ts](/Volumes/Projects/TaraSI/frontend/src/tauriBridge.ts:84). Move remaining screens and behavior to React, then retire the iframe/API bridge when parity gates pass. Python serves/handles compatibility routes but does not render React components directly. |

## Already moved or currently blocked in the standard Tauri app

- **Database files and keys:** Memory, video-project metadata, and media-library metadata use the Rust storage broker in Tauri mode. Keychain access and SQLCipher work are Rust-owned. Python’s direct SQLite paths remain for the legacy/Python app path. See [memory.py](/Volumes/Projects/TaraSI/tara/memory.py:33), [video.py](/Volumes/Projects/TaraSI/tara/video.py:643), and [media_library.py](/Volumes/Projects/TaraSI/tara/media_library.py:82).
- **Worker supervision and transport:** Rust launches and supervises the Python sidecar over private pipes. The packaged worker adapts compatibility API calls in memory rather than opening its own HTTP listener. See [lib.rs](/Volumes/Projects/TaraSI/src-tauri/src/lib.rs:1715) and [tara-worker.py](/Volumes/Projects/TaraSI/scripts/tara-worker.py:183).
- **Several unbrokered capabilities:** arbitrary shell/app-control tools, public web/MCP operations, and skill downloads are blocked in the standard Tauri path pending Rust support. Their legacy implementations still exist; do not treat their presence in Python source as proof they are enabled in the packaged app.

## Python work that remains appropriate

Keep Python for provider-specific inference and adapters, speech recognition/synthesis and speaker embeddings, attachment decoding, image/video/audio transformations, FFmpeg-based rendering/review, and other bounded domain operations. Rust must authorize the request and constrain its inputs, outputs, and resources. Python may return progress and a result, but must not broaden the grant or start unrelated work.

## Updating this tracker

For each item, record the PR/commit and a short verification result, then change its status to **Complete** only when the target boundary is enforced in the standard packaged app. Keep deferred Windows work in the migration roadmap; this audit is scoped to the current macOS-first release.
