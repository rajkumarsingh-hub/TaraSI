# Python responsibility audit

**Purpose:** track responsibilities to move out of Python as Tara’s React + Rust + Python migration continues. Update the status and evidence here when a work item changes. This is an ownership tracker, not a claim that every listed path is currently exposed in the packaged app.

**Last source review:** 2026-12-16. **Scope:** standard Tauri app and its Python worker; legacy standalone paths remain available separately.

## Agreed boundary

- **React** owns the interface and communicates through typed commands/events. It may check inputs for usability, but it does not authorize actions.
- **Rust/Tauri** owns authorization, protected storage and credentials, settings authority, scoped filesystem/network access, application lifecycle, and worker supervision.
- **Python** performs bounded model, speech, attachment, and media work that Rust has authorized. It returns results/progress and cannot grant itself additional access, dispatch another tool, or choose a broader target.

## Open ownership items

| Status | Priority | Responsibility still in Python | Evidence and target |
|---|---|---|---|
| In progress (Step 11) | High | Agent orchestration, tool schemas/selection, and tool dispatch. `Agent.handle` assembles the model request and chooses available tools; `Toolbox.dispatch` executes them. | [agent.py](tara/agent.py:134), [tools.py](tara/tools.py:189). Move policy, schema selection, and dispatch authority to Rust. Python should receive one bounded operation to perform. |
| Complete in packaged mode | High | Authorization and settings authority | [authority.rs](src-tauri/src/authority.rs) owns the settings store, allowed tool catalog and permission checks; [lib.rs](src-tauri/src/lib.rs) handles confirmations and protected settings changes. Python proposes settings and executes bounded handlers. |
| Complete in packaged mode | High | Durable media library files | [media_library.py](tara/media_library.py) stages transformations; Rust imports and deletes durable files and metadata through the host broker. |
| Complete for app job control | Medium | Chat, video and model job identity and lifecycle | Rust allocates IDs, persists lifecycle state, checks transitions and marks active jobs interrupted on restart. [host_jobs.py](tara/host_jobs.py) connects the Python execution adapters. Python still owns the threads and provider processes it runs. |
| Complete for host authorization | Medium | Model installation policy | Rust issues short lived, single use approvals after checking the request, catalog, terms and hardware resources. Python runs the approved provider operation and reports progress; provider specific checks remain in the adapter. |
| Packaged UI migrated (Steps 4/14) | Medium | React renders the workspace directly. Workspace controllers still coordinate asynchronous operations and view events. | [App.tsx](frontend/src/App.tsx), [WorkspaceMarkup.tsx](frontend/src/WorkspaceMarkup.tsx), [workspaceController.ts](frontend/src/workspaceController.ts). The standalone HTML and scripts are no longer packaged as UI dependencies. Compatibility API requests still pass over private worker pipes. See [UI_BASELINE.md](UI_BASELINE.md) for parity limits. |

## Already moved or currently blocked in the standard Tauri app

- **Database files and keys:** Memory, video-project metadata, and media-library metadata use the Rust storage broker in Tauri mode. Keychain access and SQLCipher work are Rust-owned. Python’s direct SQLite paths remain for the legacy/Python app path. See [memory.py](tara/memory.py:33), [video.py](tara/video.py:643), and [media_library.py](tara/media_library.py:82).
- **Worker supervision and transport:** Rust launches and supervises the Python sidecar over private pipes. The packaged worker adapts compatibility API calls in memory rather than opening its own HTTP listener. See [lib.rs](src-tauri/src/lib.rs:1715) and [tara-worker.py](scripts/tara-worker.py:183).
- **Several unbrokered capabilities:** arbitrary shell/app-control tools, public web/MCP operations, and skill downloads are blocked in the standard Tauri path pending Rust support. Their legacy implementations still exist; do not treat their presence in Python source as proof they are enabled in the packaged app.

## Python work that remains appropriate

Keep Python for provider-specific inference and adapters, speech recognition/synthesis and speaker embeddings, attachment decoding, image/video/audio transformations, FFmpeg-based rendering/review, and other bounded domain operations. Rust must authorize the request and constrain its inputs, outputs, and resources. Python may return progress and a result, but must not broaden the grant or start unrelated work.

## Updating this tracker

For each item, record the PR/commit and a short verification result, then change its status to **Complete** only when the target boundary is enforced in the standard packaged app. Keep deferred Windows work in the migration roadmap; this audit is scoped to the current macOS-first release.
