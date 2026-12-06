# Tara Video Workflow — Phase Tracker

## Scope and architecture

Implement the attached local-first video brief in Tara's existing Python/PySide6 and embedded HTML application. Preserve chat, existing skills, save locations, and loopback-only API. Video projects and manifests live in Tara's user data directory (`~/.tara/video-projects.sqlite`), working media defaults to `~/.tara/video-work`, and final exports use the Videos save location already configured in Tara Settings. The app must not download weights or call a remote generation service without explicit user action.

## Existing capabilities found

- Tara is a macOS desktop app built with Python/PySide6 and an embedded HTML/CSS/JavaScript UI.
- The UI talks to a loopback-only HTTP API. Chat uses local Ollama.
- Settings already provide per-file-type output folders, local macOS voices, skills, and user-granted folders.
- An existing local talking-avatar MP4 skill uses macOS voices, Swift, and FFmpeg. This is not a general video-generation or lip-sync model workflow.
- No general video project model, timeline, FFmpeg editor, LTX/MLX adapter, generated ambience, project library, or reusable visual character library existed.

## Current status — 2026-12-06

This section supersedes the earlier phase table and dated checkpoints below; those entries are retained as history. Current status was checked against the source tree, packaged app, and `/Users/rajkumarsingh/.tara/config.json` on 2026-12-06.

- Tara’s installed app is `/Applications/Tara.app`; the stale older process has been closed. The current app is running.
- The LTX-2.5 MLX int8 pack passes Tara’s exact-size pack validation. The MLX runtime and FFmpeg are available, the user’s LTX-2.x terms acknowledgement is already recorded, and the model registry reports generation enabled.
- LTX-2.3 Q4 is not available in this installation because its weights are missing. Use LTX-2.5 for local video generation.
- The current capability assignment is LTX-2.5. Its one-second temporary audio/video smoke render completed in 86 seconds and was removed after validation: FFprobe found H.264 video at 576×320 and AAC audio at 48 kHz stereo; duration was 1.042 seconds. Peak Metal memory reported by the renderer was 7.98 GB. No test project or media was added to Tara’s library.
- Phases 23–24 supersede earlier “not started” claims for story plans and reusable characters. Phase 24 has syntax checks recorded, but no automated tests were run for that phase at the time.
- The repository now also includes a Studio media library: uploaded/generated Images and Videos, reusable Characters, hover action menus, downloads, recoverable Bin, restore, and permanent deletion. Focused UI/backend checks pass (12 frontend and 80 Python tests). Media-library backend coverage is 90% combined with branches; `studio-library.js` line coverage is 95.98% in the focused run.
- Phase 27 now packages every Tara-generated export as a single MP4 with selectable video, AAC audio, and `mov_text` subtitle streams. The MP4 is verified with FFprobe before it is published; a silent AAC stream is added only when the renderer emits no audio. Subtitle edits remux the same MP4 atomically, and the old `.vtt` sidecar is removed.
- The local visual reviewer must explicitly return a burned-subtitle check and evidence for every adjacent frame pair. Detected subtitle overlays are hard anomalies and create retake windows. Retake prompts carry an explicit highest-priority reviewer directive to remove all subtitle text from frames. Tara blocks export when review is unavailable, any transition was not checked, or burned-in subtitles remain after the configured retakes. Section-updated Tara exports use the same review gate and embedded-track mux.
- LTX-2.5 generation is always prompted to produce scene audio, regardless of the former optional subtitles/audio checkboxes. LTX-2.3 outputs receive a silent AAC track when the renderer cannot create audio. All generated projects now include a selectable subtitle track, even if no dialogue cues are planned. Subtitle text remains editable in the Video Studio and is stored in the project manifest as well as embedded in the MP4.
- Phase 27 targeted verification: 78 focused Python tests and one focused frontend contract test pass, including subtitle-overlay rejection, invalid/missing reviewer fields, same-file subtitle editing, single-file stream verification, source-audio preservation, and silent-audio fallback. The reviewer and track-mux modules have 97% combined line coverage in the focused run. A real FFmpeg/FFprobe integration test found H.264 video + AAC audio + `mov_text` subtitles and only one file in the export directory. Rebuilt and relaunched `/Applications/Tara.app`; the strict code-signature check passes and its executable hash matches `dist/Tara.app`. A full 241-test Python discovery run is not green: 4 failures and 13 errors remain in stale service, voice, and configuration fixtures; the legacy 40-test video-projects frontend suite also remains stale (39 failures due to old markup/form fixtures). A real Tara/Ollama generation has not yet been run with this build.

### Pending and next

1. Complete the phase 27 end-to-end check in Tara with a compatible vision reviewer configured; confirm the saved MP4 has all three selectable streams, no `.vtt` sibling, captions can be toggled, and a test overlay causes a directed retake or a blocked export.
2. Add automated regression coverage specifically for structured storyboard persistence and section rendering; the Phase 24 checkpoint recorded syntax checks only.
3. Repair the stale `tests/frontend/video-projects.test.cjs` fixture and assertions before relying on that broader UI suite; it currently fails against newer form controls and story-plan labels.
4. Continue the roadmap’s remaining product work: dedicated narration/ambience controls, an editable/resumable timeline, general video editing/joining, and broader UI/reliability work. LTX-2.5 audio in the MP4 does not replace separate narration and ambience controls.
5. Raise coverage of the rest of Tara. The latest recorded package-wide result is 51% (197-test checkpoint), below the earlier 90% goal.

## Delivery plan and status

| Phase | Scope | Status |
|---|---|---|
| 1 | Inspect repository, capabilities, architecture, and define staged plan | Complete |
| 2 | Model capability registry, job/project foundation, settings, durable manifests | Substantially implemented; dependency-aware multi-model scheduling remains |
| 3 | Script-to-video and brief-to-prompt review flow | Implemented across the prompt/story-plan phases; generation is tracked under phases 4, 14, and 25 |
| 4 | LTX-2.3 MLX Q4 setup and local generation | Historical 30-second validation completed; LTX-2.3 weights are missing in the current install |
| 5 | Narration and ambient sound tracks | Partial: LTX-2.5 can generate audio with video; separate narration and ambience export controls remain |
| 6 | Dynamic timeline and resumable long-form jobs | Partial: structured storyboards, section updates, and cancellation exist; editable timeline and pause/resume remain |
| 7 | Character library and continuity references | Core library and project snapshots implemented in phase 23; media gallery/details added in phase 26 |
| 8 | Import, edit, and join user videos | Upload/library support implemented in phase 26; editing and joining remain |
| 9 | Lip-sync workflow | LTX-2.5 path is wired for requested lip-sync; end-to-end quality and controls still need validation |
| 10 | UI polish and reliability | Ongoing; current media library and action controls are implemented, broader pass remains |
| 11 | Settings model selection by generation capability | Implemented; current runtime/model status checked on 2026-12-06 |
| 12 | Update a section of a Tara-generated video | Implemented; automated and temporary-project integration checks pass |
| 13 | Optional media cleanup when deleting a video project | Implemented; opt-in cleanup is covered by tests |
| 14 | Extend local LTX generation up to 30 seconds and make review clips | Historical LTX-2.3 validation completed; five review clips were generated |
| 15–22 | Local frame review, retakes, discovery, cancellation, prompt adherence | Implemented; see phase records below for test and validation limits |
| 23–24 | Story plans, reusable characters, structured storyboard and section rendering | Implemented; automated regression coverage for phase 24 remains pending |
| 25 | LTX-2.5 MLX bucket source and native audio/video | Pack installed/verified, terms acknowledged, and temporary audio/video smoke render passed |
| 26 | Studio Images, Videos, Characters, and Temporary Bin lifecycle | Implemented; focused UI/backend checks pass; installed app verified |
| 27 | Single-file selectable AV/subtitle tracks and burn-in review gate | Implemented; targeted tests and FFmpeg/FFprobe integration pass; full in-app generation check pending |

