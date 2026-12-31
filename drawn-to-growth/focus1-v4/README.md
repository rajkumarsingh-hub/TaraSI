# Focus video v4 — Why Did Looking Sideways Slow Him? (arm/hand pass)

Raj on v3: "Better, but the hand movement can be improved to give it a
proper running feel" 🏃‍♂️🏃‍♀️

## Root cause
v3 placed the hand on a shallow line past the chest. At mid-swing the hand
passed ~0.09h from the shoulder, collapsing the elbow to ~35° — tucked,
chicken-wing arms instead of a runner's drive.

## Changes vs v3 (arms/hands only; legs/camera/HUD/music/story unchanged)
- Arm action rebuilt as forward kinematics driven from the shoulder:
  upper arm swings in the sagittal plane (back-biased, elbows drive back,
  hands never cross the midline), hand travels cheek-to-pocket on an arc.
- Elbow held ~90° through the cycle: ~81° at front extreme (hand at
  chin/cheek height in front of chest), ~95° passing, ~109° at back
  extreme (hand at hip/pocket behind torso). Never straight, never folded.
- Strict opposite arm-leg, phase-locked to the gait cycle: forward hand
  peaks as the opposite foot strikes / opposite knee drives.
- tanh-shaped swing: dwell at extremes, accelerate through mid-swing —
  no robotic linear motion, no jitter, no phase drift.
- Shoulder counter-rotation against the pelvis: forward arm's shoulder
  protracts and dips, other retracts; shoulder bar drawn so the rotation
  reads in side view. Constant near/far depth offset so arms separate
  when passing.
- Amplitude scales with speed: strong drive in fast beats, shorter and
  tighter as the watcher slows; stumble windmill, copying-beat stiff arms
  (arm_amp 0.35) and celebration arms-up retained.
- Hands: relaxed fist (oval aligned with forearm), near hand larger,
  far hand smaller/darker; near arm wider/brighter with a subtle dark
  under-stroke so it separates from the white torso when crossing the body.

## Files
- 02-looking-sideways_master.mp4 (1080x1920, 30fps, 34.0s)
- 02-looking-sideways_review540.mp4 (approval copy)
- 02-looking-sideways_poster.png ("EYES ON YOUR LANE", regenerated —
  poster pose now shows cheek-to-pocket arm drive)
- gait-test.mp4 (4s run-cycle loop, new arm action)
- script/metadata copies (unchanged)
- work/preview4/ verification frames + sheets (gait8 with phase labels,
  master_sheet 12 beats)

## Verification
- 8-phase gait sheet viewed: forward hand at cheek when opposite knee
  drives, back hand at pocket, elbows back in every phase, arms separate
  at passing phases. Numeric check across speeds 0.3-1.12: elbow angle
  81° front / 95° mid / 109° back throughout.
- Master contact sheet (12 beats) + poster viewed full-res: arm drive
  readable in close-ups for both runners, captions legible, tableau clean.
- ffprobe master: 1080x1920, 30fps, 34.000s, h264+aac.
- Loudness -13.86 LUFS, TP -0.59 dB.
- blackdetect/freezedetect: only the intentional hook crouch hold
  (freeze 0.20-1.03s, same as v3) and a 0.13s dark transition at 29.7s;
  no unintended freeze/black stretches.

Honest gaps: still 2.5D layered set (not true 3D), flat shading vs
references' soft 3D shading, crowd silhouettes stylised.
Nothing uploaded/scheduled — Raj approval first.
