> Historical design and checkpoint log. Some early checkpoints and proposed gates were superseded by later implementation. See [current strategy](../../PARALLEL_VIDEO_GENERATION_STRATEGY.md).

# Tara Parallel Video Generation Strategy

**Status:** Category Videos offers Current flow and Parallel generation. Qualified projects with a shared image can render scenes concurrently, including supported continuous narration or ambience. Lip sync uses the full-clip renderer.
**Purpose:** Keep Tara’s current generation flow available and add an optional, coordinator-managed parallel flow that uses resources efficiently while preserving video quality and continuity.

## Product behavior

The Category Videos page should offer two explicit modes:

- **Current flow** — runs the existing logic unchanged.
- **Parallel generation** — runs the adaptive, coordinator-managed workflow described here.

The existing flow remains available for comparison. Save the selected mode, configuration, and project snapshot with each run. If the same project is run through both modes, keep the runs and outputs separately identifiable; neither run should overwrite the other.

## Implementation checkpoints

1. **Observability foundation — implemented:** structured per-run operation logs, stage timings, live pipeline state, progress lights/connectors, and a visible operation log. Logs exclude prompt/media contents and raw request bodies.
2. **Resource baseline — implemented:** tag runs with `execution_mode: current`; sample worker/renderer RSS, interval CPU use, CPU count, and approximate available system memory every 15 seconds; persist the latest sample with job state and display it in the Video pipeline. GPU memory is reported as unavailable when the active runtime does not expose a reliable value.
3. **Versioned shared-plan boundary — implemented:** Rust validates and persists immutable plan version 1 in Tara’s protected video-project database, including shared asset refs, continuous in-range scene coverage, and acyclic scene dependencies; retrieval rechecks the plan hash and verifies every referenced asset still exists and matches its hash. Shared JSON/text components are content-addressed, deduplicated, capped at 2 MiB each, and hash-verified on read and before a plan can reference them. Existing media-library items can be referenced by stable media ID plus SHA-256 without copying their binary data; the reference check validates the protected metadata, and the media fetch boundary re-hashes the file.
4. **Run/task/event persistence — implemented as a disabled scaffold:** Rust can create a prepared run pinned to a stored plan, persist one planned task per scene, read task snapshots and ordered events after a sequence number, and cancel a prepared run transactionally. Cancellation only covers undispatched planned tasks; active-worker cancellation and restart recovery remain unimplemented. There is no UI entry point or worker dispatch.
5. **Task result acceptance — implemented but dormant:** Rust validates result identity, plan/idempotency scope, timestamps, frame coverage, output asset hashes, and structured errors; it stores only an allowlisted result projection and appends a task terminal event. Identical retries of an already accepted terminal result are acknowledged idempotently; a conflicting retry is rejected. A failed task atomically fails its run, cancels undispatched planned tasks, and records terminal events. A successful final export marks the run complete only after all dependencies succeeded and the reviewer explicitly approved. First-time results require the run and task to be `running`; no current code can dispatch or transition a parallel task to that state.
6. **Backend capability gate — implemented for current LTX adapters:** model metadata now declares independent-scene support, temporal-retake support, audio scope, safe generator count, and cross-process model sharing. Current LTX adapters conservatively allow one generator and do not claim independent scene rendering.
7. **LTX-2.5 coordinator task map — implemented as a disabled scaffold:** a prepared run now plans one full-clip render, one full-clip review, and one export task in dependency order. Each task envelope carries only the deduplicated shared asset references it needs; asset content remains stored once. It records the model-specific policy: one renderer, no independent scene generation, and no render/review overlap. This matches the current MLX adapter and does not dispatch work.
8. **Live resource evaluation — implemented as a disabled scaffold:** a Rust command samples total/approximate available Mac memory and Tara worker RSS/CPU, records the snapshot and an admission recommendation in the protected run event log, and reports GPU telemetry as unavailable. The provisional pressure bands are diagnostic; execution remains disabled. Sampling is currently on explicit evaluation, not yet coupled to a worker task claim.
9. **Worker claim boundary — implemented as a hard-disabled scaffold:** a Rust claim-attempt command samples resources immediately before the transaction, checks run/task state, dependency completion, explicit reviewer approval, and the LTX-2.5 single-task limit, then atomically records the sample and admission decision. An unapproved review cannot unlock export. Dispatch is compile-time disabled until a coordinator owns the executor lifecycle.
10. **Read-only asset handoff — implemented as a disabled scaffold:** a worker broker request names a run, task, lease, and asset ref. Rust checks the active lease token and declared input scope, then appends a `task_asset_accessed` event. JSON assets are returned as content; media is opened read-only and hash-verified without copying bytes. No task can currently reach this handoff because dispatch remains disabled.
11. **Durable lease lifecycle — implemented behind the dispatch gate:** leases store ownership, expiry, heartbeat and a token hash. Results and asset access require the active token. Cancellation requests a worker stop; acknowledgement completes cancellation. Startup or expiry reconciliation quarantines the lease and marks the run `recovery_required`, cancelling undispatched tasks. It never automatically retries possibly orphaned work. A stopped worker can acknowledge cleanup; unresolved orphans require recovery before new leases can issue.
12. **LTX-2.5 render adapter — implemented, dispatch disabled:** the Rust render dispatcher can send a leased task to the Python worker. The worker resolves the frozen project snapshot and scoped image references, forces LTX-2.5, heartbeats while rendering, stops the process group on cancellation or lease loss, and submits a result. Rust stores a hashed candidate in the private run directory. The adapter does not publish the candidate.
13. **Full-clip review adapter — implemented, dispatch disabled:** Rust resolves the exact hashed candidate from the review task's completed render dependency. The worker uses the frozen review policy and existing adjacent-frame reviewer, checks full frame coverage, and submits the score and approval. Rust checks the frozen threshold and pair count; a rejected review fails the run and cancels downstream tasks. Cancellation is checked between review batches; an in-flight model request or frame extraction may finish before acknowledgement.
14. **Export and private coordinator — implemented, dispatch disabled:** the export worker copies only an approved candidate, adds requested selectable subtitles, verifies tracks and requested audio, and commits a hashed export. Rust registers the export in the project in the transaction that completes the run. The worker then indexes the approved file in the media library using streaming copies. A private Rust coordinator schedules the render, review and export in order, resamples memory before admission, and prevents duplicate coordinators for a run. Media indexing failure is logged; the project export remains registered.
15. **Project plan builder and mode selector — implemented:** Category Videos can select either flow. Rust freezes the saved project, scoped reference images, timeline and review/output policies, then starts the coordinator. Job polling exposes stage progress, resource samples and operation events; cancellation requests lease cleanup. Approved exports are copied to the configured Videos directory and registered with the project and media library. LTX-2.5 remains limited to one full-clip renderer followed by review and export.
16. **Scene plan and targeted repair — implemented:** the frozen plan records scene frame ranges and sequential continuity dependencies. LTX still renders the full clip. The review task retakes flagged temporal windows up to the frozen attempt limit, retains improved windows, and rechecks changed ranges and their joins. Unchanged adjacent-pair scores are reused. The best assembled candidate is retained privately; export requires every pair to pass. Review results show retake rounds and unresolved time ranges. Generation and review lights distinguish retakes from rechecks.
17. **Live resource observations — implemented:** while a task runs, sample system memory and worker process usage every 15 seconds. Persist samples and per-run minimum available memory and peak worker RSS; show the current scheduling limits and memory condition in the Video section. Sampling stops when the task ends. These observations do not measure GPU allocation or establish independent scene quality.
18. **Adaptive review requests — implemented:** in Parallel generation, review batches start serially. After warmup, two timed serial batches establish a baseline. With sufficient live system memory and enough work remaining, Tara tries two requests together. It keeps two only if the pair takes at least 10% less than the estimated serial time; two slow pairs or a request failure return it to serial. Failed requests are retried serially, and successful results are retained. Resource pressure returns review to serial, with headroom reconsidered later. The Video log records qualification timings and mode changes. This is an in-run throughput estimate, not a controlled benchmark. Current flow and repair rechecks remain serial.
19. **Retake and review overlap — implemented:** after a successful serial retake and review establish a timing and memory baseline, Tara can review one completed repair while rendering the next against the same source. Admission requires live memory headroom above the observed render memory change plus a safety margin. Critical memory pressure stops the overlapping render and retries it serially. A slower overlap returns the round to serial. The Video lights and log show overlap and timing decisions. Final assembly and join review remain mandatory. Timing and available memory are estimates, and overlap requires at least three repair windows.
20. **Independent scene visual probe — implemented:** Prompt review offers a cancellable qualification action for a saved project in Parallel generation. It renders two short scenes serially and, if measured headroom permits, concurrently using the same cast, first reference image and per-scene seeds. It joins and reviews both versions, records timings and scores in the protected project database, then removes temporary files. Reports are invalidated when project content changes. The probe uses video only; its result does not enable independent production rendering or qualify audio.
21. **Scene assembly and audio checks — implemented:** the qualification probe now uses the reusable scene assembler to verify ordered frame coverage, dimensions and frame rate. It discards scene audio and, when requested, uses one continuous LTX audio reference for both joins. Audio presence, level, clipping and duration must score at least 95. Parallel export also rejects requested audio below this threshold. The probe cannot verify speech meaning or lip sync; independent production rendering remains disabled.
22. **Reusable machine profiles — implemented:** check hardware identity before qualification and parallel runs, and offer **Settings → Overview → Hardware → Detect hardware changes** for an explicit refresh. Startup does not run the scene hardware profile. Hardware changes invalidate saved scene benchmarks. Model files, runtime, OS, resolution, aspect ratio, frame rate and audio mode identify compatible benchmarks. Subsequent qualifications reuse serial timing and memory estimates, while rendering and reviewing the current video’s parallel join and checking requested audio again. Live memory still gates concurrency. Rebenchmark machine explicitly to refresh measurements. The cache stores performance evidence, never another video’s quality approval.
23. **Guarded production scene orchestration — implemented:** a current project probe must pass continuity and speed checks with a shared image, matching machine, reviewer and threshold. Tara renders scene instructions against that shared image, admitting up to two processes as live memory permits. Memory pressure stops the second process and retries it serially; failed overlapping renders get one serial retry. The assembler trims exact frame ranges and the existing full-clip review and export gates remain mandatory. The Video pipeline shows serial, parallel and assembly activity. The short probe does not prove every scene will be consistent; review remains required.
24. **Continuous audio and lip sync diagnostics — implemented with limits:** new storyboards can carry timed off-screen narration cues. A narration probe compares a short sample with an on-device speech transcript; production generates one continuous LTX audio source and checks its technical metrics and exact transcript before joining. Ambience uses a continuous source and technical checks. Audio generation still requires a full-length LTX render, so total time may increase. Lip sync probes measure single-face mouth aperture against audio energy at several offsets using macOS Vision. This diagnostic cannot establish phoneme alignment and never enables independent lip sync scenes. Missing scripts, unavailable speech recognition, multiple narration languages, dialogue and failed checks keep the full-clip path. **Next:** establish a validated audiovisual lip sync evaluator and measure end-to-end continuity and timing on real projects.
25. **Production continuity and timing — implemented:** after normal review and retakes, each planned scene join is checked using frames on both sides and the shared reference. Identity, wardrobe, environment and props must pass the configured threshold with confident evidence. Missing or failed checks prevent export; join times and scores appear in Video. This check currently flags failed joins without automatically retaking them. Retake assembly preserves the original continuous audio track. Parallel run timing is derived from persisted events, from generation preparation through project registration, with phase and operation breakdowns. Media indexing may finish afterward. These are observed timings, not a controlled comparison with Current flow. **Next:** add targeted seam repair and compare both flows on equivalent real projects; validate lip sync separately.

