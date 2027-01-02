"""Caption fonts/shaping and the flat 2D caption pill.

Extracted from the deleted stick 3D renderer: 2D/2.5D captions,
Devanagari shaping and HUD text remain supported.
"""
from __future__ import annotations

import math
import os

PLUM = (43, 26, 48)          # dark plum outline
WHITE = (255, 255, 255)
EXPRESSIONS = ("happy", "sad", "surprised", "neutral", "angry", "scared",
               "laugh", "think", "wink", "sleep", "talk", "determined")

def expression_for(scene, t=0.0):
    """2D doodle expression from scene data; 2.5D stays faceless."""
    expr = str(getattr(scene, "expression", "neutral") or "neutral").lower()
    return expr if expr in EXPRESSIONS else "neutral"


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
    # Whole cue held for the scene; never a tail fragment.
    shown = words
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


caption_pill_2d = _caption_pill
