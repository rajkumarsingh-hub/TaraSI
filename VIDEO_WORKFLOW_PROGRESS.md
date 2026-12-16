# Tara Video Studio

This is the current feature and release-check reference for Video Studio. Older phase logs, transfer checkpoints, process IDs, and repeated test output were removed; implementation history belongs in Git. The broader desktop migration is tracked in [ARCHITECTURE_MIGRATION_PLAN.md](ARCHITECTURE_MIGRATION_PLAN.md).

## Current capabilities

- **Projects:** script-to-video and brief/topic story plans; saved drafts; structured timed shots, dialogue, prompts, and section-level updates. Reusable character configurations can be saved, edited, and snapshotted into a project so later character edits do not silently change an existing project.
- **Local generation:** capability-based model selection, hardware/dependency checks, user-reviewed source/license/size, resumable installs, progress/cancellation, and local LTX generation when the runtime and model are ready. The current Mac configuration previously passed the pinned LTX-2.5 MLX int8 pack checks. LTX-2.3 Q4 weights were absent at the last documented check. Confirm current readiness in Tara’s Settings; installations and terms can change.
- **Review and retakes:** a local vision model reviews prompt adherence and adjacent-frame continuity. Review evidence and score history are stored with the project; configured score limits control bounded retakes. The best reviewed regions are assembled and the completed candidate is reviewed again. If review is unavailable, a transition is unchecked, or a hard anomaly remains, publishing is blocked.
- **Subtitles and audio:** generated exports are one MP4 with selectable video, AAC audio, and `mov_text` subtitle tracks. Subtitle edits update the MP4; no `.vtt` sidecar is used. Tara asks LTX-2.5 for scene audio; if the renderer returns none, a silent AAC track is added. LTX-2.3 does not generate source audio. Dedicated narration/ambience controls remain future work.
- **Library:** uploaded and generated Images and Videos, reusable Characters, and a recoverable Bin. Items can be previewed, renamed, downloaded, restored, or permanently deleted. Character configurations download as JSON. Media remains local under Tara’s data directory.

## Important quality limits

- A one-second temporary LTX-2.5 smoke render was previously verified as H.264 576×320 with AAC 48 kHz stereo in about 86 seconds. It proved basic runtime and muxing only; it did not establish full-length quality or performance.
- Vision-review scores are model estimates, not calibrated guarantees of real-world continuity or prompt adherence.
- A tiny SmolVLM model’s image response was only a transport check. Use an appropriate compatible local vision model for meaningful review.
- Lip-sync quality, long-form consistency, and full-length render performance require separate manual review.

## Remaining work

1. Run the complete in-app generation and publish flow with a compatible local vision reviewer. Verify review of every adjacent pair, evidence recording, blocked export when review is unavailable, burn-in detection and retake/block behavior, and final MP4 streams.
2. Add/maintain regression coverage for structured storyboard persistence, character snapshots, section updates, job cancellation, library lifecycle, frame review/retakes, and subtitle/audio muxing.
3. Review user-facing behavior for Images, Videos, Characters, and Bin in the packaged app, including preview, rename, download, restore, and permanent deletion.
4. Plan dedicated narration/ambience controls, editable/resumable timelines, general video editing/joining, and broader performance and reliability work as separate roadmap items.

## Release verification

Use disposable projects and local media. Follow [the test guide](tests/VIDEO_TESTING.md). Do not treat a smoke render or passing unit tests as a substitute for app-level review. Do not leave verification media in the user’s library.