26. **Best available export — implemented:** quality rejection and unavailable review no longer block a playable export. The exported version retains the finalized prompt and settings, adjusted and unapproved timestamps, and review status. The Video section supports timestamp updates and reviewing a saved version. Earlier checkpoints describing a blocking approval gate are historical.
27. **Targeted scene join repair — implemented:** confidently scored failing joins receive bounded LTX retakes using the shared cast and prompt. Tara rechecks the changed frames and neighboring joins, retains improvements without degrading the checked visual range or adjacent joins, and records attempts and scores. Unverified joins remain flagged. The Video section displays join repair history; unresolved joins remain exportable.
28. **Flow comparison — implemented:** Video offers repeat runs of a saved sample up to six seconds, with separate exports in the same conversation. Longer projects offer a five second Category Videos brief. A fingerprint covers the prompt, story, cast, references, format, sound settings and model ID. Matching runs show wall time, phase times, sampled memory, quality scores and unapproved ranges. Parallel flow reports whether it actually used scene scheduling. LTX-2.5 is required for a comparison rerun of Current flow. Older exports without fingerprints cannot be paired reliably.

29. **Guided paired comparison — implemented:** On a completed sample of at most six seconds, **Run both flows** starts Current and Parallel sequentially, saves each version, and displays matching results. Cancellation stops the active job and prevents the next run. Leaving the page stops the sequence after the active job; it does not cancel that job. Scene scheduling still requires prior successful qualification. A failed job stops the sequence.

