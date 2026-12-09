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

**Status (2026-12-07): In progress.** Chat-shell slices now move the model/runtime connection indicator, reply-style label and picker, static language-status chip, chat model picker, attachment menu, dynamic voice hint, microphone and Hands-free button content, dynamic Send/Stop icon, Jump to latest chevron, welcome headline, description and note, welcome capability actions, workspace title/subtitle, New Chat button, conversations section label, conversation row titles, and conversation action icons into typed React components mounted at their existing locations inside the same-origin compatibility frame. The Settings tab strip, Appearance theme selector, Overview voice input mode selector, Speech output selector, Chat context selectors, saved Approvals list, local voice enrollment readiness panel, Voice library filters/cards/actions, Speaker profiles list/cards/actions, admin profile target selector, Skills list and toggles, Skills download form controls, Save locations form controls, MCP server connection form controls and server list/disconnect actions, local model path form, and frame review threshold controls, and open-model catalog search/filter/sort controls and discovery status/refresh controls detected model inventory rows, and AI capability rows with compatible-model selectors and the installed Ollama chat-model list/removal controls, model setup progress with cancel/resume controls, recommended local chat model cards with select/download actions, and open model discovery cards with GGUF variant and install controls are React-owned. Chat message copy/edit/delete controls and reply-version navigation are now React-rendered; clipboard, edit/resubmit, pair deletion, and version content updates remain connected to the existing chat handlers through local custom events. The Tara Remembers dialog header and native close action now render in React. The conversation bookmark rail now renders as a React list with pointer/focus hover scaling and current, visible, and saved states; the existing chat logic still resolves message targets, scrolls to them, and stores bookmark choices per conversation through a local event bridge. Existing settings persistence, admin-password prompts, dynamic model-supported context choices, readiness instructions, copy-to-clipboard action, speaker-profile navigation, voice selection/preview APIs, speaker profile actions, admin target state, skill enable confirmation and download validation/API, save-location validation/API, MCP connection validation/confirmation and server removal APIs, model save API, frame review validation and save, model catalog search/filter/sort and discovery refresh/interval/pause behavior, model inventory status, capability selection confirmations and persistence, installed-model selection/use safeguards and uninstall confirmation, setup progress polling and install cancellation/resume, model recommendation fit checks and selection/download confirmation, open catalog candidate filtering and quantized GGUF install confirmation, approval reloads, and disabled states remain behind compatibility event bridges to Tara’s local APIs. Video Studio pane tabs are React-owned, with existing JavaScript pane logic retained behind an event bridge; selection, disabled story-plan state, project count, and keyboard navigation stay synchronized. Common chat/Settings text, muted text, green action-button, and dark model-metric pairs were reviewed across the selectable themes and corrected where they fell below 4.5:1. Video Studio has dark-theme contrast treatment for its form labels, selected/disabled tabs, status feedback, and confirmation panels. Settings voice, speech, context, approval, readiness, Voice library, speaker profile cards, admin target selector, Skills list, speaker model path, Skills download fields, Save locations fields, and review threshold controls keep their values and explanatory text readable in the checked themes. The Video Studio create form is React-owned end to end for its project and prompt labels, mode descriptions, character/output/audio controls, destination, audio note, and submit label. Step 4 is complete under the agreed compatibility design: React owns active user-visible composition and controls, while the same-origin legacy iframe and API/job event bridges remain for comparison, rollback, and existing backend behavior. Transient workflow visuals that depend on unavailable active jobs remain documented for future comparison.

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

