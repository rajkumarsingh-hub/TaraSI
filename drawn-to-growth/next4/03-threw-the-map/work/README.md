# #3 Threw the Map — work notes

Engine copied from focus1-v4/work/engine.py (original unmodified). scene.py /
audio.py / render.py adapted from focus1-v4 templates. tts.py generates
narration chunks (edge-tts en-US-GuyNeural -12%, proxy from env).

Music (Raj rule — by scenario activeness/theme): brash striding march at map
throw/sign ignores, minor tension through bushes, quiet listening pluck+owl,
humbling near-silence in mud, warmth at hand reach, hopeful lift home, calm
resolve on moral. Ducked under narration; pause music ~16 dB below speech RMS.

Verification (2027-01-01):
- Master 1080x1920@30, 39.0s; review540 540x960, 39.0s.
- Loudness -14.07 LUFS, TP -0.88 dB (loudnorm measure of master).
- blackdetect/freezedetect: none.
- Contact sheet + full-res caption/hand frames inspected; defects fixed
  (camera transition timing, counter overlap, map size, owl visibility,
  hand-meet staging, mud overlay, tableau framing, music pause level).
- faster-whisper tiny.en transcription matches narration exactly except
  "mock" heard as "mine" by the tiny model (source chunk is exact TTS text).
- Speech RMS ~-13..-15 dBFS; pause music -29..-36 dBFS; mud pause -42.7 dBFS.
Nothing uploaded. Slot 2 Jan 2027 7:30 PM IST, publish only with Raj's approval.
