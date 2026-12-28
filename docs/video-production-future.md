# Future video production work

_Documentation refreshed 2026-12-26 from the modules present in the repository
and the open checks in [VIDEO_WORKFLOW_PROGRESS.md](../VIDEO_WORKFLOW_PROGRESS.md).
"Exists" below means code is present; it does not mean the flow was re-run and
verified in a packaged build on that date. Do not add a feature to the
"exists" list without a module path as evidence._

## What exists today (evidence)

- **Story planning and storyboard production** — structured story plans,
  storyboard/scene production, character sheets/references and world anchors
  (`tara/storyboard.py`, `tara/video_production.py`, `tara/story_planner.py`,
  `tara/character_references.py`, `tara/world_visuals.py`,
  `tara/scene_world.py`). Two overlapping production systems exist; merging
  them is consolidation work, not a new feature.
- **Local rendering** — LTX MLX rendering with segmented/parallel/resident
  paths (`tara/parallel_video.py`, `tara/video_segments.py`,
  `tara/ltx_session.py`, `tara/ltx_parallel.py`, `tara/pipeline_scheduler.py`).
  Model/runtime readiness depends on what is installed on the Mac.
- **Review and retakes** — vision-model frame-pair review, speech review,
  burned-in text detection, object continuity, and bounded retakes
  (`tara/video_review.py`, `tara/video_key_review.py`,
  `tara/video_speech_review.py`, `tara/video_text_check.py`,
  `tara/object_continuity.py`, `tara/production_review.py`). Scores are model
  estimates, not calibrated guarantees.
- **Audio** — scene speech, character voice, soundscape/ambience, and
  song/vocal performance (`tara/scene_speech.py`, `tara/character_voice.py`,
  `tara/soundscape.py`, `tara/scene_audio.py`, `tara/stable_audio.py`,
  `tara/song_performance.py`, `tara/vocal_performance.py`), subject to the
  optional local audio runtimes being installed.
- **Character video and lip-sync code** — walking/dialogue character video and
  lip-sync modules exist (`tara/character_video.py`, `tara/lip_sync.py`);
  quality is not established by their presence (see item 7).
- **Export shape** — one MP4 with selectable video, audio, and subtitle tracks
  (`tara/video_tracks.py`, `tara/subtitles.py`), plus versions, section
  updates, and the media library/Bin (`tara/video_versions.py`,
  `tara/media_library.py`).
- **Rule authoring** — editable rules in `rule_authoring/` compile to bundled
  `.tvr` resources consumed via `tara/video_rules.py`. Re-run
  `rule_authoring/compile_rules.py` after editing rule JSON.

## What's next, in order

### 1. Verify the export gate (top priority)

Prove end to end, in the packaged app with disposable projects, that export is
blocked when (a) required frame review is unavailable/missing, (b) a transition
is unchecked or a hard anomaly remains, and (c) burned-in subtitles remain.
A past post-mortem showed export succeeding with the reviewer down and garbled
captions, so the documented claim is unproven until this is re-verified.
Record the date, build, project, reviewer model, and result in
[VIDEO_WORKFLOW_PROGRESS.md](../VIDEO_WORKFLOW_PROGRESS.md). No new video modes
should jump ahead of this gate.

### 2. Narration and ambience controls

Dedicated user controls for narration and ambience (level, enable/disable,
per-section choice) remain future work. Soundscape/song generation exists
(see above); the missing piece is predictable user control and mixing
behaviour, verified on real exports — not another generation path.

### 3. Editable, resumable timelines; general editing/joining

Plan editable/resumable timelines and general video editing/joining as a
separate roadmap item after the export gate passes. Define what state is
persisted per section, how a resumed edit invalidates prior review, and how
joined material re-enters review/export blocking.

### 4. Reference conditioning and targeted repairs

Evaluate stronger reference conditioning and localized image or video repairs to
avoid regenerating entire scenes. Preserve approved material outside the repair
region and retain user review before accepting changes.

### 5. Score calibration against labelled defects

Calibrate review scores against labelled examples before trusting thresholds
for automatic retake/block decisions. Follow
[OBJECT_REVIEW_CALIBRATION.md](OBJECT_REVIEW_CALIBRATION.md): independent human
labels, disagreement recorded separately, held-out labels before changing
production thresholds, and private clips/label files kept outside the
repository. Extend the same discipline from object review to frame-pair,
speech, and burned-in-text scores.

### 6. Reproducible generation

Record model versions, runtime versions, seeds and generation parameters for
each asset and export. Define how to replay a generation when the original
model or runtime is no longer installed. Start with recording (cheap, no
behaviour change); replay semantics come after the record format is stable.

### 7. Lip-sync verification

Verify lip-sync quality on real character/dialogue exports before describing
it as a supported capability. `tara/lip_sync.py` and
`tara/character_video.py` existing is not evidence of acceptable sync.
Define pass/fail examples (close-up dialogue, head movement, Hindi and
English speech) and keep failures as known limits until they pass.

### 8. Parallel-scene qualification across hardware

Qualify parallel/segmented rendering (`tara/parallel_video.py`,
`tara/pipeline_scheduler.py`) across the hardware/memory configurations Tara
is expected to run on, including failure and cancellation behaviour. See
[PARALLEL_VIDEO_GENERATION_STRATEGY.md](../PARALLEL_VIDEO_GENERATION_STRATEGY.md).

## Non-goals for now

- New generation modes before items 1 and 5 pass.
- Treating model review scores as calibrated guarantees.
- Claiming Windows video support; Windows is deferred pending Raj's decision
  (see [README](../README.md#decisions-needed-raj)).
