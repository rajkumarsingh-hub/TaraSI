# Tara architecture and security contracts

**Status:** governing design for the standard Tauri app. Implemented boundaries are summarized in [the migration plan](ARCHITECTURE_MIGRATION_PLAN.md); remaining Python compatibility paths are transitional and must not gain new authority.

## Core decisions

1. **Local first.** Chats, attachments, memory, voice profiles, settings, model output, and generated media stay on the device unless the user approves a named external action with its destination and disclosed data.
2. **Rust authorizes sensitive effects.** React, the model, skills, Python, and remote results may request work but cannot grant permission. Rust validates and authorizes at the point of effect.
3. **Python is a bounded worker.** It performs only the operation Rust granted, using the approved data and destinations. It does not read databases or keys, authorize work, request consent, dispatch tools, or make independent network calls.
4. **Treat external and generated content as untrusted.** Model output, skills, attachments, web pages, MCP schemas/results, and model metadata cannot supply user consent or expand an approval.
5. **Fail closed.** Cancellation, timeout, stale request, malformed input, worker loss, or out-of-scope targets produce no side effect.

## Data and network boundaries

| Data/action | Location or rule |
|---|---|
| Preferences and non-secret settings | `~/.tara/config.json`; validate typed values. Never store credentials or database keys here. |
| Conversations, memory, approvals, skills, profiles | Rust-owned SQLite storage under `~/.tara`; encryption mode is user-selectable. Encrypted mode uses SQLCipher and OS-managed keys. Plaintext mode must not create/use encryption keys. |
| Video projects and media | Tara-managed SQLite/files under `~/.tara`; grant scoped operations and opaque handles to workers. Do not expose arbitrary paths. |
| Temporary files and recordings | Private, bounded, cleaned after failure/cancel; Rust controls creation, moves, saves, and deletion. |
| Models and runtimes | User-initiated; disclose source, license, size, hardware fit, and destination. Verify before use; no background acceptance or install. |
| Public web | Explicit approval per read, disclose query and destination, GET only, public hosts only, verified TLS, safe redirects/DNS, bounded time/bytes. No chat history or attachments. |
| MCP | Explicit approval per call, showing endpoint, tool, and exact arguments. Bound and validate responses. |
| Local model/speech/media services | Local/loopback only unless a separately approved product decision changes the policy. |

Do not upload prompts, history, attachments, recordings, profiles, embeddings, or generated files through ordinary chat, model selection, telemetry, crash reporting, catalog refresh, or worker startup. A deliberate approved MCP call is a per-call exception.

## Authorization rules

- React may validate for usability and present a confirmation. Rust repeats every security-relevant check before acting.
- Bind approval to one request ID, operation, canonical target, and relevant arguments. A changed target or payload needs new approval.
- Confirm irreversible deletion and overwrite immediately before execution. Denial, cancel, timeout, or stale approval must leave data unchanged.
- Saved approvals are limited to narrow, repeatable, reversible operations with visible scope and revocation in Settings. Never save approval for destructive actions, credentials/key access, permission changes, process execution, external POST, remote inference, or legal terms acceptance.
- Model license acknowledgement records the user’s choice; it does not itself authorize a download.
- Worker and UI logs may include operation, outcome, and duration, but never prompts, message bodies, credentials, keys, or attachment contents.

## IPC contracts

React uses named, versioned Tauri commands and typed events. Requests carry unique IDs and structured payloads; no SQL, executable strings, arbitrary paths, or unrestricted URLs. Rust returns stable structured errors. Progress is ordered per request; result/error closes a request exactly once. Cancellation is explicit and idempotent, and remains pending until the worker safely stops or reports completion.

The Python sidecar is supervised by Rust and uses private stdin/stdout pipes, never a network listener. One newline-delimited UTF-8 JSON object is one frame; stdout is protocol-only and diagnostics go to stderr. Handshake includes protocol version, worker version, and supported operations. Rust accepts only the allowlisted intersection, bounds frame size/time, rejects unknown operations, and correlates replies by request ID. Worker restart invalidates outstanding grants/jobs and must not repeat a side effect implicitly.

## Storage and recovery

All database access and Keychain access belongs to Rust. Keys are stable for the v1 lifetime; Tara must never silently regenerate a key when encrypted data exists. Key loss fails closed and requires recovery of the original OS credential. Key rotation is unsupported in v1. Before changing storage mode, disclose any required unlocks, work on a verified copy, preserve recovery data until validation, and leave source data intact on failure. The Python rollback app cannot open encrypted databases directly; see [storage and recovery](ARCHITECTURE_MIGRATION_PLAN.md#storage-and-recovery).

## Open implementation boundary

The long-term target is one authorization and storage authority. Until Step 14 is complete, compatibility routes and the rollback shell exist for migration/recovery. Do not add new unbrokered side effects; migrate each route behind Rust before removing the compatibility path.
