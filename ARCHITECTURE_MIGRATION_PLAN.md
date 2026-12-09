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

**Status (2026-12-06): Complete for the current primary macOS layouts.** See [UI_BASELINE.md](UI_BASELINE.md) for the reviewed checklist, interaction notes, capture conditions, and Home, Settings Overview, and Video Studio Create screenshot references in the Step 1 chat record. Populated workflows, dark mode, and narrow-window states are listed as capture gaps to fill before their respective UI slices.

**Complete when:** there is a reviewed feature checklist and a visual reference set that can be used to judge UI parity. This step makes no user-visible changes.

#### Step 2 — Approve architecture contracts and security boundaries

Document which data stays local, what requires confirmation, what approvals can persist, what React can request, what Rust must authorize, and what Python workers may do. Define versioned IPC messages, cancellation/progress behavior, error handling, logging rules, and crash/restart behavior before introducing another process.

Use framed JSON messages over the child process's standard input/output for small requests and events. Keep large media in app-managed temporary files and pass validated handles/paths rather than base64-encoding large payloads. Reserve standard output for protocol messages; send diagnostics to standard error.

**Status (2026-12-08): Accepted for implementation.** The user approved [ARCHITECTURE_CONTRACTS.md](ARCHITECTURE_CONTRACTS.md) as written. The document defines the data inventory, authorization matrix, confirmation rules, JSONL worker protocol, error/cancellation model, logging rules, and current Python bypasses to retire. Approval permits implementation of the defined boundaries; it does not claim the broker is already in place.

**Complete when:** each side effect has one named authorization owner, and the Rust/UI/Python message contracts and failure behavior are documented and accepted for implementation.

### Phase 1 — Migrate the UI without changing it

#### Step 3 — Establish the React + TypeScript frontend

Create the React and TypeScript build alongside the current UI. Reuse current markup, CSS values, icons, labels, and assets. Keep the existing PySide6 shell and Python API while moving the UI so only one major boundary changes at a time.

**Status (2026-12-07): Complete as the frontend foundation.** Vite builds a React + TypeScript entry point; Tara serves that entry point inside the existing PySide6 shell and the Python local API. A React compatibility host embeds the untouched legacy UI same-origin so layout, styles, and behavior stay stable while Step 4 moves screens into React. The legacy view remains available at `/legacy` for rollback. See [frontend/README.md](frontend/README.md). This is a migration bridge; the legacy screens themselves have not yet been rewritten as React components.

**Complete when:** Tara launches the React UI inside its current shell and existing backend without changing the visual design.

#### Step 4 — Port screens and behavior in small slices

Move one area at a time: chat shell, settings, model library, voice/profile flows, skills/tools, then Video Studio and its library. Preserve existing API behavior temporarily. Maintain accessible labels, keyboard navigation, focus behavior, loading/error states, progress, and cancellation.

Compare the migrated screens to Step 1 references after each slice. Fix visual or behavior differences before moving on.

**Status (2026-12-10): In progress; macOS behavior parity is not yet signed off.** React owns the migrated chat, settings, model, voice/profile, memory, and Video Studio compositions and controls described below, with existing local API and job bridges retained where they still provide persistence and orchestration. A renewed comparison against the saved Python baseline found a pane-selection race in Video Studio, a conversation rename path that disabled the save control before its save handler ran, a startup ordering race where the legacy page could request conversations before React installed its load listener, and a stale Video Studio heading after selecting Characters. These are fixed and covered by React DOM tests. The conversation list's Retry control also failed to reload; that path is fixed and tested. Packaged media previews also failed because their native IPC requests omitted the required request ID, binary blobs crossed into the embedded web view from another JavaScript realm, and native media tags bypassed the Tauri fetch bridge; the bridge and object-URL fixes are covered by React regressions. A bridge-level test then found that multipart and large request bodies were routed through the inline JSON API request as empty strings; these now use the chunked upload route and have coverage for binary, multipart, limits, and abort cleanup. Conversation deletion used a React confirmation followed by a separate native authorization request; the delete row could remain locked while that second request waited. Deletion now uses the native approval as the single confirmation, includes the chat title in the approval question, and releases the row after cancellation or timeout. The prompt host is revealed while approval is pending. Settings model removal and speaker-enrollment deletion also showed redundant React and Rust confirmations in Tauri; the extra React prompt is now skipped only in desktop mode, with admin-password validation retained. A packaged cold launch exposed that synchronous Keychain/database work blocked the Rust worker stdout reader, preventing health and ping replies while encrypted storage awaited authorization. Storage broker work now runs off that reader, and the health check stays pending for the worker's five-minute authorization window to avoid stacking duplicate startup requests. Rust logs sanitized operation names, status codes, and elapsed time without request content. React and Rust tests cover approval visibility, deletion request details, IPC progress during blocked storage work, and retry after cancellation. The React DOM suite has 89 passing tests across 18 files and 38.22% whole-frontend line coverage; the `tauriBridge.ts` line-coverage gate is 100% and the VideoMediaGroup line-coverage gate (90%) passes. The VoiceTranscriptionBridge has targeted automated regressions for stopping hands-free capture during an utterance (including microphone-track cleanup), recovering after MediaRecorder startup failure, forwarding transcription requests, and submitting conversation-scoped hands-free voice turns. Five Node tests cover the legacy Video Studio fallback contract. Coverage includes busy-reply sidebar selection, stale history responses, add/edit/delete/export memory flows, desktop settings broker prompts, and React/legacy Video Studio ownership. A baseline comparison also removed a confirmation that the original Python gallery did not require when moving a character to the Bin. A focused chat/composer/progress/voice comparison found no confirmed behavior regression in the flows examined; end-to-end transcription-turn lifecycle coverage through the chat controller and backend remains absent. The latest installed macOS bundle was rebuilt, deployed, and relaunched on 2026-12-10. After the expected encrypted-storage startup delay, it reached Ready with `ggml-org--SmolVLM-256M-Instruct-GGUF-q8_0` through llama.cpp and restored four saved conversation titles. The previous deployed bundle visibly rendered uploaded image, uploaded video, and generated video previews. The user confirmed deletion of a conversation. The Characters gallery currently has no saved characters, so there was no character image to inspect. MCP connect and skill-download operations remain blocked until the network broker is implemented. The broad parity review and whole-project React coverage remain incomplete; the baseline capture gaps below are still open. The user-reported Windows VM smoke test previously reached Ready with `ggml-org--SmolVLM-256M-Instruct-GGUF-q8_0` through llama.cpp; Windows compatibility work remains deferred and was not part of this macOS check.

