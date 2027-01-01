# Drawn to Growth port — morning deploy manifest

Status: **local commit only, push pending Raj's approval** (Raj shut the
Mac down on 2027-01-01 ~02:36 IST; cloud-only work, no Mac access).
Base: `origin/main` e1332b1. Pipeline source: branch
`drawn-to-growth-pipeline` 45284b6 (engine/scene/audio_final).

## What landed

- `tara/stick_growth.py` (new): generic Drawn to Growth engine —
  bean-head glow figures (white hero, grey cast, colour token cap/band/
  scarf, gaze eye), sprint gait (stance 0.38 + flight, FK
  cheek-to-pocket arms, elbow 81–109°, shoulder counter-rotation) and
  walk gait (stance 0.62, double support), parallax backdrop by place,
  ground-speed dashes, spotlight/glow/reflection/shadow, camera shot
  list (wide/close-up every ~2.3 s, finish push-in), HUD counters/
  labels/gap pill, caption pill with gold accent word, warm moral
  tableau final scene, 1080×1920 poster/thumbnail, and an
  activeness-matched procedural score (heartbeat → 156 BPM driving →
  falter on energy drop → comeback riser → warm tableau), ducked under
  narration. Everything derives from brief/scene plan + settings; no
  channel story is hardcoded.
- Caption formats: `narration` (deep narrator installed voice default,
  reference clip stays local on the Mac, never bundled),
  `captions_only`, `music_only`. Wordless formats use caption
  reading-time timing, no TTS, silent speech mix replaced by score.
- Wiring: manifest keys `stick_caption_format`, `stick_hud`,
  `stick_music` (video.py creation + planner details, fingerprint),
  `_stick_clips` score mix + poster.png + generation record,
  export text policy treats HUD/captions as intentional, export speech
  review `not_requested` for wordless formats, UI render-mode +
  caption-format + HUD/music controls (English, 9:16 Shorts hint).

## Cloud evidence (no Mac)

- `tests/test_stick_growth.py`: 17 tests (gait elbow/counter-rotation/
  flight/no-skating, energy arc, 156 BPM, shot list, counters, formats,
  frames all formats, poster 1080×1920, score plan/render/mix, text
  policy, deep-narrator default, wordless timing with TTS forbidden).
- Suites: stick_growth + stick_figure + export_gate + narration
  clarity 84 OK; video_pipeline/tracks/subtitles/still_narration 26 OK.
- Frontend: typecheck OK, build OK, still-narration vitest 10 OK
  (full react suite: 1 pre-existing flaky library test failed once,
  unrelated; voice-preset expectation updated to Raj's approved
  deep-narrator default).
- Synthetic render inspected: race frame (HUD 9 M vs 6 M, gap pill,
  caption pill), warm tableau, poster; 360×640 clip + score mux
  verified with ffprobe (video+audio, 2.92 s).
- Perf (cloud, 1.5 CPU): ~0.29 s/frame at 576×1024; score ~0.36 s per
  audio second. Scene render timeout raised 180→300 s for growth.

## Morning Mac deploy steps (after Raj approves push)

1. Approve push of branch `drawn-growth-port` (or cherry-pick to main),
   then on Mac: `git pull` in TaraSI.
2. `./build_tauri_macos.sh`, install to `/Applications/Tara.app`, launch
   (per AGENTS.md). Report any build/deploy failure.
3. Verify deep-narrator reference is imported locally (never bundled):
   narration format needs the installed reference; captions_only /
   music_only need no voice.
4. Smoke: new stick project, render mode "Drawn to Growth glow",
   aspect 9:16, English brief; try captions_only first (no TTS),
   check HUD/poster/score, then narration format; export and confirm
   text/speech gates pass.
5. Known limits: rival can leave frame in hero close-ups (by design,
   wide shots show both); poster saved as `poster.png` in the project
   production root and recorded in state, not yet surfaced as a
   downloadable thumbnail in UI; aspect is user-selected (UI hints
   9:16, not forced).
