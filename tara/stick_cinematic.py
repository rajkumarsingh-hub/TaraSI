"""Cinematic stick mode: flat bean-head billboard character in a 3D set.

The popular Shorts technique, drawn deterministically with Pillow (no
model, no LTX): a filled pure-white bean head and filled bean torso in
the outfit colour, thin near/far limbs (far side behind the torso,
12-18% darker), hand balls, foot wedges, shoulder/hip counter-tilt and
a curved spine, dark-plum outline (thicker on the shadow side), one
shadow tone plus contact shadow and a rim arc. The set is a perspective
ground with side walls, cast shadows offset from the sun, a blurred
depth-of-field background layer and foreground occluders. The camera is
never static: snap-creep push/dolly with eased beat changes about every
2.1s, roll/shake on impact. Expressions (12) blink and shift gaze on
beats; actions use anticipation/overshoot/settle, squash-stretch and
follow-through lag. Captions are 1-3 bold words in a rounded pill at
68-72% frame height with a keyword accent, Devanagari font when the
system provides one (fallback is reported, never silent).
"""
from __future__ import annotations

import math
import os

PLUM = (43, 26, 48)          # dark plum outline
WHITE = (255, 255, 255)
EXPRESSIONS = ("happy", "sad", "surprised", "neutral", "angry", "scared",
               "laugh", "think", "wink", "sleep", "talk", "determined")

_BUNDLED_FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "fonts", "NotoSansDevanagari-Bold.ttf")
_FONT_CANDIDATES = (
    # Bundled first: captions must render the same on every machine.
    # The Mac failure (Hindi latin-1 encode error, EN font.size
    # AttributeError) came from falling back to Pillow's bitmap
    # load_default() when no candidate path matched that system.
    _BUNDLED_FONT,
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansDevanagari-SemiBold.ttf",
    "/System/Library/Fonts/Supplemental/DevanagariMT.ttc",
    "/System/Library/Fonts/DevanagariMT.ttc",
    "/System/Library/Fonts/Supplemental/KohinoorDevanagari.ttc",
    "/System/Library/Fonts/KohinoorDevanagari.ttc",
    "/System/Library/Fonts/Kohinoor.ttc",
    "/Library/Fonts/NotoSansDevanagari-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/Library/Fonts/Arial Bold.ttf",
    "C:\\Windows\\Fonts\\mangalb.ttf",
    "C:\\Windows\\Fonts\\arialbd.ttf",
)
_FONT_DIRS = (
    "/System/Library/Fonts", "/System/Library/Fonts/Supplemental",
    "/Library/Fonts", os.path.expanduser("~/Library/Fonts"),
    "/usr/share/fonts", "/usr/local/share/fonts",
    os.path.expanduser("~/.fonts"), "C:\\Windows\\Fonts",
)
_font_cache = {}


def _discovered_fonts():
    """System fonts whose names suggest Devanagari/Unicode coverage."""
    if "paths" in _font_cache:
        return _font_cache["paths"]
    found = []
    for folder in _FONT_DIRS:
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            low = name.lower()
            if not low.endswith((".ttf", ".otf", ".ttc")):
                continue
            if any(tag in low for tag in ("devanagari", "kohinoor",
                                           "notosans", "dejavu", "arial",
                                           "helvetica", "mangal", "hind")):
                found.append(os.path.join(folder, name))
    # Bold faces first, Devanagari faces before generic Unicode faces.
    found.sort(key=lambda path: (
        "devanagari" not in path.lower() and "kohinoor" not in path.lower(),
        "bold" not in path.lower(), path.lower()))
    _font_cache["paths"] = found
    return found


def _font_covers(font, text):
    """True when ``font`` has real glyphs for ``text`` (not tofu).

    The bundled Noto Sans Devanagari subset has no Latin glyphs and
    DejaVu has no Devanagari, yet both happily draw .notdef boxes with
    positive width -- so coverage compares each character mask with
    the font's .notdef mask instead of trusting draw/length.
    """
    try:
        if font.getlength(str(text)) <= 0:
            return False
        notdef = bytes(font.getmask("\uffff"))
        for ch in str(text):
            if ch.isspace():
                continue
            if bytes(font.getmask(ch)) == notdef:
                return False
        return True
    except Exception:
        return False


_dylibs_preloaded = False


def preload_caption_dylibs():
    """Load Pillow's own FreeType/HarfBuzz before any other package's.

    Several bundled packages ship a ``libharfbuzz.0.dylib`` (PyAV's is
    older and lacks ``hb_ft_font_create_referenced``). macOS dyld binds
    by install name, so whichever copy loads first wins for every later
    library: if PyAV imports before captions render, Pillow's
    ``_imagingft`` fails to dlopen with a missing-symbol error even
    though Pillow's own HarfBuzz is present. Preloading Pillow's copies
    by full path, with RTLD_GLOBAL, makes the newer pair the one dyld
    reuses. Generic: no-op where Pillow ships no ``.dylibs`` folder.
    """
    global _dylibs_preloaded
    if _dylibs_preloaded:
        return
    _dylibs_preloaded = True
    try:
        import ctypes
        import glob
        import importlib.util

        spec = importlib.util.find_spec("PIL")
        if spec is None or not spec.origin:
            return
        dylib_dir = os.path.join(os.path.dirname(spec.origin), ".dylibs")
        for pattern in ("libfreetype*.dylib", "libharfbuzz*.dylib"):
            for path in sorted(glob.glob(os.path.join(dylib_dir, pattern))):
                try:
                    ctypes.CDLL(path, mode=ctypes.RTLD_GLOBAL)
                except OSError:
                    pass
    except Exception:
        pass


def caption_shaping_available():
    """True when Pillow can complex-shape (libraqm/HarfBuzz present).

    Devanagari conjuncts and matras are wrong under Pillow's basic
    layout engine, so captions must know shaping is real rather than
    silently drawing broken Hindi.
    """
    preload_caption_dylibs()
    try:
        from PIL import features
        return bool(features.check("raqm"))
    except Exception:
        return False


_ffmpeg_shaping = None