## Testing after each phase

For every phase delivered, provide a phase-specific checklist with (1) automated commands run and their results, (2) manual steps in the Tara app, (3) the expected result after each manual step, and (4) capabilities that are not yet testable because they are not implemented. Update the phase status only after its checks pass. Keep test setup and data local; do not leave verification projects in the user's library.

## Initial draft-flow delivery (historical)

### Implemented

- Added `tara/video.py` with local capability metadata and a SQLite project manifest store.
- Added `/api/video/projects` GET/POST routes and `/api/video/projects/update` for editing an existing saved draft.
- Added a Video Projects dialog with Script to video selected by default, mode switching, draft settings, local capability status, and saved-project list.
- New projects record prompt/script, mode, target duration, aspect ratio, frame rate, narration/ambience intent, output destination, and empty scene/shot/job/asset/export collections for later resumable work.
- Export destination is read from Tara's existing Videos save location. The project database is stored under `~/.tara`, not the packaged app.
- Local LTX weights path and working directory can be configured in the Video Projects screen. The working directory must be inside `~/.tara` or a Tara-granted read-write folder. Model weights are never downloaded automatically.
- Generation is intentionally disabled and the UI says so. Detecting MLX, model weights, or FFmpeg is not represented as a working generator.
- Draft save now shows inline `Saving…`, success, and error feedback inside the modal; errors are no longer sent only to the toast behind the modal. The frontend controller is served as a dedicated local script for isolated testing.
- Reopening Video Projects resets project fields to defaults while leaving local video settings intact. Saved drafts are selectable and repopulate editable fields; saving a selected item updates the existing project instead of creating a duplicate.
- Topic/brief mode sends the user's topic and selected duration, ratio, frame rate, and track preferences to Tara's configured local Ollama model. The generated result replaces the topic field and appears in a dedicated Updated prompt pane; **Generate video draft** saves that result. No confirmation dialog is used. Script mode saves directly through **Generate project draft**.
- Saved drafts have a confirmed **Delete draft** action backed by a draft-only DELETE API route. Cancel keeps the project; successful removal refreshes the list and clears the editor if that draft was selected.
- Opening Video Projects resets its scrollable content area to the top.
- LTX status now treats an empty configured weights path as missing, rather than accidentally checking whether the current directory exists.

### Still unavailable

- Script drafting, scene/shot plan, narration file export, ambience generation, timeline, character library, general lip-sync, and import/edit/join remain unavailable. LTX generation is wired for validation clips up to 30 seconds and has been exercised with five local renders.
- Project jobs currently remain `draft`; no renderer, retry, pause, or resume UI is wired yet.

### Manual try steps — draft persistence and editing

1. Launch Tara and select **Video projects** in the top bar.
2. Choose a mode, enter a project name and script or brief, set duration/ratio/frame rate, and optionally mark requested tracks.
3. In Script to video mode, select **Generate project draft**. The button should change to **Saving…**, and an inline status should say the draft was saved.
4. Confirm the new project appears under **Saved projects** with its mode, aspect ratio, and duration.
5. Close and reopen **Video projects**. Confirm project name, prompt, and options reset to defaults while the saved item remains listed.
6. Select the saved draft. Confirm its values return to the form; change one and save. Confirm the same project updates instead of a duplicate appearing.
7. Confirm Create, Updated prompt, Saved projects, and Local setup are separate tabs along the top of the dialog; clicking a tab replaces the workspace pane while the tab bar remains visible.
8. In Topic or brief mode, enter a topic and submit with **Generate prompt for video**. Confirm the local model expands it into the topic field and switches to the Updated prompt pane. Edit if desired and click **Generate video draft**; confirm the Saved projects pane opens and lists the draft. In Script to video mode, submit with **Generate project draft**; it should save directly and switch to Saved projects.
9. Scroll to the bottom, close, and reopen Video Projects. Confirm it opens at the top.
10. Select **Delete draft** for a saved item. Confirm the confirmation appears; cancel once and verify the draft remains, then confirm removal and verify it disappears from Saved projects.
11. Try saving with the prompt empty. The browser should stop submission and identify the required field. For invalid server-side settings, the dialog should show an inline error and keep the entered prompt.
12. Review **Local setup** and its **Local video capabilities**. This is a prerequisite report only; no generation can start in this phase.

Expected results: drafts persist, reopening starts with defaults, selection restores editable draft fields, updates preserve project identity, and the four top-level tabs switch between independent workspace panes. Prompt generation requires no dialog; the generated prompt is editable before it is saved as a draft. Video generation itself is unavailable.

Automated checks for the current phase:

```sh
.venv/bin/python -m coverage run --branch --source=tara.video -m unittest discover -s tests -p 'test_video_backend.py'
.venv/bin/python -m unittest discover -s tests
node --experimental-test-coverage --test tests/frontend/video-projects.test.cjs
```

Latest prior results: all 66 Python tests and 23 frontend tests passed. Focused `tara/video.py` coverage is 100% for lines and branches; `video-projects.js` coverage is 100% for lines. The configured local `qwen3.5:9b` Ollama model generated a sample prompt. In the installed Tara app, **Generate prompt for video** replaced an unsaved topic with a generated prompt and opened the Updated prompt tab; the dialog was closed without saving, leaving Saved projects unchanged. The modal opens at the top.

## Change log

- 2026-11-28: Repository inspection complete; created this tracker and implemented the initial project/capability foundation and draft flow.
- 2026-11-28: Added UI-backed local video path settings and validation for user-selected working folders.
- 2026-11-28: Added visible inline saving, success, and error feedback to Video Projects forms so modal feedback is not hidden behind the dialog.
- 2026-11-29: Added backend storage/model/settings/API tests and frontend controller tests. Focused coverage: `tara/video.py` 100% line and branch coverage; `video-projects.js` 100% line and 97.83% branch coverage. Full Python suite: 54 tests passed.
- 2026-11-29: Fixed cross-thread SQLite access used by Tara's threaded local API with a serialized shared connection. Added worker-thread and real threaded HTTP get/post/get regressions; all 54 Python tests pass. Rebuilt Tara and verified the installed app loads the Video Projects dialog, configured export location, capabilities, and empty-project state without the SQLite thread error.
- 2026-11-29: Added default form reset, saved draft selection and update endpoint, and a Topic/brief review confirmation dialog; Script mode saves without confirmation. Added backend/API/frontend cases. Video generation remains unavailable until a generation adapter is implemented.
- 2026-11-29: Replaced brief confirmation with local Ollama prompt generation and a two-tab prompt review/save flow. Script projects save directly using **Generate project draft**; prompt projects use **Generate prompt for video**, followed by **Generate video draft** on the updated-prompt tab. General video generation itself remains unavailable.
- 2026-11-29: Verified a real prompt generation call against local `qwen3.5:9b`, all 66 Python and 23 frontend tests, and backend video line/branch coverage at 100%. Rebuilt and installed Tara; verified the updated prompt tabs and top-aligned modal in the installed app.
- 2026-11-29: Ran the installed app end-to-end with an unsaved sample topic; the AI prompt appeared in the Updated prompt tab. Closed without saving to preserve the user's existing saved projects.
- 2026-11-29: Verified final suite (58 Python, 18 frontend), focused coverage (backend 100% lines/branches; frontend 100% lines/93.55% branches), rebuilt and installed Tara, and confirmed the updated Video Projects dialog opens with default form state.
- 2026-11-29: Added confirmed draft deletion with backend/API checks, delete success/cancel/failure UI tests, and dialog scroll-to-top reset. Final suite: 61 Python and 22 frontend tests passed; backend coverage 100% lines/branches and frontend 100% lines/92.96% branches. Rebuilt/reinstalled Tara and confirmed Video Projects opens at the top. Saved project list was empty, so no user project was created or removed for manual verification.

