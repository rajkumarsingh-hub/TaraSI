# Tara Desktop

Tara is a local-first macOS desktop assistant built with React, Tauri/Rust, and a Python service worker. Ollama and llama.cpp are supported local model providers; speech, image, audio, and video features use local runtimes. The app can start without a model installed.

_Documentation refreshed 2026-12-26. Feature entries below were checked against module names in the repository on that date; presence of a module is not proof that a packaged build was run end to end. Migration status tables keep their own last-verified dates — see [Architecture and migration status](ARCHITECTURE_MIGRATION_PLAN.md)._

## Use Tara

Open `Tara.app` from Applications or Finder. Conversations, memory, settings, model state, and media are stored locally under `~/.tara`. Tara does not send chat history or local files to public services during ordinary chat. Public web reads and external tools require explicit approval; model downloads require user action and license/source review.

### Storage protection

On first setup, choose whether Tara’s databases should be encrypted or stored without database encryption. Encryption uses SQLCipher with keys held in macOS Keychain. Switching modes preserves existing data and may require unlocking each encrypted database; Tara explains this before conversion. Keep the recovery/export data and Keychain credentials safe. See [the migration and recovery plan](ARCHITECTURE_MIGRATION_PLAN.md#storage-and-recovery).

## Features

- **Chat, memory, and agent tools** — local chat with Ollama / llama.cpp, conversation history, memory, attachments, and approval-gated tools. In the packaged Tauri app, Rust owns authorization; some legacy tool paths (shell/app control, public web/MCP, skill downloads) remain blocked pending Rust ownership. See [Python responsibility audit](PYTHON_RESPONSIBILITY_AUDIT.md).
- **Voice and content languages** — speech input/output and voice profiles, with content/enrollment languages including Hindi (`tara/languages.py`). This is content language support, not a Hindi user interface; UI internationalisation is not implemented yet. See [Step 11/14 and Hindi UI plan](docs/migration-step11-14-plan.md#hindi-ui-internationalisation-assessment).
- **Video Studio** — local generation, story plans, reusable character configurations, section updates, frame review/retakes, and a local media library. Images, Videos, and Characters can be renamed, downloaded, moved to Bin, restored, or permanently deleted. Generated exports use one MP4 with selectable video, audio, and subtitle tracks. Export is intended to be blocked if the required frame review is missing or burned-in subtitles remain; re-verifying that gate end to end is the top open video check. See [video workflow status](VIDEO_WORKFLOW_PROGRESS.md) and [future video production work](docs/video-production-future.md).
- **Image Studio** — local image generation jobs with staged progress and cancellation (`tara/image_studio.py`, `frontend/src/ImageStudio.tsx`), feeding the same local media library as Video Studio. Available backends depend on which local runtimes/models are installed; check readiness in the app rather than assuming a backend is present.
- **Soundscape and song** — scene soundscape/ambience generation (`tara/soundscape.py`, `tara/scene_audio.py`, `tara/stable_audio.py`) and song/vocal performance (`tara/song_performance.py`, `tara/vocal_performance.py`) for video scenes, subject to the optional local audio runtimes being installed. Dedicated narration/ambience controls are still future work; see [future video production work](docs/video-production-future.md).
- **Diagnostics and operations log** — local, redacted diagnostic records (`tara/diagnostics.py`, `tara/operation_log.py`). Logs are local, append-only, and not automatically rotated; review them before sharing because they can contain file paths and tool output. See [Diagnostics](DIAGNOSTICS.md).
- **Video rule authoring** — human-editable video rules in `rule_authoring/` (`common.json`, `cinematic.json`) are compiled by [`rule_authoring/compile_rules.py`](rule_authoring/compile_rules.py) into bundled `.tvr` resources under `tara/video_rules_data/`, consumed via `tara/video_rules.py`. After editing a rule JSON file, re-run the compiler and confirm the `.tvr` output changed; do not assume a build step does this for you.

## Build on macOS

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
./build_macos.sh
```

`build_macos.sh` builds the standard Tauri app and its Python worker. To build the separate PySide rollback app, first install `requirements-legacy.txt`, then run `./build_legacy_macos.sh`. It is not an in-place fallback for encrypted databases. macOS signing configuration is described in the build script and migration plan. A local signing identity is not the same as Developer ID signing or notarization.

For frontend-only development, see [frontend/README.md](frontend/README.md). Test commands and isolation guidance are in [tests/VIDEO_TESTING.md](tests/VIDEO_TESTING.md); results are intentionally not duplicated here.

## Decisions needed (Raj)

These are documented contradictions/open choices, not settled policy. Do not resolve them by deleting scripts or changing signing setup without Raj's decision.

1. **Windows: deferred or supported?** The migration plan defers Windows (Steps 12–13) and says not to expand that work until requested, yet a maintained Windows build script exists ([`build_tauri_windows.ps1`](build_tauri_windows.ps1), plus Windows llama staging/validation scripts under `scripts/`). Decide one of: (a) keep deferred and label the scripts experimental/untested, (b) support Windows properly (build, sign, test speech/model/video parity), or (c) archive the Windows scripts. Until then, do not describe Tara as Windows-supported.
2. **Local-only or distribution?** Current signing is local/self-signed for this Mac's Keychain trust; it is not Developer ID signing or notarization, so the app is not distributable to other Macs as-is. Distributing requires Raj's Apple Developer credentials, Developer ID signing, notarization, and a DMG/updater decision. Until Raj decides and provides credentials, document and treat Tara as local-only.

## Project documentation

- [Architecture and migration status](ARCHITECTURE_MIGRATION_PLAN.md)
- [Migration Step 11/14 plan and Hindi UI assessment](docs/migration-step11-14-plan.md)
- [UI parity capture checklist (Step 4)](docs/ui-parity-capture-checklist.md)
- [Python responsibility audit and follow-up tracker](PYTHON_RESPONSIBILITY_AUDIT.md)
- [Security and IPC contracts](ARCHITECTURE_CONTRACTS.md)
- [Python UI behavior baseline](UI_BASELINE.md)
- [Model runtime adapters](MODEL_ADAPTERS.md)
- [Local model runtimes](docs/local-model-runtimes.md)
- [Video workflow and remaining checks](VIDEO_WORKFLOW_PROGRESS.md)
- [Future video production work](docs/video-production-future.md)
- [Object review calibration](docs/OBJECT_REVIEW_CALIBRATION.md)
- [Parallel video roadmap](PARALLEL_VIDEO_GENERATION_STRATEGY.md)
- [Diagnostics](DIAGNOSTICS.md)
- [Frontend development](frontend/README.md)
- [Video testing guide](tests/VIDEO_TESTING.md)