30. **Explicit run recovery — implemented:** interrupted runs can resume from verified completed render or review artifacts. The user must confirm that the previous worker and its render processes have stopped; Tara also rejects recovery while the recorded worker PID is alive. Unfinished tasks get new IDs and attempts. The frozen plan and asset hashes are checked again. An export that already started requires separate reconciliation and is never replayed automatically.

31. **Performance profile — implemented:** Video shows queue wait and, when the LTX runtime emits phase markers, model loading and prompt encoding time. Asset handoff measures broker access and verification together. Scene times may overlap, so their sum can exceed wall time. Missing runtime markers remain unavailable.

32. **GPU memory telemetry — implemented:** LTX renderer processes sample MLX active, cached and peak memory against the device's recommended working set. Video displays the latest Tara renderer allocation and the recommended limit. Scene qualification records a serial GPU baseline; parallel scenes require that baseline and live headroom, with a return to serial rendering under pressure or when telemetry disappears. Older qualifications without a GPU baseline must be repeated. These counters cover Tara's MLX renderer processes only; they do not measure systemwide GPU use or the reviewer. The system memory guard remains active.

**Next:** retry scene qualification when scheduled, then compare qualified scene scheduling on matched projects. Validate lip sync separately. A single sample is not a general performance benchmark. Model residency and two-pointer scheduling remain future work.

