"""Generate and align a sung performance before scene rendering, fast.

Verification policy (generic, brief/character/UI driven only):
- The singing model is asked for the lyric span, not the whole video, so it
  is not pushed to repeat lyrics or invent an outro to fill silent scenes.
- Whisper transcripts are aligned to the requested lines with normalisation
  (punctuation, contractions, numbers, common homophones, phonetic proper
  name mishearings, and name+word merges/splits such as a name slurred into
  the next word). A missing content word or a wrong line is still rejected;
  extra sung words before/after the matched performance (intro ad-lib,
  repeat, outro) are trimmed instead of failing the take.
- Time is budgeted: at most two full-song batches, then only the failed
  lines are regenerated (passing lines are cut from the best take), with
  phonetic respelling variants for proper names. Accepted line clips are
  cached across runs, so a retry only regenerates lines that never passed.
  The ACE-Step model loads once per song (persistent worker), Whisper
  passes are adaptive (extra filters only while no take is accepted), and
  the first accepted take stops the search instead of chasing a stronger
  score. Every attempt, score, transcript and phase timing is recorded in
  speech/song-attempts.json and reported through the progress callback.
"""
import difflib
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

from tara.config import DATA_DIR
from tara.scene_audio import _words

# Accept a take only when the whole lyric sheet and every individual line
# are clearly present. One misheard word in a line passes; a missing or
# substituted line does not.
ACCEPT_SCORE = 0.82
ACCEPT_LINE_SCORE = 0.60
STRONG_SCORE = 0.93
# A line scoring below this in the best full take is repaired per-line even
# when the whole take is close; passing lines are reused, never regenerated.
REPAIR_LINE_SCORE = 0.80
MAX_FULL_BATCHES = 2
MAX_LINE_BATCHES = 3
DEFAULT_BUDGET_SECONDS = 600.0
# Words whose omission does not change the lyric's meaning. Any other
# expected word with no matched credit rejects the take, however high the
# average score is, so a missing word is never silently accepted.
_FUNCTION_WORDS = {
    "the", "a", "an", "and", "or", "of", "in", "on", "at", "is", "are",
    "my", "your", "me", "you", "it", "this", "that", "with", "for", "to",
}
_NEGATIONS = {"not", "no", "never", "cannot", "cant", "wont", "dont"}

_CONTRACTIONS = {
    "can't": "can not", "won't": "will not", "ain't": "is not",
    "let's": "let us", "gonna": "going to", "wanna": "want to",
    "gotta": "got to", "yeah": "yes",
}
_HOMOPHONES = {
    "reign": "rain", "rein": "rain", "too": "to", "two": "to",
    "their": "there", "theyre": "there", "hear": "here",
    "see": "sea", "sun": "son", "flower": "flour", "flour": "flower",
    "night": "knight", "knight": "night", "write": "right",
    "by": "bye", "bye": "by", "oh": "o", "o": "oh",
    "u": "you", "ur": "your", "wanna": "want to",
}
_NUMBERS = {
    "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four",
    "5": "five", "6": "six", "7": "seven", "8": "eight", "9": "nine",
    "10": "ten", "11": "eleven", "12": "twelve", "13": "thirteen",
    "14": "fourteen", "15": "fifteen", "16": "sixteen",
    "17": "seventeen", "18": "eighteen", "19": "nineteen", "20": "twenty",
}


def runtime_python():
    return DATA_DIR / "runtime" / "ace-step-1.5" / ".venv" / "bin" / "python"


def _tokens(text):
    """Normalise lyric/transcript text to comparable word tokens."""
    text = str(text or "").replace("\u2019", "'").casefold()
    for contraction, expanded in _CONTRACTIONS.items():
        text = re.sub(r"\b" + re.escape(contraction) + r"\b", expanded, text)
    text = re.sub(r"n't\b", " not", text)
    text = re.sub(r"'(re|ve|ll|d|m)\b",
                  lambda m: {"re": " are", "ve": " have", "ll": " will",
                             "d": " would", "m": " am"}[m.group(1)], text)
    text = re.sub(r"'s\b", "", text)
    tokens = []
    for token in _words(text).split():
        token = _NUMBERS.get(token, token)
        tokens.extend(_HOMOPHONES.get(token, token).split())
    return tokens


@lru_cache(maxsize=8192)
def _phonetic(token):
    token = token.casefold()
    for old, new in (("ph", "f"), ("sh", "s"), ("ch", "k"), ("th", "t"),
                     ("ee", "i"), ("ea", "i"), ("oo", "u"), ("ou", "u"),
                     ("ai", "e"), ("ay", "e"), ("ey", "e"), ("oa", "o"),
                     ("ck", "k"), ("qu", "kw"), ("x", "ks")):
        token = token.replace(old, new)
    token = re.sub(r"[cq]", "k", token)
    token = token.replace("h", "")
    token = re.sub(r"(.)\1+", r"\1", token)
    if len(token) > 2 and token.endswith("e"):
        token = token[:-1]
    return token


def _proper_names(cues, extra=None):
    """Proper-name tokens from speaker fields / character data only.

    Lyric capitalisation is unreliable (title-case lines capitalise every
    word), so names come from who is singing and the character profiles,
    never from guessing at lyric text.
    """
    names = set()
    for name in extra or []:
        names.update(_tokens(name))
    for cue, _visible in cues:
        names.update(_tokens(cue.get("speaker") or ""))
    return {name for name in names if len(name) > 1}


@lru_cache(maxsize=8192)
def _word_credit(expected, observed, is_name=False):
    if expected == observed:
        return 1.0
    if _phonetic(expected) == _phonetic(observed):
        return 0.85
    ratio = difflib.SequenceMatcher(
        None, _phonetic(expected), _phonetic(observed)).ratio()
    if is_name and ratio >= 0.60:
        # A sung proper name is routinely misheard by Whisper (an unfamiliar
        # name mapped to a near-sounding English word). Credit the close
        # phonetic match, but never as much as the exact name.
        return max(0.65, 0.85 * ratio)
    ratio = difflib.SequenceMatcher(None, expected, observed).ratio()
    return ratio if ratio >= 0.72 else 0.0


