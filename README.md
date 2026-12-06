# Tara Desktop for macOS

Tara is a macOS desktop application that preserves the original Tara chat interface inside an app window. It does not open an external browser. The packaged UI uses a loopback-only local API (`127.0.0.1`) for chat, settings, and microphone controls; it is not exposed on the network.

## Studio library

Open **Video studio → Studio Settings** to manage **Images**, **Videos**, and **Characters**. Uploaded and Tara-generated images and videos are grouped separately and ordered by when they were added. Thumbnails open the original media when selected. Hover or focus a media or character card to open its ellipsis menu:

- Rename images, videos, and character configurations.
- Download images and videos; character configurations download as JSON.
- Move items to **Bin** in the left utility rail, below Settings. Restore them from Bin or permanently delete them there.

Character details retain the visual description, dialogue style, voice, image guidance, and video specifications used by Tara. Media and character data is stored locally under `~/.tara`.

## Launch

Open `Tara.app` from `/Applications` or double-click it in Finder. Tara opens even when no language model is installed. If Ollama and the selected model are ready, Tara warms the model before chat; otherwise the app points to **Settings → AI models** so the user can inspect system requirements and add a compatible model. Tara does not download or accept model terms in the background. On quit, Tara stops Ollama only if Tara started that process.

The first microphone use may prompt for macOS microphone and Speech Recognition permissions. Hands-free mode listens while Tara thinks, works, and speaks. To use speaker matching, install the local `sherpa-onnx` and NumPy runtime and select a local speaker embedding ONNX model in Settings. Tara will not download these components.

## Settings

- Set separate save folders for images, videos, audio, text, Word, and Excel under **Settings → Save locations**. Each destination must be inside a folder already granted read-write access; an explicit output path in the user's request takes precedence.
- Open **Model library** to browse popular, permissively licensed Hugging Face models by task, compare download counts and published evaluations, and check local memory/disk fit. Tara can download text-generation GGUF variants through Ollama, verify them, and select them for chat in the same session. Qwen4 includes Unsloth 4-bit and 3-bit low-memory GGUF options with runtime-memory warnings and an 8K context cap; the standard 37 GB Ollama build remains blocked on devices below its memory requirement. The library also shows milestone progress, saves resumable transfer state across Tara/system restarts, and can remove local chat models only after they are unassigned and unloaded. The supported LTX video packs are checked and configured for Tara video after verification. Other model formats/tasks remain catalog references until Tara has a compatible runtime adapter; a Hugging Face listing alone does not mean Tara can run that model.
- Switch between casual and formal reply styles.
- Select and preview installed macOS voices.
- Set the chat context window for the active Ollama model. Tara reads the model’s declared context length, limits the available choices accordingly, and restores your preferred size when switching back to a larger model.
- Review or disable saved approvals.
- Enable or disable built-in and downloaded skills.
- View saved facts and recent actions, and teach Tara a new fact.
- Enroll English (default), Hindi, Bengali, Telugu, Marathi, Tamil, Gujarati, Kannada, Malayalam, Punjabi, or Urdu voice profiles. Each language displays a translated reading paragraph and stores its own three embeddings under the person profile.
- Set the first admin password during the first profile enrollment. Later profile enrollment, primary-profile changes, and admin transfers require that password.
- Switch reply language by voice among the languages enrolled for the matched profile. Tara stays in the selected language when the user code-switches.

Memory and configuration are stored under `~/.tara`. The folder `/Volumes/Projects` remains Tara's read-write workspace. Public internet reads require approval and use GET only over HTTP or HTTPS. HTTPS certificates are verified; redirects are followed only to public hosts, HTTPS-to-HTTP downgrades and private/local addresses are blocked, and local files or conversation history are never sent.

## Development

The numbered target-architecture migration is documented in [ARCHITECTURE_MIGRATION_PLAN.md](ARCHITECTURE_MIGRATION_PLAN.md). Each step has a completion gate and can be requested by number; the current UI is the visual reference throughout.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
./build_macos.sh
```

The app is Python/PySide6 with its original HTML/CSS/JavaScript chat UI embedded in Qt WebEngine. The local chat API binds only to loopback; no browser is launched.

## Video workflow status

The staged plan and current status are tracked in [VIDEO_WORKFLOW_PROGRESS.md](VIDEO_WORKFLOW_PROGRESS.md); model adapters are listed in [MODEL_ADAPTERS.md](MODEL_ADAPTERS.md). Video projects save story plans and drafts locally. Tara supports local generation, frame review and retakes, section updates, and asynchronous job cancellation when the selected model is ready. Tara-generated video exports are packaged as one MP4 containing selectable video, audio, and subtitle tracks. Tara never writes subtitles to a companion file; a local visual reviewer checks every adjacent frame pair for burned-in subtitles, supplies repair guidance, and blocks export if the reviewer is unavailable or subtitle overlays remain. LTX‑2.5 is instructed to generate scene audio; if a renderer provides no audio, Tara embeds a silent AAC track so all three tracks remain available in the MP4. LTX‑2.3 still cannot generate source audio, and dedicated narration/ambience editing remains pending.

On this Mac, the LTX‑2.5 MLX int8 pack and runtime passed Tara's readiness checks on 2026-12-06, the LTX‑2.x terms acknowledgement is recorded, and generation is enabled. A one-second local smoke render completed in 86 seconds; FFprobe verified H.264 576×320 video and AAC 48 kHz stereo audio. Its temporary output was removed and no Tara library entry was created. This confirms basic generation and audio muxing, not full-length quality or the complete in-app review workflow. LTX‑2.3 Q4 weights are not present in the current installation. Model availability and acknowledgement state can change; check **Settings → AI models** in Tara for the live status.

The latest five-second Video Studio run is recorded in the roadmap. Its audio, subtitles, and review behavior are covered by the newer single-file track and fail-closed reviewer workflow; a new end-to-end check with a compatible local vision reviewer is still pending.