### UX research and pane redesign — 2026-11-29

The previous nested prompt stages have been replaced by a true tabbed workspace. The persistent top navigation exposes **Create**, **Updated prompt**, **Saved projects**, and **Local setup** as separate peer panes; the content area scrolls independently. Prompt generation lands in Updated prompt, where the prompt remains editable and can be saved as a draft. Selecting a saved prompt draft opens that pane for editing; script drafts open in Create. Saving returns to Saved projects.

This follows the practical patterns in Runway's current text-to-video flow: keep generation settings and the prompt together, make prompt enhancement an explicit action, and let the user review/edit enhanced text before generation. In Tara this final action is explicitly a **draft save**, since a video renderer is not implemented. References: [Runway Text to Video Prompting Guide](https://help.runwayml.com/hc/en-us/articles/42460036199443-Text-to-Video-Prompting-Guide), [Creating with Gen-4.5](https://help.runwayml.com/hc/en-us/articles/46974685288467-Creating-with-Gen-4-5), [Enhancing your Prompts](https://help.runwayml.com/hc/en-us/articles/50012632982163-Enhancing-your-Prompts).

Automated UX regression: `node --experimental-test-coverage --test tests/frontend/video-projects.test.cjs` — 24 tests pass; controller line coverage 100%. Full verification on this redesign: 66 Python tests and 24 frontend tests pass; focused backend coverage is 100% on lines and branches; frontend controller coverage is 100% lines and 87.10% branches. `./build_macos.sh` succeeded and the installed Tara app was opened and manually checked: the four top-level tabs are visible, the Saved projects tab switches to its own pane, and the existing “A Thirsty Crow” draft remains listed.

- 2026-11-29: Replaced stacked/nested workflow controls with four peer tabs and separate Create, Updated prompt, Saved projects, and Local setup panes. Added pane switching regression; all 66 Python and 24 frontend tests pass. Rebuilt and reinstalled Tara; verified the real app’s Saved projects pane and preserved existing draft.

## Phase 11 — Capability-specific AI model selection

### Implemented

- Added Settings → **AI models**, with separate capabilities for text/script/prompt writing, video generation, video prompt encoding, upscaling, section updates, narration, and ambient audio.
- Each capability lists only compatible, integrated models available on this Mac. Ollama models are discovered from Tara's local service; LTX/Gemma readiness is based on the local prerequisites. Wan 2.1 MLX and other future models can be shown with a clear adapter/install status without pretending they are active.
- Added persistence for capability assignments and a right-aligned **Restore defaults** action. Text model selection updates Tara's active Ollama model.
- Unsupported capabilities remain visible with an explanation and a disabled empty dropdown.

### Testing after Phase 11

1. Automated: `.venv/bin/python -m unittest discover -s tests` — final suite passed 109 tests.
2. Automated: `node --experimental-test-coverage --test tests/frontend/video-projects.test.cjs` — 33 tests passed; controller line coverage is 100%, branches 87.10%.
3. Manual: open **Settings → AI models**. Each capability should have its own dropdown or a disabled “No compatible model installed” control and a prerequisite hint.
4. Choose another installed Ollama model and close/reopen Settings. The choice should persist and text/script/prompt work should use that model.
5. Press **Restore defaults**. Installed defaults should be selected and unsupported features should retain their hints.
6. Verify video generation, Gemma prompt encoding, and LTX upscaling show their installed states. Wan stays unavailable until Tara has a Wan adapter.

## Phase 12 — Update a section in a Tara-generated video

### Implemented

- Generated projects expose **Update a section** in **Saved projects** when the project contains an export recorded by Tara. The user selects a version, time range, and replacement visual description.
- The **Generate video** action changes to **Generating…** immediately after click and remains disabled while the local job is active. Job errors restore the retry action; completed exports are reported by path and the project row shows **Video generated**.
- The server accepts only an MP4 referenced by a generated project's manifest and contained in Tara's configured Videos folder. Arbitrary files and external uploads are not eligible.
- Current validation renders allow an edited section up to five seconds. Tara extracts a frame from the selected section, renders an image-conditioned replacement with LTX, conforms it to the source dimensions/frame rate, then writes a new MP4 with the original audio. The source export is never overwritten.
- The new manifest export stores its source version and edited time range. Legacy manifests are eligible only when the export was already recorded in Tara's prior renderer and its file remains inside the configured Videos folder.
- Ran the complete section-update service worker against a disposable temporary Tara project and the locally rendered 576x320 clip. Real frame extraction, Gemma prompt encoding, image-conditioned LTX rendering, and FFmpeg assembly completed; the test reported `source_unchanged=True`, two manifest exports, and an existing new output before its temporary directory was cleaned.

### Testing after Phase 12

1. Automated: `.venv/bin/python -m unittest discover -s tests` — final suite passed 109 tests, including segment validation, worker success/failure, version preservation, and export provenance.
2. Automated: `node --experimental-test-coverage --test tests/frontend/video-projects.test.cjs` — 33 tests passed, including action submission, completion path feedback, and failure/retry state.
3. Manual: choose a **Generated** Tara project in **Saved projects**. Confirm its tracked export is available in the version dropdown.
4. Enter a section range within the video's duration (up to five seconds), describe the new shot, and choose **Update selected section**. Status should show work in progress and then a new MP4 path.
5. Verify the original and new version both remain listed and the original file is intact.
6. Try invalid ranges, missing exports, untracked files, and paths outside the Videos folder. Each should return an inline error and leave the export list unchanged.
7. The complete update job has now passed in a disposable temporary project using the LTX/Gemma models, FFmpeg, and a Tara-recorded source export. The interactive Tara UI flow and a user-library video with an audio track remain for manual verification.

Final automated checks before Phase 13: `.venv/bin/python -m unittest discover -s tests` — 109 tests pass; `node --experimental-test-coverage --test tests/frontend/video-projects.test.cjs` — 35 tests pass, 100% controller lines. Phase 13 checks: 115 Python tests and 36 frontend tests pass; frontend controller line coverage is 100%. Generation buttons now change to **Generating…** while active, and project deletion offers the opt-in media checkbox. The Phase 13 app rebuild and installation completed. Manual inspection of the installed app confirmed an existing generated project remains listed, the delete confirmation offers the associated-media checkbox unchecked by default, and Cancel closes the panel without deleting the project. The checkbox-on destructive path was not executed against user media. The local LTX render and temporary section-update service integration passed without leaving test media in the library.

## Phase 13 — Optional media cleanup when deleting a project

### Implemented

- Delete draft/project now opens an inline confirmation panel with an unchecked **Also delete associated media files listed in this project** checkbox. The user must check it and click Delete to remove media.
- The unchecked default removes only the project record and leaves all files untouched. When checked, Tara considers media paths explicitly listed by that project's `exports` and `assets` manifest entries.
- File deletion is limited to media files inside the configured Videos export folder or the Tara video working folder. Symlinks, paths outside those roots, relative paths, and non-media paths are kept. The result reports removed, kept, and failed files.
- All generated export versions listed by the project are considered. No project output directory is recursively deleted.

### Testing after Phase 13

1. Automated: `.venv/bin/python -m unittest discover -s tests` — 115 tests pass, including checked/unchecked media deletion, external paths, symlinks, active jobs, and API checkbox validation.
2. Automated: `node --experimental-test-coverage --test tests/frontend/video-projects.test.cjs` — 36 tests pass, 100% controller lines.
3. Manual: choose **Delete project** or **Delete draft**. Confirm an inline checkbox appears and starts unchecked.
4. Leave it unchecked and click Delete. Confirm the project disappears from Saved projects while its referenced media file remains in the Videos folder.
5. Repeat using a disposable Tara-generated project, check **Also delete associated media files listed in this project**, and click Delete. Confirm the project and its listed media files are removed; unrelated files in the same folder remain.
6. Cancel the confirmation panel once and verify neither the project nor its media files are changed.

