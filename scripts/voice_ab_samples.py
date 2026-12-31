"""Generate Tara's own narration A/B samples for Raj's verdict.

Same line, both channel styles, English and Hindi. Each sample goes
through the production clarity chain and two-pass loudnorm to
-14 LUFS / -1.5 dBTP, and is measured (loudness, true peak, duration,
Whisper WER when a model for the language is installed). Run on the
Mac after importing both references; nothing becomes the default
until Raj approves these samples.
"""
import argparse
import difflib
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tara.audio_mix import clarity_filter, loudnorm_filter, loudnorm_measure_filter, parse_loudnorm_measurement
from tara.narration_reference import synthesize_preset_narration
from tara.voice import ffmpeg_executable

LINES = {
    "en": ("Welcome back. Today we will see, step by step, how a clear "
           "voice makes every story easy to follow."),
    "hi": ("वापस स्वागत है। आज हम कदम-दर-कदम देखेंगे कि साफ़ आवाज़ "
           "हर कहानी को समझना कितना आसान बना देती है।"),
}
PRESETS = ("deep_narrator", "energetic_hindi")


def run(command):
    subprocess.run(command, check=True, capture_output=True, text=True, timeout=600)


def measure(ffmpeg, path):
    probe = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(path), "-af", loudnorm_measure_filter(),
         "-f", "null", "-"], capture_output=True, text=True, timeout=120)
    data = parse_loudnorm_measurement(probe.stderr) or {}
    return {"lufs": float(data["input_i"]) if data else None,
            "true_peak_dbtp": float(data["input_tp"]) if data else None}


def wer(path, expected, language):
    try:
        import numpy as np
        from tara.scene_audio import _words
        from tara.video_speech_review import speech_model
        model, ffmpeg = speech_model(language), ffmpeg_executable()
        if not model or not ffmpeg:
            return None, ""
        raw = subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-i", str(path),
                              "-f", "f32le", "-ar", "16000", "-ac", "1", "-"],
                             capture_output=True, check=True, timeout=120).stdout
        segments, _ = model.transcribe(
            np.frombuffer(raw, dtype=np.float32), language=language, beam_size=5,
            temperature=0, condition_on_previous_text=False, vad_filter=False)
        heard = " ".join(s.text.strip() for s in segments).strip()
        ratio = difflib.SequenceMatcher(
            None, _words(expected).split(), _words(heard).split()).ratio()
        return round(1 - ratio, 3), heard
    except Exception as exc:  # measurement must never hide the sample
        return None, f"WER unavailable: {exc}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="voice-ab-samples")
    args = parser.parse_args()
    ffmpeg = ffmpeg_executable()
    if not ffmpeg:
        raise SystemExit("FFmpeg is required.")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    report = {}
    for preset in PRESETS:
        for language, line in LINES.items():
            name = f"{preset}-{language}"
            raw, final = out / f"{name}-raw.wav", out / f"{name}.wav"
            print(f"Generating {name}…", flush=True)
            synthesize_preset_narration(preset, line, raw, run, language=language)
            # Clarity first, measure, then two-pass loudnorm on the
            # clarified signal (same order as a published export).
            clarified = out / f"{name}-clarified.wav"
            run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(raw),
                 "-af", f"aresample=48000,{clarity_filter(preset)}",
                 "-ar", "48000", "-ac", "1", str(clarified)])
            measured = measure(ffmpeg, clarified)
            probe = subprocess.run(
                [ffmpeg, "-hide_banner", "-i", str(clarified), "-af",
                 loudnorm_measure_filter(), "-f", "null", "-"],
                capture_output=True, text=True, timeout=120)
            run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(clarified),
                 "-af", loudnorm_filter(parse_loudnorm_measurement(probe.stderr)),
                 "-ar", "48000", "-ac", "2", str(final)])
            error, heard = wer(final, line, language)
            report[name] = {"file": str(final), "line": line,
                            "before_loudnorm": measured,
                            "after_loudnorm": measure(ffmpeg, final),
                            "wer": error, "heard": heard}
            print(json.dumps({name: report[name]}, ensure_ascii=False), flush=True)
    (out / "measurements.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Samples + measurements in {out}/")


if __name__ == "__main__":
    main()
