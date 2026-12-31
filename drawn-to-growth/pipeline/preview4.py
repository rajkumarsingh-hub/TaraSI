"""v4 verification previews: 8-phase gait sheet + master beat sheet.
Run after render.py. Usage: python3 preview4.py"""
import os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from engine import *
from PIL import Image

ROOT = os.path.expanduser("~/workspace/drawn-to-growth/focus1-v4")
OUT = os.path.join(ROOT, "work", "preview4")
os.makedirs(OUT, exist_ok=True)

# --- 8-phase gait sheet (same framing as gait-test clip) ---
tiles = []
for k in range(8):
    ph = k / 8.0
    ctx = Ctx((9, 12, 20), (15, 19, 30))
    ctx.text((540, 300), "RUN CYCLE TEST", 52, (220, 230, 245, 255), "ExtraBold", spacing=4)
    ctx.text((540, 380), f"PHASE {ph:.3f}", 40, (150, 165, 190, 255), "Bold", spacing=3)
    for j in range(-1, 8):
        x = j * 190
        ctx.rect([x, 1240, x + 64, 1246], fill=(130, 144, 170, 90))
    ctx.rect([0, 1200, 1080, 1205], fill=(52, 140, 134, 220))
    layer, ld = figure_layer()
    draw_figure(ld, 540, 1200, 620, WHITE, gait_pose(ph, 0.95), facing=1, token=TEAL, shoe=TEAL)
    composite_figure(ctx, layer, 1200, glow=0.55, reflect=0.28, shadow_x=[(540, 170)])
    img = ctx.finish(vignette=0.35)
    img.save(os.path.join(OUT, f"gait_{k}.png"))
    tiles.append(img.resize((540, 960)))
sheet = Image.new("RGB", (540 * 4, 960 * 2), (0, 0, 0))
for k, t in enumerate(tiles):
    sheet.paste(t, ((k % 4) * 540, (k // 4) * 960))
sheet.save(os.path.join(OUT, "gait8.jpg"), quality=88)
print("gait8 done")

# --- master beat frames + contact sheet ---
master = os.path.join(ROOT, "02-looking-sideways_master.mp4")
beats = [0.3, 2.0, 5.5, 8.0, 11.0, 15.0, 18.0, 21.0, 23.6, 26.5, 28.2, 33.4]
tiles = []
for t in beats:
    p = os.path.join(OUT, f"m_{t}.png")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", str(t), "-i", master,
                    "-frames:v", "1", p], check=True)
    tiles.append(Image.open(p).resize((360, 640)))
sheet = Image.new("RGB", (360 * 4, 640 * 3), (0, 0, 0))
for k, t in enumerate(tiles):
    sheet.paste(t, ((k % 4) * 360, (k // 4) * 640))
sheet.save(os.path.join(OUT, "master_sheet.jpg"), quality=88)
print("master sheet done")
