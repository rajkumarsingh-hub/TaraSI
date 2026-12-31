# Drawn to Growth v2 — Reference Technique Study (26 Shorts)

Date: 2026-12-31. Technique study only. No stories, scripts, audio, characters or frames from these videos are to be copied into our videos; only generic craft (proportions, pacing, counters, framing, caption placement) is extracted.

## Method & coverage

- All **26/26** IDs obtained. 25 downloaded with audio at ≤640p via yt-dlp (venv at `ref-work/venv/`); #22 `YLCCRYwoXwI` first failed with HTTP 403 on the audio format — its video-only 1080×1920 stream was recovered, so #22 has frames/metadata/captions-visible but **no audio track to analyse** (its burned-in captions show it is dialogue-driven).
- Contact sheets: 9 frames per video, evenly spaced, in `ref-work/sheets/` (listed at the end), plus `00_hooks_t0.3s.jpg` (frame at t=0.3 s for all 26). Every sheet was viewed.
- Metadata (title/duration/views/channel) from yt-dlp info JSON, summarised in `ref-work/metadata-summary.json`. View counts are as fetched 2026-12-31.
- Audio format checked by transcribing every soundtrack (faster-whisper tiny.en, `ref-work/transcripts-tiny.json`) + volume/scene-cut stats (`ref-work/sheets-final.log`). **Result: 22 of 25 audible videos have zero intelligible speech — music/SFX only.** Speech exists only in #2 (dialogue comedy), #19 (narration), #24 (voice gag); #22 is dialogue per its burned captions. No video has an uploaded subtitle track; YouTube auto-captions exist on 16/26 but are mostly spurious on music-only videos.
- Durations: median 40 s, range 13–99 s; excluding the 99 s outlier #22, range 13–61 s and most cluster 35–50 s. Total views across the set ≈ 361M, median ≈ 6.4M. All 30 fps; 25/26 are 9:16, #7 is 4:5 (480×600).

## Per-video brief

Format key: **M** = music/SFX only, no speech · **D** = dialogue · **N** = narration · labels/counters = burned-in text system.

