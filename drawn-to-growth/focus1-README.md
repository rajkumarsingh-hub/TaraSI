# Drawn to Growth — Focus Video 1: "Why Did Looking Sideways Slow Him?"

One video, maximum quality (Raj's scope change, 31 Dec 2026): instead of five v2
videos, all effort went into the single strongest story, iterated render → frames →
side-by-side vs the 26 reference Shorts → fix → re-render. Nothing uploaded or
scheduled. Proposed slot: **1 Jan 2027, 10:30 AM IST**, publish only with Raj's approval.

## Why this story
Assessed #1 Nobody Clapped (day counter), #2 Looking Sideways (race counter),
#5 Roots (day counter). #2 wins: purest reference-format match — A-vs-B race already
in motion in frame 1, distance counters diverging on screen (the retention engine of
refs #1/#6/#8), wordless captions+music (22/26 refs use no speech), a stumble/copy/
knee/cone beat every ~3s, and an emotional reversal (winner turns back, offers a hand).
#1 needs many sets + narration; #5's figures are mostly static. Format: captions +
music, no narration (narration would only duplicate the burned-in captions; a voice
mix can be added later if Raj wants it).

## Deliverables
- `02-looking-sideways_master.mp4` — 1080×1920, 30fps, 34.0s, H.264 + AAC, −14.6 LUFS
- `02-looking-sideways_review540.mp4` — 540×960 review copy, faststart
- `02-looking-sideways_poster.png` — "EYES ON YOUR LANE" poster (hook frame)
- `02-looking-sideways_script.txt` — storyboard, exact captions, audio design
- `02-looking-sideways_metadata.txt/.json` — title/description/hashtags/playlist
  (Motivation Unlocked)/AI disclosure Yes/English/not made for kids/slot
- `work/` — new engine (`engine.py`), scene (`scene.py`), procedural music+SFX
  (`audio.py`), renderer (`render.py`), preview contact sheets (`work/preview/`)
- Other stories kept ready: `../first5-v2-stories.md`, `../next5-scripts.md`
  (#1/#3/#4/#5 + #6 focus-vs-distraction "He Scrolled. Who Built?")

## What changed vs v1
v1 was bright hills, thin stick figures, narration-led. This is the reference style:
near-black stadium stage, glowing white hero vs grey rival (one token each: teal/red
cap — brim direction IS the story), floor reflections + contact shadows, floodlight
cones, crowd/skyline depth layers, huge distance counters + gap pill, headline
captions with gold accent word, one accent colour (gold: forward counter, ribbon,
moral keyword), sky warms night→sunrise at payoff, held moral tableau with tagline.

## Iteration log
- Pass 1: vignette mask inverted (near-black frames) — fixed; glow compositing
  cropped to figure bbox (1.25s→0.42s/frame).
- Pass 2 (vs ref sheets #1/#6/#8): figures too spindly, 31° lean (falling), arms
  vanished into torso, caption collided with head labels, crowd read as foam,
  floodlight cones hard-edged, tableau cramped at frame bottom, ribbon moment
  exited frame. Fixed: proportions (shorter torso, thicker tapered limbs, bigger
  head), lean ≤~10°, arm pump separated, head labels removed (counter block is the
  label system, like ref #1), crowd/skyline dimmed, cones softened, tableau push-in,
  camera biased toward leader at finish.
- Pass 3: full render; verified master contact sheet + gait strip (8 frames,
  0.09s apart — clean cycle, no pops), loudness, freeze/black scan.
- Pass 4: crouch hands didn't reach track (IK target beyond arm length) → true
  sprint-start pose (low shoulders, fingertips down); ribbon camera push cropped
  counter labels → gentler push; poster text overlapped counters → opaque band;
  camera eases back after ribbon so Watcher re-enters before tableau cut. Re-rendered.

## Honest side-by-side vs references
Matches: frame-1 hook (contest + labels + counters, no intro), dark stage, glowing
white hero ~22% of frame height, grey rival + one token, contact shadow/reflection
every frame, counters ticking continuously and colour-matched, headline captions
2–5 words on beat changes, moral ≤7 words upper-third held ≥2s, new visual state
every 2–4s, split-lane A-vs-B readable in any frame, music duck before payoff +
swell at reversal, sparse functional SFX.
Still below the best refs: (1) gait is a clean 2-bone IK cycle but less fluid than
ref #6's hand-tuned run (arms occasionally read as a boxing guard); (2) set dressing
is lighter — refs #6/#11 have richer textured environments, ours is deliberately
minimal stadium; (3) crowd is silhouette dots, not individual figures; (4) no
close-up shot (refs use one at emotional peaks) — tableau push-in substitutes.
None of these block approval; (1) and (4) are the next quality levers for video 2.

## Verification evidence
- ffprobe: master 1080×1920, 30fps, 34.000s, H.264+AAC; review 540×960.
- Loudness: −14.64 LUFS integrated, true peak −1.05 dB (target −14/−1).
- blackdetect + freezedetect scan: no black or frozen stretches.
- Frames viewed from the actual master: opening, every beat, stumble, knee, cone,
  ribbon, tableau, moral; captions legible full-res, no overlaps after pass 4.
- No narration to transcribe (wordless by design); music/SFX are original procedural
  synthesis, no samples, no reference audio/frames copied.
- Not checked: how it sounds on Raj's phone speaker / looks in the YouTube app —
  review540 is the approval copy for that.

## GitHub
Intended repo `rajkumarsingh-hub/drawn-to-growth-pipeline` (private). Creation via
the Muse GitHub connector failed: `POST /user/repos: 403 Resource not accessible by
integration` — the GitHub App installation cannot create repositories. All push files
(pipeline, study, stories, scripts, metadata, README; text only — poster/master are
binary and excluded) are staged in `../github-push/`. Once Raj creates the repo and
adds it to the Muse GitHub App repository selection, the snapshot push is one step.