Resource estimates are diagnostic signals, not a complete hardware capability test. The macOS available-memory figure is approximate; renderer process measurements do not reveal GPU allocation or a separately hosted reviewer’s full resource use.

## Versioned execution contracts

These are the proposed boundaries for the optional flow. They are deliberately separate from the current generation path. The initial implementation should validate and persist these envelopes in Rust before any worker can receive a scene task.

### Video Plan reference

The plan is an immutable, content-addressed manifest stored once per run. Persist large assets separately and refer to them by asset ID and hash; do not embed image/audio bytes or duplicate the full prompt in every task. The first Rust implementation persists and reads version 1 only; plan update/version creation and run association will be implemented with the coordinator.

```json
{
  "schema_version": 1,
  "plan_id": "opaque-id",
  "plan_version": 1,
  "content_hash": "sha256:…",
  "project_id": "opaque-id",
  "created_at_unix_seconds": 0,
  "timeline": {"duration_ms": 0, "frame_rate": 0, "width": 0, "height": 0, "frame_count": 0},
  "shared_components": {
    "brief_ref": {"asset_id": "…", "content_hash": "sha256:…"},
    "cast_refs": [], "environment_refs": [], "style_refs": [], "audio_refs": []
  },
  "scenes": [{
    "scene_id": "stable-id", "ordinal": 0, "start_frame": 0, "end_frame_exclusive": 1,
    "depends_on": [], "continuity_anchor_refs": [], "instruction_ref": {"asset_id": "…", "content_hash": "sha256:…"}
  }],
  "output_policy_ref": {"asset_id": "…", "content_hash": "sha256:…"},
  "review_policy_ref": {"asset_id": "…", "content_hash": "sha256:…"}
}
```

Validation must reject overlapping or out-of-range scene frame intervals, gaps unless explicitly represented, duplicate scene IDs, missing references, invalid hashes, and dependencies that form a cycle. A worker receives the plan ID/version/hash and scoped refs; it cannot mutate the manifest. An edit creates a new plan version. A running task is never silently rebound to the new version.

### Run and task envelopes

Every execution has a stable `run_id`, an `execution_mode` (`current` or `parallel`), and a frozen plan version. Each task has a stable `task_id`, a task kind, an attempt number, and an idempotency key. Initial task kinds are `generate_scene`, `review_range`, `assemble`, and `verify_export`; this list can grow only through a schema-versioned change.

