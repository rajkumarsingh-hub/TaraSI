# Hinglish feasibility (Raj, 2026-12-31)

Decision: English text + narration is the default for now
(Drawn to Growth English Shorts/Reels). Hinglish is a later option,
not a blocker.

## Feasible today
- Roman-script Hinglish captions: trivial — Latin glyphs, existing
  caption pill, no shaping needed.
- Hinglish script generation: planner LLM writes Roman Hindi well;
  needs a style instruction + glossary so spelling stays consistent
  (e.g. "nahi" vs "nahin", "kya" vs "kyaa").
- Mixed English/Hinglish captions word-by-word already work.

## Hard part: TTS pronunciation
- English TTS reading Roman Hindi mispronounces ("chalo" -> "chay-lo",
  nasalisation and aspirated consonants lost).
- Hindi TTS (Qwen3-TTS Hindi / macOS Hindi voice) reading Roman text
  is unreliable; it expects Devanagari.
- Robust route: keep two text forms per line — display Hinglish for
  captions, Devanagari for TTS input — via transliteration
  (rule-based Roman->Devanagari + correction dictionary), then Hindi
  voice speaks it naturally while captions stay Hinglish.
- Voice preset delivery (deep narrator / energetic) applies unchanged.

## Effort estimate
- Phase 1 (captions + script style, English voice): small.
- Phase 2 (dual-form lines + transliteration + Hindi TTS): medium;
  needs pronunciation A/B samples for Raj before defaulting.
- Risk: transliteration errors on names/English loanwords; mitigate
  with per-channel glossary and Raj-approved sample lines.

Recommendation: ship English now; add Hinglish as a language option
with dual-form lines when Raj approves pronunciation samples.
