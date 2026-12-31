# 02-red-scarf — Who Returned the Red Scarf?

Drawn to Growth Short, music only / near-textless, 38s, 1080x1920@30.
Slot (proposed, awaiting Raj's approval; **nothing uploaded**):
2 Jan 2027, 10:30 AM IST. Playlist: Kindness & Courage.
Poster: KINDNESS COMES BACK. Moral: "Kindness always finds its way back."
Tagline: Tiny Stories. Big Motivation.

## Files
- `02-red-scarf_master.mp4` — 1080x1920 master, -14 LUFS / TP -1
- `02-red-scarf_review540.mp4` — 540x960 review copy
- `02-red-scarf_poster.png` — opaque top/bottom bands, poster text + tagline
- `02-red-scarf_script.txt` — storyboard + audio design
- `02-red-scarf_metadata.txt` / `.json` — title, description, hashtags, slot
- `work/` — engine.py (copy of focus1-v4 engine, unmodified), scene.py,
  audio.py, render.py, preview.py, preview/ contact sheet + beat frames

## Music design (Raj's rule: activeness + theme)
Activeness is low and the theme is tenderness, so no driving beat: warm
gentle slow piano/pad (72 BPM, original procedural, Am-F-C-G lifting to
C major at the return). Cold sparse opening, softening as the scarf is
given, quiet lonely dip while the hero shivers and seasons pass, emotional
swell at the scarf return/cups, calm warm resolve on the moral. Sparse
synced SFX: wind, soft snow steps, fabric whoosh, chime, cup clink.

## Rebuild
`cd work && python3 render.py` (renders audio, frames, master, review, poster).
Low-memory alternative used for this master (4-worker render OOM-killed under
parallel sibling renders): `python3 render_chunks.py` — 2 workers, resumable
190-frame segments, then concat + mux + review + poster. It reuses the
loudnorm wav from render.py, so run render.py's audio step first on a fresh tree.
