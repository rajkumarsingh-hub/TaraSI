# Tara React + Rust migration

## Goal

Finish a reliable macOS desktop app using React + TypeScript, Tauri/Rust, and the existing Python services where they remain useful. Preserve the Python app’s user-visible behavior and local data. Remove legacy paths only after parity, recovery, and rollback are demonstrated. Windows compatibility is explicitly deferred until requested.

## Target architecture

- **React:** UI, navigation, accessible status/progress, and user intent. No authority decisions or direct database access.
- **Tauri/Rust:** app lifecycle, typed IPC, authorization, storage, OS credential access, scoped filesystem/network operations, and worker supervision.
- **Python worker:** bounded model, speech, and media tasks explicitly authorized by Rust.
- **Local data:** under `~/.tara`; user chooses encrypted or plaintext database storage. Model/runtime files remain outside the app bundle.

The security and IPC invariants live in [ARCHITECTURE_CONTRACTS.md](ARCHITECTURE_CONTRACTS.md). The pre-migration behavior reference is [UI_BASELINE.md](UI_BASELINE.md). The Python ownership gaps are tracked in [PYTHON_RESPONSIBILITY_AUDIT.md](PYTHON_RESPONSIBILITY_AUDIT.md). Video feature status is [VIDEO_WORKFLOW_PROGRESS.md](VIDEO_WORKFLOW_PROGRESS.md).

## Current status (2026-12-10)

_Documentation refreshed 2026-12-26; the status table below was not re-verified against code on that date and keeps its 2026-12-10 dating. Groundwork added 2026-12-26: [UI parity capture checklist](docs/ui-parity-capture-checklist.md) for Step 4 and [Step 11/14 plan](docs/migration-step11-14-plan.md). Windows remains deferred below, yet a maintained Windows build script (`build_tauri_windows.ps1`) exists — that contradiction is a decision for Raj, recorded in [README](README.md#decisions-needed-raj); do not delete the script or claim Windows support until he decides. Likewise, local/self-signed signing is not Developer ID/notarization; distribution needs Raj's Apple Developer credentials._

| Step | Scope | Status |
|---|---|---|
| 1 | Capture existing UI and behavior | Complete for primary Home, Settings Overview, and Video Studio Create layouts. Populated, narrow, dark, and error-state captures remain parity references to add as needed. |
| 2 | Agree architecture/security contracts | Complete; see [contracts](ARCHITECTURE_CONTRACTS.md). |
| 3 | Establish React + TypeScript | Complete as foundation. Vite/React hosts the app; compatibility routes remain during migration. |
| 4 | Port UI and behavior | The packaged workspace now renders directly in React, including shell, chat, settings, memory and Video Studio. React integration and component checks cover navigation and startup. Full visual comparison remains gated by the missing reference captures listed in [UI_BASELINE.md](UI_BASELINE.md). |
| 5 | Tauri/Rust shell and supervised worker | Complete for macOS standard build. Worker uses private pipes, typed/versioned protocol, health/restart handling, and graceful shutdown. |
| 6 | Rust permission broker | Complete for the standard Tauri build’s migrated operations. Unbrokered network/MCP, skill downloads, and unsupported paths remain blocked pending Rust ownership. Python-only rollback has a separate policy path. |
| 7 | Database protection and recovery | Complete for protected-copy migration and macOS restart gate. Existing records were readable, encrypted files were verified, recovery exports retained, and restart persistence checked. Users may choose SQLCipher encryption or plaintext; switching mode warns about any required Keychain unlocks. Keys are stable in v1; key rotation is unsupported. Protect recovery data and original OS credentials. |
| 8 | Model provider boundary | Complete for existing Ollama chat and vision workflows. Existing model IDs/settings are preserved. |
| 9 | llama.cpp GGUF provider | Complete for macOS text, image transport, model verification, and restart. Ollama and llama.cpp are selectable providers; automatic failover is not implemented. Tiny SmolVLM image output is a transport smoke test, not a quality benchmark. Windows app checks are deferred. |
| 10 | Speech provider boundary | Complete for macOS-first boundary: Apple Speech, `say`, and optional sherpa-onnx remain supported. Windows speech parity is deferred. |
| 11 | Move agent policy/control into Rust | In progress. Rust owns tool-to-required-skill mapping and encrypted skill/approval persistence; Python still owns enabled-skill decisions, tool schemas, and orchestration/dispatch. |
| 12 | Windows model/video support | Deferred by user direction. |
| 13 | Windows build and verification | Deferred by user direction. |
| 14 | Retire legacy code | The packaged frontend no longer loads the legacy HTML, scripts or workspace iframe. Some APIs still use compatibility requests over private pipes; the separate PySide rollback app remains. |

The latest documented packaged macOS run reached Ready and restored four conversation titles after restart. A prior Keychain wait during storage initialization was unusually long; treat startup latency as a separate issue to validate. A local self-signed signing identity supports this Mac’s Keychain trust setup but does not provide Developer ID distribution or notarization.

## Storage and recovery

There are three logical SQLite databases for memory/conversations, video projects, and media-library metadata. A database can contain multiple tables; separation is for data ownership/lifecycle, not a one-table limitation. In encrypted mode each database has its own SQLCipher key stored in macOS Keychain. In plaintext mode the database content is unencrypted and Tara should not request or create database keys.

Before converting existing data, explain whether unlocking encrypted sources is required, then create and verify converted copies before switching over. Retain recovery data until records and restart have been verified. On failure, preserve the source and recovery copies. Key loss must fail closed; restore the original Keychain credential before using encrypted recovery data. v1 does not rotate keys. The Python rollback app cannot read encrypted databases directly; use the documented export/recovery path before rollback.

## Remaining work and completion gates

1. **Finish Step 4 parity:** compare migrated flows against the Python baseline, close priority behavior/accessibility gaps, and add missing populated/error/cancelled/narrow-window references. Expand React tests around shipped behavior rather than relying on historical counts.
2. **Finish Step 11:** move enabled-skill policy, tool-schema selection, and orchestration/dispatch authority into Rust. Verify Python cannot authorize or chain operations.
3. **Finish Step 14:** migrate remaining UI/API routes off the legacy iframe and compatibility HTTP bridge. Remove the PySide rollback shell only after parity and a tested data recovery/rollback procedure.
4. **Keep macOS release checks:** build and launch the packaged app; verify Ready, conversation list/history, storage mode, Keychain behavior, provider selection, media previews, and recovery after restart.
5. **Defer Windows:** do not expand Steps 12–13 until cross-platform work is requested.

Migration is complete when the standard macOS app uses the target UI/IPC/storage/authorization paths for all supported features, preserves existing user data, meets the parity and recovery gates, and no longer depends on the legacy implementation. Cross-platform support is a later roadmap, not a condition for the current macOS-first milestone.

## Related references

- [Architecture and security contracts](ARCHITECTURE_CONTRACTS.md)
- [Python responsibility audit](PYTHON_RESPONSIBILITY_AUDIT.md)
- [Python UI baseline](UI_BASELINE.md)
- [Model adapters](MODEL_ADAPTERS.md)
- [Video workflow](VIDEO_WORKFLOW_PROGRESS.md)
- [Future video production work](docs/video-production-future.md)
- [UI parity capture checklist (Step 4)](docs/ui-parity-capture-checklist.md)
- [Migration Step 11/14 plan and Hindi UI assessment](docs/migration-step11-14-plan.md)
- [Diagnostics](DIAGNOSTICS.md)
- [Test commands and isolation](tests/VIDEO_TESTING.md)
