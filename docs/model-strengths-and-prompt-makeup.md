# Tara local models: strengths, weaknesses, and prompt makeup

Tara generates video with the same local models on the user's Mac
(24 GB unified memory reference machine). Quality therefore comes from
using each model for what it is good at and compensating for its known
weaknesses with generic prompt design, configuration, sequencing and
deterministic post-processing — never with story-, character- or
rhyme-specific instructions. Generation is driven only by the user
brief, selected character data and screen-control settings.

## Model inventory (as implemented in this repo)

| Area | Model / runtime | Role |
| --- | --- | --- |
| Video | LTX-2.5 MLX int8, distilled by default (`--distilled --low-ram`) | Scene animation, single-clip, a2v lip-sync |
| Video | LTX-2.3 MLX Q4 + Gemma 3 | LipDub IC-LoRA host pack; silent single-clip |
| Video | LipDub IC-LoRA (Dub-It) | Lip re-sync finishing pass over a reference clip |
| Text encoder | Gemma 4 (bundled with LTX-2.5), Gemma 3 12B 4-bit | Prompt encoding for LTX |
| Planner/chat | Ollama `qwen3.5:9b` default; llama.cpp GGUF optional | Compact story-plan JSON, chat |
| Image | FLUX.2 Klein 4B 8-bit (mflux, 4 steps, ≤4 references) | Scene keyframes, design sheets |
| Voice | Qwen3-TTS 0.6B reference clone; macOS `say` voices | Character/scene speech |
| Singing | ACE-Step 1.5 turbo | Sung lines, Whisper-verified, assembled per line |
| Verification | faster-whisper `small.en`; Apple Vision text/face detectors; local vision model review | Speech, visible-text, identity/mouth checks |
| Sound | Stable Audio 3 Small SFX; procedural soundscape | Ambience beds, ducked under voice |
| Deterministic | FFmpeg assembly, crop camera move, exposure finish, mixing | Camera/exposure/loudness guarantees |

Wan 2.1 is a catalogue placeholder only (no renderer). There is no
embedding model; memory recall is FTS5/token overlap. Speaker ID needs
a user-supplied ONNX model.

## Strengths to exploit

- **FLUX keyframe first.** A reference-conditioned still gives far
  stronger composition, identity and environment control than text-only
  video. Tara animates an approved keyframe instead of asking LTX to
  invent the scene and the motion at once.
- **LTX distilled speed + a2v.** Distilled a2v is the measured-best
  lip-sync configuration on memory-limited hosts (better offset and
  correlation than dev CFG in Tara's own tests, at a fraction of the
  time). Keep distilled as default; dev stays behind a flag.
- **Audio-guided mouth.** Spoken words reach LTX through the audio
  guide; the visual prompt carries only speaker + timing. This both
  improves sync and stops the encoder drawing the words as captions.
- **ACE-Step per-line assembly.** A full-song model cannot guarantee
  line timing; Tara verifies with Whisper, repairs only failed lines,
  and schedules accepted lines with a minimum gap on a beat grid.
  No-overlap is constructed in assembly, not hoped for in generation.
- **Deterministic post.** Camera crop movement, exposure correction,
  loudness ducking and hard trims are executed in FFmpeg, so they do
  not depend on the model obeying prose.
- **Apple Vision gates.** Pixel text detection and face/mouth
  landmarks are cheap, local and deterministic — they gate where a
  small vision LLM can only advise.

## Weaknesses and the generic makeup for each

### LTX distilled runs at effectively CFG 1; negative prompt is weak
Long forbidden-word lists prime the Gemma encoder to draw exactly
those things (subtitles, signs, lettering). Makeup: state the clean
frame positively and once; keep spoken/lyric text, headings and policy
blocks out of the visual prompt; plain unmarked surfaces; send the
clean-frame negative prompt on every LTX command as weak complement,
never as the main mechanism; verify pixels per scene/segment early
and retry only the flagged unit with a new seed.

### The encoder is literal
"Rainy room" puts water inside; "fixed in every shot" freezes the
camera. Makeup: never copy brief sentences into the environment.
Infer a standard designed place (`tara/scene_design.py`): layout
anchors, standard objects, lighting, weather boundary, camera
staging. Layout stability is stated as *set* stability while the
camera explicitly moves through the space.