| # | ID / channel | Title (short) | Dur / views | Theme · central prop | Format | Hook in first ~1 s | Structure |
|---|---|---|---|---|---|---|---|
| 1 | WtvBlN9HfLw · STICK TO IT | Too Busy to Get Better? | 14s · 3.2M | Fix-vs-push · cart with square vs round wheels | M, split-screen, distance counters | Both carts already moving, counters at 4M/5M | Split race; one stops, repairs, overtakes hugely; one-line moral at end |
| 2 | vF5sYANW5KM · HEY STICKMAN | The Judge Asked What He Stole… | 14s · 0.69M | Courtroom joke · gavel/bench | D, top captions, live-action meme clip ending | Judge mid-question, caption on screen | 3-beat escalating Q&A gag, punchline, reaction clip |
| 3 | 7Tnw8w0Kjvo · STICK TO IT | He Held It Up For Everyone… | 45s · 4.3M | Loyalty · giant rock slab | M, near-textless (2 labels) | Slab already falling/being held | Sacrifice → abandonment (day→night) → one returns → hug at dawn |
| 4 | jpj3u8o8pv0 · STICK TO IT | Overthinker vs Doer: Same Stone | 25s · 14.3M | Action vs planning · stone block→ball | M, split-screen, DAY counter | Day 1, both panels + labels visible | Parallel time-lapse; prop visibly transforms in one panel only; moral line |
| 5 | mzgyP6oBjAw · Simply Animated | When Discipline Becomes Obsession | 39s · 12.7M | Talent/discipline/obsession · running track + stairs | M, name labels | Race already at full sprint in stadium | Race → solo stair grind → rematch race, order reverses |
| 6 | vS8BYQWDlJM · Simply Animated | Hard Work Beats Money | 37s · 67.2M | Effort vs shortcuts · platformer levels/stairs/wall | M, two stacked lanes, labels | Both lanes + labels in frame | Side-scroller obstacle course; shortcut lane stalls, effort lane climbs |
| 7 | mdhjKvGE3Lo · Evanimation | Discipline vs Distraction | 37s · 4.5M | Temptation · staircase + glowing tempter figure | M, labels; 4:5 | Figure already climbing toward a lit doorway | Stair climb, one temptation vignette per landing, final clear flight |
| 8 | MBghiGJ6Gso · MindFrame | Motivation vs Discipline vs Obsession: 365 Days | 50s · 37.0M | Consistency · pull-up bar | M, DAY + rep counters, time-skip cards | "DAY 1", three counters at 0, all hanging | Counter race across day 1/30/100/365; two stop, one never does |
| 9 | 4HPWzNqiWz0 · True Frames | Dad always there, never seen | 60s · 0.19M | Parental sacrifice · reserved chair/signs | M, scene story, sparse text | Child on stage, empty labelled chair | Life-stage montage of missed moments → graduation reunion hug |
| 10 | GtSpreu25u8 · Simply Animated | Act like you've already made it | 36s · 3.8M | Self-belief · mirror, typography, seed/tree | M, text-as-prop | Figure flexing at muscular mirror reflection | 4–5 disconnected visual-metaphor vignettes, wordplay gags |
| 11 | 8d3aBCnrRLQ · MandorixEditz | Be Kind For No Reason | 57s · 40.8M | Kindness chain · scarf (recurring token) | M (credited track), title card in/out | Title text + first kind act already happening | Episodic rescues, each beneficiary returns later; group finale at sunrise |
| 12 | reZKuFBMhtQ · Obsessed Animated | Which one You Are? | 28s · 5.0M | Traits race · pickaxes digging to a goal slab | M, headline captions, labels | "WHO REACHES IT?" + 4 diggers + goal visible | Vertical race; eliminations one by one; surprise winner |
| 13 | xBqCZDzFmog · MindsetEvolving | Who did you guess to win? | 45s · 15.1M | Traits race · ropes up a wall, % markers | M, colour-coded labels | "WHO REACHES THE TOP?" + 6 climbers | Climb with attrition; camera follows leaders; last-place finisher twist |
| 14 | KGTq5z5GnLc · Simply Animated | Quiet doesn't mean weak | 41s · 7.5M | Introvert/extrovert · pull-up scoreboard, trophy | M, labels, score counter | Party scene, both labelled | Alternating home-turf scenes, then scored contest reverses expectation |
| 15 | H-Un3CblJr4 · MindFrame | They Laughed. He Kept Going. | 44s · 9.5M | Underdog · exam paper→fire helmet | M, headline captions | "EVERYONE" caption, classroom mockery | Humiliation → training montage → rescue of the mocker |
| 16 | 87qHBPt6mJ4 · Simply Animated | Don't Follow the Crowd | 43s · 66.2M | Conformity · mass crowd, cliff edge | M, near-textless | Lone white figure facing red-capped crowd flow | Crowd marches to edge; one resists, others peel off; aerial reveal |
| 17 | 1Yy3KW4pJv8 · STICK TO IT | Can You Do Me a Quick Favor? | 13s · 12.1M | Boundaries · stacking boxes | M, split-screen, task counters, speech bubbles | Counters 1 vs 1, first box handed over | Split accumulation race; stack grows absurd, collapse, moral line |
| 18 | qCUL44rmN2E · MindFrame | Every Crash Is a Step Closer | 39s · 6.1M | Doing vs planning · flying machines over a chasm | M, distance counter, labels | "WHO FLIES FIRST?" + crash already happening | Repeated attempts, distance counter rises, machine improves, crossing |
| 19 | SpdHjGwXH5c · Stickocalypse | Stickocalypse Ch.1 (The Last Farm) | 61s · 9.4M | Survival explainer · farm, supply HUD | **N + burned captions**, infographic overlays | Alert phone / "IF THE ZOMBIE APOCALYPSE" caption | Narrated listicle: problem → inventory HUD → cliffhanger |
| 20 | GPF8tPvbG8M · aesthetic Animation | Success Ki Keemat… (Hindi title) | 35s · 1.2k | Sacrifice · balloons / phone / rope climb | M, labels, attempt counter | Two balloons labelled, goal flag visible | 3 separate metaphors stitched in one video (weakest performer) |
| 21 | L5yChjzaafY · theunbrokengrind | He Saved Everyone. Then He Fell. | 39s · 29k | Loyalty · cliff edge | M, faces, 2 labels | Figures already falling/being pulled up | Same beat family as #3 but flatter staging; dawn rescue hug |
| 22 | YLCCRYwoXwI · Little matchstick man | Toxic managers be like | 99s · 6.7M | Workplace comedy · office/phone | D, persistent title box + bottom captions | Title box + first caption line immediately | Long dialogue scene, shot/reverse-shot, part-2 serial hook |
| 23 | wZlbVtOumi8 · Alteron | Who are you smiling for? | 46s · 26.7M | Hidden struggle · glowing smile masks, crowd | M, one speech bubble | Corridor of mask-faced crowd, hero centred | Mask drops → honesty spreads person to person → crowd transforms |
| 24 | 2Kqd0zIHQuo · Zero Budget Stickman | Turn Your Volume Up… | 23s · 2.0M | Meta audio gag · volume slider UI | **Voice + huge word captions** | Figure + slider UI, caption starts | Volume literally drives the scene (shake/mute); CTA joke ending |
| 25 | 3HLjwoLL58w · True Frames | Mom holds dad fights | 50s · 2.8M | Parental sacrifice · two stacked platformer lanes | M, labels | Both lanes + labels, hazards active | Parallel lanes: one shields child, other clears hazards; graduation payoff |
| 26 | aEPEYejGR6s · Animate-stk | A Real Leader Goes First | 51s · 3.1M | Leadership · two stacked platformer lanes | M, labels (red vs white) | Both groups running, labels on | Obstacle course; one leader spends followers, other leads; door payoff |


