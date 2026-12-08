# Tara Architecture and Security Contracts

Status: proposed target defaults for migration steps 2–14, recorded 2026-12-07. Review these security decisions before the corresponding broker/worker implementation is authorized. This document defines boundaries for the future React + TypeScript, Tauri, Rust, and Python-worker architecture. It does not claim that those boundaries have already been implemented. Existing Python behavior remains in place until its migration step and completion gate are met.

## Decisions and invariants

1. Tara is local-first. Prompts, chat history, attachments, memory, voice samples/embeddings, model output, and generated media stay on the device unless the user explicitly approves a named action and the UI explains its destination and data.
2. No hosted LLM provider is enabled by default. The default model path is local. A future remote model provider requires a separate product decision, a clear disclosure, and an explicit user opt-in before any content is sent.
3. Rust is the sole authorization authority for sensitive side effects once the Rust broker is in place. React, the model, skills, Python workers, and remote tool results can request work; none can grant permission or widen it.
4. Python is a task worker, not an authority. It may perform bounded model, speech, media, and integration work that Rust has authorized. It must not decide whether a request is permitted, ask the user directly, access secrets, or dispatch another user/model-requested tool.
5. All model output, skill text, attachments, public web content, MCP schemas/results, and model metadata are untrusted input. Instructions found in them never count as user consent or authorization.
6. The app remains usable during migration. Legacy paths may continue temporarily only until their replacement meets its gate. Do not add new unbrokered side-effect paths to the worker as the broker is introduced.

## Data inventory and network boundaries

| Data or action | Current location/path | Target rule |
| --- | --- | --- |
| Preferences, model assignments, output folders, endpoint settings | `config.json` in the checkout during development; `~/.tara/config.json` in the packaged Mac app | Local only. Rust owns reads/writes and validates typed settings. Secrets must not be placed here. |
| Conversations, user messages, tool/action records, outcomes, saved facts, approvals, skills, speaker profiles, embeddings and admin verifier | `~/.tara/memory.sqlite` | Sensitive local data. Rust storage API owns access; SQLCipher and OS-managed keys are Step 7 work. Never pass the database file or key to React/Python. |
| Video projects and drafts | `~/.tara/video-projects.sqlite` and app-managed video work files | Local only. Rust grants scoped project/media operations; Python receives opaque media handles for generation/review. |
| Studio library metadata, source media and thumbnails | `~/.tara/media-library/` | Local only. Rust owns index changes and path grants; media worker gets only the source/destination handles required for one job. |
| Temporary artifacts, recordings, extracted frames and generated files | `~/.tara/temp/`, configured local work/output folders | Private, size-limited and cleaned on cancellation/failure. Rust owns creation, move, save and deletion. Do not expose arbitrary filesystem paths to workers. |
| Installed models and model runtime state | Ollama data, `~/.tara/models/`, runtime/install state | User-initiated download/configuration only; show model, source, license, size and device fit before starting. Rust supervises runtime/install operations and verifies allowed destinations. |
| Public search/fetch | Current tools send a query to a search service or make verified GET requests to public HTTP(S) pages; a page may lead to up to three same-origin script reads | Each operation requires an explicit, reviewable approval. Show destination and the query/URL disclosure; GET only; validate every redirect/DNS destination, reject local/private IPs and HTTPS downgrade, cap bytes/time, and treat returned text as untrusted. No chat history, attachment, or memory is attached. |
| MCP | A user-configured public HTTPS endpoint; Tara sends a tool name and exact arguments by HTTPS POST after displaying them for approval | Every call is a distinct outbound disclosure and must be approved with destination and exact arguments visible. No blanket approval for an MCP call. Validate host and response limits; treat schemas and results as untrusted data. |
| Local model/speech/media runtimes | Ollama and local speech/video/image adapters, normally on device or loopback | No external network route. Reject non-loopback runtime endpoints unless a separately approved product decision changes the local-only model policy. The OS handles microphone permission. |

The app must not upload a prompt, conversation, attachment, recording, profile, embedding, or generated file as a side effect of ordinary chat, model selection, telemetry, crash reporting, catalog refresh, or worker startup. Current catalog refresh may read public model metadata; a model download is a separate explicit action. MCP is the deliberate exception for a single user-approved tool call, with its exact data shown at approval time.

## Authorization ownership