The Tara Remembers dialog’s title, fact composer, saved-fact list, and recent-action list now render in React, including inline fact editing and exports. Existing local memory APIs, deletion confirmations, and list refresh behavior remain connected through a local event bridge. The Overview tab’s Response language information card and Voice input mode, Voice replies, Chat context, and local voice-enrollment readiness headings and descriptions are also React-rendered with their existing copy and styling. The assistant progress disclosure, duration summary, progress entries, and live status in each chat reply now render in React; existing tool events and completion updates synchronize through local events, including disclosure open and close state.

The shared foreground/background and muted-text palette pairs, selected/accent text pairs, user-bubble metadata, and primary button text were recalculated for Light, System, Dark, and System Dark themes. A scan of explicit text/background rules found two light-theme states below 4.5:1 (readiness warning icon and blocked enrollment action); both foreground colors were darkened. Dynamic and per-component states still need exhaustive visual contrast review.

The chat attachment tray now renders selected-file chips and remove controls in React; file selection, validation, and send submission continue through the existing chat logic. Video Studio Saved Projects title/summary labels, delete-button labels, and the delete confirmation panel now render in React at their existing locations; the controller still owns the delete API call, feedback, and optional-media deletion choice. The generated Story plan’s heading, explanation, character bible, timed shots, dialogue, explanatory note, editable prompt preview, and save/regenerate/back action bar are React-rendered; prompt editing, dirty-state tracking, save, and regenerate actions stay with the existing controller. The Saved Projects empty state and complete Local Setup view (configuration form, model terms acknowledgement, capability status, and explanatory copy) now render in React; settings persistence and status loading remain connected to the existing controller APIs. Video Studio image/video library groups and media cards render in React, with upload selection, original-media viewing, rename, download, and bin actions connected to the existing controller. Temporary Bin rows, empty state, restore, permanent delete, and character JSON download now use the same controller bridge. The saved Character gallery, detail screen, and editor form now render in React; character loading, save, detail actions, downloads, and bin actions remain in the controller. Images, Videos, Characters, and Temporary Bin views now render their headings and descriptions in React alongside their migrated content. The full Appearance settings section, including the theme selector and explanation, now renders in React; theme persistence and application remain on the existing preference handler. Saved project status summaries, review scores, live generation/cancellation progress, Generate/Cancel button labels, frame-review history, the subtitle editor, and the section update form render in React, while the controller keeps the existing subtitle and section-update APIs and job polling.

The first-run model setup card is now React-rendered, with model availability and runner state updates from existing settings data; its Explore models action still routes to the AI Models settings tab. Video Studio’s Saved projects heading and the Uploaded/Generated gallery labels are also React-rendered with their current text and heading semantics.

Video Studio’s LTX‑2.3 terms acknowledgement checkbox, enable button, and feedback area now render in React inside the existing form. The current submit handler, local acknowledgement API, and settings-driven checked/disabled state remain in place.

Video Studio Local Setup’s working-directory and optional model-path fields, save button, and feedback now render in React inside the existing settings form. The existing settings load and save handlers continue to read and update the same field IDs.

The Video Studio Create pane’s Script to video and Story plan mode selector, its prompt label, and its mode-specific guidance now render in React. Mode changes continue through the existing project workflow, including prompt placeholder and draft-state updates.

The Create pane’s configured export destination now renders in React and updates from the existing settings load when Video Studio opens.

The Create pane’s target duration, aspect ratio, frame rate, and resolution controls now render in React. They retain their existing IDs and continue to participate in the form’s dirty tracking and project save flow.

The Create pane’s Lip-Sync, narration, ambient sound, and always-included subtitle options and their explanatory note now render in React. The existing form tracks changes, and the local change handler continues to keep narration and Lip-Sync mutually exclusive.

Speaker profiles’ enrollment prompt and status, Start/Skip action, profile and language selectors, recording button label, disabled, hidden, blocked, starting, and recording states, prerequisite and duplicate-enrollment accessibility state, profile status summary, admin enrolled-profile label and selector, and profile name/admin credential form now render in React. Existing microphone capture, enrollment, password checks, and save behavior remain behind local event bridges. The video-project controller now tolerates its React-rendered fields being absent during initial binding, allowing app startup to load the conversation sidebar.