```json
{
  "schema_version": 1,
  "run_id": "opaque-id",
  "task_id": "opaque-id",
  "idempotency_key": "run/scene/attempt/kind",
  "kind": "generate_scene",
  "plan_ref": {"plan_id": "…", "plan_version": 1, "content_hash": "sha256:…"},
  "target": {"scene_id": "…", "start_frame": 0, "end_frame_exclusive": 1, "attempt": 1},
  "input_refs": [],
  "limits": {"deadline_at": "RFC3339 timestamp", "memory_budget_bytes": null},
  "created_at": "RFC3339 timestamp"
}
```

Workers return a result envelope keyed to the exact task and plan version. It includes terminal status, output asset refs and hashes, covered frame range, measured start/end times, resource usage when available, and structured errors. A reviewer result additionally includes the score, threshold, rubric version, evidence refs, and approval decision. Workers may write only to their assigned output namespace; Rust validates scope, hash, frame coverage, and task identity before accepting a result. Repeated delivery with the same idempotency key must not create duplicate candidates or apply a result twice. The current dormant Rust acceptance path supports generated-scene success/failure envelopes and allowlists persisted fields; reviewer-specific result fields remain for a later schema extension.

### Run events and UI state

Append structured events with monotonically increasing per-run sequence numbers: `run_created`, `plan_frozen`, `tasks_planned`, `resource_sampled`, `task_queued`, `task_started`, `task_progress`, `task_asset_accessed`, `task_succeeded`, `task_failed`, `run_cancel_requested`, `task_cancel_requested`, `task_cancelled`, `candidate_scored`, `candidate_approved`, `candidate_selected`, `assembly_started`, `export_verified`, and `run_terminal`. Each event carries `schema_version`, `run_id`, timestamp, sequence, optional `task_id`/`scene_id`, phase, and safe metadata. Events contain no prompt text, raw request body, secrets, or absolute media paths. The UI derives live status, per-scene indicators, current operation, and overall progress from this event stream plus a persisted snapshot; it must recover its view after reconnect by reading the snapshot and then events after its sequence.

### State, cancellation, and recovery

The coordinator owns a persisted state machine: `queued → preparing → running → assembling → verifying → complete`, with side exits to `cancelling → cancelled` and `failed`. A task can be `queued`, `running`, `succeeded`, `failed`, `cancel_requested`, or `cancelled`. Terminal states are immutable; a retry is a new attempt/task record, not a rewrite of history.

On cancellation, stop dispatch immediately, signal active workers, allow a bounded cleanup window, record each task’s terminal outcome, and retain valid completed candidates as recoverable run data. Do not mark the run cancelled until children have stopped or been recorded as orphaned with a cleanup handle. On app restart, reconcile persisted tasks with worker liveness, mark abandoned leases, and resume only tasks whose inputs and plan hash still match. Idempotency keys and atomic result acceptance prevent duplicate outputs after recovery. Hibernation/checkpointing of model latents is a separate capability and is not assumed by this contract.

### Rust middleware boundary

Rust is the authority for job creation, project snapshotting, plan validation/storage, resource policy, task dispatch, worker scoping, cancellation, result acceptance, recovery, event persistence, and final export registration. Python/model processes receive bounded task envelopes and scoped asset handles; they do not query or mutate the project database, change the plan, choose their own permissions, or register final exports. The UI requests actions and renders accepted events; it is not authoritative for progress or approval. Keep the existing current-flow command and payload compatible while this contract is introduced behind a separate, disabled parallel-mode command.

## Core design: one shared video plan

All workers should use one canonical, versioned **Video Plan** for the job. It contains or references the shared components that define the video:

- Prompt and project brief
- Cast identities and approved cast references
- Clothing, appearance, and other character invariants
- Environment and background references
- Palette, props, lighting, and visual style
- Storyboard and ordered timeline
- Final list of scenes/sequences, their timestamps and frame ranges
- Scene dependencies, transition requirements, and continuity constraints
- Output settings, requested audio/subtitle settings, and review policy

The coordinator creates and validates this plan before dispatching work. Shared components are immutable for the duration of a run. If a user edits a shared component while work is underway, Tara should create a new plan version and either finish/cancel the current run explicitly or restart affected work against the new version. Workers must never silently mix plan versions.

### Sharing data without maintaining duplicate copies

