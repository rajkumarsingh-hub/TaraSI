# Tara Architecture Migration Plan

## Goal

Move Tara toward a cross-platform, local-first architecture while preserving the current UI and the behavior users rely on. Migrate in small, reversible steps. Keep the existing app usable until the replacement for each boundary meets its completion gate.

This plan records the intended direction; it does not mean migration work has started. Refer to steps by number when choosing the next change.

## Non-negotiable requirements

- Keep Tara visually and behaviorally consistent through the UI migration. Use the current app as the reference for layout, colors, typography, spacing, wording, controls, keyboard behavior, and dark/light themes. Do not redesign as part of the migration.
- Keep data local by default. Do not add network services or send conversation content to providers without an explicit product decision and user-facing disclosure.
- Models and skills are untrusted. They can request actions but cannot grant permissions or bypass checks.
- Rust owns authorization for sensitive side effects. A check in React or in a prompt is not an authorization boundary.
- Keep Python for integrations that benefit from its AI and media ecosystem while moving authority and orchestration into Rust in stages.
- Retain a working rollback path until each replacement has passed its gate.
- Build and verify on each supported operating system. A macOS build alone does not establish Windows compatibility.

## Target architecture

```text
React + TypeScript UI
        │ typed commands/events
        ▼
Tauri desktop shell + Rust core
  lifecycle · permission broker · approvals · secrets · encrypted storage
        │ versioned, private local IPC
        ▼
Python worker processes (during and after migration where useful)
  model/media adapters · selected Python integrations
        ├── llama.cpp runtime using GGUF models
        ├── sherpa-onnx speech adapters
        └── platform-specific video generation adapters
```

The UI should call Rust commands, not access files, databases, shell commands, secrets, model processes, or Python directly. Rust may delegate narrowly scoped work to a Python worker. The worker returns results; it does not make permission decisions.

## Migration sequence

### Phase 0 — Define and baseline

#### Step 1 — Capture current behavior and visual reference

Inventory the existing screens, settings, skills, tool actions, speech flows, model flows, video flows, stored data, and platform-specific behavior. Capture reference screenshots and interaction notes for the current layouts at representative window sizes, themes, and accessibility settings.

**Complete when:** there is a reviewed feature checklist and a visual reference set that can be used to judge UI parity. This step makes no user-visible changes.

#### Step 2 — Approve architecture contracts and security boundaries

Document which data stays local, what requires confirmation, what approvals can persist, what React can request, what Rust must authorize, and what Python workers may do. Define versioned IPC messages, cancellation/progress behavior, error handling, logging rules, and crash/restart behavior before introducing another process.

Use framed JSON messages over the child process's standard input/output for small requests and events. Keep large media in app-managed temporary files and pass validated handles/paths rather than base64-encoding large payloads. Reserve standard output for protocol messages; send diagnostics to standard error.

**Complete when:** each side effect has one named authorization owner, and the Rust/UI/Python message contracts and failure behavior are documented.

### Phase 1 — Migrate the UI without changing it

#### Step 3 — Establish the React + TypeScript frontend

Create the React and TypeScript build alongside the current UI. Reuse current markup, CSS values, icons, labels, and assets. Keep the existing PySide6 shell and Python API while moving the UI so only one major boundary changes at a time.

**Complete when:** Tara launches the React UI inside its current shell and existing backend without changing the visual design.

#### Step 4 — Port screens and behavior in small slices

Move one area at a time: chat shell, settings, model library, voice/profile flows, skills/tools, then Video Studio and its library. Preserve existing API behavior temporarily. Maintain accessible labels, keyboard navigation, focus behavior, loading/error states, progress, and cancellation.

Compare the migrated screens to Step 1 references after each slice. Fix visual or behavior differences before moving on.

**Complete when:** every current screen and workflow has parity in the React UI, and the legacy UI can be selected as a rollback during the transition.

### Phase 2 — Introduce Tauri and move authority into Rust

#### Step 5 — Add the Tauri + Rust desktop shell

Run the React UI in Tauri. Keep the Python application as a supervised sidecar process, started and stopped by Rust. Add versioned IPC with request IDs, progress events, cancellation, timeouts, structured errors, worker health checks, and safe restart handling. Do not expose the worker on a network interface.

**Complete when:** the macOS app starts, communicates, handles a worker restart, and shuts down cleanly without changing the UI or losing user data.

#### Step 6 — Build the Rust permission broker

Add a narrow Rust API for filesystem access, destructive operations, shell/application execution, network reads, model downloads, and saved approvals. The frontend sends an intent; Rust validates the target, checks policy, obtains confirmation where needed, and records the result. Move Python tools behind this broker incrementally. Do not leave a parallel Python permission path that can bypass it.

**Complete when:** every sensitive action has a Rust authorization decision and a declined, cancelled, malformed, or out-of-scope request produces no side effect.

#### Step 7 — Encrypt local databases and protect secrets

Inventory all SQLite databases and determine which contain conversations, approvals, memory, media metadata, or other sensitive records. Use SQLCipher for the agreed databases. Store encryption keys in macOS Keychain and Windows secure credential storage, never in config files or the frontend. Define backup, key-loss, rotation, WAL/temporary-file, and migration behavior.

Migrate existing data transactionally: create an encrypted copy, verify it, retain a recoverable backup until validation, and make restart-safe migration progress. Do not silently discard an unreadable source database.

**Complete when:** existing records are readable through the new storage API, database files are encrypted at rest, and an interrupted migration can safely resume or roll back.

### Phase 3 — Replace runtime dependencies behind stable interfaces

#### Step 8 — Define model provider interfaces and keep Ollama working