@lru_cache(maxsize=8192)
def _merge_credit(first, second, observed):
    """Credit when Whisper merges a name and the next word into one token.

    E.g. a slurred "<name> wants" heard as one English word whose phonetics
    start with the name. Capped well below two exact words, and only when
    the observed token phonetically begins with the first expected word,
    so an unrelated substituted word cannot pass through this path.
    """
    joined = _phonetic(first + second)
    heard = _phonetic(observed)
    if len(heard) < 4 or not heard.startswith(_phonetic(first)[:3]):
        return 0.0
    ratio = difflib.SequenceMatcher(None, joined, heard).ratio()
    return min(1.55, 1.9 * ratio) if ratio >= 0.62 else 0.0


@lru_cache(maxsize=8192)
def _split_credit(expected, first, second):
    """Credit when Whisper splits one sung name into two tokens."""
    ratio = difflib.SequenceMatcher(
        None, _phonetic(expected), _phonetic(first + second)).ratio()
    return 0.9 * ratio if ratio >= 0.62 else 0.0


_VOWEL_LENGTHEN = {"a": "ah", "e": "eh", "i": "ee", "o": "oh", "u": "oo"}


def _pronunciation_variants(name):
    """Generic phonetic respellings of a proper name for the singer.

    Derived from the name itself (no per-character table): lengthen the
    first vowel so it is sung distinctly, then hyphenate a final
    consonant cluster so it is not swallowed into the next word.
    """
    clean = re.sub(r"[^A-Za-z'-]", "", str(name or "")).strip("-'")
    if not clean:
        return []
    variants = [clean]
    match = re.search(r"[aeiouAEIOU]", clean)
    if match:
        vowel = match.group(0).lower()
        lengthened = (clean[:match.start()] + _VOWEL_LENGTHEN[vowel]
                      + clean[match.end():])
        if clean[:1].isupper():
            lengthened = lengthened[:1].upper() + lengthened[1:]
        if lengthened.casefold() != clean.casefold():
            variants.append(lengthened)
            cluster = re.search(r"(sh|ch|th|ng|ck)$", lengthened, re.I)
            if cluster and cluster.start() > 1:
                variants.append(lengthened[:cluster.start()] + "-"
                                + lengthened[cluster.start():])
    return variants


def _respell_line(text, names, variant_index):
    """Lyric line with proper names respelled for retry variant N."""
    if not variant_index or not names:
        return str(text), []
    hints = []
    result = str(text)
    for name in names:
        variants = _pronunciation_variants(name)
        if len(variants) <= 1:
            continue
        variant = variants[min(variant_index, len(variants) - 1)]
        pattern = re.compile(r"\b" + re.escape(name) + r"\b", re.I)
        match = pattern.search(result)
        if match:
            shown = (variant[:1].upper() + variant[1:]
                     if match.group(0)[:1].isupper() else variant)
            result = pattern.sub(shown, result)
            hints.append((name, shown))
    return result, hints


def _align_window(expected, observed, name_flags=None):
    """Best alignment of expected words inside one observed window.

    Returns (credit, pairs, credits): pairs maps expected index -> observed
    index (or None), credits is the per-expected-word credit actually
    earned (merge/split credit is split across the words it covers).
    """
    name_flags = name_flags or [False] * len(expected)
    n, m = len(expected), len(observed)
    filler = {"mmm", "mm", "oh", "ah", "la", "na", "yeah", "whoa", "ooh", "hmm", "hey"}
    def extra_cost(word):
        if word in _NEGATIONS:
            return 1.0  # an inserted negation reverses the lyric
        return 0.10 if word in filler else 0.60
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    choice = [[None] * (m + 1) for _ in range(n + 1)]
    for j in range(1, m + 1):
        dp[0][j] = dp[0][j - 1] - extra_cost(observed[j - 1])
        choice[0][j] = "skip_observed"
    for i in range(1, n + 1):
        dp[i][0] = dp[i - 1][0] - 1.0
        choice[i][0] = "skip_expected"
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            options = [
                (dp[i - 1][j - 1] + _word_credit(
                    expected[i - 1], observed[j - 1], name_flags[i - 1]), "match"),
                (dp[i][j - 1] - extra_cost(observed[j - 1]), "skip_observed"),
                (dp[i - 1][j] - 1.0, "skip_expected"),
            ]
            if i >= 2 and (name_flags[i - 2] or name_flags[i - 1]):
                credit = _merge_credit(expected[i - 2], expected[i - 1],
                                       observed[j - 1])
                if credit:
                    options.append((dp[i - 2][j - 1] + credit, "merge"))
            if j >= 2 and name_flags[i - 1]:
                credit = _split_credit(expected[i - 1], observed[j - 2],
                                       observed[j - 1])
                if credit:
                    options.append((dp[i - 1][j - 2] + credit, "split"))
            dp[i][j], choice[i][j] = max(options)
    pairs = [None] * n
    credits = [0.0] * n
    i, j = n, m
    while i > 0 or j > 0:
        step = choice[i][j]
        if step == "match" and i > 0 and j > 0:
            credit = _word_credit(expected[i - 1], observed[j - 1],
                                  name_flags[i - 1])
            if credit > 0:
                pairs[i - 1] = j - 1
                credits[i - 1] = credit
            i, j = i - 1, j - 1
        elif step == "merge" and i >= 2 and j > 0:
            credit = _merge_credit(expected[i - 2], expected[i - 1],
                                   observed[j - 1])
            pairs[i - 2] = pairs[i - 1] = j - 1
            credits[i - 2] = credits[i - 1] = credit / 2
            i, j = i - 2, j - 1
        elif step == "split" and i > 0 and j >= 2:
            pairs[i - 1] = j - 2
            credits[i - 1] = _split_credit(
                expected[i - 1], observed[j - 2], observed[j - 1])
            i, j = i - 1, j - 2
        elif step == "skip_expected" and i > 0:
            i -= 1
        elif j > 0:
            j -= 1
        else:
            i -= 1
    matched = {pair for pair in pairs if pair is not None}
    extras = sum(extra_cost(observed[j]) for j in range(m) if j not in matched)
    return sum(credits) - extras, pairs, credits