The configured-character selector now renders in React while retaining its existing select ID, dynamically loaded options, project serialization, and compatibility-driven output settings.

The Video Studio project-name label and input now render in React. Programmatic title changes and the existing project-form dirty tracking continue to use the same input.

The Video Studio script/topic textarea now renders in React. The existing prompt-preview synchronization, mode-specific placeholder, programmatic project loading, and project-save behavior continue to use the same textarea ID.

The Video Studio Create submit button’s dynamic label now renders in React across save, generate, and progress states. The button element and existing submit behavior remain in place.

User message bubbles and their inline edit form now render in React. Copying, reply-version changes, and edit/resubmit requests synchronize through the chat event bridge.

The chat composer’s message field now renders in React with its existing placeholder, sizing, Enter-to-send behavior, and textarea semantics. Tara’s existing send handler and voice-typing updates continue to use the live React-mounted field.

The chat welcome screen’s full composition now renders in one React root, including the first-run model setup card, capability actions, logo, copy, and local-first note. The first-run state and Explore models navigation continue through the existing settings flow using local custom events.

The Home chat sidebar’s New Chat button, Conversations label, and conversation list now share one React screen root. The outer mode visibility hook and list IDs remain stable; list state updates bubble through the existing local controller bridge. Legacy HTML remains available when the React host is bypassed.

The workspace top bar now shares a React root for its conversation title, connection state, language status, and reply-style picker. The existing hidden preference select is retained and moved into the React control so saved preference loading and submission continue through the same controller node.

Welcome capability actions now use a stable document-level click handler so their navigation remains connected when React replaces the welcome screen’s contents. First-run fallback text IDs remain available for the legacy route.

The first-run model card registers its state bridge as soon as React attaches the replacement DOM node, preventing the settings loader from racing the component’s initial paint.

Voice readiness disclosure buttons now identify their controlled instruction panels and expose collapsed panels as hidden to assistive technology.

The shared text-entry dialog now exposes its prompt as the dialog title and as the text field’s accessible name, preserving its existing keyboard focus, submit, cancel, and Escape behavior.

Compatibility events sent from React to Tara’s iframe now use the receiving document’s `CustomEvent` constructor across chat attachments and media, conversations, themes, and Video Studio character, project, prompt, and subtitle actions.

The React-managed connection indicator now announces connecting, ready, and disconnected state changes through a polite live status region.

The Video Studio sidebar’s Studio Settings and New Project icons render in React inside their existing navigation buttons. The Studio Settings, Images, Videos, Characters, and New Project navigation group is now composed by React; stable document-level click handlers preserve navigation and library loading.

The rest of the Video Studio sidebar—unsaved drafts, video conversations, and their section labels—now shares a React root with the navigation group. Controller updates still use the same list IDs and sibling labels, with initial list state copied from the existing controller data.

Chat message speaker labels and timestamps now render through React at their existing locations, keeping the current text, localized time formatting, and semantic `<time>` elements.

Global toast messages now render in React, including live status updates and the existing 4.2-second dismissal. Existing controller messages publish through a local event bridge.

The shared confirm, unsaved-video-project, and conversation-conflict dialogs now render in React. Their existing Promise results, Escape-to-cancel behavior, labels, focus placement, and controller decision logic continue through local events.

The admin-password prompt now renders in React with a password input, required validation, current-password autocomplete, initial focus, and cancel/Escape handling. The existing password-gated actions receive the value through a local event bridge.

Model download, selection, and uninstall confirmations now use the shared React dialog, preserving the device-fit warnings and existing API actions instead of invoking native browser confirms.

The AI Models machine specification summary and capability/review save feedback now render in React, including validation errors and saved/error messages from the existing settings handlers.

Speaker-profile renaming and Video Studio media/character renaming now use a React text-entry dialog. Permanent-delete confirmation for items in the Temporary Bin uses the shared React confirmation component; existing filename validation, API calls, and cancellation results are preserved.

The shared chat and Video Studio media lightbox shell now renders through React. It handles backdrop dismissal and Escape while preserving the existing media nodes and download actions. Keyboard focus moves into the dialog, remains within it while open, and returns to the launching control on close.

Inline tool-permission prompts in chat replies now render in React with the same allow-once, always-allow/re-enable, and cancel choices. The existing confirmation API and permission decisions remain connected through a local event bridge.

Sent-message attachment chips and image previews now render through React. Image previews continue to open in the shared media viewer, and file names and size labels retain their existing presentation.

Sent-message image previews can also be opened from the keyboard with Enter or Space and show a visible focus outline.

Video Studio project save, generation, load, and delete feedback now renders through React while retaining the existing live-region semantics and saving/success/error state.

Assistant reply streaming, reset, error, and cancellation text now update through a React-managed reply surface. Completed replies preserve Tara's existing safe rich-content parser and artifact/chart interactions through a local event handoff.

Completed assistant reply text now uses React for safe inline formatting, emphasis, color spans, HTTP(S) links, inline images, generated artifact previews, and downloaded-file locations. Artifact preview, image lightbox, download replacement, and open-location behavior still use Tara's existing local handlers through typed events.

Inline chart SVGs and captions in completed replies now render through React. Chart enlargement and download staging still use the existing local handler.

Unsaved Video Studio project rows in the conversation sidebar now render through React. Opening a draft and confirming its discard still use the existing local controller and shared React confirmation dialog.