Create a provider contract for chat, vision, model discovery, install/remove status, context limits, and progress. Adapt the current Ollama integration to it first. Preserve model IDs and settings or provide a clear migration for them.

**Complete when:** Tara can use Ollama through the new provider contract with existing chat and review behavior intact.

#### Step 9 — Add llama.cpp as a GGUF provider

Add a supervised llama.cpp runtime using GGUF models. Build model discovery, license review, explicit user-initiated downloads, quantization selection, checksums/integrity verification, hardware checks, cancellation, and removal through Tara's Rust-controlled operations. Keep Ollama as a selectable fallback until task-by-task parity is proven.

**Complete when:** selected chat and vision models work through llama.cpp on supported Mac and Windows hardware, and provider switching does not corrupt conversations or settings.

#### Step 10 — Unify speech behind adapters and expand sherpa-onnx

Put speech recognition, VAD, speaker verification/identification, and speech output behind a stable interface. Use sherpa-onnx for local capabilities where its models meet Tara's accuracy, language, latency, and usability needs. Keep macOS-native speech features behind the same interface until sherpa-based replacements are validated; avoid forcing an inferior replacement just for uniformity.

**Complete when:** supported speech flows pass on both platforms, enrolled profiles remain usable or are explicitly migrated, and missing models/dependencies fail with clear setup guidance.

### Phase 4 — Move agent control and reach platform parity

#### Step 11 — Move skill and agent control into Rust incrementally

Move the skill registry, policy evaluation, tool schemas, approval decisions, and orchestration into Rust one slice at a time. Keep Python workers for model/media integrations where they remain the practical option. Migrate memory access through the Rust-owned encrypted storage API rather than allowing independent database access from both runtimes.

Do not port code merely to change languages. Each Rust move must remove a real bypass, improve reliability, or establish a cross-platform boundary.

**Complete when:** Rust is the single authority for agent policy and tool dispatch; Python workers only perform scoped tasks granted by Rust.

#### Step 12 — Resolve Windows model and video capability gaps

Design platform adapters for accelerator selection and runtime lifecycle. Tara's current LTX video path uses Apple MLX, so it does not provide Windows video parity. Evaluate a supported Windows video runtime and define which models and workflows it can run. If equivalent local video is not practical, explicitly document a Windows feature difference rather than implying parity.

**Complete when:** the supported model and video capability matrix is approved for each platform, with a tested Windows path or a clearly bounded feature difference.

#### Step 13 — Build and verify on macOS and Windows

Set up repeatable per-platform builds and a CI matrix. The Windows CI job should run on a pinned GitHub-hosted Windows runner (initially Windows Server 2025 x64, or another explicitly supported runner), build the Rust/Tauri app and Python worker, package the Windows installer, launch the packaged app, and run the Tauri WebDriverIO end-to-end flows against WebView2. Save test logs and screenshots as build artifacts. Pinning the runner image makes changes to the build environment reviewable.

Cover startup/shutdown, worker IPC and restart, UI navigation and screenshot parity, database migration/encryption, secure credential access, file permissions, path handling, confirmation/cancellation, model-provider setup, and speech flows. Run backend and Rust platform tests on Windows as well as macOS; do not treat passing Mac tests as evidence of Windows behavior.

Use the hosted runner for ordinary Windows x64 build, integration, and UI checks. It does not prove behavior on every retail Windows version or on GPU hardware. Complete a final interactive installer and upgrade check in a Windows 11 desktop VM when available. Check CUDA/Vulkan or other selected GPU backends on a Windows GPU runner/device; use CPU-only tests for the standard hosted job. A temporary paid Windows desktop or GPU VM is an option if no suitable device is available, but do not create billable cloud resources without explicit user approval.

**Current prerequisite:** this Tara workspace is not a Git repository and has no CI workflow. Hosted Windows CI cannot start until the source is available in an authorized Git remote (which may be private) and a Windows workflow is added. This plan does not authorize publishing or pushing the source.

**Complete when:** both platform builds meet the agreed feature, security, recovery, and UI-parity gates. A successful macOS build alone is not enough.

### Phase 5 — Cut over and retire the old paths

#### Step 14 — Remove legacy paths only after parity

After the replacement has been used successfully and rollback/data recovery are proven, remove the PySide6 shell, the temporary loopback API, direct Python side effects, and duplicate permission or storage paths. Keep migration tooling and the documented recovery procedure for supported upgrades.

**Complete when:** the shipped app uses the target architecture end-to-end, existing user data is preserved, the legacy implementation is no longer required, and release rollback/recovery is documented.

## Project-specific risks to keep visible

- The current app is Python/PySide6 with one large HTML entry point and additional JavaScript modules; UI migration is sizable but can be isolated from backend changes.
- Current chat and vision paths depend on Ollama. Direct llama.cpp will require model/runtime management work, not just a URL change.
- Current speech recognition/output includes macOS-specific behavior; sherpa-onnx does not make every voice feature equivalent automatically.
- The current LTX video runtime is MLX-based and Mac-specific. Windows video support is a separate runtime decision.
- Database encryption requires key lifecycle and migration design. File permissions alone are not equivalent to encryption.
- Tauri uses the system webview, so React does not guarantee pixel-identical rendering across operating systems by itself. Keep screenshot comparisons and interaction parity as release gates.

## Reference documentation

- [Tauri architecture and platform model](https://v2.tauri.app/concept/architecture/)
- [Tauri security capabilities](https://v2.tauri.app/security/capabilities/)
- [React with TypeScript](https://react.dev/learn/typescript)
- [llama.cpp acceleration/build options](https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md)
- [sherpa-onnx capabilities and platforms](https://k2-fsa.github.io/sherpa/intro.html)
- [SQLCipher](https://github.com/sqlcipher/sqlcipher)