def align_lyrics_scored(cues, words, proper_names=None):
    """Align Whisper words to requested lines; never raises for a mismatch.

    Returns intervals, overall/per-line scores, unmatched content words,
    the matched token range and whether extra words surround the
    performance, or None when there is nothing to align. ``proper_names``
    (character/speaker names) enables name-aware mishearing credit.
    """
    tokens = [(token, float(w["start"]), float(w["start"]) + float(w["duration"]))
              for w in words for token in _tokens(w["text"])]
    expected_lines = [_tokens(c["text"]) for c, _ in cues]
    flat = [word for line in expected_lines for word in line]
    if not flat or any(not line for line in expected_lines) or not tokens:
        return None
    names = _proper_names(cues, proper_names)
    name_flags = [word in names for word in flat]
    observed = [t[0] for t in tokens]
    planned_first = float(cues[0][0].get("time_seconds") or 0)
    best = None
    max_extra = max(4, len(flat) // 2)
    min_window = max(1, min(len(flat) - 3, len(observed)))
    for start in range(len(observed)):
        for length in range(min_window, len(flat) + max_extra + 1):
            window = observed[start:start + length]
            if len(window) < min_window:
                break
            credit, pairs, credits = _align_window(flat, window, name_flags)
            score = credit / len(flat)
            matched = [pair for pair in pairs if pair is not None]
            if not matched:
                continue
            first_at = tokens[start + matched[0]][1]
            rank = score - 0.01 * abs(first_at - planned_first) - 0.002 * start
            if best is None or rank > best[0]:
                best = (rank, score, start, pairs, credits)
    if best is None:
        return None
    _, score, start, pairs, credits = best
    line_scores, intervals, unmatched_lines, index = [], [], [], 0
    last_end = tokens[start][1]
    for line in expected_lines:
        line_pairs = pairs[index:index + len(line)]
        line_credits = credits[index:index + len(line)]
        line_scores.append(sum(line_credits) / len(line))
        unmatched_lines.append([
            word for word, credit in zip(line, line_credits)
            if credit <= 0 and word not in _FUNCTION_WORDS])
        hits = [start + pair for pair in line_pairs if pair is not None]
        if hits:
            begin, end = tokens[hits[0]][1], tokens[hits[-1]][2]
        else:
            begin = end = last_end
        begin = max(begin, last_end if intervals else begin)
        end = max(end, begin + 0.2)
        intervals.append((begin, end))
        last_end = end
        index += len(line)
    matched = [start + pair for pair in pairs if pair is not None]
    unmatched = [word for line in unmatched_lines for word in line]
    return {
        "intervals": intervals,
        "score": round(score, 4),
        "line_scores": [round(s, 4) for s in line_scores],
        "unmatched": unmatched,
        "unmatched_lines": unmatched_lines,
        "transcript": " ".join(observed),
        "extra_before": matched[0] if matched else 0,
        "extra_after": len(observed) - 1 - matched[-1] if matched else 0,
        "first_word_at": tokens[matched[0]][1] if matched else 0.0,
        "last_word_end": tokens[matched[-1]][2] if matched else 0.0,
        "accepted": bool(score >= ACCEPT_SCORE
                         and all(s >= ACCEPT_LINE_SCORE for s in line_scores)
                         and not unmatched),
    }


def _failed_lines(alignment, cues):
    """Line indexes needing per-line repair; [] when the take is usable."""
    if alignment is None:
        return list(range(len(cues)))
    return [i for i in range(len(cues))
            if alignment["line_scores"][i] < REPAIR_LINE_SCORE
            or alignment["unmatched_lines"][i]]


def full_take_interval_problems(alignment, min_gap=0.35):
    """Overlap/too-close problems in an accepted full take's lines.

    A full take can score well while ACE-Step overlaps lines or leaves
    no breath pause between them (the "not poem-like, overlapping
    lines" defect).  Such a take is not accepted as a whole: it goes
    through per-line repair/assembly, which re-places verified line
    clips with the minimum phrase gap instead of overlapping them.
    """
    if not alignment:
        return ["no alignment"]
    intervals = alignment.get("intervals") or []
    if not intervals:
        return ["no line intervals"]
    from tara.visual_quality import validate_intervals
    return validate_intervals(
        [(float(begin), float(end)) for begin, end in intervals],
        min_gap=min_gap)


def _full_take_accepted(alignment):
    return bool(alignment and alignment.get("accepted")
                and not full_take_interval_problems(alignment))


def align_lyrics(cues, words):
    """Return lyric intervals, rejecting a missing or wrong line."""
    result = align_lyrics_scored(cues, words)
    if result is None or not result["accepted"]:
        raise ValueError("The singing model did not reproduce all requested lyrics clearly.")
    return result["intervals"]


def _song_section(prompt):
    text = str(prompt or "")
    match = re.search(r"(?ims)^\s*(?:VOICE\s+AND\s+MUSIC|MUSIC\s+DIRECTION|AUDIO\s+DIRECTION)\s*\n(.*?)(?=^\s*[A-Z][A-Z0-9 &/-]{2,}\s*$|\Z)", text)
    return " ".join(line.strip(" -*•\t") for line in match.group(1).splitlines() if line.strip()) if match else ""


def _median_gap(cues):
    gaps = [float(b[0]["time_seconds"]) - float(a[0]["time_seconds"])
            for a, b in zip(cues, cues[1:])]
    gaps = [g for g in gaps if g > 0]
    return sorted(gaps)[len(gaps) // 2] if gaps else 2.0


def _song_tempo(project, cues):
    text = str(project.get("prompt") or "")
    explicit = re.search(r"(?i)(?:tempo|bpm)[^\d]{0,30}(\d{2,3})\s*(?:bpm)?", text)
    if explicit:
        return max(60, min(180, int(explicit.group(1))))
    # Two beats per planned line, clamped to a singable range. The old
    # four-beats-per-line formula turned 1.5 s spacing into 160 BPM
    # (rushed); a wide scene spacing must not drop to ~55 BPM either,
    # where the model stretches vowels and hums between lines.
    return max(95, min(120, round(120 / _median_gap(cues))))


def _generation_seconds(cues, duration):
    """Ask the model for the lyric span plus a tail, not the whole video.

    Filling a long video with a short lyric sheet invites repeats and
    invented outros; scenes after the song keep the faded accompaniment
    tail and the soundscape instead.
    """
    first = float(cues[0][0]["time_seconds"])
    last = float(cues[-1][0]["time_seconds"])
    line_seconds = max(1.2, min(4.0, _median_gap(cues)))
    span = max(0.0, last - first) + line_seconds
    words = sum(len(_tokens(c["text"])) for c, _ in cues)
    # Sung words land at roughly 1.8 words/second. Asking for far more
    # time than the lyrics need makes the model hum and mumble between
    # lines; scene timing is remapped to the real lyric intervals later.
    lyric_seconds = words / 1.8 + 3.0
    return max(10.0, min(float(duration), span + 3.0, lyric_seconds))


# Retry ladder: vary seed, tempo, accompaniment, steps, reference use,
# generation length and proper-name respelling variant. The model is
# trained on full songs, so takes ask for more time than the lyric span
# and verification trims any repeat/outro. Each batch is two takes from
# one model load; the worker keeps the model loaded across batches.
# Full-song phase is capped at MAX_FULL_BATCHES: after that, regenerating
# lines that already passed is pure waste, so repair goes per-line.
_ATTEMPTS = [
    {"seed": 42, "tempo_factor": 1.00, "steps": 8, "reference": False, "seconds": 24.0,
     "variant": 0, "accompaniment": "simple piano accompaniment"},
    {"seed": 1234, "tempo_factor": 1.08, "steps": 8, "reference": False, "seconds": 20.0,
     "variant": 1, "accompaniment": "soft acoustic accompaniment"},
    {"seed": 777, "tempo_factor": 0.95, "steps": 12, "reference": False, "seconds": 24.0,
     "variant": 2, "accompaniment": "simple piano accompaniment"},
    {"seed": 2026, "tempo_factor": 1.05, "steps": 8, "reference": True, "seconds": 20.0,
     "variant": 1, "accompaniment": "soft acoustic accompaniment"},
    {"seed": 99, "tempo_factor": 1.12, "steps": 8, "reference": False, "seconds": 18.0,
     "variant": 2, "accompaniment": "simple piano accompaniment"},
    {"seed": 31337, "tempo_factor": 1.00, "steps": 12, "reference": False, "seconds": 24.0,
     "variant": 1, "accompaniment": "soft acoustic accompaniment"},
]
# Per-line takes: one line sung twice in a short clip gives two chances
# per batch; verification picks the better rendition.
_LINE_SECONDS = 14.0


def _budget_seconds(settings):
    data = getattr(settings, "data", settings)
    value = data.get("song_time_budget_seconds") if isinstance(data, dict) else None
    try:
        return max(120.0, min(1800.0, float(value)))
    except (TypeError, ValueError):
        return DEFAULT_BUDGET_SECONDS


def _elapsed_text(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60}m{seconds % 60:02d}s" if seconds >= 60 else f"{seconds}s"


def _caption(profile_note, music_note, direction, accompaniment, hints=()):
    # Tag-style caption: the singing model responds to genre/instrument
    # tags, not long instructions, and a truncated instruction list
    # measurably degraded lyric clarity. Brief/character/UI direction
    # supplies the style; clarity tags are appended.
    style = (music_note or direction or "").split(".")[0].strip()[:140]
    parts = []
    if style:
        parts.append(style.rstrip(".") + ".")
    if profile_note:
        parts.append("Singer: " + profile_note[:90].rstrip(".") + ".")
    parts.append(
        "Clear solo vocal, simple memorable melody, steady beat, "
        + accompaniment + ", English lyrics sung clearly word by word.")
    for name, variant in hints:
        parts.append(f"Pronounce the name {name.title()} clearly as {variant}.")
    return " ".join(parts)[:500]


def _best_alignment(cues, result_paths, tmp, run, stop, english_segments, tag,
                    proper_names=None):
    """Best Whisper alignment across takes, with adaptive extra passes.

    Pass 1 is the raw mix keeping low-confidence words (singing scores
    low). Band-pass / loudness-normalised passes run only while no take
    is accepted yet, and stop as soon as one is: the old fixed
    3 filters x 2 confidence modes x 2 takes = 12 Whisper runs per batch
    cost more time than generating the takes. No lyric prompt is given
    to Whisper, so verification cannot force a match.
    Returns (recognition_available, best, best_result, stats).
    """
    started = time.monotonic()
    recognition_available = False
    best = None
    best_result = None
    passes_used = 0
    for name, audio_filter in (
            ("raw", None),
            ("bandpass", "highpass=f=120,lowpass=f=6500"),
            ("loudnorm", "highpass=f=100,loudnorm=I=-16:TP=-1.5,lowpass=f=7000")):
        for take_index, result in enumerate(result_paths):
            wav = tmp / f"recognition-{tag}-{take_index}-{name}.wav"
            command = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", result]
            if audio_filter:
                command += ["-af", audio_filter]
            run(command + ["-ac", "1", "-ar", "16000", wav], stop)
            words = english_segments(wav, include_low_confidence=True)
            passes_used += 1
            if words is None:
                continue
            recognition_available = True
            alignment = align_lyrics_scored(cues, words, proper_names)
            if alignment is None:
                continue
            alignment["pass"] = name + "+low"
            alignment["take"] = take_index
            if best is None or alignment["score"] > best["score"]:
                best, best_result = alignment, result
        if best is not None and best["accepted"]:
            break
    stats = {"whisper_passes": passes_used,
             "whisper_seconds": round(time.monotonic() - started, 1)}
    return recognition_available, best, best_result, stats


def _generate_take(python, script, runtime, tmp, run, stop, request):
    """One-shot generation (fallback when the persistent worker fails)."""
    req = tmp / "request.json"
    req.write_text(json.dumps(request))
    run([python, script, req], stop, {**os.environ, "ACESTEP_LM_BACKEND": "mlx",
                                      "ACESTEP_CHECKPOINTS_DIR": str(runtime / "checkpoints")})
    data = json.loads((tmp / "result.json").read_text())
    return [Path(path) for path in data.get("paths") or [data["path"]]]


class _SingWorker:
    """ACE-Step subprocess kept alive across batches for one song.

    The one-shot script reloads the singing model for every batch; with
    several batches that reload rivalled generation time. The worker
    loads once, answers one JSON request per line, and is always
    terminated before prepare_song returns so its memory is freed for
    the video model. Falls back to one-shot generation if the worker
    cannot start or dies before its first result.
    """

    def __init__(self, python, script, runtime, tmp, run, stop):
        self.python, self.script, self.runtime = python, script, runtime
        self.tmp, self.run, self.stop = tmp, run, stop
        self.process = None
        self.succeeded = False
        self.fallback = False
        self._errors = None

    def _start(self):
        self._errors = open(self.tmp / "ace-worker.log", "wb")
        env = {**os.environ, "ACESTEP_LM_BACKEND": "mlx",
               "ACESTEP_CHECKPOINTS_DIR": str(self.runtime / "checkpoints")}
        self.process = subprocess.Popen(
            [str(self.python), str(self.script), "--serve"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=self._errors, text=True, env=env,
            start_new_session=True)

    def generate(self, request):
        if self.fallback:
            return _generate_take(self.python, self.script, self.runtime,
                                  self.tmp, self.run, self.stop, request)
        try:
            if self.process is None:
                self._start()
            self.process.stdin.write(json.dumps(request) + "\n")
            self.process.stdin.flush()
            line = self._readline()
            data = json.loads(line)
            if data.get("error"):
                raise RuntimeError(str(data["error"])[:900])
            paths = [Path(path) for path in data.get("paths") or [data["path"]]]
            self.succeeded = True
            return paths
        except InterruptedError:
            raise
        except Exception:
            self.close()
            if self.succeeded:
                raise
            # Worker never produced a result (startup/protocol failure):
            # one-shot generation is the previously proven path.
            self.fallback = True
            return _generate_take(self.python, self.script, self.runtime,
                                  self.tmp, self.run, self.stop, request)

    def _readline(self):
        import select
        buffer = ""
        while True:
            if self.stop is not None and self.stop.is_set():
                raise InterruptedError("Production stopped.")
            if self.process.poll() is not None:
                raise RuntimeError("Singing worker exited.")
            ready, _, _ = select.select([self.process.stdout], [], [], 0.5)
            if not ready:
                continue
            chunk = os.read(self.process.stdout.fileno(), 65536).decode(
                "utf-8", "replace")
            if not chunk:
                raise RuntimeError("Singing worker closed its output.")
            buffer += chunk
            if "\n" in buffer:
                return buffer.split("\n", 1)[0]

    def close(self):
        process, self.process = self.process, None
        if process is not None:
            for stream in (process.stdin, process.stdout):
                try:
                    if stream:
                        stream.close()
                except OSError:
                    pass
            if process.poll() is None:
                import signal
                try:
                    os.killpg(process.pid, signal.SIGTERM)
                    process.wait(timeout=5)
                except Exception:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait(timeout=5)
                    except Exception:
                        pass
        if self._errors is not None:
            try:
                self._errors.close()
            except OSError:
                pass
            self._errors = None


def _line_cache_dir():
    folder = DATA_DIR / "song-line-cache"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    return folder


def _line_cache_key(line_text, caption_base, bpm, speaker):
    payload = json.dumps({
        "line": " ".join(_tokens(line_text)), "caption": caption_base,
        "bpm": int(bpm), "speaker": str(speaker or "").casefold(),
    }, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()[:32]


def _cache_read(key):
    folder = _line_cache_dir()
    clip, meta = folder / f"{key}.wav", folder / f"{key}.json"
    if not clip.is_file() or not meta.is_file():
        return None
    try:
        data = json.loads(meta.read_text())
        begin, end = float(data["begin"]), float(data["end"])
        if not 0 <= begin < end:
            return None
        return {"clip": clip, "begin": begin, "end": end,
                "score": float(data.get("score") or 0),
                "transcript": str(data.get("transcript") or "")}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _cache_write(key, clip_source, begin, end, score, transcript):
    folder = _line_cache_dir()
    clip = folder / f"{key}.wav"
    shutil.copyfile(clip_source, clip)
    (folder / f"{key}.json").write_text(json.dumps({
        "begin": begin, "end": end, "score": score,
        "transcript": transcript}))
    return {"clip": clip, "begin": begin, "end": end,
            "score": score, "transcript": transcript}


def prepare_song(project, root, settings, stop, progress=None):
    from tara.video_production import schedule, speech_manifest, run, check_stop
    from tara.video_speech_review import _english_segments
    manifest = speech_manifest(project)
    plan = manifest.get("story_plan") or {}
    cues = sorted([(dict(c), True) for c in plan.get("dialogues", []) if manifest.get("lip_synced_requested")]
                  + [(dict(c), False) for c in plan.get("narration", []) if manifest.get("narration_requested")],
                  key=lambda item: float(item[0]["time_seconds"]))
    if not cues:
        return project, schedule(project), False
    languages = [str(l.get("code", "")).lower() for l in manifest.get("video_languages", [])]
    if languages and any(code != "en" for code in languages):
        raise ValueError("Song alignment currently supports English. Choose English or use a recorded performance.")
    speakers = {str(c.get("speaker") or "Narrator").casefold() if visible else "narrator" for c, visible in cues}
    if len(speakers) > 1:
        raise ValueError("Song performance currently supports one singer per video.")
    python = runtime_python()
    if not python.is_file():
        raise ValueError("Install the ACE-Step singing runtime with scripts/install_singing_macos.sh.")
    runtime = python.parents[2]
    script = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "scripts" / "tara-sing-ace.py"
    folder = Path(root) / "speech"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    fps = int(project["frame_rate"])
    old_duration = float(project["target_duration"])
    duration = max(10.0, old_duration) if manifest.get("auto_duration") else old_duration
    timeline_scenes = schedule(project)
    from tara.vocal_performance import performance_direction
    _, direction = performance_direction(manifest)
    bpm = _song_tempo(project, cues)
    generate_seconds = _generation_seconds(cues, duration)
    profiles = {str(p.get("name", "")).casefold(): p for p in manifest.get("character_profiles", [])}
    profile_note = ""
    if cues[0][1]:
        profile = profiles.get(str(cues[0][0].get("speaker", "")).casefold(), {})
        profile_note = str(profile.get("voice_description") or "").strip()[:100]
    music_note = _song_section(project.get("prompt"))[:180]
    reference = None
    if cues[0][1]:
        ref_id = profiles.get(str(cues[0][0].get("speaker", "")).casefold(), {}).get("voice_reference_video_id")
        if ref_id:
            from tara.character_references import reference_path
            ref = reference_path(ref_id, "voice.wav")
            if ref.is_file():
                reference = str(ref)
    names = _proper_names(cues, [p.get("name") for p in profiles.values()])
    caption_base = _caption(profile_note, music_note, direction,
                            "simple piano accompaniment")
    speaker = str(cues[0][0].get("speaker") or "")
    line_keys = [_line_cache_key(cue["text"], caption_base, bpm, speaker)
                 for cue, _ in cues]
    cached = [_cache_read(key) for key in line_keys]
    budget = _budget_seconds(settings)
    started = time.monotonic()
    attempts_log = []
    batch_costs = []

    def elapsed():
        return time.monotonic() - started

    def report(message):
        if progress is not None:
            try:
                progress(message)
            except Exception:
                pass

    def log_attempt(entry):
        entry["elapsed_seconds"] = round(elapsed(), 1)
        attempts_log.append(entry)
        (folder / "song-attempts.json").write_text(
            json.dumps(attempts_log, indent=2))

    def budget_left_for_batch():
        if not batch_costs:
            return elapsed() < budget
        estimate = sum(batch_costs) / len(batch_costs)
        return elapsed() + 0.7 * estimate <= budget

    def make_lyrics(variant, only_line=None):
        # One verse per continuous lyric run; splitting every line into
        # its own [Verse] made the model sing line one, then hum.
        lines = [cues[only_line]] if only_line is not None else cues
        verses, previous_at, hints = [], None, []
        for cue, _visible in lines:
            text, line_hints = _respell_line(cue["text"], names, variant)
            hints.extend(h for h in line_hints if h not in hints)
            at = float(cue["time_seconds"])
            if only_line is not None:
                verses = [[text.strip(), text.strip()]]
                break
            if previous_at is None or at - previous_at > 6.0 or len(verses[-1]) >= 8:
                verses.append([])
            verses[-1].append(text.strip())
            previous_at = at
        lyrics = "\n\n".join("[Verse " + str(i + 1) + "]\n" + "\n".join(v)
                              for i, v in enumerate(verses))
        return lyrics, hints

    if len(make_lyrics(0)[0]) > 4000:
        raise ValueError("The song exceeds the singing model's lyric limit.")

    import tempfile
    best = None  # (score, result_path_copy, alignment, attempt)
    alignment = None
    intervals = None
    with tempfile.TemporaryDirectory(prefix="song-", dir=folder) as tmp:
        tmp = Path(tmp)
        worker = _SingWorker(python, script, runtime, tmp, run, stop)
        try:
            def generate_and_verify(attempt, lyrics, hints, seconds,
                                    verify_cues, tag, line_index=None):
                check_stop(stop)
                attempt_bpm = max(50, min(180, round(bpm * attempt["tempo_factor"])))
                caption = _caption(profile_note, music_note, direction,
                                   attempt["accompaniment"], hints)
                request = {"root": str(runtime), "output_dir": str(tmp),
                           "result": str(tmp / "result.json"),
                           "caption": caption, "lyrics": lyrics,
                           "language": "en", "bpm": attempt_bpm,
                           "timesignature": "4",
                           "inference_steps": attempt["steps"],
                           "thinking": False, "batch_size": 2,
                           "duration": seconds, "seed": attempt["seed"],
                           "reference_audio": reference if attempt["reference"] else None}
                batch_started = time.monotonic()
                result_paths = worker.generate(request)
                generation_seconds = time.monotonic() - batch_started
                available, attempt_best, attempt_result, stats = _best_alignment(
                    verify_cues, result_paths, tmp, run, stop,
                    _english_segments, tag, names)
                batch_costs.append(time.monotonic() - batch_started)
                if not available:
                    raise ValueError("Install Whisper base English to align the sung lyrics.")
                entry = {"seed": attempt["seed"], "bpm": attempt_bpm,
                         "steps": attempt["steps"],
                         "take": attempt_best.get("take") if attempt_best else None,
                         "reference": bool(reference and attempt["reference"]),
                         "accompaniment": attempt["accompaniment"],
                         "variant": attempt.get("variant", 0),
                         "generate_seconds": seconds,
                         "generation_wall_seconds": round(generation_seconds, 1),
                         **stats,
                         "score": attempt_best["score"] if attempt_best else 0.0,
                         "line_scores": attempt_best["line_scores"] if attempt_best else [],
                         "unmatched": attempt_best["unmatched"] if attempt_best else [],
                         "transcript": attempt_best["transcript"] if attempt_best else "",
                         "pass": attempt_best.get("pass") if attempt_best else None,
                         "interval_problems": full_take_interval_problems(attempt_best),
                         "accepted": _full_take_accepted(attempt_best)}
                if line_index is not None:
                    entry["line"] = line_index
                log_attempt(entry)
                return attempt_best, attempt_result

            def cut_clip(source, begin, end, dest):
                trim_start = max(0.0, begin - 0.25)
                clip_seconds = (end - trim_start) + 0.35
                run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", source,
                     "-af", f"atrim=start={trim_start:.3f}:end={trim_start + clip_seconds:.3f},"
                            f"asetpts=PTS-STARTPTS,"
                            f"afade=t=out:st={max(0.0, clip_seconds - 0.5):.3f}:d=0.5",
                     "-ar", "48000", "-ac", "1", dest], stop)
                return {"clip": dest, "begin": begin - trim_start,
                        "end": end - trim_start}

            def assemble(clips):
                """Place verified line clips at planned cue times and mix.

                Lines are scheduled with a phrase gap on the beat grid
                and are never clamped backwards over the previous line;
                if they cannot fit, this fails clearly instead of
                producing overlapping singing.
                """
                from tara.visual_quality import fit_schedule, schedule_lines
                nonlocal duration
                try:
                    schedule, tempo = fit_schedule(
                        [cue for cue, _visible in cues], clips, duration,
                        min_gap=0.35, beat_seconds=60.0 / bpm)
                except ValueError:
                    # Preserve the poem's phrasing: extend the video a
                    # little (at most 50%) rather than overlapping or
                    # rushing lines.  Scene timing is remapped to the
                    # new duration below.
                    needed = schedule_lines(
                        [cue for cue, _visible in cues], clips,
                        duration * 2, min_gap=0.35)
                    required = needed[-1][2] + 0.35
                    if required > max(duration * 1.5, duration + 6):
                        raise ValueError(
                            f"The sung lines need {required:.1f}s "
                            f"for a {duration:.1f}s video; request a "
                            "longer video. Lines were not overlapped.")
                    duration = math.ceil(required * 2) / 2
                    schedule, tempo = fit_schedule(
                        [cue for cue, _visible in cues], clips, duration,
                        min_gap=0.35, beat_seconds=60.0 / bpm)
                placed, line_intervals = [], []
                for i, ((cue, _visible), info) in enumerate(zip(cues, clips)):
                    place_at = schedule[i][0]
                    clip = tmp / f"placed-{i}.wav"
                    tempo_filter = (f"atempo={tempo:.4f}," if tempo > 1.01
                                    else "")
                    run(["ffmpeg", "-nostdin", "-v", "error", "-y",
                         "-i", info["clip"],
                         "-af", f"{tempo_filter}adelay={round(place_at * 1000)}:all=1,apad",
                         "-t", str(duration), "-ar", "48000", "-ac", "1", clip],
                        stop)
                    placed.append(clip)
                    line_intervals.append((schedule[i][1], schedule[i][2]))
                inputs, filters = [], []
                for i, clip in enumerate(placed):
                    inputs += ["-i", clip]
                    filters.append(f"[{i}:a]")
                mix_filter = "".join(filters) + \
                    f"amix=inputs={len(placed)}:normalize=0,alimiter=limit=0.95,apad"
                for name in (["mix.wav", "dialogue.wav"] if cues[0][1] else ["mix.wav"]):
                    run(["ffmpeg", "-nostdin", "-v", "error", "-y"] + inputs +
                        ["-filter_complex", mix_filter, "-t", str(duration),
                         "-ar", "48000", "-ac", "1", folder / name], stop)
                return line_intervals

            cached_count = sum(1 for item in cached if item)
            if cached_count == len(cues):
                report(f"Singing · all {len(cues)} lines from cache · "
                       f"elapsed {_elapsed_text(elapsed())}")
                intervals = assemble(cached)
                alignment = {"score": round(
                                 sum(c["score"] for c in cached) / len(cached), 4),
                             "line_scores": [c["score"] for c in cached],
                             "transcript": " | ".join(c["transcript"] for c in cached)}
            else:
                # Full-song phase, capped: two batches (four takes). The
                # first accepted take wins; no chasing a stronger score.
                # Skipped when most lines are already cached.
                if cached_count * 2 < len(cues):
                    for attempt_index in range(MAX_FULL_BATCHES):
                        if attempt_index and not budget_left_for_batch():
                            report(f"Singing · time budget reached, repairing "
                                   f"failed lines only · elapsed "
                                   f"{_elapsed_text(elapsed())}")
                            break
                        attempt = _ATTEMPTS[attempt_index]
                        report(f"Singing · full take batch "
                               f"{attempt_index + 1}/{MAX_FULL_BATCHES} · "
                               f"elapsed {_elapsed_text(elapsed())} of "
                               f"{_elapsed_text(budget)} budget")
                        lyrics, hints = make_lyrics(attempt["variant"])
                        attempt_best, attempt_result = generate_and_verify(
                            attempt, lyrics, hints,
                            max(generate_seconds, attempt["seconds"]),
                            cues, "song")
                        if attempt_best is not None and (
                                best is None or attempt_best["score"] > best[0]):
                            kept = folder / "best-song-take.wav"
                            shutil.copyfile(attempt_result, kept)
                            best = (attempt_best["score"], kept,
                                    attempt_best, attempt)
                        if attempt_best is not None:
                            report(f"Singing · batch {attempt_index + 1} scored "
                                   f"{attempt_best['score']:.2f} lines "
                                   f"{attempt_best['line_scores']} · elapsed "
                                   f"{_elapsed_text(elapsed())}")
                        if _full_take_accepted(attempt_best):
                            break
                        if (attempt_best is not None
                                and attempt_best["accepted"]):
                            report(f"Singing · batch {attempt_index + 1} "
                                   "lines overlap or lack a phrase gap "
                                   f"({'; '.join(full_take_interval_problems(attempt_best))}); "
                                   "not accepting the full take, "
                                   "repairing per line instead")
                        # A close take with only a minority of lines
                        # failing is repaired per-line immediately;
                        # another full batch would regenerate the lines
                        # that already passed.
                        if best is not None and best[0] >= 0.70 and len(
                                _failed_lines(best[2], cues)) <= max(
                                1, len(cues) // 2):
                            break
                if best is not None and _full_take_accepted(best[2]):
                    _, result, alignment, _attempt = best
                    intervals = alignment["intervals"]
                    trim_start = max(0.0, alignment["first_word_at"] - 0.25)
                    span_end = intervals[-1][1] - trim_start
                    tempo = 1.0
                    if span_end + 0.15 > duration:
                        tempo = span_end / max(1.0, duration - 0.3)
                        if tempo > 1.3:
                            raise ValueError(
                                "The sung lyrics exceed the requested video duration "
                                f"({span_end:.1f}s sung for a {duration:.0f}s video).")
                    planned_first = float(cues[0][0]["time_seconds"])
                    scaled = [((begin - trim_start) / tempo,
                               (end - trim_start) / tempo)
                              for begin, end in intervals]
                    delay = max(0.0, min(planned_first - scaled[0][0],
                                         duration - 0.15 - scaled[-1][1]))
                    intervals = [(begin + delay, end + delay)
                                 for begin, end in scaled]
                    filters = []
                    if trim_start:
                        filters.append(f"atrim=start={trim_start:.3f},asetpts=PTS-STARTPTS")
                    if tempo > 1.01:
                        filters.append(f"atempo={tempo:.4f}")
                    if delay > 0.01:
                        filters.append(f"adelay={round(delay * 1000)}:all=1")
                    if alignment["extra_after"]:
                        fade_at = max(0.0, (alignment["last_word_end"] - trim_start)
                                      / tempo + delay + 0.35)
                        filters.append(f"afade=t=out:st={fade_at:.3f}:d=0.8")
                        filters.append(f"atrim=end={fade_at + 0.85:.3f},asetpts=PTS-STARTPTS")
                    filters.append("apad")
                    for name in (["mix.wav", "dialogue.wav"] if cues[0][1] else ["mix.wav"]):
                        run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", result,
                             "-af", ",".join(filters), "-t", str(duration),
                             "-ar", "48000", "-ac", "1", folder / name], stop)
                    # Cache every line of the accepted take for future runs.
                    for i, (begin, end) in enumerate(alignment["intervals"]):
                        info = cut_clip(result, begin, end, tmp / f"cache-{i}.wav")
                        _cache_write(line_keys[i], info["clip"], info["begin"],
                                     info["end"],
                                     alignment["line_scores"][i],
                                     alignment["transcript"])
                else:
                    # Per-line repair: reuse passing lines from the best
                    # take and cached lines; regenerate only failed lines.
                    failed = _failed_lines(best[2] if best else None, cues)
                    clips = [None] * len(cues)
                    line_results = {}
                    for i in range(len(cues)):
                        if i in failed:
                            continue
                        begin, end = best[2]["intervals"][i]
                        info = cut_clip(best[1], begin, end, tmp / f"line-{i}.wav")
                        clips[i] = _cache_write(
                            line_keys[i], info["clip"], info["begin"],
                            info["end"], best[2]["line_scores"][i],
                            best[2]["transcript"])
                        line_results[i] = (best[2]["line_scores"][i],
                                           best[2]["transcript"])
                    report(f"Singing · {len(cues) - len(failed)}/{len(cues)} "
                           f"lines passed; repairing line(s) "
                           f"{[i + 1 for i in failed]} only · elapsed "
                           f"{_elapsed_text(elapsed())}")
                    accompaniment = (best[3]["accompaniment"] if best
                                     else "simple piano accompaniment")
                    failures = []
                    for i in failed:
                        if cached[i]:
                            clips[i] = cached[i]
                            line_results[i] = (cached[i]["score"],
                                               cached[i]["transcript"])
                            log_attempt({"line": i, "cached": True,
                                         "score": cached[i]["score"],
                                         "line_scores": [cached[i]["score"]],
                                         "transcript": cached[i]["transcript"],
                                         "accepted": True})
                            continue
                        cue, visible = cues[i]
                        has_name = bool(names & set(_tokens(cue["text"])))
                        variants = [1, 2, 0] if has_name else [0, 1, 2]
                        line_best, line_result, scores = None, None, []
                        for attempt_index in range(MAX_LINE_BATCHES):
                            if not budget_left_for_batch():
                                failures.append((i, line_best))
                                break
                            base = _ATTEMPTS[attempt_index]
                            attempt = {**base,
                                       "seed": base["seed"] + i * 101,
                                       "tempo_factor": (1.0, 1.05, 0.95)[attempt_index],
                                       "variant": variants[attempt_index],
                                       "accompaniment": accompaniment,
                                       "reference": attempt_index == 2}
                            report(f"Singing · line {i + 1}/{len(cues)} "
                                   f"attempt {attempt_index + 1}/{MAX_LINE_BATCHES} "
                                   f"· elapsed {_elapsed_text(elapsed())} of "
                                   f"{_elapsed_text(budget)} budget")
                            lyrics, hints = make_lyrics(attempt["variant"],
                                                        only_line=i)
                            attempt_best, attempt_result = generate_and_verify(
                                attempt, lyrics, hints, _LINE_SECONDS,
                                [(cue, visible)], f"line{i}", line_index=i)
                            score = attempt_best["score"] if attempt_best else 0.0
                            scores.append(score)
                            if attempt_best is not None and (
                                    line_best is None
                                    or score > line_best["score"]):
                                line_best, line_result = attempt_best, attempt_result
                            if line_best is not None and line_best["accepted"]:
                                break
                            # Plateau: two flat, weak attempts on a line
                            # without a name to respell will not be saved
                            # by a third; fail fast instead of burning time.
                            if (attempt_index == 1 and not has_name
                                    and max(scores) < 0.45
                                    and scores[1] <= scores[0] + 0.03):
                                break
                        else:
                            failures.append((i, line_best))
                        if line_best is not None and line_best["accepted"]:
                            begin, end = line_best["intervals"][0]
                            info = cut_clip(line_result, begin, end,
                                            tmp / f"line-{i}.wav")
                            clips[i] = _cache_write(
                                line_keys[i], info["clip"], info["begin"],
                                info["end"], line_best["line_scores"][0],
                                line_best["transcript"])
                            line_results[i] = (line_best["line_scores"][0],
                                               line_best["transcript"])
                            if failures and failures[-1][0] == i:
                                failures.pop()
                        elif not failures or failures[-1][0] != i:
                            failures.append((i, line_best))
                    if all(clips):
                        intervals = assemble(clips)
                        alignment = {
                            "score": round(sum(line_results[i][0]
                                               for i in range(len(cues)))
                                           / len(cues), 4),
                            "line_scores": [line_results[i][0]
                                            for i in range(len(cues))],
                            "transcript": " | ".join(line_results[i][1]
                                                      for i in range(len(cues)))}
                    else:
                        detail = "; ".join(
                            f"line {i + 1} best "
                            f"{best_line['score']:.2f} heard "
                            f"\"{best_line['transcript'][:120]}\""
                            if best_line else f"line {i + 1} not attempted "
                                              f"(time budget)"
                            for i, best_line in failures)
                        kept = sum(1 for clip in clips if clip)
                        raise ValueError(
                            "The singing model did not reproduce all requested "
                            f"lyrics clearly after {len(attempts_log)} batches "
                            f"in {_elapsed_text(elapsed())} (budget "
                            f"{_elapsed_text(budget)}); no missing or wrong "
                            f"line was accepted. {detail}. {kept} accepted "
                            "line(s) are cached, so a retry only regenerates "
                            "the failed line(s). Per-batch transcripts are "
                            "in speech/song-attempts.json.")
        finally:
            worker.close()
    timeline = timeline_scenes
    # Map shot boundaries between actual lyric intervals, preserving shot order.
    import bisect
    original = [float(c["time_seconds"]) for c, _ in cues]
    total = round(duration * fps)
    edges = [0]
    for scene in timeline[:-1]:
        boundary = scene["end"] / fps
        i = bisect.bisect_left(original, boundary)
        low = intervals[i-1][1] if i else 0
        high = intervals[i][0] if i < len(intervals) else duration
        fraction = boundary / old_duration
        candidate = round(max(low, min(high, fraction * duration)) * fps)
        edges.append(max(edges[-1]+1, min(total-(len(timeline)-len(edges)), candidate)))
    edges.append(total)
    for i, scene in enumerate(timeline):
        scene.update(start=edges[i], end=edges[i+1], part=0, parts=1)
    timed = {True: [], False: []}
    for (cue, visible), (start, end) in zip(cues, intervals):
        timed[visible].append({**cue, "time_seconds": start})
    timing = {"scenes": [{k: s[k] for k in ("start", "end", "shot", "part", "parts")} for s in timeline],
              "dialogues": timed[True], "narration": timed[False],
              "dialogue_intervals": [list(t) for t, (_, visible) in zip(intervals, cues) if visible],
              "song_verification": {"score": alignment["score"],
                                    "line_scores": alignment["line_scores"],
                                    "transcript": alignment["transcript"],
                                    "attempts": len(attempts_log),
                                    "elapsed_seconds": round(elapsed(), 1),
                                    "budget_seconds": budget}}
    updated = {**project["manifest"], "production_timing": timing}
    return {**project, "target_duration": duration, "manifest": updated}, timeline, True