def ffmpeg_shaping_available():
    """True when ffmpeg drawtext can shape Devanagari (libharfbuzz)."""
    global _ffmpeg_shaping
    if _ffmpeg_shaping is not None:
        return _ffmpeg_shaping
    _ffmpeg_shaping = False
    try:
        import shutil
        import subprocess
        exe = shutil.which("ffmpeg")
        if exe:
            out = subprocess.run([exe, "-hide_banner", "-buildconf"],
                                 capture_output=True, text=True, timeout=10)
            filters = subprocess.run([exe, "-hide_banner", "-filters"],
                                     capture_output=True, text=True, timeout=10)
            _ffmpeg_shaping = ("libharfbuzz" in (out.stdout + out.stderr)
                               and "drawtext" in (filters.stdout + filters.stderr))
    except Exception:
        _ffmpeg_shaping = False
    return _ffmpeg_shaping


def _ffmpeg_shaped_word(word, size, colour):
    """Render one shaped word to RGBA via ffmpeg drawtext/HarfBuzz.

    Used only when Pillow lacks libraqm (packaged Mac Pillow): ffmpeg
    is already a Tara dependency, so no new install is needed.
    """
    import shutil
    import subprocess
    import tempfile
    from PIL import Image
    exe = shutil.which("ffmpeg")
    if not exe:
        raise ValueError("ffmpeg is required for Devanagari caption shaping")
    font_path = _BUNDLED_FONT if os.path.isfile(_BUNDLED_FONT) else next(
        (p for p in _FONT_CANDIDATES if os.path.isfile(p)), "")
    if not font_path:
        raise ValueError("No Devanagari caption font is available")
    hex_colour = "%02x%02x%02x" % tuple(colour[:3])
    with tempfile.TemporaryDirectory() as tmp:
        text_file = os.path.join(tmp, "word.txt")
        out_file = os.path.join(tmp, "word.png")
        with open(text_file, "w", encoding="utf-8") as fh:
            fh.write(word)
        def esc(path):
            return path.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
        vf = (f"drawtext=fontfile='{esc(font_path)}':textfile='{esc(text_file)}'"
              f":fontsize={int(size)}:fontcolor=0x{hex_colour}:x=8:y=8")
        subprocess.run(
            [exe, "-nostdin", "-v", "error", "-y", "-f", "lavfi",
             "-i", f"color=c=black@0.0:s={max(128, int(size) * 14)}x{int(size) * 3}:d=1,format=rgba",
             "-vf", vf, "-frames:v", "1", out_file],
            check=True, capture_output=True, timeout=30)
        img = Image.open(out_file).convert("RGBA")
        bbox = img.getbbox()
        return img.crop(bbox) if bbox else img


def _caption_render_binary():
    """Bundled CoreText caption renderer (macOS), if present."""
    import shutil
    import sys
    candidates = []
    meipass = getattr(sys, "_MEIPASS", "")
    if meipass:
        candidates.append(os.path.join(meipass, "tara_tools",
                                       "tara-caption-render"))
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates.append(os.path.join(repo, "src-tauri", "binaries",
                                   "tara-caption-render"))
    found = shutil.which("tara-caption-render")
    if found:
        candidates.append(found)
    return next((p for p in candidates if os.path.isfile(p)
                 and os.access(p, os.X_OK)), "")


def coretext_shaping_available():
    return bool(_caption_render_binary())


def _coretext_shaped_word(word, size, colour):
    """Render one shaped word via macOS CoreText (no install needed)."""
    import subprocess
    import tempfile
    from PIL import Image
    binary = _caption_render_binary()
    if not binary:
        raise ValueError("CoreText caption renderer is not bundled")
    with tempfile.TemporaryDirectory() as tmp:
        out_file = os.path.join(tmp, "word.png")
        args = [binary, word, str(int(size)),
                str(int(colour[0])), str(int(colour[1])),
                str(int(colour[2])), out_file]
        if os.path.isfile(_BUNDLED_FONT):
            args.append(_BUNDLED_FONT)
        subprocess.run(args, check=True, capture_output=True, timeout=30)
        img = Image.open(out_file).convert("RGBA")
        bbox = img.getbbox()
        return img.crop(bbox) if bbox else img


def _shaped_word(word, size, colour):
    """Shaped Devanagari word: CoreText first, ffmpeg fallback."""
    if coretext_shaping_available():
        return _coretext_shaped_word(word, size, colour)
    return _ffmpeg_shaped_word(word, size, colour)


def caption_font(size, text=""):
    """(font, devanagari_available) for caption text at ``size`` px.

    The bundled Noto Sans Devanagari Bold covers Devanagari and Latin,
    so both scripts take the same Unicode path. System fonts are only
    a fallback if the bundle is missing, and Pillow's bitmap default
    (latin-1 only, no ``size`` attribute) is never returned for text
    it cannot encode: that fallback is what broke captions on Mac.
    """
    preload_caption_dylibs()
    from PIL import ImageFont
    size = max(8, int(size))
    devanagari_text = any("\u0900" <= ch <= "\u097f" for ch in str(text))
    if devanagari_text and not caption_shaping_available() \
            and not coretext_shaping_available() \
            and not ffmpeg_shaping_available():
        raise ValueError(
            "Devanagari captions need libraqm/HarfBuzz shaping (Pillow "
            "RAQM or ffmpeg libharfbuzz), which this Tara build does "
            "not provide; drawing with the basic layout engine would "
            "break conjuncts and matras. Turn captions off or install "
            "a libraqm-enabled Pillow (uharfbuzz/libraqm, MIT-licensed, "
            "~2 MB) with Raj's approval.")
    layout = (ImageFont.Layout.RAQM if caption_shaping_available()
              else ImageFont.Layout.BASIC)
    candidates = list(_FONT_CANDIDATES) + _discovered_fonts()
    seen = set()
    for path in candidates:
        if path in seen or not os.path.isfile(path):
            continue
        seen.add(path)
        try:
            font = ImageFont.truetype(path, size, layout_engine=layout)
        except Exception:
            continue
        if _font_covers(font, text or "Ag"):
            return font, devanagari_text or "devanagari" in path.lower() \
                or "kohinoor" in path.lower()
    # Last resort: Pillow >= 10 load_default(size=) is a real
    # FreeType font; older Pillow returns a latin-1 bitmap font, which
    # is usable only for latin-1 text.
    try:
        font = ImageFont.load_default(size=size)
    except TypeError:
        font = ImageFont.load_default()
    if _font_covers(font, text or "Ag"):
        return font, devanagari_text
    raise ValueError(
        "No Unicode caption font is available to render "
        f"{str(text)[:40]!r}; Tara's bundled caption font is missing. "
        "Reinstall Tara so captions can be drawn.")