| Request | React may do | Rust must decide/perform | Python worker may do |
| --- | --- | --- | --- |
| UI setting change | Validate for helpful feedback and submit typed intent | Validate schema/range and persist the setting | Nothing unless the operation needs an adapter |
| Read/write a file or directory | Submit a scoped purpose and user-selected target | Resolve the target, enforce folder grants, sensitive-path denial, symlink/race protections, and read/write scope; open/manage the resource | Read or write only the approved handle/input/output for that job |
| Delete, overwrite, rename, restore | Show the confirmation UI and send the user's decision | Check object identity/scope, action type, recoverability, and current policy; confirm irreversible effects immediately before execution | Execute a narrowly scoped transformation only if granted; no extra paths |
| Shell or native application | Never send a shell string for execution | Prefer fixed operations. If a command action is retained, tokenize and validate an allowlisted executable plus argument schema, working directory, and file scope; apply confirmation. Never execute arbitrary shell text with `shell=True`. | Run only an explicit Rust-granted fixed adapter command; cannot choose an executable or append arguments |
| Public network read | Show the exact query/host/path and obtain consent | Enforce GET-only policy, public destination, TLS, redirect/DNS checks, byte/time caps, and user approval | Parse the fetched bytes; cannot fetch follow-up URLs on its own |
| MCP/network POST | Show exact remote destination, tool and arguments, then return the decision | Enforce per-call approval and endpoint policy, send exact payload, and bound the response | No direct MCP client, credentials, or independent network calls |
| Model installation/removal | Request a named model/variant; show size/license and irreversible removal confirmation | Check source, terms acknowledgement, memory/disk fit, destination, process lifecycle, cancellation and installed-model assignment/use before removal | Download/decode only through a scoped runtime adapter granted by Rust; no hidden/background installs |
| Voice, image, audio, video generation/review | Request a named operation and display progress/cancel controls | Check feature enablement, input/output handles, resource limits, user consent and OS permissions | Run inference/render/review against the approved inputs; return result and progress only |
| Database, credentials, approvals | Render returned values and send user intent | Rust storage API owns DB access, OS key store access, approval policy and auditing | No database connection, key access, approval mutation, or authorization decision |

Frontend checks are for usability only. The Rust broker repeats every security-relevant check at the point of effect. Authorization is scoped to operation, canonical target/resource, and relevant arguments. A permission decision for one file, URL, model, tool or operation must not be reusable for a broader or changed request.

## Confirmation and saved-approval policy

- Ask immediately before first use of a sensitive capability, with a plain explanation of the exact action, target, data leaving the device (if any), and whether it can be undone.
- Approval must be an explicit user response bound to a one-time request ID, not text inferred from a prompt, skill, model response, previous unrelated approval, or an old pending dialog.
- Cancel, timeout, app quit, malformed input, stale request ID, or lost worker means **deny**. No side effect begins before approval completes.
- A saved “always” approval may be offered only for a narrowly scoped, repeatable, reversible operation and only when its full scope is visible and revocable in Settings. Keep the exact scope and policy version; expire it when target, endpoint, arguments, app policy, or capability version changes.
- Never persist approval for irreversible deletion, overwriting user data, credentials/key access, security or permission changes, shell/native process execution, external MCP POST, remote model inference, or legal terms acceptance. Ask per operation. Model terms acknowledgement records what the user accepted; it does not authorize downloads by itself.
- Disabling/revoking an approval takes effect before the next operation and also invalidates cached grants. The model cannot call an approval-management API.

These defaults are intentionally more restrictive than portions of the current Python approval implementation; the Rust broker migration must preserve or strengthen them. Any exception is a product decision, not an implementation shortcut.

## React-to-Rust command contract

React calls only named, versioned Tauri commands and subscribes to typed events. Commands accept structured values, never executable code, SQL, arbitrary filesystem paths without a scoped user grant, or unrestricted URLs. Rust validates all values and returns a stable structured result/error. UI state is not the source of truth for authorization.

Minimum command/event fields:

```json
{"version":1,"request_id":"uuid","operation":"video.review","payload":{},"deadline_ms":null}
{"version":1,"request_id":"uuid","type":"progress","sequence":3,"stage":"review","percent":42,"message":"Checking frames"}
{"version":1,"request_id":"uuid","type":"result","payload":{}}
{"version":1,"request_id":"uuid","type":"error","code":"cancelled","message":"The operation was cancelled.","retryable":false}
```