Workers should receive **read-only references or scoped handles** to shared components, plus only the small scene-specific instructions they need. Large images, reference media, prompts, and plan data should not be copied into every worker’s request or separately maintained by each agent.

- Store each shared asset once in Tara-managed storage, with a stable ID and content hash. Reuse the same asset when multiple scenes or workers reference it.
- Give workers opaque, scoped handles and a versioned manifest; do not pass arbitrary filesystem paths or large base64 payloads between workers.
- Keep common metadata in one immutable job manifest. A worker reads the shared manifest and its own scene assignment; it writes only its own result and evidence.
- Use shared-memory, memory-mapped, or runtime-native reference mechanisms where supported. Use copy-on-write for changes rather than editing the canonical plan.
- Avoid loading duplicate model weights in separate processes when the runtime can safely share one resident model. Reuse prompt embeddings or conditioning data only when the model/runtime explicitly supports safe reuse and the inputs match exactly.
- Track the actual memory behavior of frameworks and GPU runtimes. Shared file references do not guarantee shared GPU tensors or model state; Tara must measure this rather than assume zero-copy behavior.

Tara’s architecture contract makes Rust the authority for storage and sensitive effects. The coordinator should therefore be Rust-owned (or implemented behind the approved Rust command boundary). It grants bounded workers scoped access to approved project data. Python/model workers perform only their assigned operation and do not independently read project databases, authorize work, or expand access. UI and workers cannot change the canonical plan or grant themselves new permissions.

## Coordinator and workers

Use a **supervising coordinator with bounded workers**, rather than an unconstrained autonomous agent. The coordinator owns the job state, Video Plan version, timeline, resource limits, task queue, retries, candidate selection, and final assembly. Specialized workers can generate assigned scenes, review outputs, prepare audio/subtitles, or verify/export media. They return outputs, scores, and evidence to the coordinator, which applies explicit project rules.

“Agents” do not need to be separate autonomous models. A worker may be a task in one resident model runtime, a separate process when required, or a deterministic media tool. Parallelism is an execution choice; it should not require duplicating the shared project state.

## Current LTX adapter boundaries

The existing integration in `tara/video.py` and `tara/service.py` currently exposes these capabilities:

- Initial generation builds one `ltx-2-mlx generate` command for the complete clip and runs one subprocess. Tara does not currently expose per-scene render requests with shared conditioning or a validated way to stitch independently generated scenes while preserving visual and audio continuity.
- The retake adapter uses `ltx-2-mlx retake` with a source video and temporal frame window. This is dependent on an existing clip and is a repair operation, not an independent scene-generation interface.
- LTX-2.5 audio is requested as part of the full render. LTX-2.3 generation passes `--no-audio`. The current generation command does not provide independent per-scene audio generation or an audio continuity contract, so splitting an LTX-2.5 render into scene jobs could break narration, dialogue, and ambience continuity.
- `review_video_file` extracts frames, partitions adjacent pairs into overlapping batches of four frames with stride three, then calls the configured local vision endpoint sequentially. Tara currently runs retake, retake review, and assembled-video review in its iteration loop sequentially.
- Final export and review-region stitching have one canonical timeline and output file. Independent candidates cannot be registered as the final export until their frame coverage, joins, tracks, and full assembled clip pass verification.

Therefore the current LTX adapters must declare `independent_scene_generation: false`, `max_concurrent_generators: 1`, and no safe model-weight sharing across separate processes until measured runtime support proves otherwise. The repair-window capability can be exposed separately. Review-batch concurrency is a possible later optimization, but it must be benchmarked against the actual local reviewer server; multiple requests can queue or contend for the same model and memory. The coordinator should reevaluate measured resources continuously, but it must not infer extra capacity from CPU headroom alone when GPU/model residency is unknown.

For Tara's current LTX-2.5 MLX path, the coordinator represents the model call as one full-clip render task, followed by full-clip review and final export. Scene boundaries remain in the shared plan for prompt context, continuity checking, and review evidence; they do not become separate render jobs. Retake tasks are dependent on the source clip and review findings, so they are created only after a failed range is identified. The first adapter-gated implementation can reduce avoidable serial work by building references once, reusing approved pair scores, and retaking only failed ranges. It preserves a single LTX generator unless a future adapter explicitly reports and passes a multi-instance safety/throughput qualification.