## Synthesis

### Format mix (the single biggest finding)
- **22/26 are wordless**: music/SFX + burned-in labels/counters/headlines. Only #2, #22 (dialogue comedy), #19 (narration explainer) and #24 (voice gag) use speech — and none of the top-5 by views uses speech. The growth/mindset sub-genre (#1,3–8,11–18,20,21,23,25,26) is *entirely* wordless. Meaning is carried by (a) a labelled A-vs-B setup, (b) a visible counter or transforming prop, (c) one moral line at the end.
- Text systems, in frequency order: character labels floating above heads (~17/26), numeric counters — days/reps/metres/tasks/score (~10/26), headline captions for beats ("MOTIVATION FADES", "EVERYONE PASSED.") (~7/26), speech bubbles for 2–5-word lines (~5/26), full sentence captions (only the speech videos #19/#22/#24, plus #2 at top).
- Consequence for v2: narration is optional garnish, not the engine. If we keep Hindi narration, it must not be load-bearing — the video should read muted.

### Character design
- Two families. **(A) Glowing white "energy" figure** (dominant, ~17/26): solid white filled silhouette, no outline, soft outer glow, round head, tapered limbs thicker at shoulder/hip, simple mitten/rounded hands and feet. Reads instantly on dark sets and at thumbnail size. **(B) Black-outline cartoon figure** (#2, #9, #11, #14 partly, #19, #22, #24): white/pale head fill, 2–4 px black stroke, facial features, often coloured clothes/hair. Used for comedy, emotional story and explainer — i.e. when faces/identity matter.
- Proportions: head diameter ≈ 1/5 to 1/6 of figure height in family A (smaller, more "athletic" — long legs, torso short); family B head ≈ 1/3.5–1/4.5 (cuter, expression-led). Legs are the longest segment in both; arms reach mid-thigh.
- Figure height in frame: hero typically **18–30% of frame height** in race/platformer framings (small figure, big world/counter), **35–55%** in story/comedy framings (#2, #9, #11, #22, #24). Crowd members 8–15%. Nobody fills the frame except #24's one close-up gag.
- Differentiation is by **one token only**: scarf colour (#3, #11, #21), cap colour (#9, #16), hoodie vs orange scarf (#14), red fill for antagonist (#26, #12's "red mode"), grey/desaturated fill for background people. Heroes are pure white; everyone else is grey, dark or colour-coded. Labels do the rest.
- Expressions: family A usually **faceless** — emotion is posture (head bow, slump, arms up, kneel). Faces appear only at emotional peaks or in family B, where 2 dot/oval eyes + one mouth line carry everything; anger/shock use symbols (flame eyes, "!!!", sweat, steam) rather than detailed faces.

### Sets, depth, palette, shadow
- Dominant look: **dark stage** — near-black blue/brown background, one lit ground plane, vignette, spotlight cones. ~15/26. It makes white figures and counters pop, hides cheap backgrounds, and unifies cuts.
- Depth is faked with 3 layers: silhouette backdrop (skyline/mountains/crowd, 20–40% opacity or desaturated), midground set piece, foreground ground with reflection/shadow. Platformer videos (#6, #25, #26) use stacked horizontal lanes with brick/block texture and thin neon edge-light (red/gold/cyan) — depth by lane separation, not perspective.
- True perspective appears in stadium/track (#5), city street (#11, #23), corridor (#14, #23): converging lines, figures shrink with distance. Emotional stories (#9, #11, #14, #15) use fully dressed rooms (furniture, windows, props) with warm/cool colour scripts per scene.
- Palette discipline: base = dark desaturated blue-grey/brown; **one accent colour per video** carries meaning (red = obsession/danger, gold = goal/success, green = money, purple = distraction, orange = warmth). Accent is reserved for labels, counters, glow and the key prop — never spread around.
- Shadows: soft elliptical contact shadow or floor reflection under every figure; long cast shadows only in spotlight scenes. Figures never float without a shadow — contact grounding is universal.
- Time-of-day as emotion: dawn/dusk gradient = hope/payoff, night+moon = abandonment/grind, sunrise = resolution. Used in #3, #11, #18, #21, #23. Sky gradient changes substitute for dialogue about time passing, alongside counters.

### Camera & framing
- Mostly **locked-off wide shots**; movement is inside the frame (figures run/climb/dig) or a slow push-in/pan following the leader. Hard cuts are rare in race videos (scene-cut detector found 0–2 in most); instead the *world scrolls* (side-scroller) or the camera pans across lanes. Story videos cut every ~3–6 s between dressed sets (#9: 12 cuts/60 s; #11: 12/57 s; #19 explainer: ~34/61 s, cut every ~1.8 s).
- Split-screen is a core device (~8/26): horizontal split with two lanes/panels, each labelled, counters centred above. It guarantees the comparison is legible in every single frame — a viewer landing mid-video understands instantly.
- Framing change rate: a new visual state (counter jump, prop change, elimination, scene) every **2–4 s** even when the camera never moves. Static composition + changing numbers = motion.
- End framing: final 2–3 s is a held tableau (hug, summit, sunrise group) with the moral line — designed to be screenshotted and to loop back to the opening setup.

### Animation: gait, squash, contact, counters
- Gait: simple 2-bone IK-style limbs, run cycle with forward lean, arm swing opposite legs, slight vertical bob; climb/dig/pull-up cycles are 2-pose loops. No detailed foot roll; speed is sold by background scroll + lean angle + dust/spark particles at contact points.
- Squash & stretch is minimal in family A (posture changes instead: crouch before jump, slump when quitting); family B/comedy uses squash, shake, overshoot (#2, #24). Impact moments add particles (sparks, debris, dust) and a 2–4 frame hold.
- Prop contact is explicit and continuous: hands stay glued to cart handles/bar/rope/pickaxe; the prop reacts (wheel wobbles, stone rounds off, stack sways, rope frays). The transforming prop *is* the plot graph.
- Counters tick continuously (not in steps), accelerate with time-skips, and are colour-matched to their character. Counter divergence is the suspense: viewers watch the gap, not the figures. Time-skip cards ("100 DAYS LATER") reset the counter scale.
- Eliminations/attrition are staged one at a time with a clear visual verb: sit down, drop tool, fall, grey out, label changes ("QUIT", "TORN"). Never two at once.

### Pacing & the first second
- t=0.3 s frames show: **no logos, no titles-first, no empty stage** (except #11/#12/#13/#18 where the question/title is overlaid *on* the already-moving scene). In ~20/26 the contest/story is already in motion with labels and counters visible in the first frame. The hook is a question the frame itself asks: Who wins? Why is he alone? What happens to the stack?
- Structure template (wordless majority): **Setup-as-question (0–2 s) → parallel race/accumulation with counter (2–70%) → reversal or attrition climax (70–90%) → held tableau + one-line moral (last 2–3 s)**. Emotional variant: wound → montage of repetitions → payoff reunion. Comedy variant: 3 escalating beats → punchline → reaction.
- Repetition with escalation: the same action loops (push, dig, climb, rescue) while one variable worsens/improves. New information every loop, never a new mechanic after the midpoint.
- Length: the two 13–14 s videos (#1, #17) are pure split-screen counter races and both cleared 3M/12M views; 25–45 s is the sweet spot for a full arc; 50–60 s only when there are 5+ scene vignettes. #20 (3 unrelated metaphors, no single counter) is the set's flop at 1.2k views — one video, one metaphor, one counter.

### Captions & text
- Labels: bold sans, ALL CAPS, white or accent-coloured, ~3–4% of frame height, centred above the head, slight dark outline/glow. They persist — not timed captions.
- Counters: large tabular numerals (~5–8% of frame height) under the label or top-centre; unit letter smaller ("DAY 100", "828 M").
- Headline captions: top-third or centre, bold condensed sans, white with one accent word in red/gold; 2–5 words; appear on beat changes only.
- Sentence captions (speech videos): bottom ~12–18% of frame, bold white with black outline, 3–7 words per card, keyword highlighted (#19, #24). #22 adds a persistent title box at top (~15% of frame) — effective for serial comedy, wasteful elsewhere.
- Moral line: centred upper-third, letterspaced caps, appears word-by-word or fades in over the final tableau; ≤7 words.

### Music & SFX
- Wordless videos: one continuous music bed (emotional piano/strings for story, driving beat for races), swelling at reversal, resolving on the tableau. Mean levels mostly −22…−5 dB, peaks at ~0 dB — loud, compressed, phone-speaker optimised. SFX are sparse and functional: impacts, whooshes, counter ticks, crowd gasps; silence/ducking before the payoff beat is common.
- No video mixes narration over the race format. Where speech exists it *is* the content (joke/explainer/gag) and music drops under it.

### Titles & themes
- Title patterns: **A vs B** ("Overthinker vs Doer", "Hard Work Beats Money", "Discipline vs Distraction"), **question** ("Too Busy to Get Better?", "Who did you guess to win?", "Who are you smiling for?"), **wound + twist** ("He Held It Up For Everyone. Then They Left Him.", "They Laughed. He Kept Going."), **numbered ordeal** ("365 Days on One Bar"). Hashtags are tail filler; the first 4–6 words carry the hook. Several top performers have no hashtags at all (#5, #6, #10, #14, #16).
- Strongest themes by views: effort-vs-shortcut races (#6 67M, #16 66M, #8 37M), kindness/loyalty payoff (#11 41M, #23 27M), trait races with attrition (#13, #5, #4, #17). Weakest: multi-metaphor stitch (#20), near-duplicate staging of a stronger video (#21 vs #3), slow scene story without a counter (#9, despite good craft).
- Recurring abstract cast (motivation/discipline/talent/ego/obsession) works because labels + colours make an ensemble instantly readable; the *surprise* is which trait wins, so the same cast can rerun with different props.


## Concrete technique rules for the v2 engine

Character & frame
1. Canvas 1080×1920, 30 fps. Hero figure height **20–30% of frame height** (384–576 px) for race/counter formats; **38–52%** for story/comedy scenes. Crowd/background figures 8–15%.
2. Head diameter = **1/5.5 of figure height** (glow-silhouette style) or 1/4 (outline-cartoon style). Pick one family per video; never mix.
3. Hero = solid white fill + soft glow (blur ≈ 6–10 px at 1080w, 40–60% opacity) on dark sets; all other figures grey (40–60% luminance) or one flat colour. Antagonist = single accent fill (e.g. red).
4. Differentiate characters by **exactly one token** (scarf/cap/hoodie colour or label colour). No token = background.
5. Faceless by default in silhouette style; emotion = posture (lean, slump, kneel, arms-up). Faces only in outline style or at the emotional peak; max 2 eyes + 1 mouth line, symbols (!!!, sweat, steam) for extremes.
6. Every figure gets a contact shadow/reflection (ellipse ≈ 70% of stance width, 35–50% opacity) in every frame. No shadow = floating = defect.

Set & palette
7. Default set: dark stage (background luminance ≤15%), one lit ground plane, vignette, optional spotlight cone. Dressed rooms only for story format.
8. **One accent colour per video**, reserved for: key prop, its label, its counter, glow highlights, moral-line keyword. Everything else desaturated blue-grey/brown.
9. Three depth layers minimum: backdrop silhouettes at 20–40% opacity → set piece → ground plane. Side-scroller lanes separated by a dark band ≥4% of frame height with a thin (2–3 px) edge-light line.
10. Sky/time gradient is a storytelling channel: dusk = setup, night = grind/abandonment, sunrise = payoff. Change it at act breaks, not continuously.

Text system
11. Character labels: ALL-CAPS bold sans, cap-height **3–4% of frame height** (58–77 px at 1920), centred above head with ≥1.5% clearance, persistent for the whole video, colour-matched to character/accent.
12. Counters: numerals **5–8% of frame height**, tabular figures, tick continuously (interpolate, don't step), unit label at 40% of numeral size. Place top-centre or directly under each label; keep ≥6% clear of frame top (Shorts UI) and ≥18% clear of bottom (title/UI zone) for anything essential.
13. Headline beat captions: 2–5 words, top-third, one accent word, only on beat changes (≤1 per 4 s).
14. Moral line: ≤7 words, centred at ~22–30% from top over the final tableau, letterspaced caps, word-by-word reveal ≤0.25 s/word, held ≥2 s.
15. If narration is used, sentence captions sit at 78–86% of frame height, 3–7 words/card, bold white + black outline, keyword in accent. The video must still read with sound off and captions removed.

Structure & pacing
16. **Frame 1 is the hook**: contest/story already in motion, labels + counters visible, no logo/intro/title card (title text, if any, overlays the moving scene). A viewer must be able to state the question within 1 s.
17. One video = one metaphor = one prop = one counter. Never stitch unrelated metaphors.
18. Default arc: setup-question 0–2 s → parallel accumulation 2–70% → reversal/attrition 70–90% → held tableau + moral, final 2–3 s. Target length **25–45 s**; 13–15 s only for pure split-screen counter races; >50 s only with ≥5 scene vignettes.
19. A new visual state (counter milestone, prop transformation, elimination, scene) every **2–4 s**, even with a locked camera.
20. Eliminations one at a time, each with a distinct visual verb (sit, drop, fall, grey-out) + label change. No new mechanic after the midpoint; escalate the existing variable.
21. Split-screen comparison: horizontal split, each panel labelled, counters aligned so the gap is readable in any single frame. Use it whenever the idea is A-vs-B.

Animation
22. Run/walk: forward lean 10–20° scaling with speed, arm swing opposite legs, vertical bob ≈ 2% of figure height, background scroll sells speed. Climb/dig/pull cycles: 2-pose loops at 1.2–2 Hz.
23. Hands stay glued to props (handles, bar, rope, tool) for the whole contact; prop reacts continuously (wobble, sway, wear, fray). Any frame with a visible hand–prop gap is a defect.
24. Impact beats: particle burst (sparks/dust/debris) + 2–4 frame hold + optional 1–2% frame shake. Squash/stretch ≤10% in silhouette style; reserve big squash for comedy/outline style.
25. Camera: locked wide or slow pan/push (≤5% scale change per shot) following the leader; world scrolls instead of cutting in race formats. Story format cuts every 3–6 s; explainer every ~2 s.

Audio
26. Default soundtrack: one music bed, no narration; swell at reversal, resolve on tableau, duck or brief silence just before payoff. Master peaks ≈ −1…0 dBFS, integrated loudness phone-forward (reference mean volumes −22…−5 dB).
27. SFX only where they mark state change: impact, tick on counter milestone, whoosh on elimination, gasp/cheer on reversal. If Hindi narration is added, it duplicates the on-screen text system — it never carries information the frame doesn't.

Titles
28. Title = A-vs-B, a question, wound+twist, or numbered ordeal; hook inside the first 4–6 words; hashtags optional tail. Thumbnail/first frame must show both labelled sides or the wound.

## Files

- Study: `~/workspace/drawn-to-growth/reference-study.md` (this file)
- Contact sheets (9 frames each + hook sheet): `~/workspace/drawn-to-growth/ref-work/sheets/`
  - `00_hooks_t0.3s.jpg`, `01_WtvBlN9HfLw.jpg`, `02_vF5sYANW5KM.jpg`, `03_7Tnw8w0Kjvo.jpg`, `04_jpj3u8o8pv0.jpg`, `05_mzgyP6oBjAw.jpg`, `06_vS8BYQWDlJM.jpg`, `07_mdhjKvGE3Lo.jpg`, `08_MBghiGJ6Gso.jpg`, `09_4HPWzNqiWz0.jpg`, `10_GtSpreu25u8.jpg`, `11_8d3aBCnrRLQ.jpg`, `12_reZKuFBMhtQ.jpg`, `13_xBqCZDzFmog.jpg`, `14_KGTq5z5GnLc.jpg`, `15_H-Un3CblJr4.jpg`, `16_87qHBPt6mJ4.jpg`, `17_1Yy3KW4pJv8.jpg`, `18_qCUL44rmN2E.jpg`, `19_SpdHjGwXH5c.jpg`, `20_GPF8tPvbG8M.jpg`, `21_L5yChjzaafY.jpg`, `22_YLCCRYwoXwI.jpg`, `23_wZlbVtOumi8.jpg`, `24_2Kqd0zIHQuo.jpg`, `25_3HLjwoLL58w.jpg`, `26_aEPEYejGR6s.jpg`
- Metadata summary: `~/workspace/drawn-to-growth/ref-work/metadata-summary.json`
- Transcripts (speech check): `~/workspace/drawn-to-growth/ref-work/transcripts-tiny.json`
- Downloads + info JSON: `~/workspace/drawn-to-growth/ref-work/videos/` (#22 video-only, audio 403)
- Scripts: `ref-work/download.py`, `ref-work/make_sheets.py`, `ref-work/transcribe2.py`; yt-dlp venv: `ref-work/venv/`
