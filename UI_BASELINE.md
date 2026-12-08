# Tara UI and Behavior Baseline

Captured for migration Step 1 on 2026-12-06. This is the comparison checklist for the React migration. The screenshots named below are the native Tara window captures shown in the Step 1 chat record; they were captured from the running app with CUA so they reflect the actual Qt WebEngine rendering. The reference window measured 2360 × 1778 screen pixels. Tara was using the System theme (light on this Mac), with the sidebar expanded and the normal 100% WebEngine zoom.

## Visual references

| Reference | Screen | Capture |
| --- | --- | --- |
| UI-01 | Home / new chat, welcome cards, conversation sidebar, model and voice controls | Step 1 chat screenshot “Capturing Tara’s current layout” |
| UI-02 | Settings → Overview, with settings sections inside the workspace | Step 1 chat screenshot “Inspecting Settings behavior” |
| UI-03 | Video Studio → Create, with Studio Settings and media subsections in the sidebar | Step 1 chat screenshot “Inspecting Video Studio” |

The chat captures are the baseline raster references. Keep this file beside the roadmap so later visual comparisons can use the same named screens and capture conditions. The screenshot payloads are part of the chat record rather than separate checked-in image files.

## Feature and interaction checklist

### Shared desktop shell

- [x] Native Tara window with title-bar sidebar toggle and persistent utility rail.
- [x] Utility destinations: Home, Video Studio, Settings, Bin, and Tara remembers.
- [x] Expanded/collapsed sidebar; Home shows conversation navigation and Video Studio shows its library shortcuts.
- [x] Workspace title/subtitle and shared status, response-language, and reply-style controls.
- [x] UI is an HTML/CSS/JavaScript app inside PySide6 Qt WebEngine; the Python desktop shell starts a loopback-only HTTP API. There is no React, TypeScript, Tauri, or Rust frontend/core yet.
- [x] System/light appearance observed. System, light, and dark appearance behavior needs a same-machine follow-up capture before visual parity work; no dark-mode screenshot was captured for this baseline.

### Home and chat

- [x] New conversation and selecting a saved conversation; saved conversation list in the left sidebar.
- [x] Welcome state and shortcuts to Video Studio, Model library, and Skills & tools.
- [x] Text composer, send, attachment menu, active chat-model selector, voice typing, and continuous Hands-free mode.
- [x] Reply-style dropdown and automatic response-language status.
- [x] Conversation history is saved locally; chat UI exposes jump-to-latest and message-pair navigation when relevant.
- [ ] Capture a populated chat covering message actions, attachments, streaming/progress, and error/cancellation states before migrating those components.

### Settings

- [x] Settings is a workspace view titled “Settings - [section]”; section navigation is Overview, AI models, Voice library, Speaker profiles, Skills, Save locations, and MCP tools.
- [x] Overview: voice-input mode, response language, appearance, speech output, context/history limits, and local voice enrollment readiness.
- [x] AI models: recommended local chat models, model library/catalog, model readiness and hardware fit, downloads/install state, selection, removal, and model capability assignments.
- [x] Voice library: installed macOS voices, filter by country/language, select and preview.
- [x] Speaker profiles: local speaker model, enrollment, language-specific voice samples, profiles, and password-protected admin actions.
- [x] Skills: built-in/downloaded skills enablement plus public URL-based text skill download; downloaded skills start disabled and do not execute code.
- [x] Save locations: per-file-type destinations and video-generation fallback settings.
- [x] MCP tools: public HTTPS server connections and approval-mediated tool use.
- [ ] Capture enrollment, model install/progress, permission/approval, validation/error, and responsive/narrow-window states before migrating these flows.

### Memory and local media organization

- [x] Tara remembers dialog: review/export saved facts and recent actions, add a fact.
- [x] Video Studio library destinations: Images, Videos, Characters, and Bin; library cards support preview and item actions.
- [x] Bin is a recoverable holding area with restore and permanent delete operations.
- [ ] Capture a populated library, media preview/lightbox, and Bin with representative recoverable items before migration.

### Video Studio

- [x] Create, Story plan, Saved projects, and Local Setup panes (Story plan becomes available after generating a draft).
- [x] Script-to-video and topic/brief story-plan modes; project name, prompt, character selection, duration, aspect ratio, frame rate, resolution, lip-sync, narration, ambient sound, and selectable subtitles.
- [x] Save draft, reopen project, edit story sections/prompts, generate frames/video when the local runtime is ready, review frames, retake/revise, cancel asynchronous work, and export.
- [x] Export review checks adjacent frames for visual consistency and burned-in subtitles; unavailable/failed checks can block export. Audio/subtitle/video tracks are packaged into one MP4 where the selected workflow supports them.
- [x] Studio Setup configures local working directory/model and records model terms acknowledgement; it can use the local LTX MLX runtime on this Mac.
- [ ] Capture populated Saved projects, Story plan, Local Setup, generation progress/cancellation, frame review/retake, export success/failure, and media library states before migrating them.

## Behavior and environment notes

- The app is currently macOS-only. This capture does not establish Windows behavior.
- The desktop shell uses Qt WebEngine at fixed 1.0 zoom, grants microphone capture only to its local loopback origin, blocks remote content access from local UI resources, and opens HTTPS links externally.
- Settings, conversations, memory, skills, profiles, model configuration, and studio assets are local by default under Tara's app data/configuration paths; model/video capabilities depend on installed local runtimes and hardware.
- Visual and interaction parity needs reference captures at the same logical window size, theme, and content state. OS-native fonts, controls, WebView, and scaling may differ between macOS and Windows.

## Capture gaps to close before UI slices

The three screenshots above establish the shared shell, Settings Overview, and Video Studio Create layout. Before migrating each deeper workflow, add its populated/active, error/cancelled, and narrow-window states to its own comparison set. Capture dark and light themes and keyboard/focus behavior as well. Do not change UI text, spacing, colors, controls, or interaction order as part of architecture-only work.