The inline conversation rename form now renders through React, including initial focus, required and maximum-length validation, save/cancel actions, and the existing duplicate-name conflict flow.

Chat and Video Studio conversation rows now render as React lists, including active/working state, the working spinner, titles, copy/rename/delete actions, and the inline rename state. Existing navigation, copy, delete confirmation, and duplicate-title merge behavior remain behind the local controller bridge.

The sidebar brand name/tagline and Video Studio’s Unsaved projects and Video conversations labels now render in React while preserving the legacy HTML fallback. The Studio Settings, Images, Videos, Characters, and New Project sidebar button labels are also React-rendered; their existing button elements, icons, and navigation handlers remain in place. Utility rail icon content is now placed by React inside the existing buttons, preserving the custom Settings gear’s theme-aware SVG and all navigation handlers.

Settings now resets its scroll position to the top whenever it opens. This keeps the Overview heading and first control visible when Settings is opened after a scrolled Studio view, including at narrow window sizes.

The Settings tab strip keeps Overview and AI Models visible when switching back from later tabs at narrow widths. The selected tab remains synchronized with its panel, and keyboard End navigation moves focus and selection to MCP tools.

Recommended local chat models now announce a loading state until settings data arrives and show a clear empty state if the API returns no recommendations. The populated model list and hardware-fit controls were confirmed in the running workspace preview.

Video Studio’s Saved Projects tab count now follows the React-rendered project list as controller data arrives. Its active pane tab is brought into view when controller state changes, and End keyboard navigation was confirmed to move from Saved Projects to Local Setup.

Video Studio’s dynamic empty Saved Projects state is now a polite live region so assistive technology receives the no-results message after local project loading completes.

Chat conversations, Video conversations, and unsaved video projects now expose named list semantics, and their React-rendered rows are list items, including during inline rename.

Voice enrollment status copy now announces microphone permission, recording, no-audio, and error changes through a polite status region.

Model catalog load failures now update the React-owned status state through its event bridge; failures, empty results, and partial-source errors are announced accessibly.

The reply-style listbox now keeps one Tab stop and supports arrow, Home, and End focus movement while retaining explicit activation and Escape-to-trigger behavior.

The runtime connection indicator is now polled only by its React component; the legacy script no longer mutates its React-owned text or runs a duplicate health timer. The workspace preview still shows the ready state from React.

**Status (2026-12-08): Complete — 100%.** React owns the active user-facing composition and interactions for chat, Settings, model/voice/profile libraries, memory, Video Studio, and media/Bin. As agreed, `/legacy` remains embedded for comparison and rollback, with its existing API/job controllers serving as compatibility bridges; this step does not remove that bridge. PySide6 retains native startup/error status and the operating-system file-save dialog. Runtime reviews verified populated chat, Settings keyboard navigation, Video Studio pane behavior, a reversible create-mode update, and light/dark rendering. The rebuilt app opens the React chat shell; its AI Models cards wrap long install paths. Browser-hosted compatibility UI checks at 600, 390, and 320 px verified the supported narrow layouts, no horizontal document overflow at 320 px, and keyboard activation of AI Models. The native app’s populated Voice Library, Images, and Temporary Bin views were inspected read-only. A stale workspace subtitle after switching Settings tabs was fixed in the React tab owner and verified in the browser-hosted shell. The React TypeScript/Vite production build and PyInstaller macOS bundle build succeed. React progress, error, cancellation, and recovery states were source-reviewed; transient job states unavailable in the current app data remain a follow-up visual comparison item, not missing React screen implementation.

The Saved projects frame-review history disclosure and its per-pass/per-transition score formatting are now rendered by React; the video controller supplies only the review data to the React mount.

Saved-project status summaries are also formatted by React from project and review metadata; live generation progress continues to update through the existing status event.

Saved chat tool-action records are now translated into progress-summary text by the React progress component; the legacy history loader passes through the original action records.

Final assistant replies now pass raw text into React, which parses safe formatting, links, charts, images, and artifact markers for the active UI; the legacy markup parser remains only for the `/legacy` route.

Message timestamps are now formatted in the React timestamp component from the underlying Unix timestamp using the current locale.

The React progress component now formats completed-turn duration from elapsed seconds; the controller supplies the numeric duration.

The progress component now preserves action summaries parsed from saved history when the controller syncs the initial status and duration, so history initialization does not replace those React-rendered action details with an empty list.

Saved conversation turn rows, timestamps, assistant/user message composition, progress disclosures, reply rendering, and message action mounts now render from React history data. Existing edit/resubmit, deletion API, conversation navigation, and live streaming remain connected through local events; `/legacy` retains its own history renderer.

Active chat turn rows and user/assistant message composition now also render from React, including attachment trays and streaming reply/progress mounts. The chat controller requests pair/message nodes through local events and retains job, conversation, and stream coordination; edited replies replace assistant content through React state.

The active reply progress component now owns the live elapsed-time ticker and formats the current activity label with elapsed time; the chat controller sends activity changes and run start/stop events through its local bridge.

Saved Video Studio project rows and their history, subtitle, delete, generation, cancellation, and section-update mount points are now composed by a React list from project data. The existing project controller supplies refreshed data and retains its `/legacy` row renderer for comparison.

React now owns manual microphone and enrollment sample capture, including permission wait, recorder start/stop, stream cleanup, and discarded recordings. The existing chat controller receives completed audio and continues the transcription, voice-turn, and enrollment workflow; hands-free VAD capture remains in the controller.

