"""Render Nobody Clapped master (1080x1920@30) + review540 + poster.
Frames in parallel (4 workers), piped to ffmpeg. Loudnorm -14 LUFS TP-1 two-pass.
Usage: python3 render.py [outdir]
"""
import io, os, subprocess, sys, wave
import numpy as np
from multiprocessing import Pool

ROOT = os.path.expanduser("~/workspace/drawn-to-growth/next4/01-nobody-clapped")
WORK = os.path.join(ROOT, "work")
sys.path.insert(0, WORK)
SLUG = "01-nobody-clapped"

def _frame_bytes(i):
    import scene
    return scene.frame(i / 30.0).tobytes()

def sh(cmd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(cmd + "\n" + r.stderr[-2500:])
    return r

def main(outdir):
    import scene, audio
    os.makedirs(outdir, exist_ok=True)
    n = int(scene.DUR * 30)
    mix = audio.mix(scene.EVENTS, scene.DUR)
    wav = os.path.join(WORK, SLUG + ".wav")
    with wave.open(wav, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(audio.SR)
        w.writeframes((np.clip(mix, -1, 1) * 32767).astype(np.int16).tobytes())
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
    silent = os.path.join(WORK, SLUG + "_silent.mp4")
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", "1080x1920", "-r", "30", "-i", "-",
         "-c:v", "libx264", "-preset", "medium", "-crf", "17",
         "-pix_fmt", "yuv420p", "-movflags", "+faststart", silent],
        stdin=subprocess.PIPE)
    with Pool(4) as pool:
        for i, b in enumerate(pool.imap(_frame_bytes, range(n), chunksize=6)):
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
    # --- poster: tableau hero standing at dawn + opaque bands + poster text ---
    from PIL import Image, ImageDraw
    import engine
    img = scene.frame(32.6)
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle([0, 0, 1080, 580], fill=(4, 6, 12, 255))  # covers moral HUD
    d.rectangle([0, 1620, 1080, 1920], fill=(4, 6, 12, 255))
    big = Image.new("RGBA", (1080*2, 580*2), (0, 0, 0, 0))
    bd = ImageDraw.Draw(big)
    fb = engine.font(118 * 2 / engine.SS, "ExtraBold")
    bd.text((1080, 330), "DAY 30.", font=fb, fill=(248, 250, 253, 255), anchor="mm")
    bd.text((1080, 575), "STILL HERE.", font=fb, fill=engine.GOLD_TXT + (255,), anchor="mm")
    big_r = big.resize((1080, 580), Image.LANCZOS)
    img.paste(big_r, (0, 0), big_r)
    bot = Image.new("RGBA", (1080*2, 300*2), (0, 0, 0, 0))
    bd2 = ImageDraw.Draw(bot)
    bd2.text((1080, 210), "TINY STORIES. BIG MOTIVATION.",
             font=engine.font(54 * 2 / engine.SS, "Bold"),
             fill=(214, 224, 240, 255), anchor="mm")
    bd2.text((1080, 360), "DRAWN TO GROWTH",
             font=engine.font(44 * 2 / engine.SS, "Bold"),
             fill=engine.MUTED + (255,), anchor="mm")
    bot_r = bot.resize((1080, 300), Image.LANCZOS)
    img.paste(bot_r, (0, 1620), bot_r)
    poster = os.path.join(outdir, SLUG + "_poster.png")
    img.save(poster)
    print("poster", poster)

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else ROOT)
