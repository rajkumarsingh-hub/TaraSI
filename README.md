# Tara Desktop

Tara is a local-first macOS desktop assistant built with React, Tauri/Rust, and a Python service worker. Ollama and llama.cpp are supported local model providers; speech and video features use local runtimes. The app can start without a model installed.

## Use Tara

Open `Tara.app` from Applications or Finder. Conversations, memory, settings, model state, and media are stored locally under `~/.tara`. Tara does not send chat history or local files to public services during ordinary chat. Public web reads and external tools require explicit approval; model downloads require user action and license/source review.

### Storage protection

On first setup, choose whether Tara’s databases should be encrypted or stored without database encryption. Encryption uses SQLCipher with keys held in macOS Keychain. Switching modes preserves existing data and may require unlocking each encrypted database; Tara explains this before conversion. Keep the recovery/export data and Keychain credentials safe. See [the migration and recovery plan](ARCHITECTURE_MIGRATION_PLAN.md#storage-and-recovery).

### Video Studio

Video Studio supports local generation, story plans, reusable character configurations, section updates, frame review/retakes, and a local media library. Images, Videos, and Characters can be renamed, downloaded, moved to Bin, restored, or permanently deleted. Generated exports use one MP4 with selectable video, audio, and subtitle tracks. Export is blocked if the required frame review is missing or burned-in subtitles remain. See [video workflow status](VIDEO_WORKFLOW_PROGRESS.md).

## Build on macOS

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
./build_macos.sh
```

`build_macos.sh` builds the standard Tauri app and its Python worker. To build the separate PySide rollback app, first install `requirements-legacy.txt`, then run `./build_legacy_macos.sh`. It is not an in-place fallback for encrypted databases. macOS signing configuration is described in the build script and migration plan. A local signing identity is not the same as Developer ID signing or notarization.

For frontend-only development, see [frontend/README.md](frontend/README.md). Test commands and isolation guidance are in [tests/VIDEO_TESTING.md](tests/VIDEO_TESTING.md); results are intentionally not duplicated here.

## Project documentation

- [Architecture and migration status](ARCHITECTURE_MIGRATION_PLAN.md)
- [Python responsibility audit and follow-up tracker](PYTHON_RESPONSIBILITY_AUDIT.md)
- [Security and IPC contracts](ARCHITECTURE_CONTRACTS.md)
- [Python UI behavior baseline](UI_BASELINE.md)
- [Model runtime adapters](MODEL_ADAPTERS.md)
- [Video workflow and remaining checks](VIDEO_WORKFLOW_PROGRESS.md)
- [Parallel video roadmap](PARALLEL_VIDEO_GENERATION_STRATEGY.md)