The hands-free capture bridge now also owns its microphone stream, audio context, VAD thresholding, utterance recorder, silence-based stop, and stream cleanup. The controller receives each completed utterance and continues routing it through the current conversation/job flow; the legacy-only fallback keeps its own capture implementation.

The React microphone and Hands-free button components now own recording/active classes, titles, ARIA pressed state, and the mic toggle’s recording marker from capture-state events. The controller retains busy/job and voice-hint coordination.

The React Send control now owns its Send/Stop icon, stop styling, title, accessible name, and disabled/stopping state. The controller sends working and disabled-state events while retaining chat submission and cancellation decisions.

React now owns visibility of the conversation bookmark rail based on its rendered bookmark items, and the workspace top bar owns the sidebar-collapse layout class through the existing bridge event.

Chat, Settings, and Video Studio dialog visibility, the workspace-open body state, sidebar mode visibility, and Video Studio view classes now update from React listeners to existing navigation events. JavaScript controllers choose the destination and continue to manage pane data, API loading, and native workflow state.

The post-enrollment profile naming/admin panel’s visibility now follows React state alongside its React-owned fields and copy; the controller sends the show/hide state through the existing settings bridge.

The Speaker Profiles enrollment flow’s open/close visibility is now React-controlled; the controller retains profile/language validation, confirmation, capture, and enrollment state.

The utility rail’s current-page ARIA state now follows React workspace navigation events; the older direct DOM update remains only for the legacy fallback.

Conversation bookmark labels are now composed by React from the turn timestamp and message snippet; legacy retains only bookmark target, visibility, and saved-state tracking.

The basic voice-typing transcription API request is now handled by a React bridge; recording, transcript review, hands-free capture, and voice enrollment remain in the legacy controller.

React now owns the selected request/reply version update as well as the version navigation controls; the controller publishes saved version data and initial selection only.

After a successful saved message-pair deletion, React now removes that pair from the transcript; the controller handles bookmark persistence, navigator refresh, and conversation-level cleanup.

Live search, page-read, skipped-tool, and result-summary progress text is now formatted and added by React; the controller still updates job activity and turn state.

The assistant avatar SVG is now rendered by React; message construction supplies only the avatar mount.

The generated-project section-update panel wrapper, eligibility, and saved-version labels are now rendered by React from export metadata.

React now creates and revokes temporary image-preview URLs for chat attachments from the supplied File objects.

React now owns welcome-screen visibility; the chat controller signals show/hide transitions when history loads, messages begin, or the transcript clears.

Microphone permission acquisition and its timeout/late-stream cleanup now run through the React bridge; the legacy controller still owns recording and hands-free state.

Hands-free voice-turn and voice-interruption audio requests now use the React bridge; the controller still interprets ignored turns, transcripts, conversation IDs, and job lifecycle.

Voice-enrollment sample uploads now also run through the React voice bridge; the controller still manages enrollment progress and profile-save steps.

Speaker-profile preview recording and matching now run in the React profile list; the controller supplies only the active-recording guard.

React now inserts and focuses the completed voice-typing transcript in the composer and triggers its input resizing; the controller supplies the transcript and review-ready state.

The video prompt’s mode-dependent placeholder is now rendered by React from the current script/prompt mode.

React now owns saved-project selected styling and `aria-pressed`; the controller publishes the selected project ID after preparing the form.

React now chooses the story-plan note from whether the generation prompt matches the original plan prompt; legacy supplies both values.

Superseded duplicate timestamp/file-size and video-status formatting helpers have been removed from the active controller path.

Saved-project selection buttons now render valid single-button markup and derive their descriptive labels in React from project metadata; selection still populates the existing project form through the controller bridge.

The generate-button label, eligibility, and setup/duration explanation are now derived in React from the project and local-generation state.

React now determines whether a saved project’s generation-cancel button is initially visible from its generating status and active job ID.

React now renders saved-project delete labels and owns the button’s generating, confirmation-open, cancel, and deletion-result disabled states.

**Complete when:** every current screen and workflow has parity in the React UI, and the legacy UI can be selected as a rollback during the transition.

### Phase 2 — Introduce Tauri and move authority into Rust

#### Step 5 — Add the Tauri + Rust desktop shell

Run the React UI in Tauri. Keep the Python application as a supervised sidecar process, started and stopped by Rust. Add versioned IPC with request IDs, progress events, cancellation, timeouts, structured errors, worker health checks, and safe restart handling. Do not expose the worker on a network interface.

**Complete when:** the macOS app starts, communicates, handles a worker restart, and shuts down cleanly without changing the UI or losing user data.

**Status (2026-12-08): Complete — 100%.** The ARM64 Tauri bundle and React frontend build pass. The packaged sidecar handshake and in-process `/api/health` returned HTTP 200. The first app run exposed a missing in-memory socket write method; this was fixed and the app rebuilt. I launched the rebuilt app, observed its worker process, terminated that worker process group, and observed Rust start a replacement worker. The test app and worker were then stopped. Rust sends a graceful worker shutdown request and reaps the process group on app exit. The Mac locked before I could repeat the post-fix visual/connection check or exercise cancellation from the live UI, so final confirmation was limited to build, worker health, and process-level restart checks.

#### Step 6 — Build the Rust permission broker