The installed Phase 13 app was manually inspected: the existing generated project remained listed, its Delete project panel displayed the associated-media checkbox unchecked by default, and Cancel closed the panel without removing the project. The checkbox-on destructive path was not run against user media. The rebuilt app is installed at `/Applications/Tara.app`.


## Phase 4 — LTX-2.3 MLX Q4 setup and short local generation

### Current status

- This Mac is Apple Silicon M4 Pro with 24 GB unified memory and sufficient free storage. The selected Q4 MLX pipeline documents a 16 GB minimum; Tara uses block-streaming low-memory mode and now supports validation renders up to 30 seconds, 576x320 landscape or 320x576 portrait (accepted distilled-mode dimensions close to the selected aspect ratios), without generated audio.
- Installed an isolated Python 3.11.18 / MLX 0.32.2 runtime at `~/.tara/runtime/ltx-2-mlx-src/.venv`; it does not modify Tara's packaged/chat Python. The `dgrauet/ltx-2-mlx` source is pinned locally at commit `6a25c29131bb5a99720f1d3a668b5bd435188a00` (MIT).
- Selective download of `dgrauet/ltx-2.3-mlx-q4` completed at `~/.tara/models/ltx-2.3-mlx-q4` (about 19 GB including Hugging Face resume cache). The LTX connector, distilled transformer, VAE encoder/decoder, and spatial upscaler safetensors all opened and exposed tensors. Gemma (about 7.5 GiB on disk) passed `mlx_lm.load`. Its upstream shard index incorrectly named five Google-format shards; the local index was rebuilt from actual safetensors headers to map the installed two MLX Q4 shards correctly, with the original index preserved beside it. Tara's real model registry reports LTX `ready_for_test`, weights and text encoder present, generation enabled, and both terms acknowledged.
- LTX-2.3 weights are subject to the [LTX-2 Community License Agreement](https://github.com/Lightricks/LTX-2/blob/main/LICENSE-2); the text encoder is subject to [Google's Gemma Terms of Use](https://ai.google.dev/gemma/terms). Tara gates video generation on acknowledgement of both; the user's acknowledgement was already recorded in Tara. The agent does not accept model terms on the user's behalf.
- Added model prerequisite reporting, a local generation command bounded to 30 seconds, background job/status APIs, export recording, UI actions/status, and a persisted generated-project state. Failed worker-thread startup now restores the project to Draft and records a failed job. The renderer process and user prompt stay local.

### Phase 4 test steps after installation

1. Open **Video projects → Local setup**. Confirm the MLX runtime, LTX Q4 weights, Gemma text encoder, and FFmpeg each report their own status. (Registry verified by command; visual UI confirmation remains pending.)
2. Both model-term acknowledgements were already recorded in Tara. Confirm the local setup panel reflects this and generation is enabled.
3. Create or select a saved project, set the duration to 30 seconds or less, and save it. In Saved projects choose **Generate video**.
4. Confirm the row shows local generation progress, then a completed output path. The project changes from Draft to Generated and the exported MP4 should exist under the configured Videos location.
5. Open the MP4 and review motion and framing. If the output fails, the row should show the local model error and the project should remain a draft for retry.

Local CLI smoke render passed without writing to Tara's library: the two-stage distilled Q4 model generated a fox-in-snow clip in 55.9 seconds (25 frames, 576x320, 24 fps, 1.04 seconds), including Gemma encoding and VAE decode. The output has video only. An earlier 512x288 probe showed the model snapped that request to 512x256; Tara's dimensions were corrected to 576x320 / 320x576 so distilled mode does not snap geometry. The rendered frame showed a recognizable fox with coherent snow/forest framing. The real Tara UI generation button has not yet been manually exercised.

Automated checks after the full implementation: `.venv/bin/python -m unittest discover -s tests` — 109 passed; focused full-suite `tara/video.py` coverage — 100% line and branch coverage. `node --experimental-test-coverage --test tests/frontend/video-projects.test.cjs` — 33 passed, 100% controller lines and 87.10% branches. The full temporary section-update smoke also passed, preserving the original and recording a new version. The app rebuilt and replaced `/Applications/Tara.app`; a CUA attempt to inspect the installed UI reported that the Mac is locked. In-app generation and interactive project controls are still to be manually exercised after unlock.

## Phase 14 — 30-second generation and physical review set

### Implemented and tested

- Raised Tara's local LTX generation and project duration cap from 5 to 30 seconds. The Saved projects action now disables drafts over 30 seconds with an edit hint. Kept section updates capped at 5 seconds.
- Default new-project duration is 15 seconds. Long-form renderer remains local, low-RAM, 576x320 at 24 fps, video-only, and currently uses LTX-2.3 MLX Q4.
- Generated five clips through Tara's local generation API and saved each as a Generated project. Three are 15.04 seconds and two are 30.04 seconds; all contain 361/721 H.264 frames at 24 fps, 576x320.
- Prompts cover animation and realistic wildlife/family scenes. Multiple characters appear in the Lantern Parade, Fox Family Meadow, and Puppy Garden Helpers projects.
- Full MP4 decode via FFmpeg passed on all five. `ffprobe` verified each duration, frame count, frame rate, size, and H.264 video stream. Beginning/middle/ending contact sheets were visually sampled. The samples show temporal/prompt-following limitations: overlapping fox paws, the kingfisher staying perched instead of flying in sampled frames, and changing character framing in the 30-second puppy scene. These are model-quality review clips, not polished final masters. All videos have no audio.
- Automated: `.venv/bin/python -m unittest discover -s tests` — 115 passed. `node --experimental-test-coverage --test tests/frontend/video-projects.test.cjs` — 37 passed; video controller line coverage 100%, branches 87.72%. `./build_macos.sh` succeeded; installed updated `/Applications/Tara.app` and restarted it. The Mac is currently locked, so interactive UI inspection was unavailable; the running app's loopback project API confirms all five Generated projects.

### Generated library entries

1. **Lantern Parade — Animated**, 15.04 s — `generated-items/videos/Lantern-Parade-Animated-fdfa5f54.mp4`
2. **Fox Family Meadow — Animated**, 15.04 s — `generated-items/videos/Fox-Family-Meadow-Animated-dc167f7f.mp4`
3. **Kingfisher at Dawn — Realistic**, 15.04 s — `generated-items/videos/Kingfisher-at-Dawn-Realistic-3e814b66.mp4`
4. **Puppy Garden Helpers — Realistic**, 30.04 s — `generated-items/videos/Puppy-Garden-Helpers-Realistic-60e13300.mp4`
5. **Red Fox Creek Crossing — Realistic**, 30.04 s — `generated-items/videos/Red-Fox-Creek-Crossing-Realistic-cc48ff14.mp4`

Open **Video projects → Saved projects** in Tara to review them. The app currently creates the `Generating…` state during generation; outputs remain saved in this local library.

## Video quality follow-up — temporal consistency

- User reported that a subject's right front leg partially disappeared near the end of a render that was within the five-second validation limit. The clip was not attached, so the exact frames, prompt, and model settings could not be inspected.
- The five-second limit is a runtime/validation cap; it does not guarantee temporal consistency. This symptom is consistent with frame-to-frame anatomy drift in generated video, but the cause cannot be confirmed from the description alone.
- The current Saved projects → Update a section workflow can regenerate only the affected final segment and save it as a new version while preserving the original. For a clip ending at five seconds, a user can describe the issue and select a short final range (for example, 3.5–5 seconds) if its opening frame is suitable for conditioning.
- Follow-up QA should review the original prompt and sample frames around the disappearance, then assess whether prompt conditioning, render settings, or model limitations caused the issue. No media was changed during this review.

## User review follow-up — Fox Family vs. Red Fox quality

- User confirmed that the 15-second `Fox-Family-Meadow-Animated-dc167f7f.mp4` looks distorted, while 30-second `Red-Fox-Creek-Crossing-Realistic-cc48ff14.mp4` has few movements and looks comparatively stable.
- One-frame-per-second contact sheets across both clips support that observation: the fox-family interaction changes overlap, poses, and apparent fox count across the clip; the red-fox clip keeps one fox and a fixed composition but has only small motion. This points to a complexity/motion versus consistency tradeoff in the current LTX-2.3 Q4 low-resolution renders, not simply a pixel-count problem.
- Spatial upscaling may sharpen the output but cannot reconstruct a missing or morphed leg. Prioritize a controlled generation test with fewer subjects and simpler, slower, clearly staged actions before treating upscaling as a quality fix.

## Phase 15 — Local temporal frame reviewer and bounded retake

### Implemented

- Added a pre-publish reviewer to Tara's local video-generation worker. After LTX has completed the candidate MP4, Tara decodes it with FFmpeg and submits overlapping four-frame batches to the selected vision-capable local Ollama model. Each adjacent transition receives an explicit 0–100 continuity score and short evidence note; the lowest transition score is the conservative whole-video score.
- Added **Review frame consistency** to the Settings model-capability list. Installed Ollama models are compatible only when their local tag metadata declares the `vision` capability. Tara defaults to `qwen3.5:4b` when present, otherwise the first installed vision model. If none is installed, generation still completes and the export reports that automatic review was unavailable.
- Added a configurable **Frame approval percentage** in Settings, defaulting to 95. Any adjacent transition scoring at or below this value is mapped to a context-padded LTX temporal latent window and retaken. Tara reviews the entire candidate again for the configured maximum number of iterations (default 3) and marks the export for attention if any transition still misses the threshold. The original candidate is retained until a retake succeeds.
- Live job progress reports the current lowest score, threshold, frames reviewed, retake cycle, and re-review progress. Saved projects shows the final score and configured threshold with passed, repaired, attention, or unavailable state. Every transition score and retake history are recorded in the export manifest.
- LTX's current pipeline does not expose final decoded frames as an independently reviewable stream while denoising. Therefore review begins after the candidate render is complete and before Tara registers it as the export. Retake uses LTX's temporally connected latent window, not isolated decoded-frame replacement, to reduce new seams. LTX retake still computes the timeline, so the extra correction pass can take substantial time.

### Testing after Phase 15

1. Automated backend: `.venv/bin/python -m unittest discover -s tests` — 127 tests passed at the Phase 15 checkpoint; the expanded score/threshold regressions are recorded under Phase 16.
2. Automated frontend: `node --experimental-test-coverage --test tests/frontend/video-projects.test.cjs` — 38 tests passed; controller line coverage is 100% (branch coverage 86.26%).
3. Reviewer module coverage: `.venv/bin/coverage run --branch --source=tara.video_review -m unittest tests.test_video_review` followed by `.venv/bin/coverage report -m` — 100% statement and branch coverage.
4. Manual: open **Settings → Model capabilities**, confirm the vision model selection, set **Frame approval percentage** (0–100), save, reopen Settings, and confirm the value persists. **Restore defaults** sets it back to 95.
5. Manual: generate a short disposable Tara project and watch the live lowest score and transition count during review. Confirm the final score and threshold appear in Saved projects and per-transition scores are stored with the export.
6. Manual repair check: when a score is at or below threshold, confirm Tara retakes, re-reviews the full clip, retries up to the configured limit (default 3) if necessary, and saves a playable clip with its retake history. Deterministic worker tests cover successful repair and unresolved configured-limit retry; intentionally inducing a false-positive retake on a user-facing render was not done.
7. For a clip whose every transition scores above threshold, verify Tara reports **Frame review passed**. With no compatible vision model, verify Tara still records the generated export and reports **review unavailable** rather than implying a pass.

- Local integration smoke: the installed Ollama `qwen3.5:4b` vision model reviewed a four-frame/three-transition excerpt decoded from the existing Fox Family Meadow clip. It returned a valid **passed** assessment; no source library file was modified. Full-length review timing and the visual-review accuracy on every transition still require user runs on generated clips.

## Phase 16 — Configurable visual approval score

### Implemented

- The selected local vision model separately scores character continuity (age/readability, identity, anatomy, clothing, count, and position/action) and background continuity (setting, object identity and position, camera, and character-to-background spatial relationships). These component scores receive equal weight in each transition's 0–100 score. The clip-level approval score is the lowest transition score, so an average cannot hide a weak transition.
- Added **Frame approval percentage** and **Maximum retake iterations** to **Settings → AI models by capability**. The approval threshold defaults to 95%; maximum iterations default to 3 and can be set from 1 to 10. Any transition scoring less than or equal to the threshold is retaken. Tara repeats until all transitions pass or the configured iteration limit is reached. **Restore defaults** resets both settings.
- Tara shows the current lowest score during review and records character/background component scores, evidence, approval threshold, iteration limit, final score, and retake history with the export. Unresolved clips remain saved and marked **needs attention**.
- If the vision model omits a transition, Tara retries that pair alone. If it still cannot score the pair, the review is unavailable and Tara does not mark the video as passed.

### Testing after Phase 16

1. Automated backend: `.venv/bin/python -m unittest discover -s tests` — 135 tests passed. Includes equal component weighting, threshold boundaries, settings persistence/validation, malformed or omitted pair recovery, configurable iteration limits, and retry exhaustion.
2. Automated frontend: `node --experimental-test-coverage --test tests/frontend/video-projects.test.cjs` — 38 tests passed; controller line coverage is 100% (branch coverage 85.57%). Threshold/iteration controls and balanced component-score display are checked.
3. Reviewer module coverage: `.venv/bin/coverage run --branch --source=tara.video_review -m unittest tests.test_video_review` followed by `.venv/bin/coverage report -m` — 100% statement and branch coverage. Inline Settings JavaScript passed `node --check`.
4. Manual: in Settings, change the frame approval percentage and maximum retake iterations (1–10), save, close/reopen Settings, and confirm both values persist. Restore defaults and confirm they return to 95% and 3.
5. Manual: generate a short scene with a child and a stationary sofa. Check whether the character score reflects the child's age/readability and whether the background score catches the sofa changing position after the child walks away. Watch the lowest score and threshold; if any transition is at or below threshold, confirm Tara retakes/rechecks until it passes or the iteration limit is reached. Confirm component scores and final state appear in Saved projects.

The local Qwen 3.5 4B smoke check reviewed a four-frame Fox Family excerpt and separately scored characters/backgrounds for all three transitions: (98, 97), (97, 96), and (98, 97). Their equally weighted transition scores were 98, 96, and 98; the conservative clip score was 96/100 and passed the 95% threshold. This is a short integration sample; it does not establish score calibration across complete clips.


- Rebuilt and installed `/Applications/Tara.app`; verified its live Settings API reports the reviewer model, 95% threshold, and 3 maximum iterations. Saved and read back a temporary 93% / 2-iteration setting, then restored the original 95% / 3 values.

## Phase 17 — Retain the best reviewed frames

### Implemented

- Each retake iteration is compared against the currently retained frame transitions. A transition is eligible for replacement only when its character/background average score improves; overlapping replacement regions are split so previously retained best regions survive.
- Tara stitches the selected frame regions into a complete clip and reviews that assembled clip again. If a retake scores 87, then 93, then 91 for the same transition, the 93-point iteration remains in the final export. Any unresolved transition stays in **needs attention** after the configured maximum number of iterations.
- Section updates now run through the same configured approval percentage and iteration limit. The updated version is reviewed, locally retaken as needed, and saved as a new version with its quality review attached; the original export remains preserved.

### Testing after Phase 17

1. Backend regression suite: `.venv/bin/python -m unittest discover -s tests` — 138 tests passed, including 87 → 93 → 91 retention for generation and section updates, configured iteration limits, and unresolved attention status.
2. Frontend suite: `node --experimental-test-coverage --test tests/frontend/video-projects.test.cjs` — 38 tests passed; line coverage remains 100% (branch coverage 85.57%).
3. FFmpeg integration smoke check: stitched a 24-frame 160×90 sample with one replaced region and verified the output decodes as 24 frames at 24 fps and 1.0 second duration.

## Phase 18 — Monthly open-model discovery

### Implemented

- Tara checks the public Hugging Face Hub model API for recent text generation, text-to-video, text-to-image, image-to-image/upscaling, text-to-speech, and speech-recognition models. On the packaged desktop app, overdue checks run in the background at launch; source/API runs start an overdue check when the discovery Settings panel is opened.
- Reports include model-card links, task tags, repository license tags, recency, download counts, Hub-published evaluation metadata when available, source URLs, partial-query errors, and an explicit compatibility/quality caveat. The current public list endpoint does not return reliable total model storage, so Tara does not estimate download size. Only non-gated models with recognized permissive license identifiers are listed. Unknown and restricted licenses are excluded.
- Settings → AI models has 30/60/90/180-day cadence choices, last-check/status, Check now, Skip this check, and Pause/Resume controls. Tara never downloads, installs, or switches a model from this report. The user must inspect the model card/license and validate runtime, hardware, and quality locally.
- Hugging Face task tags and license metadata are discovery filters, not proof of quality or compatibility. This phase does not rank model quality from benchmarks, compare performance against Tara's current assignments, or claim that a newer model is an upgrade.

### Testing after Phase 18

1. Backend: `.venv/bin/python -m unittest discover -s tests` — 197 tests passed. Model discovery module coverage is 100% line and branch coverage.
2. Frontend: `node --experimental-test-coverage --test tests/frontend/video-projects.test.cjs` — 38 tests passed; discovery controls and source/license caveats are checked in Settings markup. Controller line coverage remains 100%.
3. Live source smoke: six official Hub task queries succeeded with certificate verification enabled and returned ten permissively licensed, non-gated candidates. An initial probe found an unsupported `usedStorage` expansion; Tara removed that field and now displays no speculative storage estimate.
4. Manual: open Settings → AI models while online and wait for the source report; inspect model-card links and status. Change the cadence, pause/resume, and skip a check. Confirm Tara never downloads or changes a capability assignment.
5. Rebuilt and installed `/Applications/Tara.app`; the process launched and its local API reported the monthly check enabled at 30 days, status `complete`, and 41 model candidates. This confirms persistence and API status; a visual pass through the Settings controls is still for the user to review.

Sources: [Hugging Face Hub API documentation](https://github.com/huggingface/hub-docs/blob/main/docs/hub/api.md) and [model-card metadata guidance](https://github.com/huggingface/hub-docs/blob/main/docs/hub/model-cards.md).

## Backend coverage follow-up

- Expanded backend tests across configuration, language switching, folder policy, speaker embeddings, voice helpers, MCP validation/RPC, and file/tool workflows. The whole Tara Python package is now at 51% coverage (197 tests); this does not meet the requested 95% goal. Large general-purpose areas still need tests, especially Tara's tool implementations, conversation service, memory/profile workflows, web routes, and application launch code.
- Focused video backend modules (`tara.video`, `tara.video_review`, and `tara.model_discovery`) are at 97% combined coverage with branch measurement (model discovery itself is 100%). The remaining 3% in the focused modules is uncovered edge handling in video-model helpers and reviewer-window/stitching error branches. See [VIDEO_TESTING.md](tests/VIDEO_TESTING.md) for the focused command and full-package command.

## Phase 19 — Asynchronous video job cancellation

### Implemented

- Added `POST /api/video/jobs/{job_id}/cancel`. It returns immediately with `cancelling`; the worker continues asynchronously until the local render process has stopped, then reports terminal status `cancelled`.
- LTX render and retake subprocesses run in their own process groups. Cancellation sends SIGTERM and escalates to SIGKILL after a short grace period. Workers also check for cancellation around review, ffmpeg preparation, and publishing.
- Saved projects exposes **Cancel generation** while a whole-video job is active. Section replacement exposes **Cancel section update**. Both use status polling and inline progress messages.
- Cancelling generation removes its partial export and returns the saved project to Draft. Cancelling a section update removes only the replacement file and preserves the original generated video and its project record.
- A short `finalizing` phase closes the cancellation window atomically as a completed export is committed. This prevents a cancellation request from racing with project-library publication.

### Testing after Phase 19

1. Backend service/API: `.venv/bin/python -m unittest tests.test_video_service tests.test_video_api` — 66 tests pass, including asynchronous API response, process-group termination, queued/running cancellation, partial-file cleanup, project restoration, original preservation, and finalization race handling.
2. Frontend: `node --experimental-test-coverage --test tests/frontend/video-projects.test.cjs` — 40 tests pass; `video-projects.js` line coverage is 98.53%. Tests cover cancellation for both job types, inline status, and saved-draft/original-video retention.
3. Syntax: `node --check tara/web/video-projects.js` and `.venv/bin/python -m compileall -q tara/service.py tara/webapp.py`.
4. Manual app check after safe restart: start a long generation and a section replacement separately, choose each Cancel button, confirm the job reaches Cancelled, generation returns to Draft, and section replacement leaves the original export playable. The currently running Tara instance and its active render were left untouched during this implementation; its UI must be restarted onto the updated app before the new controls are available.

## Phase 20 — Reviewer overlap feasibility and A/B telemetry

### Findings and baseline instrumentation

- Added append-only local JSONL run telemetry at `~/.tara/video-generation-runs.jsonl`. It records stage timestamps and elapsed times for LTX rendering, initial review, each retake render, candidate review, and assembled-video review. Summary events include clip duration/FPS, reviewer model, threshold, iteration limit, transition counts, final score/status, repair count, total time, and a SHA-256 fingerprint of normalized prompt text so matching stories can be paired without storing the prompt itself.
- The installed LTX-2.3 MLX distilled pipeline denoises a latent sequence representing the requested clip in two stages; it does not finish pixel frames one at a time. It decodes the final latent video after denoising, then streams decoded chunks into FFmpeg. Its optional stepwise images are intermediate denoising previews rather than final frame batches, and the runtime warns they keep the VAE decoder resident and raise peak memory.
- Therefore the proposed “LTX renders frames 9–12 while Tara reviews finished frames 1–4” mode cannot be implemented accurately by attaching the current reviewer to existing CLI frame output. A true overlap mode requires chunked/causal generation with explicit temporal context and repair behavior, or a different video pipeline. Current post-generation runs are now measurable as the baseline; no parallel mode is reported as implemented.
- To compare a future mode, pair runs by `story_fingerprint` and compare total time, render time, review time, repair time, score/anomalies, iteration count, memory pressure, and human-rated continuity. Use the same story/settings/seed where supported; run order can affect Apple Silicon thermal and memory behavior.

### Analysis only: image sequences as video

- Generating 24 unrelated images per second and joining them creates a 24 fps file, but not necessarily coherent motion. Character identity, object layout, lighting, and pose may drift between images, causing flicker or a slideshow-like result. It also multiplies generation and review work.
- A more practical image-based workflow is to generate a small set of keyframes, then use a video model to animate between them. Frame interpolation can increase frame rate after coherent motion exists, but it does not invent reliable story motion or fix identity drift. Lightricks documents keyframe conditioning in its video pipelines; Google's FILM work is designed to interpolate between near-duplicate images.

## Phase 21 — Finder-launched FFmpeg discovery

- Fixed the disabled **Generate video** control when the model terms were accepted but Tara was launched from Finder without Homebrew in its restricted `PATH`. Desktop startup now prepends existing `/opt/homebrew/bin` and `/usr/local/bin` directories before creating the service, allowing both FFmpeg and FFprobe to be discovered by the model readiness check and video workers.
- The user's LTX/Gemma terms acknowledgement was already persisted; no terms or model settings were changed.

## Phase 22 — Prompt adherence review and per-iteration score history

- LTX generation now receives an explicit instruction to preserve requested subjects, actions, setting, objects, appearance, and camera or mood details, and not to omit or contradict requested elements. The user's original scene description remains intact in the render prompt.
- The local reviewer receives the full saved scene description (up to Tara's 20,000-character prompt limit), separately scores visible prompt adherence for every adjacent transition, and records short evidence. A video only passes when all transitions clear both the configured continuity threshold and the fixed 98% prompt-match score threshold. The weakest prompt-match estimate contributes to retake-window selection; continuity remains separately visible.
- Prompt adherence is model-estimated. Tara labels it as such and does not claim 98% calibrated real-world accuracy; establishing that accuracy would require validation against a representative human-rated clip set.
- Export manifests retain full transition scores for the initial review, every retake candidate, and each assembled review. Retake comparison records prior and candidate quality scores, selected regions, anomalies, and the final review. Saved projects displays the overall prompt-match estimate and its required threshold, plus a collapsed per-iteration/per-transition score history.

## Phase 23 — Tara story plans and reusable character configurations

- New story and video-prompt drafts go through Tara's selected local text model before saving. Tara requires the character-bible, timeline, dialogue, and generation-prompt sections, then validates that timeline ranges cover the full requested duration without gaps or overlaps. The plan assigns dialogue to timestamps and speakers (or explicitly marks no dialogue) and remains editable before saving. The user's original brief is also saved separately in the project manifest.
- Added a local character configuration library under Video projects → Local setup. Each reusable profile stores a name, stable visual description, and dialogue style. The Create pane can select up to eight configured characters; Tara receives those profiles while writing and their configuration snapshots are saved with the project, so later configuration edits or deletion do not alter old drafts.
- When no saved character is selected, Tara is instructed to invent a compact cast, define stable appearances in the character bible, and reuse those definitions in every applicable timeline entry and the LTX prompt. Selected character locks are also appended deterministically to the generated prompt.
- Section updates also have a **Generate section timeline and dialogue with Tara** action. Tara uses the project's story plan and saved character snapshots to write the short timed replacement plan; the reviewer checks the updated export against that plan and the established character context.
- Dialogue is currently a text plan for timing and visual performance. LTX renders video without audio in this phase; no dialogue audio is claimed or produced.

## Phase 24 — Structured storyboard persistence and section rendering

- Story plans are stored as structured project data: character bible, scene ranges, shot times and direction, character references, and timestamped dialogue. The editable LTX prompt remains alongside the plan, with a flag indicating whether its text was changed after Tara generated it.
- The review pane now shows the character bible and each timed shot with action, staging, camera, lighting, cast, and dialogue. Section plans use the same structured format, are passed to LTX with continuity context, and are attached to the new export's section-update record.
- Fixed the section-plan API response so the UI receives both its structured plan and rendered prompt. Added finite-time and character-reference checks for model output.
- Validation: Python and JavaScript syntax checks passed. Automated tests were not run in this phase.

## Phase 25 — Hugging Face bucket source for LTX‑2.5 MLX

### Current verification — 2026-12-06

- The installed app’s settings report the LTX-2.5 pack, runtime, FFmpeg, and terms acknowledgement ready; video generation is assigned to LTX-2.5 and enabled. The older LTX-2.3 pack is absent in this installation.
- A real one-second local render completed in 86 seconds. FFprobe verified a 1.042-second MP4 with H.264 576×320 video and AAC 48 kHz stereo audio. The renderer reported 7.98 GB peak Metal memory. The render was written to a temporary directory and deleted after verification; Tara’s library was not changed.
- This verifies basic generation and audio muxing only. It does not validate full-length quality, Tara’s job/reviewer/publish flow, or narration/lip-sync quality.

### In-app generation follow-up — 2026-12-06

- Tara generated `Paste-this-into-Video-Studio-Create-Topic-or-bri-f8efd7c5.mp4` from a 5-second, 16:9, 24 fps project. FFprobe reports 5.042 seconds, H.264 576×320, and no audio stream.
- The saved project manifest has `ambience_requested: false` and its story plan says “No dialogue, no music”; the prose request for a rolling sound did not enable the separate **Ambient Sound** project control. For an audio test, enable that control before generating.
- The local visual reviewer returned invalid JSON; the manifest records review `unavailable`, with zero frames/transitions checked and no score. Thus this run did not validate the automatic review flow.
- A one-frame-per-second visual sample shows the red ball moving from left to right across a stable wooden table shot. The ball is very small in frame, and repeated text-like marks appear along the lower table edge. Sound quality cannot be assessed because the output is silent.
- Next validation: address the reviewer’s invalid-JSON failure, then rerun a short disposable project with **Ambient Sound** explicitly enabled. Confirm an audio stream and non-unavailable review status before evaluating sound and review quality.

- Confirmed that `RajKumarSingh2002/ltx-2.5-mlx-q8-bucket` contains the exact MLX pack Tara expects: both dev and distilled int8 transformers, connector, Gemma text encoder and tokenizer assets, VAEs, upscalers, duration head, license, and pack manifests. Its manifest records LTX‑2.5, int8 quantization, and both transformer variants.
- Added `huggingface_bucket_sync` to the model adapter catalog and installer. The model library can sync a compatible pack from a configurable Hugging Face bucket, checks the license and hardware before transfer, and keeps model files outside the app bundle. The default source is this user’s bucket; the source field can be changed in the model card.
- LTX‑2.5 generation now decodes and muxes its native audio. Tara adds guidance to follow the story plan’s timed dialogue without adding extra speech; LTX‑2.3 remains silent, and retakes preserve the existing audio track.
- Confirmed the conditional-audio integration is present: LTX‑2.5 generation omits `--no-audio` and adds dialogue/narration/ambience guidance only when the saved project requests an audio track; projects without requested audio pass `--no-audio`. A focused regression test covers silent, narration, and timed-dialogue projects. Runtime rendering is now smoke-tested; see the 2026-12-06 result above.
- Started syncing the complete ~75 GB pack to `~/.tara/models/ltx-2.5-mlx-q8`. The transfer is active at about 1 MB/s; 1.3 GB had arrived at the latest check, with roughly 19–25 hours remaining at the observed rate. File validation, Tara’s terms acknowledgement, and a generation smoke render remain pending until the sync completes.
- 2026-11-30 continuation check: sync PID 57047 is still alive. The destination currently occupies about 2.1 GiB, but several files are still zero bytes and the Xet log contains repeated HTTP 416 reconstruction errors. File sizes changed during observation, so the process is still transferring intermittently; do not use the pack yet. The focused conditional-audio regression passes. The full backend test file currently has four other failures (retake setup, voice capability expectation, and two story-plan response expectations); they do not involve the audio regression. Pack integrity, license acknowledgement, and a real LTX‑2.5 audio/video smoke render remain pending.
- Later 2026-11-30 check: PID 57047 remains active with four established HTTPS connections and the destination has grown to about 2.9 GiB. Six files are still zero bytes; required pack manifests, the license, transformer checkpoints, text encoder, and upscalers are not present yet. Tara reports `missing_weights` and keeps LTX‑2.5 generation disabled. The focused conditional-audio regression passes again. Wait for the sync to exit before pack verification; license acknowledgement and a real audio/video smoke render are still pending.
- Follow-up integration fix: quality-review retakes were encoded into an assembled video with FFmpeg's `-an` flag, which discarded LTX‑2.5 native audio whenever a better retake was selected. The stitcher now maps the source clip's optional audio stream and encodes it as AAC while replacing only the video frames. The stitcher regression and conditional-audio regression both pass. A temporary FFmpeg/FFprobe integration check stitched a retaken region into a synthetic clip and confirmed the final file contains both H.264 video and AAC audio. A broader `test_video_review` run still has six failures in older pairwise-review response fixtures/expectations; pack verification and an actual LTX‑2.5 audio-preservation render are pending the model download.
- The sync continued during a one-minute follow-up: PID 57047 is still active, and the destination grew from about 2.9 to 3.0 GiB. The pack remains unverified.
- Rebuilt and installed the updated Tara.app with the audio-preserving retake stitcher. The installed app passes `codesign --verify --deep --strict`, and its executable SHA-256 matches the build output. The prior app bundle is retained at `~/.tara/backups/Tara-pre-ltx25-20261130.app`. This does not mark the model pack ready; Tara continues to gate LTX‑2.5 on complete weights and explicit license acknowledgement.
- Sync watcher checkpoint at 30 minutes: PID 57047 is still active; the destination is about 9.0 GiB (9.3 GB), with five zero-byte files. The files changed during the interval, so the transfer is progressing despite intermittent Xet range errors. Pack verification, terms acknowledgement, and generation smoke test remain pending.
- Sync watcher checkpoint at 45 minutes: PID 57047 is still active; the destination reached 10.3 GB across 24 files, with six zero-byte placeholders. The transfer continues to change; Tara remains gated until the complete pack passes integrity validation.
- Sync watcher checkpoint at 60 minutes: PID 57047 remains active; the destination reached 11.1 GB across 26 files, with six zero-byte placeholders. Tara's installed build is ready to discover the model at the configured default path after pack verification and user terms acknowledgement.
- Sync watcher checkpoint at 75 minutes: PID 57047 remains active; the destination reached 12.0 GB across 26 files, with six zero-byte placeholders. The transfer continues; verification and the licensed render remain outstanding.
- Sync watcher checkpoint at 90 minutes: PID 57047 remains active; the destination reached 12.9 GB across 27 files, with five zero-byte placeholders. The sync remains in progress; no model-ready status is being asserted.
- Sync watcher checkpoint at 105 minutes: PID 57047 remains active; the destination reached 13.8 GB across 28 files, with five zero-byte placeholders. Transfer data is still arriving. Tara's readiness remains disabled until the downloader exits and verification passes.
- Recovery after PID 57047 exited incomplete: the first retry (PID 60810) also stalled at 14.97 GB while Xet returned repeated HTTP 416 errors; Tara's pack verifier returned false. Stopped that retry without deleting partial files and restarted the same bucket sync as PID 60870. Although it was launched with `HF_HUB_DISABLE_XET=1`, inspection of the installed `huggingface_hub` implementation shows `download_bucket_files` directly invokes `hf_xet`, so the variable does not bypass Xet for bucket sync. PID 60870 remains active, the destination is growing, and Xet 416 errors continue intermittently. Integrity verification and model use remain gated until sync completion.
- The user-provided size labels are binary-style values: the listed files total about 69.59 GiB (74.72 GB decimal). The active fallback sync has reached about 15.7 GB (roughly 21% of the full pack by decimal bytes); all current files are non-empty, but several remain partial.
- A read-only Hugging Face dry-run plan confirms 24 source files can be skipped as identical and four large files are marked for download; their reported total size is 66,103,387,717 bytes. The plan proposed no deletes. The active no-Xet sync continues reconciling those four files.
- PID 60870 monitor checkpoints at 15/30/45 minutes: 15.62/15.73/16.25 GB on disk, respectively. At 45 minutes the text encoder had grown to 1.02 GB of its 16.01 GB remote size. The process remains active; integration verification waits for the full transfer.
- PID 60870 checkpoint at 75 minutes: 16.51 GB logical destination size. The process remains active; recent network counters increased while some file lengths stayed flat, consistent with range writes into large partial files. Tara's pack verifier remains false until all required file sizes and metadata pass.


- 2026-12-01: High-performance Xet bucket sync PID 62076 remains active; destination is about 15 GiB. Current reported sizes are LoRA 3.10/8.90 GB, text encoder 1.02/16.01 GB, dev transformer 2.74/20.60 GB, and distilled transformer 1.02/20.60 GB. Added exact byte-size validation for every pack file because the previous non-empty-file check could incorrectly accept partial downloads; focused regression passes. Integration rebuild is pending.
- Tara’s truncated-pack false-positive is fixed by checking the exact byte size of all 26 bucket files, including the LoRA and small config assets. The regression test rejects a non-empty but truncated weight file and accepts the expected size. Rebuilt Tara.app, installed it to /Applications/Tara.app, verified its code signature, and matched its executable SHA-256 against dist/Tara.app. The bucket sync is still active (PID 62076); all four large files remain incomplete, so model readiness and generation remain unverified.
- 2026-12-01 continuation: the existing high-performance bucket sync PID 62076 is active again and has advanced to about 30 GiB at an elapsed 6h25. The LoRA is complete (8,899,889,568 bytes); the text encoder is 8,192,098,272/16,013,053,557 bytes (51.2%); dev and distilled transformers are each 3,000,000,000/20,595,222,296 bytes (14.6%). Incoming network traffic is active. Exact-size validation remains false until every file finishes.
- Follow-up monitor checkpoint: PID 62076 remains active at 6h37; the bucket sync monitor reports 28 files and zero zero-byte files, with 32,082,232,884 total bytes in the destination at its 390-minute checkpoint. Current large-file lengths: LoRA 100%, text encoder 55%, dev transformer 14.6%, distilled transformer 14.6%. Tara's exact-size pack gate correctly remains false.
- Follow-up 2026-12-01: PID 62076 continues transferring without zero-byte files. At about 8h15 elapsed, the LoRA is complete; the text encoder is about 66.5%, and the dev/distilled transformers are about 21.4%/21.2%. Exact-size validation still correctly rejects the incomplete pack. Tara.app already contains the LTX-2.5 conditional audio path, audio-preserving retake stitcher, and pack-size readiness gate.
- Completion 2026-12-01: bucket sync PID 62076 exited successfully (exit code 0). Tara's pinned pack verifier found all 26 expected files at their exact byte sizes and accepted the LTX-2.5 manifest/license metadata; the pack totals 74,718,754,809 bytes. At that checkpoint the registry reported `license_required`; on 2026-12-06 the installed settings showed that the user had acknowledged the terms and the model was generation-ready.

## Phase 26 — Studio media library and recoverable Bin

### Implemented

- Added Images, Videos, and Characters under Video studio → Studio Settings. Uploaded and generated media are grouped separately, shown as thumbnails, and ordered by when they were added. Original media opens on selection.
- Added hover/focus ellipsis menus to image, video, and character cards for Rename, Download, and Move to Bin. Character rename opens its configuration editor; character download exports its configuration as JSON.
- Added Bin to the left utility rail below Settings. Images, videos, and characters can be restored from Bin or permanently deleted there.
- Focused verification on 2026-12-06: 12 frontend tests and 80 Python tests passed across the media library/API and video backend modules. `tara.media_library` is at 90% combined statement/branch coverage when running its 24 library/API tests; `studio-library.js` is at 95.98% line coverage in the focused frontend run. The older `video-projects.test.cjs` suite is stale (its 52-test run had 39 failures caused by markup/form fixture drift, including obsolete button-label expectations); it needs fixture/assertion maintenance before it can be used as a broad coverage gate. The installed app was manually checked: Bin is in the rail, Images is under Studio Settings, and an image ellipsis exposes all three actions. The stale process from `/Applications/Tara.app.previous/Tara.app` was closed.
