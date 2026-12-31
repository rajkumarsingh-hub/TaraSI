"""Build FINAL: approved v4 visuals (stream copy, unchanged) + new
activeness-matched score. Loudnorm two-pass -14 LUFS / TP -1."""
import json, os, re, subprocess, sys, wave
import numpy as np

FINAL = os.path.expanduser("~/workspace/drawn-to-growth/focus1-final")
V4 = os.path.expanduser("~/workspace/drawn-to-growth/focus1-v4")
sys.path.insert(0, os.path.join(FINAL, "work"))
sys.path.insert(0, os.path.join(V4, "work"))
import audio_final, scene  # scene only for EVENTS timing

SLUG = "02-looking-sideways"

def sh(cmd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(cmd + "\n" + r.stderr[-2500:])
    return r

mix = audio_final.mix(scene.EVENTS)
wav = os.path.join(FINAL, "work", SLUG + "_final.wav")
with wave.open(wav, "wb") as w:
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(audio_final.SR)
    w.writeframes((np.clip(mix, -1, 1) * 32767).astype(np.int16).tobytes())
print("wav peak", float(np.max(np.abs(mix))))

r = subprocess.run(["ffmpeg", "-i", wav, "-af",
                    "loudnorm=I=-13.5:TP=-1.6:LRA=11:print_format=json",
                    "-f", "null", "-"], capture_output=True, text=True)
stats = json.loads(re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S).group(0))
print("loudnorm in:", stats["input_i"], "TP", stats["input_tp"], "LRA", stats["input_lra"])
norm = os.path.join(FINAL, "work", SLUG + "_final_norm.wav")
af = (f"loudnorm=I=-13.5:TP=-1.6:LRA=11:measured_I={stats['input_i']}"
      f":measured_TP={stats['input_tp']}:measured_LRA={stats['input_lra']}"
      f":measured_thresh={stats['input_thresh']}:offset={stats['target_offset']}:linear=true")
sh(f"ffmpeg -y -v error -i {wav} -af '{af}' -ar 48000 {norm}")

silent = os.path.join(V4, "work", SLUG + "_silent.mp4")
master = os.path.join(FINAL, SLUG + "_master.mp4")
sh(f"ffmpeg -y -v error -i {silent} -i {norm} -c:v copy -c:a aac -b:a 192k "
   f"-shortest -movflags +faststart {master}")
review = os.path.join(FINAL, SLUG + "_review540.mp4")
sh(f"ffmpeg -y -v error -i {master} -vf scale=540:960 -c:v libx264 -preset fast "
   f"-crf 25 -c:a aac -b:a 128k -movflags +faststart {review}")
print("master", os.path.getsize(master), "review", os.path.getsize(review))