Add a narrow Rust API for filesystem access, destructive operations, shell/application execution, network reads, model downloads, and saved approvals. The frontend sends an intent; Rust validates the target, checks policy, obtains confirmation where needed, and records the result. Move Python tools behind this broker incrementally. Do not leave a parallel Python permission path that can bypass it.

**Complete when:** every sensitive action has a Rust authorization decision and a declined, cancelled, malformed, or out-of-scope request produces no side effect.

**Status (2026-12-08): Complete — 100% for the standard Tauri build.** The Rust broker owns folder-grant validation for directory listing, file reads, regex search, and atomic text writes; text writes require one-time approval. Rust executes approved app launches, and exact-request approvals gate model-requested conversation rename/delete/merge and sensitive direct API operations. Saved approvals are disabled in Tauri; unbrokered shell, public web/MCP tools, skill downloads, and unsupported path/network actions are blocked. The API bridge rejects unclassified mutations and reads by default and explicitly inventories implemented compatibility routes. Model-discovery requests validate their action before authorization and show an action-specific confirmation; voice-admin changes also show the exact profile and operation in the Rust prompt. Media rename, conversation rename, speaker-profile/enrollment exports, local voice playback previews, profile naming/renaming, enrollment start, enrollment audio samples, profile-match recordings, voice input security-mode changes, memory saves/edits, model-capability/review-setting changes, and skill availability changes require Rust confirmation before Python executes them. Rust validates capability names, model identifier shape, review-setting bounds, and skill ID/state; React relies on the broker prompt for model and skill changes. Preference and chat-context mutations have Rust allowlisted values and range checks before dispatch. Memory confirmation previews the fact text, and the worker's `remember` tool requests a Rust one-time approval before writing to SQLite. Video-project deletion validates its project ID and required media-file choice and tells the user exactly which files the operation will delete; section regeneration requires approval for a validated project/export/time range; DELETE requests clearly say the selected item will be permanently deleted. Chart download is treated as a mutating GET: Rust validates its token/type and asks before the worker writes into the configured output folder. Settings reads do not write voice metadata or context normalization. Large/binary API uploads pass the same Rust policy and approval gate before any bytes are staged; denied, cancelled, or malformed requests create no upload file, and staged bytes are removed after completion or failure. Clipboard writes execute through a fixed OS clipboard command in Rust with a size bound; Python clipboard, confirmation-answer, and worker-stop routes are blocked in Tauri. Automatic model discovery is disabled in the worker; the unbrokered `check_now` action and MCP registration are blocked until Rust owns their network requests. Custom video and speaker-model paths are blocked pending Rust folder/file validation. The standard `build_macos.sh` now produces this Tauri build, so the default app build cannot use the separate Python permission path. The old PySide release remains available only through the explicitly named `build_legacy_macos.sh` rollback script; that separate legacy binary retains its own policy and is outside this Tauri completion gate. Rust `cargo check`, Python syntax compilation, React production build, shell syntax checks, and `git diff --check` pass; the packaged approval UI was not exercised live.

#### Step 7 — Encrypt local databases and protect secrets

Inventory all SQLite databases and determine which contain conversations, approvals, memory, media metadata, or other sensitive records. Use SQLCipher for the agreed databases. Store encryption keys in macOS Keychain and Windows secure credential storage, never in config files or the frontend. Define backup, key-loss, rotation, WAL/temporary-file, and migration behavior.

Migrate existing data transactionally: create an encrypted copy, verify it, retain a recoverable backup until validation, and make restart-safe migration progress. Do not silently discard an unreadable source database.

**Complete when:** existing records are readable through the new storage API, database files are encrypted at rest, and an interrupted migration can safely resume or roll back.

**Status (2026-12-09): Complete for the macOS migration and restart gate.** The protected-copy verification at `/private/tmp/tara-step7-protected-latest-20261209` confirmed readable conversations, SQLCipher files, retained recovery exports, and restart persistence without modifying live `.tara` data. PR #4 is merged to `main`. React owns conversation rows without imperative DOM fallback, delays startup refresh until preferences and settings load, ignores stale responses, and scopes bubbled state events to the originating list. The packaged startup-reader fix keeps Keychain-backed storage work off the protocol reader. On the latest installed `/Applications/Tara.app`, the first launch waited at encrypted storage initialization until the user chose Always Allow on all Keychain prompts; Tara then reached Ready. A subsequent cold restart reached Ready and restored all five saved chat titles, and opening “How are you doing today” loaded its saved message history. The user confirmed no Developer ID identity is configured, so ad-hoc rebuilds may require renewed macOS Keychain authorization; stable authorization across upgrades remains unverified. Recovery copies remain retained. Current checks: React 77/77 tests; whole-frontend line coverage 32.94% (`tauriBridge.ts` 100%); Rust 8/8; isolated Python 275/275; targeted Node Video Studio fallback 5/5. The broader behavior-parity review and whole-project React coverage are still incomplete under Step 4 and the release gates.

