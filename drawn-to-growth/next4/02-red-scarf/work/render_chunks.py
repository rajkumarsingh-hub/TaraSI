"""Chunked low-memory render (2 workers, resumable segments) after OOM
with 4 parallel sibling renders. Audio norm wav already at -13.97 LUFS.
Usage: python3 render_chunks.py [chunk_index]  (no arg = all + assemble)
"""
import os, subprocess, sys
from multiprocessing import Pool

ROOT = os.path.expanduser("~/workspace/drawn-to-growth/next4/02-red-scarf")
WORK = os.path.join(ROOT, "work")
sys.path.insert(0, WORK)
SLUG = "02-red-scarf"
CHUNK = 190           # frames per segment (6 segments = 1140)
N = 1140

def _frame_bytes(i):
    import scene
    return scene.frame(i / 30.0).tobytes()

def sh(cmd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(cmd + "\n" + r.stderr[-2000:])
    return r

def chunk_path(k):
    return os.path.join(WORK, f"seg_{k}.mp4")

def render_chunk(k):
    out = chunk_path(k)
    if os.path.exists(out) and os.path.getsize(out) > 100000:
        print("seg", k, "exists, skip", flush=True); return
    a, b = k * CHUNK, min(N, (k + 1) * CHUNK)
    tmp = out + ".tmp.mp4"
    proc = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
         "-s", "1080x1920", "-r", "30", "-i", "-",
         "-c:v", "libx264", "-preset", "fast", "-crf", "17", "-threads", "2",
         "-pix_fmt", "yuv420p", tmp], stdin=subprocess.PIPE)
    with Pool(2) as pool:
        for i, data in enumerate(pool.imap(_frame_bytes, range(a, b), chunksize=2)):
            proc.stdin.write(data)
            if i % 50 == 0:
                print("seg", k, "frame", a + i, "/", b, flush=True)
    proc.stdin.close(); proc.wait()
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg seg {k} failed")
    os.rename(tmp, out)
    print("seg", k, "done", os.path.getsize(out), flush=True)

def assemble():
    segs = [chunk_path(k) for k in range((N + CHUNK - 1) // CHUNK)]
    lst = os.path.join(WORK, "segs.txt")
    with open(lst, "w") as f:
        for s in segs:
            f.write(f"file '{s}'\n")
    silent = os.path.join(WORK, SLUG + "_silent.mp4")
    sh(f"ffmpeg -y -v error -f concat -safe 0 -i {lst} -c copy {silent}")
    norm_wav = os.path.join(WORK, SLUG + "_norm.wav")
    master = os.path.join(ROOT, SLUG + "_master.mp4")
    sh(f"ffmpeg -y -v error -i {silent} -i {norm_wav} -c:v copy -c:a aac -b:a 192k "
       f"-shortest -movflags +faststart {master}")
    review = os.path.join(ROOT, SLUG + "_review540.mp4")
    sh(f"ffmpeg -y -v error -i {master} -vf scale=540:960 -c:v libx264 -preset fast "
       f"-crf 25 -threads 2 -c:a aac -b:a 128k -movflags +faststart {review}")
    print("master", master, os.path.getsize(master), flush=True)
    print("review", review, os.path.getsize(review), flush=True)
    # poster (same design as render.py)
    import scene, engine
    from PIL import Image, ImageDraw
    img = scene.frame(35.4, hud_on=False)
    d = ImageDraw.Draw(img, "RGBA")
    d.rectangle([0, 0, 1080, 400], fill=(4, 6, 12, 255))
    d.rectangle([0, 1620, 1080, 1920], fill=(4, 6, 12, 255))
    big = Image.new("RGBA", (1080*2, 400*2), (0, 0, 0, 0))
    bd = ImageDraw.Draw(big)
    fb = engine.font(118 * 2 / engine.SS, "ExtraBold")
    bd.text((1080, 140), "KINDNESS", font=fb, fill=(248, 250, 253, 255), anchor="mm")
    bd.text((1080, 385), "COMES BACK", font=fb, fill=(238, 84, 88, 255), anchor="mm")
    img.paste(big.resize((1080, 400), Image.LANCZOS), (0, 0),
              big.resize((1080, 400), Image.LANCZOS))
    bot = Image.new("RGBA", (1080*2, 300*2), (0, 0, 0, 0))
    bd2 = ImageDraw.Draw(bot)
    bd2.text((1080, 210), "TINY STORIES. BIG MOTIVATION.",
             font=engine.font(54 * 2 / engine.SS, "Bold"),
             fill=(214, 224, 240, 255), anchor="mm")
    bd2.text((1080, 360), "DRAWN TO GROWTH",
             font=engine.font(44 * 2 / engine.SS, "Bold"),
             fill=engine.MUTED + (255,), anchor="mm")
    img.paste(bot.resize((1080, 300), Image.LANCZOS), (0, 1620),
              bot.resize((1080, 300), Image.LANCZOS))
    poster = os.path.join(ROOT, SLUG + "_poster.png")
    img.save(poster)
    print("poster", poster, flush=True)

if __name__ == "__main__":
    if len(sys.argv) > 1:
        render_chunk(int(sys.argv[1]))
    else:
        for k in range((N + CHUNK - 1) // CHUNK):
            render_chunk(k)
        assemble()