### Object count, physics, weather, doors
LTX duplicates props, floats/sticks them, splashes weather indoors and
swings doors by itself. Makeup per shot (shot contract): exactly one
of each named prop, held-or-resting state with visible pickup/release
and hand state; gravity/contact/support/contact-shadow; openables
start in a stated state, change once in one direction by a visible
hand on the handle, then stay; weather stays outside glass/walls,
interior dry, clearing stops precipitation with no new water in the
sunny part; liquid transfer shows source, stream path, contact and
settle. The same contract is injected on every render path.

### Camera movement
Framing labels are not movement. Makeup: every shot gets one smooth
motivated move (push-in/pull-back/pan/track) with start and end
framing, unless the brief/settings explicitly request a static
camera; speaking/singing faces stay large enough to read; the
deterministic crop move in post guarantees visible movement even if
the model under-delivers.

### Continuity
Identity, clothing, layout, colours and light direction are locked
once and reused; previous-shot ending state is carried forward; a
held prop stays held until a visible release. Reference images are
character design sheets only — location/prop sheets and previous
scene images as generation references caused duplicates.

### Lighting and face clarity
Small models render murky rooms and unreadable faces. Makeup:
bright, even, readable exposure by default with a stated key-light
direction and practicals (window/lamp/doorway); night scenes keep
faces readable without crushed blacks; mean-luma exposure finish in
post; subject occupies a stated fraction of frame height.

### Singing / rhyme delivery
Makeup: one shot per sung line, ≥3.25 s per line plus intro/outro,
musical phrase direction (rhythm, melody, breath pause, expression
following the music), lines never overlap — enforced by interval
validation on every accepted take, including full takes, and by
per-line scheduling with a minimum gap.

### Planner JSON reliability (small local LLM)
Makeup: the model writes only compact JSON; timing, staging, camera,
lighting, environment and sound are derived deterministically;
validation + quality gate + one correction retry; failure fails
directly with model guidance — never a degraded fallback prompt.
Cast is closed: selected characters or brief-named subjects only;
the narrator is never visible; animals never get hands.

### Memory on 24 GB
LTX-2.5, FLUX, ACE-Step, Qwen3-TTS and a resident 9B planner cannot
coexist. Makeup: strict sequencing and unloading (planner/vision
released before rendering, ACE worker terminated before video), one
concurrent generator, `--low-ram`, resolution ladders that shrink on
GPU-memory errors and upscale back (a2v 448×768→384×640→320×576;
LipDub 320×576→256×448; scene production likewise), unknown memory
treated as ≤24 GB (fail safe), LipDub per segment rather than over a
whole assembled clip where possible.

### Lip-sync limits
a2v sync is syllable-level, not phoneme-perfect. LipDub is the
purpose-built re-sync pass but has not completed on the 24 GB
reference machine (Metal OOM at larger sizes). Makeup: measured-best
a2v configuration, pause-snapped segments, lead-in/tail with mouth
closed in silence, hard trim at speech end; LipDub attempted at
memory-safe sizes, retrying smaller only for GPU-memory errors; if
LipDub is absent or fails, that degradation is recorded on the
generation/export record and shown to the user — never presented as
a completed refinement.

### Voice limits
Qwen3-TTS cloning is close, not identical, and hostage to reference
quality; macOS `say` is intelligible but not expressive, and has no
Hindi child voice (adult base + bounded pitch is the interim).
Makeup: deterministic voice decision by age/gender/language with
bounded pitch/rate, Premium voices preferred, clone verified by ASR
before use, failure surfaced instead of silently substituted.

## Fallback policy

Quality-preserving retries are fine (serial instead of parallel
render, smaller resolution + upscale, resident worker → CLI).
Quality-changing substitutions (LipDub→a2v, clone→system voice,
FLUX→LTX keyframe, Stable Audio→procedural, review unavailable)
must either fail directly with a clear reason or require an explicit
user choice that is recorded on the export with the degraded parts
named. A review that could not run is "manual review needed", never
a pass. The pixel visible-text gate cannot be bypassed by Fast mode
or user override.

## What still needs the user's Mac to verify

Live LTX/LipDub rendering and Metal memory behaviour, Ollama planner
latency/quality, ACE-Step/Whisper take quality, Swift Vision detector
thresholds on real frames, and Tauri/WebKit visual parity. Cloud
verification covers prompt construction, orchestration, fallback
policy, frontend typecheck/lint/tests/build and unit/integration
tests with fakes.