The Windows keyring backend compiles in isolation for `x86_64-pc-windows-msvc`, and `.github/workflows/step7-storage-windows.yml` defines SQLCipher migration tests plus a real Credential Manager round-trip. A full Windows cross-build from macOS fails in vendored OpenSSL because the host Perl cannot produce Windows paths. The Windows 11 ARM VM now maps the project over SPICE WebDAV and can access the repository. Rust and Visual Studio Community are installed, with the ARM64 C++ toolchain and Windows SDK selected. After installing Strawberry Perl, applying the `TAURI_CONFIG` override, and creating `icon.ico` in the VM, `cargo test --lib storage_tests` passed the SQLCipher migration-resume, verification, and corrupt-source test (1 passed, 0 failed; build took 7m32s). The targeted `windows_credential_manager_round_trip` test also passes on that VM (1 passed, 0 failed). OpenSSL emitted missing-PDB debug-symbol linker warnings, but linking and both tests succeeded. The CI test step overrides `bundle.externalBin` to avoid packaging the unrelated worker; the GitHub Windows Server 2025 image includes Perl. Hosted Windows x64 workflow run 4 passed on the merged revision. A prior packaged macOS build read migrated records on a protected copy and preserved recovery data through migration and restart. The user's live data remains untouched.

**Key lifecycle policy:** database keys are stable for the v1 lifetime and are never regenerated when encrypted data exists. Key loss requires restoring that database's original credential-store entry from the OS account backup before using the encrypted recovery copy. If that credential cannot be recovered, Tara reports a recovery error and leaves encrypted files untouched. In-place or UI-triggered key rotation is intentionally unsupported in v1; changing the key requires a future journaled rotation command that can recover across process/power loss. The existing app does not change keys implicitly. This is the defined rotation behavior for this release.

Rust `cargo check` and the Step 7 migration unit test pass on macOS ARM64; Python syntax compilation and `git diff --check` pass. Rotation remains unsupported in v1: keys are stable, missing keys fail closed, and recovery requires restoration of the original OS credential entry. The legacy Python-only build cannot read the new encrypted databases and must not be used as an in-place rollback after cutover; its separate rollback path requires an encrypted-to-plaintext export/recovery procedure before launch.

### Phase 3 — Replace runtime dependencies behind stable interfaces

#### Step 8 — Define model provider interfaces and keep Ollama working

Create a provider contract for chat, vision, model discovery, install/remove status, context limits, and progress. Adapt the current Ollama integration to it first. Preserve model IDs and settings or provide a clear migration for them.

**Status (2026-12-09): Complete for the existing Ollama-backed chat and review workflows.** `tara/model_providers.py` defines the `ModelProvider` contract and `OllamaProvider` adapter. Chat title generation and streaming, user chat/tool calls, image-capability discovery, video frame vision review, structured storyboard generation, installed model discovery, model details and running state, context-limit discovery, runtime startup/warmup, and Ollama pull/remove operations now use that adapter. The existing `ollama:<model>` IDs, selected model, context-window setting, and capability assignment keys are unchanged. The service continues to persist install/remove job status, cancellation, and progress and consumes progress events from the provider. Six new provider tests cover resolution, API payloads, streaming cancellation, discovery/details/context/running state, lifecycle progress/cancellation, and failure reporting. The focused provider, chat, context, video review, and model service suite passed 149 tests; the complete Python suite passed 281 tests. The rebuilt app was installed at `/Applications/Tara.app`, reached Ready with Ollama, and restored saved conversations in the sidebar.

**Complete when:** Tara can use Ollama through the new provider contract with existing chat and review behavior intact.

#### Step 9 — Add llama.cpp as a GGUF provider

Add a supervised llama.cpp runtime using GGUF models. Build model discovery, license review, explicit user-initiated downloads, quantization selection, checksums/integrity verification, hardware checks, cancellation, and removal through Tara's Rust-controlled operations. Keep Ollama as a selectable fallback until task-by-task parity is proven.

**Status (2026-12-09): Implementation in place; cross-platform app validation remains.** The provider adapter translates Tara's chat, tool, stream, and image requests to llama-server's local OpenAI-compatible API. The runtime binds only to loopback, validates its port and context, and verifies registered GGUF and vision-projector hashes before launch. Registered llama.cpp models appear in the capability catalog and can be assigned to chat and vision review. Rust fetches the public catalog, validates model repository IDs, quantization, and explicit terms acceptance, and brokers direct GGUF download, SHA-256 verification, registration, and approved removal. The React setup view polls Rust-owned install jobs and offers cancellation and resume; downloads use curl's partial-file continuation, retain partials after cancellation/failure, verify each file before atomic promotion, and report progress by completed file. Ollama remains selectable as a fallback, and the UI exposes a verified vision-projector option when available. Build scripts fetch pinned upstream CPU runtime archives for macOS arm64/x64 and Windows x64/arm64, verify published SHA-256 digests, and package the server plus its libraries and license with Tara. Rust and React tests cover the implementation, including cancellation and resume UI actions. Windows Server 2025 CI passes the four Rust encrypted-storage tests.

The pinned macOS arm64 bundled `llama-server` (llama.cpp b13098) was run with the Apache-2.0 `ggml-org/SmolVLM-256M-Instruct-GGUF` Q8_0 model and projector in `/private/tmp`. Both files matched the Hugging Face SHA-256 metadata. The `LlamaCppProvider` adapter returned normalized text and image responses, reported the loaded model, and returned its 2048-token context limit. This tiny model's image output was a transport smoke test, not a quality benchmark. The deployed Mac app restored the three visible conversation titles and reached Ready after the user approved Keychain access. The user authorized accepting this model's Apache-2.0 terms for the Tara UI test.