The coordinator can choose among sequential generation, parallel independent scenes, two-pointer generation from the opening and ending toward the middle, and queued or overlapping review. It records which strategy it chose and why. Two-pointer generation is an option only when endpoints and dependencies support it; it is not the default.

## Proposed workflow

1. **Prepare the job** — Read the saved project, prompt, cast, settings, output requirements, and timeline. Calculate dimensions, frame rate, duration, and frame count.
2. **Build and freeze the Video Plan** — Create the shared, versioned manifest containing the prompt, cast and visual references, storyboard, final scene list, dependencies, timeline, output settings, and review policy. Validate that every scene has a defined location in the timeline and required context.
3. **Profile resources and select a strategy** — Measure current hardware/runtime capacity and choose a conservative initial concurrency. Select sequential, independent-scene parallel, or two-pointer scheduling based on dependencies and measured suitability.
4. **Dispatch scene work** — Assign each worker a scene/range ID, timestamps, required neighboring context, and read-only references to shared plan components. Workers return candidate media and metadata to Tara-managed job storage; they do not keep separate editable copies of common project data.
5. **Monitor and schedule continuously** — Recheck resource use and task throughput during the run. Start queued work when resources become available, and reduce concurrency or queue tasks when memory pressure, failures, or contention rise.
6. **Review as work completes** — Review completed ranges while other work continues only when measurement shows that overlap helps overall throughput. Use shared references and the same plan version for all reviewers.
7. **Approve or retake selectively** — Approve ranges that meet the configured threshold and remove them from retake work. Retake only failing ranges, keep each candidate and its evidence, and select the highest-scoring candidate if none pass before the attempt limit.
8. **Join and verify** — Assemble chosen ranges in timeline order. Check scene joins, timing, missing/duplicated frames, continuity, and project constraints on the assembled output.
9. **Finalize export** — Add only requested audio and subtitle tracks, verify streams and duration alignment, save the export, and mark completion only after required checks pass.
10. **Report the run** — Show strategy, plan version, resource/concurrency history, worker activity, task durations, review results, retakes, selected candidate per range, and unresolved issues.

## Resource-aware scheduling across hardware tiers

Resource measurement is continuous, not a one-time startup check. Observe available GPU memory, CPU, RAM, model/runtime state, queue length, worker count, task progress, errors, and measured throughput. Reassess after major tasks and at a safe periodic interval. Start queued tasks when capacity becomes available; reduce concurrency when pressure rises. Cancellation, worker loss, and out-of-memory failure must leave the job state recoverable and must not silently repeat a side effect.

Use safe hardware profiles as initial bounds, then adapt from actual measurements:

- **Constrained systems:** one generator at a time; reuse a resident model when possible; queue expensive review if it competes with generation; offer lower resolution, shorter duration, or other explicit quality/time tradeoffs when the requested output does not fit.
- **Moderate systems:** allow generation and review to overlap only when measurements show net progress; keep a single generator unless tested concurrency improves throughput.
- **High-capacity systems:** allow additional workers only within measured runtime and memory limits. Scale up gradually and back off on contention, memory pressure, or declining throughput.

More workers do not inherently mean faster output. Multiple generators may duplicate model weights or compete for one accelerator; reviewers can compete for memory and compute too. Model loading, prompt encoding, data transfer, and GPU execution must be measured independently. Keep shared references in CPU/storage memory where appropriate, and reuse model weights or conditioning only if the runtime supports it safely.

If telemetry is unavailable or unreliable, use conservative limits and report the uncertainty. Low-resource support means reliable operation with bounded throughput and user-visible tradeoffs; it cannot promise identical duration, resolution, or quality on every machine.

## Continuity and quality requirements

Continuity is a first-class constraint, especially when scenes are generated independently:

- Freeze one shared Video Plan version and shared cast/environment references for the run.
- Give each scene worker its assigned context and relevant preceding/following scene anchors.
- Keep a canonical timeline with scene IDs, timestamps, frame ranges, dependencies, and candidate IDs.
- Compare character identity, clothing, colors, background, props, lighting, and motion against shared anchors and neighboring scenes.
- Retake mismatched ranges where possible; retain every candidate, score, and evidence.
- Check assembled joins and the final video before export. A scene passing independently does not guarantee a clean transition.
- Report uncertainty and unresolved mismatches. Automated scores are estimates, not guarantees of visual quality.

