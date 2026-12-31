"""Render focus1 master (1080x1920@30) + review540 + poster.
Frames rendered in parallel (4 workers), piped to ffmpeg. Audio loudnorm -14 LUFS.
Usage: python3 render.py [outdir]
"""
import io, os, subprocess, sys, wave
import numpy as np
from multiprocessing import Pool

ROOT = os.path.expanduser("~/workspace/drawn-to-growth/next4/04-nothing-grew")
WORK = os.path.join(ROOT, "work")
sys.path.insert(0, WORK)
SLUG = "04-nothing-grew"

def _frame_bytes(i):
    import scene
    img = scene.frame(i / 30.0)
    return img.tobytes()

def sh(cmd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(cmd + "\n" + r.stderr[-2500:])
    return r

def main(outdir):
    import scene, audio
    os.makedirs(outdir, exist_ok=True)
    n = int(scene.DUR * 30)
    # --- audio ---
    mix = audio.mix(scene.EVENTS, scene.DUR)
    wav = os.path.join(WORK, SLUG + ".wav")
    with wave.open(wav, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(audio.SR)
        w.writeframes((np.clip(mix, -1, 1) * 32767).astype(np.int16).tobytes())
    # loudnorm measure then apply (two-pass, -14 LUFS, TP -1)
    import json, re
    r = subprocess.run(["ffmpeg", "-i", wav, "-af",
                        "loudnorm=I=-14:TP=-1:LRA=11:print_format=json",
                        "-f", "null", "-"], capture_output=True, text=True)
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", r.stderr, re.S)
    stats = json.loads(m.group(0))
    print("loudnorm in:", stats["input_i"], "TP", stats["input_tp"], flush=True)
    norm_wav = os.path.join(WORK, SLUG + "_norm.wav")
    af = (f"loudnorm=I=-14:TP=-1:LRA=11:measured_I={stats['input_i']}"
          f":measured_TP={stats['input_tp']}:measured_LRA={stats['input_lra']}"
          f":measured_thresh={stats['input_thresh']}:offset={stats['target_offset']}:linear=true")
    sh(f"ffmpeg -y -v error -i {wav} -af '{af}' -ar 48000 {norm_wav}")
    # --- video frames -> silent master ---
    silent = os.path.join(WORK, SLUG + "_silent.mp4")
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", "1080x1920", "-r", "30", "-i", "-",
         "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-threads", "2",
         "-pix_fmt", "yuv420p", "-movflags", "+faststart", silent],
        stdin=subprocess.PIPE)
    with Pool(3) as pool:
        for i, b in enumerate(pool.imap(_frame_bytes, range(n), chunksize=3)):
            proc.stdin.write(b)
            if i % 150 == 0:
                print("frame", i, "/", n, flush=True)
    proc.stdin.close(); proc.wait()
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg frame encode failed")
    master = os.path.join(outdir, SLUG + "_master.mp4")
    sh(f"ffmpeg -y -v error -i {silent} -i {norm_wav} -c:v copy -c:a aac -b:a 192k "
       f"-shortest -movflags +faststart {master}")
    review = os.path.join(outdir, SLUG + "_review540.mp4")
    sh(f"ffmpeg -y -v error -i {master} -vf scale=540:960 -c:v libx264 -preset fast "
       f"-crf 25 -c:a aac -b:a 128k -movflags +faststart {review}")
    print("master", master, os.path.getsize(master))
    print("review", review, os.path.getsize(review))
    # --- poster: hook frame + poster text ---
    from PIL import Image, ImageDraw
    import engine
    scene.POSTER = True
    img = scene.frame(35.8)  # tableau: flower + grey watering new seed, no HUD
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle([0, 0, 1080, 400], fill=(4, 6, 12, 255))
    d.rectangle([0, 1620, 1080, 1920], fill=(4, 6, 12, 255))
    f1 = engine.font(118, "ExtraBold"); f2 = engine.font(118, "ExtraBold")
    # draw at final res (engine.font is supersampled; scale down via resize trick)
    big = Image.new("RGBA", (1080*2, 400*2), (0, 0, 0, 0))
    bd = ImageDraw.Draw(big)
    fb = engine.font(118 * 2 / engine.SS, "ExtraBold")
    bd.text((1080, 140), "ROOTS BEFORE", font=fb, fill=(248, 250, 253, 255), anchor="mm")
    bd.text((1080, 385), "RESULTS", font=fb, fill=scene.GREEN_TXT + (255,), anchor="mm")
    img.paste(big.resize((1080, 400), Image.LANCZOS), (0, 0),
              big.resize((1080, 400), Image.LANCZOS))
    bot = Image.new("RGBA", (1080*2, 300*2), (0, 0, 0, 0))
    bd2 = ImageDraw.Draw(bot)
    fb2 = engine.font(54 * 2 / engine.SS, "Bold")
    bd2.text((1080, 210), "TINY STORIES. BIG MOTIVATION.", font=fb2,
             fill=(214, 224, 240, 255), anchor="mm")
    bd2.text((1080, 360), "DRAWN TO GROWTH", font=engine.font(44 * 2 / engine.SS, "Bold"),
             fill=engine.MUTED + (255,), anchor="mm")
    img.paste(bot.resize((1080, 300), Image.LANCZOS), (0, 1620),
              bot.resize((1080, 300), Image.LANCZOS))
    poster = os.path.join(outdir, SLUG + "_poster.png")
    img.save(poster)
    print("poster", poster)

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ROOT)