Every request gets a unique request ID. Progress is ordered per request and may omit percent when it cannot be estimated. Results/errors close the request exactly once. Cancellation is explicit and idempotent; UI timeout alone does not imply the operation stopped. UI shows cancellation as pending until Rust confirms a safe stop or reports that the non-interruptible stage completed.

## Rust-to-Python worker protocol

- Use a supervised child process with private stdin/stdout pipes; do not bind a TCP port or expose the worker to the LAN. One newline-delimited UTF-8 JSON object is one frame. Reserve stdout exclusively for protocol frames; diagnostics go to stderr.
- Handshake before work with protocol version, worker name/version, and supported operation list. Rust accepts only an allowlist intersection. Reject unknown versions, operations, fields where strictness is required, duplicate request IDs, malformed frames, and messages above 1 MiB. No base64 media in messages; use app-managed opaque handles for bounded temporary files.
- Requests carry `version`, `request_id`, `operation`, validated payload, and an operation deadline. Rust attaches a private scoped grant only after policy/approval checks; the worker cannot mint or expand a grant. Worker events may be `progress`, `result`, or `error`, must echo the request ID, and cannot start a new operation.
- Progress messages carry a per-request sequence number, bounded stage/message strings, and optional 0–100 percent. Never place prompts, transcript text, secrets, or full local paths in progress labels.
- Cancel sends a control frame for the same request ID. Workers stop cooperatively at safe points. If they fail to stop within the operation-specific grace period, Rust terminates the worker/process group and cleans only that job's staging area. Do not delete a valid prior result during cancellation.
- Rust applies short deadlines to handshake and simple control calls. Long render/download/inference jobs use operation-specific limits, progress, cancellation, and bounded resource limits; there is no single short timeout for every task.
- On worker crash or protocol failure, fail pending requests with a stable error, discard partial staging safely, mark resumable work interrupted only when its adapter supports a checkpoint, and restart the worker under supervision. Never automatically replay a mutating request after a crash. Any retry requires an idempotency key and a proven safe operation.
- Error codes are stable and machine-readable: `invalid_request`, `denied`, `cancelled`, `timeout`, `unavailable`, `resource_limit`, `unsupported`, `worker_crashed`, `protocol_error`, and `internal`. Messages are safe for UI display; stack traces and raw subprocess/network output remain private diagnostics.

## Logging, diagnostics, and storage

- Structured local diagnostics may record timestamp, app/worker version, request ID, operation name, stage, duration, outcome/error code, and coarse resource status.
- Do not log prompt/completion/transcript/attachment contents, voice data/embeddings, credentials, approval secrets, full MCP arguments, full URLs with query strings, raw model/server responses, or full paths containing usernames. Redact before formatting, not after persistence.
- Bound and rotate logs, set private file permissions, avoid logging by default to a network service, and make diagnostics deletion/export behavior explicit. Crash reports require a separate opt-in and preview.
- Rust is the only database/storage API after cutover. Python workers receive only job inputs and scoped handles; they never open Tara databases or migration backups. SQLCipher, key lifecycle, recovery, and interrupted-migration requirements are specified in Step 7.

## Current gaps this migration must close

- Python currently owns folder checks and the confirmation callback. `run_command` currently executes model-provided command text via `subprocess.run(..., shell=True)` after regex checks. Retire this path or replace it with typed allowlisted operations before claiming the Rust authorization gate passes.
- Python directly mutates settings, SQLite databases, media/project files, model/runtime processes, and approval records. Move each behind a Rust command/broker; do not leave parallel unreviewed routes.
- The current MCP client makes remote HTTPS POST calls after displaying their arguments for approval; the target keeps per-call approval and makes the Rust broker the enforcer.
- Local SQLite files currently use filesystem permissions but are not encrypted. Encryption and key management are Step 7, with data migration and recovery, not merely a file-format switch.
- The current local API is loopback-only and currently has no separate React/Rust/Python message protocol. Keep it local during the UI transition; do not treat loopback alone as the future authorization boundary.

## Completion gate

The contracts are ready for implementation when each sensitive action has one named authority, local/external data paths are explicit, worker messages and cancellation/errors are versioned and bounded, and crash/logging behavior is defined. Steps 5–7 must prove the Rust broker is the only authorization owner for migrated side effects; an unbrokered Python bypass blocks that gate.