Two-pointer generation should be used only when the opening and ending are defined and the middle can be generated consistently from shared references and dependencies. Many video models generate in temporal context; splitting one continuous action into independent jobs can introduce discontinuities. Where continuity is critical, prefer sequential generation within a scene or use overlap/anchor frames between scene jobs if the model supports them.

## Review and candidate selection

Use a staged review policy to spend expensive review effort where it can affect the result:

- Run deterministic technical checks across the full output (duration, dimensions, frame count, decode errors, audio/subtitle tracks, and timing).
- Apply visual checks at scene keyframes and transitions, and use broader frame/pair review where risk, uncertainty, or a failed check justifies it.
- The scoring unit should be an explicitly mapped frame range or scene. Adjacent-frame checks can detect flicker or transition defects but should map their evidence back to the affected range.
- A range meeting the configured approval threshold is accepted and excluded from further retake work.
- Retake and rescore only failing ranges, within the configured attempt limit. Keep the original and all retakes with scores/evidence.
- If no attempt passes, select the highest-scoring candidate and mark it below threshold. Report its timestamps, score, attempts, and candidate identity; never describe it as approved.
- Check joins after assembly. Whether to run a full second visual pass or a seam-only pass should be decided from measured quality and review cost; it must not be assumed that a sparse review catches every defect.

The scoring threshold and review strategy must be calibrated against manually judged examples before being treated as an approval guarantee. A numeric threshold such as 95 is a policy setting, not proof of quality by itself.

## Progress indicators

Show independent status indicators for **Generation** and **Review**, since they may overlap:

- Green means actively running; red means not actively running.
- Always pair the light with a text state such as **Running**, **Queued**, **Idle**, **Paused**, **Completed**, or **Failed**, so red is not ambiguous.
- Show progress such as completed/total scenes or ranges where known. Do not show queued or paused work as active.
- Give assembly/export their own status when those phases run.

## Evaluation and optimization

Record comparable data for each run: total wall time, substep durations, scene generation/review times, frame and scene counts, concurrency over time, resource observations, model load and prompt-encoding time, queue delays, retries, scores/evidence, selected candidates, failures, and export verification.

First establish a single-worker baseline and profile the true bottleneck. Then test one scheduling change at a time (for example batched review, review/generation overlap, or a second generator). Keep the change only if it improves end-to-end time without increasing failures or reducing judged quality. Compare Current flow and Parallel generation on equivalent project snapshots and settings. Do not run both simultaneously on constrained hardware for a fair speed comparison unless contention is the subject of the test.

Prioritize reducing duplicated model loads, redundant data movement, unbatched review calls, and repeated review of already-approved ranges before increasing generator count. The previously observed review time was substantially longer than render time, so review efficiency may offer more benefit than parallel rendering; measure on the target system before deciding.

## Decisions before implementation

- Which generation and review runtimes support safe model reuse, batching, multiple workers, or shared conditioning.
- What data can be shared by immutable reference and what the runtime necessarily copies into process or GPU memory.
- Scene planning and exact mapping from story beats to timestamps/frame ranges.
- Continuity-anchor format and how neighboring scene context is supplied.
- Calibrated threshold, scoring granularity, retry limit, and final assembled review coverage.
- Resource sampling, hard safety limits, hardware profiles, and fallback when telemetry is missing.
- Whether audio generation can safely overlap scene rendering and how timing is preserved after assembly.
- Where the user sees run status, below-threshold scenes, resource history, and comparison results.

## Best available export and later repair

- Quality thresholds guide retakes and flag issues; they do not block publishing a playable video. Keep the highest scoring available version of each reviewed range, including ranges below threshold.
- Save approval status, review availability, adjusted and unapproved timestamps, and the finalized prompt and settings with each exported version. Unreviewed ranges remain marked for attention.
- The Video section offers timestamp based section updates and review of a saved version against its stored prompt and settings. Repairs create a new version and preserve the source.
- Cancellation, missing or corrupt video, and inability to write a valid export remain operational failures. Missing or unverifiable optional tracks are reported with the export.

## Non-goals

This strategy does not replace the current flow, promise a specific speedup, or guarantee perfect continuity. The checkpoints above record which implementation work is complete and which remains planned.