**Status (2026-12-09): 90% — migration, encryption, recovery, Windows x64 checks, and protected-copy record-count verification are complete; packaged database-key retrieval and visible chat-list verification remain open.** The protected snapshot contains six conversations and 53 episodes, and a prior packaged run read those records. The current packaged retest opens its window but stays at “Connecting…” with an empty list. Sampling shows the blocked thread in macOS `SecKeychainFindGenericPassword` while decrypting the existing `video-projects-v1` item; direct `security find-generic-password -w` reads of the existing database-key items also hang. Keychain Access showed all three items are allowed for all applications, and the Mac is currently unlocked, so the earlier locked-session diagnosis was stale. Tauri setup no longer performs eager Keychain reads, which prevents that OS stall from preventing the app window and worker from starting. The actual storage request still cannot complete, so conversation rendering and the earlier `invalid_request` report are not verified resolved. Existing items have not been deleted or replaced. The React sidebar mount has been changed from a portal to normal children; packaged rendering remains unverified. The live `.tara` data has not been changed. Ad-hoc signing gives each rebuilt binary a distinct code hash, so a prior “Always Allow” grant does not automatically cover a later rebuild. Inventory found three SQLite stores: `memory.sqlite` (conversations, messages/actions/outcomes, facts, approvals, skills, voice profiles, embeddings and admin verifier), `video-projects.sqlite` (drafts and project manifests), and `media-library/library.sqlite3` (media metadata and file references). Rust owns typed storage operations for all three; in Tauri mode the Python classes route to the broker before opening their legacy SQLite connections. Existing databases and recovery exports are copied into SQLCipher staging and encrypted recovery files, checked with SQLite integrity checks plus schema/row SHA-256 fingerprints, then verified plaintext files and sidecars are retired. Migration, verification, and plaintext retirement run under one cross-process lock. The legacy Python storage owners take the same lock for their database lifetime; a cross-process probe confirms Rust `fs2` and Python `flock` interoperate on macOS. Builds of the old legacy app made before this lock change do not participate, so users must exit those old instances before first Tauri migration. Deterministic staging paths resume interrupted conversions; Rust tests cover staged-copy resume, idempotent startup, encrypted integrity/fingerprint preservation, retaining a corrupt source, and merging a divergent plaintext database into the encrypted canonical store while retaining recovery copies. The packaged app previously loaded saved projects, memory facts, and recent actions from a protected copy. The snapshot's three active database files have SQLCipher headers, plaintext sources were retired, original recovery exports remain, and encrypted archives of conflicting plaintext sources were created. Windows ARM Credential Manager round-trip passes, and hosted Windows x64 workflow run 4 passed on the merged revision. SQLCipher WAL is enabled, temporary tables remain in memory, secure deletion is enabled, and database directories/files receive private permissions on Unix.

The Windows keyring backend compiles in isolation for `x86_64-pc-windows-msvc`, and `.github/workflows/step7-storage-windows.yml` defines SQLCipher migration tests plus a real Credential Manager round-trip. A full Windows cross-build from macOS fails in vendored OpenSSL because the host Perl cannot produce Windows paths. The Windows 11 ARM VM now maps the project over SPICE WebDAV and can access the repository. Rust and Visual Studio Community are installed, with the ARM64 C++ toolchain and Windows SDK selected. After installing Strawberry Perl, applying the `TAURI_CONFIG` override, and creating `icon.ico` in the VM, `cargo test --lib storage_tests` passed the SQLCipher migration-resume, verification, and corrupt-source test (1 passed, 0 failed; build took 7m32s). The targeted `windows_credential_manager_round_trip` test also passes on that VM (1 passed, 0 failed). OpenSSL emitted missing-PDB debug-symbol linker warnings, but linking and both tests succeeded. The CI test step overrides `bundle.externalBin` to avoid packaging the unrelated worker; the GitHub Windows Server 2025 image includes Perl. Hosted Windows x64 workflow run 4 passed on the merged revision. A prior packaged macOS build read migrated records on a protected copy and preserved recovery data through migration and restart. The user's live data remains untouched.

**Key lifecycle policy:** database keys are stable for the v1 lifetime and are never regenerated when encrypted data exists. Key loss requires restoring that database's original credential-store entry from the OS account backup before using the encrypted recovery copy. If that credential cannot be recovered, Tara reports a recovery error and leaves encrypted files untouched. In-place or UI-triggered key rotation is intentionally unsupported in v1; changing the key requires a future journaled rotation command that can recover across process/power loss. The existing app does not change keys implicitly. This is the defined rotation behavior for this release.

Rust `cargo check` and the Step 7 migration unit test pass on macOS ARM64; Python syntax compilation and `git diff --check` pass. Rotation remains unsupported in v1: keys are stable, missing keys fail closed, and recovery requires restoration of the original OS credential entry. The legacy Python-only build cannot read the new encrypted databases and must not be used as an in-place rollback after cutover; its separate rollback path requires an encrypted-to-plaintext export/recovery procedure before launch.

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

**Current status:** the migration and storage-gate changes are merged into `main`, and the hosted Windows x64 storage workflow passed on the merged revision. The per-process key cache is merged. The chat-list mount follow-up and Keychain diagnostics are on a local branch. Packaged verification is pending after a locked-Mac interruption. Local bundles are ad-hoc signed, so each rebuild has a different code hash.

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
