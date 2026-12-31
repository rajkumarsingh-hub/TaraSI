# Narration voice presets (channel match)

Raj heard the first deep/energetic A/B as unclear/muffled
(2026-12-31). Root causes found in code, all fixed generically:

1. Both presets ran through the same macOS Hindi system voice; the
   deep preset only added a -2 semitone `asetrate` pitch shift, which
   drags formants down and muffles. Presets now clone a locally
   imported channel reference with Qwen3-TTS, with no pitch shift and
   no system-voice fallback (missing reference = clear error).
2. `scripts/character_voice_mlx.py` hardcoded `lang_code="english"`.
   Qwen3-TTS base has no Hindi token; Hindi now uses `auto`,
   English uses `english`. Sentence splitting includes the danda.
3. Reference transcription and take verification forced English ASR,
   which rejects Hindi takes. They are language-aware now
   (multilingual Whisper small for Hindi:
   `scripts/fetch_speech_model.py --multilingual`); with no ASR for a
   language the take is kept and reported unverified, never replaced
   by a system voice.
4. No intelligibility processing existed. Narration now gets the
   `audio_mix.clarity_filter` chain (70 Hz high-pass, 250 Hz mud cut,
   3.2 kHz presence, 8 kHz air, de-ess, gentle compression) and the
   existing two-pass loudnorm export at -14 LUFS / -1.5 dBTP.
5. The installed clone model was 0.6B 4-bit. The installer now fetches
   1.7B Base 8-bit (~2.4 GB, fits 24 GB); an existing 0.6B install
   still works as fallback.

Measured channel targets (2026-12-31, approved samples): deep
narrator F0 ~111 Hz, spectral centroid ~400 Hz, 1-3 kHz energy ~6%,
median pause ~0.65 s; energetic F0 ~130 Hz, centroid ~673 Hz,
1-3 kHz ~17%, median pause ~0.45 s. Both raw samples -21.9 LUFS;
published videos are loudnormed to about -14/-15 LUFS, which is most
of why the channels sound louder/clearer than a raw Tara preview.

## Licence boundary

Channel voices are cloud TTS output. Importing Raj's own channel
audio as a Qwen reference for his personal, local Tara use is the
supported path; the reference clip and transcript live only in
`~/.tara/narration-references/<preset>/`, never in this repo or a
distributed build. Shipping a preset cloned from a cloud-TTS voice
in a commercial Tara would need its own licence/consent basis for
that voice -- do not bundle it.

## Mac setup and A/B (Raj approves before any default)

```sh
./scripts/install_character_voice_macos.sh   # 1.7B 8-bit clone model
python3 scripts/fetch_speech_model.py --multilingual
python3 scripts/import_narration_reference.py --preset deep_narrator \
    --source <kahaniyon-narrator.mp3> --start <s> --duration 10 \
    --transcript-file <exact-transcript.txt>
python3 scripts/import_narration_reference.py --preset energetic_hindi \
    --source <apnekaamkaai-voice.mp3> --start <s> --duration 10 \
    --transcript-file <exact-transcript.txt>
python3 scripts/voice_ab_samples.py --out voice-ab-samples
```

`voice_ab_samples.py` makes Tara itself generate the same line in
both styles, English and Hindi, through clarity + two-pass loudnorm,
with loudness/true-peak/WER measurements. No preset is the default
until Raj hears and approves these.