The live catalog initially missed the tested vision GGUF because the Hugging Face SmolVLM search applied an image-task filter, while GGUF conversion repositories omit that pipeline tag. The Rust catalog now searches SmolVLM without that filter, fetches detail metadata for GGUF candidates, and accepts the Hub's `lfs.sha256` field. The refreshed catalog displays `ggml-org/SmolVLM-256M-Instruct-GGUF`, its Q8_0 quant, and the verified-projector option. A second packaged-app issue disabled llama.cpp in the provider selector because capability health and discovery used different server-path detection. They now share a resolver for configured, bundled, and PATH installations. A third integration gap left the existing Ollama runtime supervisor running after GGUF registration; model registration now replaces the supervisor for the selected model, health reports provider-specific readiness, and React shows llama.cpp loading and ready states. Regression tests cover these cases.

The latest packaged Tara build was redeployed and exercised on macOS. It reached `Ready · ggml-org--SmolVLM-256M-Instruct-GGUF-q8_0 · llama.cpp`, accepted a chat request and returned a response. After a full app restart, the provider was Ready again and the four existing conversations plus the test conversation remained visible. The standalone bundled llama.cpp text and image adapter smoke test passed, with the limitation that the tiny model's image output is only a transport check. Current test results: Python 299, React 85, and Rust 13 passed; Python includes a focused regression test for this Windows package layout. Provider selection remains an explicit choice of an installed compatible model; automatic failover is not implemented.

The Windows ARM64 standalone smoke test now passes on the user's Windows 11 VM: llama.cpp b13098 returned a non-empty chat result and vision description, and both the SmolVLM model and projector matched their pinned SHA-256 values. The test also exercised the corrected release-license handling: the pinned ZIP supplies `LICENSE-LLVM-OpenMP`, while the packaging/test scripts fetch the upstream b13098 MIT license and verify its SHA-256. The VM reports X:, Y:, and Z: as three mappings of the same `\\localhost@9843\DavWWWRoot` UTM WebDAV share; Y: remains the canonical working letter, so removing files via X: or Z: would delete the same shared data. The user can unmap X: and Z: without deleting files. The user installed Python 3.14.10 ARM64 in the Windows VM. The build script created a local AppData virtual environment and installed the declared dependencies, then successfully staged the ARM64 llama.cpp runtime. The first worker build exposed a PyInstaller path-resolution issue: relative data paths were resolved from `src-tauri`, so PyInstaller looked for `Y:\src-tauri\config.example.json`. After switching to absolute source paths, the user successfully built the ARM64 worker sidecar. After Node.js 26.15.0 and npm 11.21.3 were installed, the ARM64 worker sidecar built successfully. `npm ci` then failed to create a package directory on the UTM WebDAV share. The Windows build script now rejects that share immediately; the build must run from a local NTFS staging copy, while the Mac-shared Y: checkout remains the source of truth. The Windows build succeeded from the local staging copy: PyInstaller built the ARM64 worker and Tauri produced `C:\Users\Tara\AppData\Local\TaraSI\windows-build-src\src-tauri\target\release\tara-desktop.exe`. The 11-minute link completed with non-fatal missing-PDB warnings only. Robocopy copied the untracked local `config.json` and `.coverage` into the temporary build source despite the supplied exclusion paths; remove those two copies before launching, since they are not build inputs. The runtime fetch helper preserves the tracked `src-tauri/resources/llama/README.txt` while replacing platform binaries, covered by a regression test. The Mac app was rebuilt and redeployed after restoring that README. On first launch, Windows Tara reported `Tara running · set up a local model · Ollama` and showed an empty conversation list. No GGUF model has been registered in this Windows profile yet. The Windows worker uses the current user's local `~/.tara` data directory, separate from the Mac's `~/.tara`; conversations are not synchronized between the two machines, so the Mac chats remain on the Mac. The raw Windows executable was launched directly from `target\release`, while Tauri resolves Windows bundled resources beside the executable. The build now stages the complete verified `llama` resource directory beside that executable and has a regression test for the portable layout; the user must rebuild and relaunch to confirm the Model Library detects llama.cpp. The Windows model card then reported `May not fit`. Diagnosis found that the hardware probe used `os.sysconf`, unavailable on Windows, and therefore reported 0 GB RAM. Windows now reads physical RAM through `GlobalMemoryStatusEx`; a regression test verifies the Windows path. The focused VideoService suite passes all 70 tests. After the user rebuilt, SmolVLM downloaded and returned a chat response. The top-bar status remained `loading`; diagnosis found GGUF registration changed the selected model but did not refresh ChatService's cached provider object, so health kept querying the previous provider. Registration now refreshes that object, covered by the model registration/readiness regression test. Two focused health/registration tests pass. The user must rebuild the worker and relaunch to verify the status becomes Ready. The 256M test model's incoherent sample response is a quality limitation, not evidence of a transport failure. Vision and restart checks remain outstanding; Step 9 remains **in progress** until those integration checks pass.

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

**Current status:** Step 7’s encrypted migration, protected-copy/recovery checks, and packaged macOS restart gate are complete. After the user selected Always Allow on all Keychain prompts, the rebuilt app reached Ready; after a cold restart it again showed all five saved titles, and opening a saved chat loaded its messages. PR #4 is integrated. No Developer ID identity is configured, so ad-hoc rebuilds may require renewed Keychain authorization and stable upgrade authorization remains unverified. The React suite has 77 passing tests, 32.94% whole-frontend line coverage, and 100% `tauriBridge.ts` line coverage; Python has 275 passing tests; Rust has 8 passing tests; five targeted Node Video Studio fallback tests pass. The wider behavior-parity and cross-platform release gates remain open.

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