def _shade(color, k):
    return tuple(max(0, min(255, int(c * k))) for c in color)


def _lerp(a, b, k):
    return tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3))


def _ease(k):
    k = max(0.0, min(1.0, k))
    return k * k * (3 - 2 * k)


def _overshoot(k):
    k = max(0.0, min(1.0, k))
    return 1 + 2.2 * (k - 1) ** 3 + 1.2 * (k - 1) ** 2


def expression_for(scene, t):
    """12 expressions: scene expression, action and beat changes."""
    base = str(getattr(scene, "expression", "neutral") or "neutral")
    action = getattr(scene, "action", "stand")
    if action == "sleep":
        return "sleep"
    if action == "think":
        return "think"
    if action == "talk":
        return "talk"
    beat = int(t / 2.1)  # clause-shot beats
    if base == "happy" and beat % 3 == 2:
        return "laugh"
    if base == "surprised" and beat % 2 == 1:
        return "scared"
    if base == "neutral" and action in ("walk", "run", "carry", "hold"):
        return "determined" if beat % 2 else "neutral"
    if base == "happy" and beat % 4 == 3:
        return "wink"
    return base if base in EXPRESSIONS else "neutral"


def _tapered(draw, a, b, w0, w1, fill, outline=None):
    """Tapered limb segment a->b with widths w0 (at a) and w1 (at b)."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = max(1.0, math.hypot(dx, dy))
    nx, ny = -dy / length, dx / length
    pts = [(a[0] + nx * w0 / 2, a[1] + ny * w0 / 2),
           (b[0] + nx * w1 / 2, b[1] + ny * w1 / 2),
           (b[0] - nx * w1 / 2, b[1] - ny * w1 / 2),
           (a[0] - nx * w0 / 2, a[1] - ny * w0 / 2)]
    draw.polygon(pts, fill=fill, outline=outline)
    for pt, w in ((a, w0), (b, w1)):  # round joints
        draw.ellipse([pt[0] - w / 2, pt[1] - w / 2,
                      pt[0] + w / 2, pt[1] + w / 2], fill=fill)


def _limb(draw, joints, widths, fill):
    for (a, b), (w0, w1) in zip(zip(joints, joints[1:]),
                                zip(widths, widths[1:])):
        _tapered(draw, a, b, w0, w1, fill)


def _face(draw, head, r, expr, t, facing, gaze=0.0):
    """Expressive bean face: blink, gaze, brows, mouth per expression."""
    cx, cy = head
    blink = (t % 3.4) > 3.28 or expr == "sleep"
    eye_dx, eye_dy = r * 0.34, -r * 0.08
    look = facing * r * 0.10 + gaze * r * 0.08
    for side in (-1, 1):
        ex = cx + side * eye_dx + look
        ey = cy + eye_dy
        if blink or (expr == "wink" and side == 1):
            draw.arc([ex - r * 0.13, ey - r * 0.08, ex + r * 0.13,
                      ey + r * 0.10], 15, 165, fill=PLUM,
                     width=max(2, int(r * 0.07)))
        elif expr in ("laugh", "happy") and expr == "laugh":
            draw.arc([ex - r * 0.13, ey - r * 0.02, ex + r * 0.13,
                      ey + r * 0.16], 180, 360, fill=PLUM,
                     width=max(2, int(r * 0.07)))
        else:
            er = r * (0.16 if expr in ("surprised", "scared") else 0.11)
            draw.ellipse([ex - er, ey - er * 1.25, ex + er, ey + er * 1.25],
                         fill=PLUM)
            draw.ellipse([ex - er * 0.35, ey - er * 0.8,
                          ex + er * 0.25, ey - er * 0.2], fill=WHITE)
        # Brows carry the emotion.
        brow_y = ey - r * 0.34
        tilt = {"angry": side * r * 0.12, "determined": side * r * 0.08,
                "sad": -side * r * 0.10, "scared": -side * r * 0.06,
                "surprised": -r * 0.05}.get(expr, 0)
        if expr not in ("sleep",):
            draw.line([ex - r * 0.16, brow_y + tilt,
                       ex + r * 0.16, brow_y - tilt], fill=PLUM,
                      width=max(2, int(r * 0.07)))
    mx, my = cx + look * 0.6, cy + r * 0.38
    w = max(2, int(r * 0.08))
    if expr in ("happy", "wink"):
        draw.arc([mx - r * 0.30, my - r * 0.22, mx + r * 0.30,
                  my + r * 0.28], 15, 165, fill=PLUM, width=w)
    elif expr == "laugh":
        draw.pieslice([mx - r * 0.32, my - r * 0.18, mx + r * 0.32,
                       my + r * 0.42], 0, 180, fill=(120, 40, 48),
                      outline=PLUM, width=w)
    elif expr in ("sad", "scared"):
        draw.arc([mx - r * 0.26, my + r * 0.02, mx + r * 0.26,
                  my + r * 0.44], 195, 345, fill=PLUM, width=w)
    elif expr in ("surprised",):
        draw.ellipse([mx - r * 0.13, my - r * 0.05, mx + r * 0.13,
                      my + r * 0.30], fill=(120, 40, 48), outline=PLUM, width=w)
    elif expr == "talk":
        open_k = 0.5 + 0.5 * math.sin(t * 9.0)
        draw.ellipse([mx - r * 0.20, my - r * 0.04,
                      mx + r * 0.20, my + r * (0.08 + 0.20 * open_k)],
                     fill=(120, 40, 48), outline=PLUM, width=w)
    elif expr == "think":
        draw.line([mx - r * 0.16, my + r * 0.10, mx + r * 0.20,
                   my + r * 0.02], fill=PLUM, width=w)
    elif expr in ("angry", "determined"):
        draw.line([mx - r * 0.24, my + r * 0.08, mx + r * 0.24,
                   my + r * 0.08], fill=PLUM, width=w)
    elif expr == "sleep":
        draw.ellipse([mx - r * 0.09, my, mx + r * 0.09, my + r * 0.16],
                     outline=PLUM, width=w)
    else:
        draw.arc([mx - r * 0.22, my - r * 0.14, mx + r * 0.22,
                  my + r * 0.20], 25, 155, fill=PLUM, width=w)
    # Cheek blush on warm expressions.
    if expr in ("happy", "laugh", "wink"):
        for side in (-1, 1):
            bx = cx + side * r * 0.58
            draw.ellipse([bx - r * 0.16, cy + r * 0.22,
                          bx + r * 0.16, cy + r * 0.40],
                         fill=(255, 183, 178))


def _caption_pill(img, text, progress):
    """1-3 bold words in a compact pill below the feet (~92% height).

    The pill used to sit at 70% height, covering the legs; it now sits
    in the bottom safe band under the ground line, smaller, so the
    full figure and gait stay visible.
    """
    words = str(text or "").split()
    if not words:
        return img
    from PIL import ImageDraw
    W, H = img.size
    chunk = 3
    start = min(int(progress * len(words)) // chunk * chunk,
                max(0, len(words) - chunk))
    shown = words[start:start + chunk]
    keyword = max(shown, key=len)
    font_size = max(15, W // 23)
    draw = ImageDraw.Draw(img, "RGBA")
    # Per-word fonts: mixed Hindi/English captions need a Devanagari
    # font for Hindi words and a Latin font for English words.
    shaped = {}
    def _measure(size):
        fonts = [caption_font(size, w)[0] for w in shown]
        widths = []
        for w, f in zip(shown, fonts):
            if any("\u0900" <= ch <= "\u097f" for ch in w) \
                    and not caption_shaping_available():
                # Measure with a shaped render (white; recoloured later
                # by re-rendering in the keyword/white colour).
                probe = _shaped_word(w, size, WHITE)
                shaped[(w, size)] = probe
                widths.append(probe.width)
            else:
                widths.append(draw.textlength(w, font=f))
        space = size * 0.32
        return fonts, widths, space, sum(widths) + space * (len(shown) - 1)
    fonts, widths, space, total = _measure(font_size)
    while total > W * 0.86 and font_size > 12:
        font_size = max(12, int(font_size * 0.85))
        fonts, widths, space, total = _measure(font_size)
    pad_x, pad_y = W * 0.032, H * 0.007
    box_w, box_h = total + pad_x * 2, font_size * 1.32 + pad_y * 2
    x0, y0 = (W - box_w) / 2, min(H * 0.925 - box_h / 2, H - box_h - H * 0.018)
    # Pop-in scale on each caption beat (overshoot settle).
    draw.rounded_rectangle([x0, y0, x0 + box_w, y0 + box_h],
                           radius=box_h / 2, fill=(24, 16, 36, 225),
                           outline=(255, 255, 255, 235),
                           width=max(2, W // 220))
    x = x0 + pad_x
    for word, width, font in zip(shown, widths, fonts):
        colour = (255, 209, 64) if word == keyword and len(shown) > 1 \
            else WHITE
        if any("\u0900" <= ch <= "\u097f" for ch in word) \
                and not caption_shaping_available():
            glyph = _shaped_word(word, font_size, colour)
            img.paste(glyph, (int(x), int(y0 + pad_y)), glyph)
            draw = ImageDraw.Draw(img, "RGBA")
        else:
            draw.text((x, y0 + pad_y), word, font=font, fill=colour,
                      language="hi" if any("\u0900" <= ch <= "\u097f" for ch in word) else None)
        x += width + space
    return img


def _set_background(W, H, scene, cam_x, beat):
    """Perspective 3D set: gradient sky, DOF layer, side walls, ground."""
    from PIL import Image, ImageDraw, ImageFilter
    tod = getattr(scene, "time_of_day", "")
    weather = getattr(scene, "weather", "")
    if tod == "night":
        sky_top, sky_bot = (24, 32, 72), (72, 64, 116)
        ground_far, ground_near = (52, 72, 62), (34, 54, 44)
        wall = (64, 58, 92)
    elif tod in ("sunset", "evening"):
        sky_top, sky_bot = (250, 160, 96), (255, 214, 150)
        ground_far, ground_near = (150, 120, 78), (110, 86, 54)
        wall = (196, 128, 96)
    elif weather == "rain":
        sky_top, sky_bot = (96, 116, 140), (168, 184, 198)
        ground_far, ground_near = (96, 118, 96), (66, 88, 66)
        wall = (120, 124, 138)
    else:
        sky_top, sky_bot = (92, 172, 244), (204, 236, 255)
        ground_far, ground_near = (128, 196, 110), (74, 150, 76)
        wall = (240, 196, 150)
    horizon = int(H * 0.62)
    # Gradient via a 1px strip resize (per-line drawing is the slow path).
    strip = Image.new("RGB", (1, horizon))
    strip.putdata([_lerp(sky_top, sky_bot, y / max(1, horizon))
                   for y in range(horizon)])
    img = Image.new("RGB", (W, H), sky_bot)
    img.paste(strip.resize((W, horizon)), (0, 0))
    draw = ImageDraw.Draw(img, "RGBA")
    # Sun with offset cast-shadow direction (upper right).
    sun = (W * 0.80 - cam_x * 0.2, H * 0.14)
    if tod != "night":
        draw.ellipse([sun[0] - W * 0.055, sun[1] - W * 0.055,
                      sun[0] + W * 0.055, sun[1] + W * 0.055],
                     fill=(255, 236, 150))
    else:
        draw.ellipse([sun[0] - W * 0.04, sun[1] - W * 0.04,
                      sun[0] + W * 0.04, sun[1] + W * 0.04],
                     fill=(240, 242, 220))
    # DOF background layer: distant hills/houses/trees, drawn small and
    # blurred so the billboard character stays tack sharp.
    small = Image.new("RGB", (max(8, W // 6), max(8, H // 6)), sky_bot)
    sd = ImageDraw.Draw(small)
    sw, sh = small.size
    shift = int(cam_x * 0.25) % sw
    for i in range(6):
        x = ((i * sw // 3 - shift) % (sw + sw // 3)) - sw // 6
        hill_h = sh * (0.18 + 0.05 * (i % 3))
        sd.ellipse([x - sw * 0.22, sh * 0.62 - hill_h,
                    x + sw * 0.22, sh * 0.66],
                   fill=_shade(ground_far, 0.92))
        # house block + roof, tree blob
        hx, hy = x + sw * 0.05, sh * 0.62
        sd.rectangle([hx, hy - sh * 0.10, hx + sw * 0.09, hy],
                     fill=_shade(wall, 1.05))
        sd.polygon([(hx - sw * 0.01, hy - sh * 0.10),
                    (hx + sw * 0.045, hy - sh * 0.16),
                    (hx + sw * 0.10, hy - sh * 0.10)],
                   fill=_shade(wall, 0.72))
        sd.ellipse([hx + sw * 0.13, hy - sh * 0.20,
                    hx + sw * 0.23, hy - sh * 0.06],
                   fill=_shade(ground_near, 1.15))
    bg = small.resize((W, H)).filter(ImageFilter.GaussianBlur(max(2, W / 160)))
    # Composite only the horizon band, fading its top edge into the sky.
    band = bg.crop((0, int(H * 0.34), W, horizon)).convert("RGBA")
    fade = Image.new("L", (1, band.height))
    fade.putdata([int(255 * min(1.0, y / max(1, band.height * 0.45)))
                  for y in range(band.height)])
    band.putalpha(fade.resize(band.size))
    img.paste(band, (0, int(H * 0.34)), band)
    draw = ImageDraw.Draw(img, "RGBA")
    # Side walls in perspective (set flats left/right).
    vanish = (W * 0.5 - cam_x * 0.5, horizon)
    for side in (-1, 1):
        edge_x = 0 if side < 0 else W
        inner_x = W * (0.16 if side < 0 else 0.84) - cam_x * 0.6
        draw.polygon([(edge_x, H * 0.38), (inner_x, horizon - H * 0.08),
                      (inner_x, horizon + H * 0.02), (edge_x, H * 0.86)],
                     fill=_shade(wall, 0.94 if side < 0 else 0.82))
        # Windows on the set flat, shrinking toward the vanishing point.
        for row in range(3):
            for col in range(2):
                fx = col / 2 + 0.12
                wx = edge_x + (inner_x - edge_x) * fx
                wy = H * (0.44 + row * 0.11) + (horizon - H * 0.44) * fx * 0.35
                ww = W * 0.045 * (1 - fx * 0.45)
                wh = H * 0.055 * (1 - fx * 0.35)
                draw.rounded_rectangle(
                    [wx - ww / 2, wy, wx + ww / 2, wy + wh],
                    radius=ww * 0.18, fill=(255, 240, 190, 200)
                    if tod in ("night", "sunset", "evening")
                    else (210, 235, 250, 190))
    # Perspective ground with converging seams and a centre path.
    gstrip = Image.new("RGB", (1, H - horizon))
    gstrip.putdata([_lerp(ground_far, ground_near,
                          y / max(1, H - horizon))
                    for y in range(H - horizon)])
    img.paste(gstrip.resize((W, H - horizon)), (0, horizon))
    draw = ImageDraw.Draw(img, "RGBA")
    path_top = W * 0.10
    draw.polygon([(vanish[0] - path_top / 2, horizon),
                  (vanish[0] + path_top / 2, horizon),
                  (W * 0.78 - cam_x, H), (W * 0.22 - cam_x, H)],
                 fill=_lerp(ground_far, (232, 214, 170), 0.55))
    for i in range(-4, 5):
        draw.line([vanish[0] + i * W * 0.035, horizon,
                   W * 0.5 + i * W * 0.22 - cam_x, H],
                  fill=_shade(ground_near, 0.90), width=max(1, W // 420))
    for k in range(1, 6):  # ground rows, spacing grows toward camera
        y = horizon + (H - horizon) * (k / 6) ** 1.7
        draw.line([0, y, W, y], fill=_shade(ground_near, 0.93),
                  width=max(1, W // 440))
    _set_dressing(draw, W, H, horizon, scene, cam_x)
    return img, horizon


def _set_dressing(draw, W, H, horizon, scene, cam_x):
    """Place-specific set dressing so scenes do not all share one set.

    Generic by scene.place + set_variant (shift/accent rotation):
    market stall, farm rows/fence, river bridge, school flag, city
    lamps, temple arch, house door, village tree. Drawn in the
    mid-ground band, behind the character, proportionate to horizon.
    """
    place = str(getattr(scene, "place", "village") or "village")
    variant = int(getattr(scene, "set_variant", 0) or 0) % 4
    accents = [(214, 84, 62), (62, 132, 214), (240, 178, 44), (96, 178, 96)]
    accent = accents[variant]
    shift = (variant - 1.5) * W * 0.035 - cam_x * 0.45
    base = horizon + H * 0.015
    lw = max(2, W // 260)
    if place == "market":
        for side in (-1, 1):
            x = W * (0.20 if side < 0 else 0.80) + shift
            draw.rectangle([x - W * 0.11, base - H * 0.085, x + W * 0.11, base],
                           fill=(150, 104, 66), outline=PLUM, width=lw)
            for k in range(5):
                draw.polygon([(x - W * 0.13 + k * W * 0.052, base - H * 0.085),
                              (x - W * 0.115 + k * W * 0.052, base - H * 0.14),
                              (x - W * 0.063 + k * W * 0.052, base - H * 0.14),
                              (x - W * 0.078 + k * W * 0.052, base - H * 0.085)],
                             fill=accent if k % 2 == 0 else WHITE, outline=PLUM)
            for k in range(4):
                cx = x - W * 0.075 + k * W * 0.05
                draw.ellipse([cx - W * 0.018, base - H * 0.075, cx + W * 0.018, base - H * 0.045],
                             fill=accents[(variant + k) % 4], outline=PLUM)
    elif place == "farm":
        for row in range(4):
            y = horizon + H * (0.035 + row * 0.045)
            for k in range(9):
                x = W * (0.06 + k * 0.11) + shift * (0.4 + row * 0.2)
                h = H * (0.025 + row * 0.012)
                draw.line([x, y, x - W * 0.012, y - h], fill=(52, 128, 54), width=lw)
                draw.line([x, y, x + W * 0.012, y - h * 0.9], fill=(76, 160, 70), width=lw)
        for k in range(7):
            x = W * (0.08 + k * 0.14) + shift
            draw.line([x, base - H * 0.055, x, base], fill=(122, 86, 52), width=lw + 1)
        draw.line([W * 0.05 + shift, base - H * 0.045, W * 0.95 + shift, base - H * 0.045],
                  fill=(122, 86, 52), width=lw)
    elif place == "river":
        draw.rectangle([0, horizon + H * 0.10, W, horizon + H * 0.20], fill=(86, 168, 224))
        for k in range(6):
            y = horizon + H * (0.12 + (k % 3) * 0.025)
            x = W * (0.08 + k * 0.16) + shift
            draw.arc([x, y, x + W * 0.09, y + H * 0.025], 0, 180, fill=WHITE, width=lw)
        draw.arc([W * 0.18 + shift, horizon - H * 0.02, W * 0.82 + shift, horizon + H * 0.16],
                 180, 360, fill=(150, 104, 66), width=max(4, W // 90))
    elif place in ("school", "city", "temple", "house"):
        x = W * 0.50 + shift
        wdt = W * (0.34 if place != "house" else 0.28)
        top = base - H * (0.24 if place in ("school", "temple") else 0.20)
        draw.rectangle([x - wdt / 2, top, x + wdt / 2, base], fill=(246, 226, 190), outline=PLUM, width=lw)
        draw.polygon([(x - wdt * 0.58, top), (x, top - H * 0.085), (x + wdt * 0.58, top)],
                     fill=accent, outline=PLUM)
        draw.rounded_rectangle([x - W * 0.035, base - H * 0.115, x + W * 0.035, base],
                               radius=W * 0.03, fill=(110, 72, 44), outline=PLUM, width=lw)
        for side in (-1, 1):
            wx = x + side * wdt * 0.30
            draw.rectangle([wx - W * 0.032, top + H * 0.045, wx + W * 0.032, top + H * 0.115],
                           fill=(190, 226, 248), outline=PLUM, width=lw)
        if place == "school":
            draw.line([x, top - H * 0.085, x, top - H * 0.17], fill=PLUM, width=lw)
            draw.polygon([(x, top - H * 0.17), (x + W * 0.075, top - H * 0.145), (x, top - H * 0.12)], fill=accent)
        if place == "temple":
            draw.ellipse([x - W * 0.022, top - H * 0.135, x + W * 0.022, top - H * 0.09], fill=(240, 190, 60), outline=PLUM)
        if place == "city":
            for side in (-1, 1):
                lx = W * (0.14 if side < 0 else 0.86) + shift
                draw.line([lx, base, lx, base - H * 0.17], fill=PLUM, width=lw + 1)
                draw.ellipse([lx - W * 0.02, base - H * 0.205, lx + W * 0.02, base - H * 0.165],
                             fill=(255, 236, 150), outline=PLUM)
    else:  # village / default: big tree + fence, variant side
        x = W * (0.18 if variant % 2 == 0 else 0.82) + shift
        draw.polygon([(x - W * 0.018, base), (x + W * 0.018, base),
                      (x + W * 0.008, base - H * 0.16), (x - W * 0.008, base - H * 0.16)],
                     fill=(110, 76, 46))
        for dx, dy, r in ((0, -0.24, 0.085), (-0.06, -0.19, 0.065), (0.06, -0.19, 0.065)):
            draw.ellipse([x + W * dx - W * r, base + H * dy - W * r,
                          x + W * dx + W * r, base + H * dy + W * r],
                         fill=(70, 160, 76), outline=PLUM, width=lw)
        for k in range(5):
            fx = W * (0.55 + k * 0.09) + shift if variant % 2 == 0 else W * (0.08 + k * 0.09) + shift
            draw.line([fx, base - H * 0.04, fx, base], fill=(122, 86, 52), width=lw + 1)


def _character(img, fig, scene, t, cx, ground, char_h, facing, scale_x):
    from PIL import ImageDraw
    from tara.stick_figure import _prop, skeleton
    draw = ImageDraw.Draw(img, "RGBA")
    action = scene.action if scene.action else "stand"
    pose = skeleton(action, t, cx, ground, char_h, facing=facing,
                    facing_scale=scale_x)
    outfit = tuple(fig.color)
    far_outfit = _shade(outfit, 0.85)       # far side 15% darker
    skin_far = _shade(WHITE, 0.85)
    # Squash-stretch: anticipation crouch / landing settle / gait bob.
    squash = 1.0
    if action == "jump":
        cyc = (t * 0.7) % 1.0
        if cyc < 0.18:
            squash = 1 - 0.10 * math.sin(math.pi * cyc / 0.18)
        elif cyc > 0.82:
            squash = 1 - 0.08 * math.sin(math.pi * (cyc - 0.82) / 0.18)
        else:
            squash = 1 + 0.06 * math.sin(math.pi * (cyc - 0.18) / 0.64)
    elif action in ("walk", "run", "carry", "hold"):
        squash = 1 + 0.015 * math.sin(t * math.pi * 2 * 2.9)
    hip = pose["hip"]
    def sq(pt):
        return (hip[0] + (pt[0] - hip[0]) / squash,
                hip[1] + (pt[1] - hip[1]) * squash)
    head_r = char_h / 7.0                    # 3.5 heads tall
    shoulder = sq(pose["shoulder"])
    head = (sq(pose["head"])[0],
            shoulder[1] - head_r * 0.92)
    # Contact + cast shadow, offset away from the sun (upper right).
    airborne = max(0.0, ground - max(f[1] for f in pose["feet"]))
    shadow_k = max(0.45, 1 - airborne / (char_h * 0.5))
    sw = char_h * 0.30 * shadow_k
    draw.ellipse([cx - sw - char_h * 0.06, ground - char_h * 0.028,
                  cx + sw - char_h * 0.06, ground + char_h * 0.028],
                 fill=(20, 30, 24, int(120 * shadow_k)))
    limb_w = char_h * 0.045
    # Far limbs first (behind torso), then torso, then near limbs.
    # Index 0 is the far side when facing right; mirrored by facing.
    far, near = (0, 1) if facing >= 0 else (1, 0)
    for idx, colour, skin in ((far, far_outfit, skin_far),
                              (near, outfit, WHITE)):
        leg = [sq(hip), sq(pose["knees"][idx]), sq(pose["feet"][idx])]
        arm = [sq(shoulder), sq(pose["elbows"][idx]), sq(pose["hands"][idx])]
        if idx == far:
            _limb(draw, leg, [limb_w * 1.25, limb_w, limb_w * 0.8],
                  _shade(colour, 0.48))
            _tapered(draw, arm[0], arm[1], limb_w * 1.15, limb_w * 0.9, colour)
            _tapered(draw, arm[1], arm[2], limb_w * 0.8, limb_w * 0.65, skin)
        else:
            near_leg, near_arm = leg, arm
    # Bean torso: curved spine, shoulder/hip counter-tilt.
    gait = math.sin(t * math.pi * 2 * 1.45) if action in (
        "walk", "run", "carry", "hold") else 0.0
    tilt_s = gait * char_h * 0.018
    tilt_h = -gait * char_h * 0.014
    torso_w = char_h * 0.21
    spine = []
    for k in range(9):
        f = k / 8
        x = shoulder[0] * (1 - f) + hip[0] * f + \
            math.sin(f * math.pi) * facing * char_h * 0.020
        y = shoulder[1] * (1 - f) + hip[1] * f
        spine.append((x, y))
    left, right = [], []
    for i, (x, y) in enumerate(spine):
        f = i / 8
        w = torso_w * (0.72 + 0.38 * math.sin(math.pi * (0.15 + 0.7 * f)))
        tilt = tilt_s * (1 - f) + tilt_h * f
        left.append((x - w / 2, y + tilt))
        right.append((x + w / 2, y - tilt))
    torso = left + right[::-1]
    draw.polygon(torso, fill=outfit)
    for cap_y, cap_w in ((shoulder[1], torso_w * 0.80),
                         (hip[1], torso_w * 0.94)):
        draw.ellipse([spine[0][0] - cap_w / 2, cap_y - char_h * 0.045,
                      spine[0][0] + cap_w / 2, cap_y + char_h * 0.045],
                     fill=outfit)
    # One shadow tone on the side away from the sun + rim arc.
    shadow_side = [(x + torso_w * 0.10, y) for x, y in right] + \
                  [(x + torso_w * 0.34, y) for x, y in right[::-1]]
    draw.polygon(shadow_side, fill=_shade(outfit, 0.78))
    draw.line(left, fill=_lerp(outfit, WHITE, 0.45),
              width=max(2, int(char_h * 0.012)))          # rim light
    draw.line(torso + [torso[0]], fill=PLUM,
              width=max(2, int(char_h * 0.014)), joint="curve")
    draw.line(right, fill=PLUM, width=max(3, int(char_h * 0.022)),
              joint="curve")                              # thicker shadow side
    # Near limbs over the torso, hand balls, foot wedges.
    _limb(draw, near_leg, [limb_w * 1.3, limb_w, limb_w * 0.8], _shade(outfit, 0.52))
    # Sleeve in outfit colour, forearm skin-white and thinner, plum edge
    # so the arm reads as an arm over the torso, not a stripe.
    _tapered(draw, near_arm[0], near_arm[1], limb_w * 1.25, limb_w * 0.95, outfit)
    _tapered(draw, near_arm[1], near_arm[2], limb_w * 0.85, limb_w * 0.65, WHITE)
    draw.line([near_arm[1], near_arm[2]], fill=PLUM,
              width=max(1, int(char_h * 0.006)))
    for idx in (far, near):
        foot = sq(pose["feet"][idx])
        toe = sq(pose["toes"][idx])
        wedge = [(foot[0] - char_h * 0.035, foot[1] - char_h * 0.030),
                 (toe[0] + facing * char_h * 0.030, toe[1]),
                 (foot[0] - char_h * 0.045, foot[1] + char_h * 0.012)]
        draw.polygon(wedge, fill=PLUM if idx == near else _shade(PLUM, 1.35))
    # Prop with grip contact: prop first, gripping hand ball over it.
    hand = sq(pose["hands"][near])
    if scene.prop:
        _prop(draw, scene.prop, hand, char_h * 0.74, t)
    for idx in (far, near):
        h = sq(pose["hands"][idx])
        r = char_h * 0.042
        draw.ellipse([h[0] - r, h[1] - r, h[0] + r, h[1] + r],
                     fill=WHITE if idx == near else skin_far,
                     outline=PLUM, width=max(2, int(char_h * 0.010)))
    # Bean head: pure white fill, shadow crescent, rim arc, plum outline
    # thicker on the shadow side, follow-through hair tuft with lag.
    hx, hy = head
    draw.ellipse([hx - head_r, hy - head_r * 1.08,
                  hx + head_r, hy + head_r * 1.08], fill=WHITE)
    crescent = [(hx + head_r * math.cos(math.radians(a)),
                 hy + head_r * 1.08 * math.sin(math.radians(a)))
                for a in range(-72, 73, 12)]
    crescent += [(hx + head_r * 0.52, hy + head_r * 0.72),
                 (hx + head_r * 0.40, hy),
                 (hx + head_r * 0.52, hy - head_r * 0.72)]
    draw.polygon(crescent, fill=(233, 227, 241))          # shadow tone
    draw.ellipse([hx - head_r, hy - head_r * 1.08,
                  hx + head_r, hy + head_r * 1.08], outline=PLUM,
                 width=max(2, int(char_h * 0.013)))
    draw.arc([hx - head_r, hy - head_r * 1.08,
              hx + head_r, hy + head_r * 1.08], -60, 60, fill=PLUM,
             width=max(3, int(char_h * 0.024)))           # shadow-side weight
    draw.arc([hx - head_r * 0.92, hy - head_r,
              hx + head_r * 0.92, hy + head_r], 130, 235,
             fill=(255, 244, 200), width=max(2, int(char_h * 0.014)))
    lag = math.sin((t - 0.14) * 6.0) * head_r * 0.10    # follow-through
    tuft = [(hx - head_r * 0.30, hy - head_r * 0.92),
            (hx + lag, hy - head_r * 1.38),
            (hx + head_r * 0.34, hy - head_r * 0.90)]
    draw.polygon(tuft, fill=PLUM)
    if getattr(fig, "skirt", False):
        draw.polygon([(hip[0] - torso_w * 0.42, hip[1] - char_h * 0.04),
                      (hip[0] + torso_w * 0.42, hip[1] - char_h * 0.04),
                      (hip[0] + torso_w * 0.62, hip[1] + char_h * 0.16),
                      (hip[0] - torso_w * 0.62, hip[1] + char_h * 0.16)],
                     fill=_shade(outfit, 0.88), outline=PLUM,
                     width=max(2, int(char_h * 0.010)))
    _face(draw, head, head_r, expression_for(scene, t), t, facing,
          gaze=1.0 if scene.prop else 0.0)
    return pose


def render_cinematic_frame(cast, scene, t, width=576, height=1024,
                           labels=False, zoom=1.0, progress=0.0,
                           palette=None, previous_direction=None):
    """One cinematic-depth frame. Character ~52% of frame height."""
    from PIL import Image, ImageDraw
    from tara.stick_figure import apply_palette, facing_factor
    ss = 2 if width <= 448 else 1.5 if width <= 720 else 1
    W, H = int(width * ss), int(height * ss)
    beat = int(t / 2.1)
    beat_k = _ease((t % 2.1) / 0.45)                    # snap, then creep
    # Camera never static: snap-creep push per beat + slow dolly/pan.
    cam_zoom = max(0.8, zoom) * (1 + 0.05 * beat_k + 0.04 * _ease(progress))
    if t < 3.0:                                         # hook push-in
        cam_zoom *= 1 + 0.10 * _ease(t / 3.0)
    direction = -1 if getattr(scene, "direction", 1) < 0 else 1
    cam_x = (progress - 0.5) * W * 0.10 + direction * beat_k * W * 0.015
    img, horizon = _set_background(W, H, scene, cam_x, beat)
    ground = H * 0.86
    idx = scene.figures or [0]
    char_h = H * (0.52 if len(idx) == 1 else 0.44)
    for n, fi in enumerate(idx):
        fig = cast[fi % len(cast)]
        cx = W * 0.52 if len(idx) == 1 else \
            W * (0.28 + 0.44 * n / max(1, len(idx) - 1))
        scale = facing_factor(progress, direction, previous_direction)
        variant = int(getattr(scene, "pose_variant", 0) or 0) % 4
        # Pose/framing variety per scene: phase, lateral placement and
        # scale rotate so consecutive scenes never repeat one tableau.
        cx += (variant - 1.5) * W * 0.022
        _character(img, fig, scene,
                   t + n * 0.7 + variant * 0.53
                   + float(getattr(scene, "time_offset", 0) or 0),
                   cx, ground,
                   char_h * fig.scale * (0.97 + 0.02 * variant),
                   direction, scale)
        if labels:
            d = ImageDraw.Draw(img)
            d.text((cx, ground + H * 0.02), fig.name, fill=PLUM, anchor="ma")
    # Foreground occluders sweep fastest (parallax depth cue).
    draw = ImageDraw.Draw(img, "RGBA")
    for i in range(5):
        x = ((i * W * 0.27 - cam_x * 2.6) % (W * 1.35)) - W * 0.18
        base, h = H * 1.01, H * (0.10 + 0.035 * (i % 3))
        draw.line([x, base, x + W * 0.016, base - h],
                  fill=(16, 34, 26, 170), width=max(3, W // 150))
        for k in range(4):
            y = base - h * (0.40 + 0.18 * k)
            draw.ellipse([x - W * 0.052, y - H * 0.020,
                          x + W * 0.058, y + H * 0.020],
                         fill=(20, 52, 36, 140))
    # Vignette.
    for i in range(18):
        a = int(46 * (1 - i / 18))
        draw.rectangle([i * 2, i * 2, W - i * 2, H - i * 2],
                       outline=(10, 6, 20, a))
    # Camera move: crop-zoom (dolly), pan, tiny roll; impact shake.
    cw, ch = int(W / cam_zoom), int(H / cam_zoom)
    left = int((W - cw) / 2 + cam_x * 0.35)
    top = int((H - ch) * 0.42)
    shake = 0.0
    if scene.action == "jump":
        cyc = (t * 0.7) % 1.0
        if cyc > 0.82:
            shake = math.sin((cyc - 0.82) / 0.18 * math.pi * 4) * H * 0.004
    left = max(0, min(W - cw, left))
    top = max(0, min(H - ch, int(top + shake)))
    img = img.crop((left, top, left + cw, top + ch))
    img = apply_palette(img, palette or getattr(scene, "palette", "colour"))
    img = img.resize((width, height), Image.LANCZOS)
    roll = math.sin(t * 0.9) * 0.35 + (1.2 if shake else 0)
    if abs(roll) > 0.05:
        img = img.rotate(roll, resample=Image.BILINEAR, expand=False,
                         fillcolor=(24, 16, 36))
    if getattr(scene, "captions", False):
        img = _caption_pill(img, scene.narration, progress)
    return img


def __getattr__(name):
    # 3D cinematic engine lives in stick_cinematic3d; re-export its
    # public technique API here (lazy: avoids an import cycle with
    # stick_growth, which imports caption_font from this module).
    if name in ("Camera", "Canvas", "capsule", "sphere", "joints3d",
                "draw_figure3d", "figure_shadow", "motion_ghosts",
                "set_kind", "entrance_factor", "render_cinematic3d_scene"):
        from tara import stick_cinematic3d
        return getattr(stick_cinematic3d, name)
    raise AttributeError(name)
