"""Still-image narration production: comic/line/explainer stills + narration.

These styles need no lip-sync and no 3D scene animation. Tara generates
character/scene stills, measures narration per scene, and animates each
still deterministically with a smooth zoom (plus slight pan). The method
is recorded honestly: without reliable layer segmentation there is no
true 2.5D parallax, only zoom/pan over the full-frame still.
"""
from __future__ import annotations

import math

STILL_NARRATION_STYLES = {"comic_book", "line_art", "animated_explainer"}
ZOOM_DIRECTIONS = {"alternate", "zoom_in", "zoom_out"}
BREATH_SECONDS = 0.6
LEAD_SECONDS = 0.3
MIN_SCENE_SECONDS = 2.5
CROSSFADE_SECONDS = 0.35
MAX_ZOOM = 1.12  # safe crop: faces/props near edges stay in frame


def is_still_narration(manifest_or_style) -> bool:
    style = (manifest_or_style.get("visual_style")
             if isinstance(manifest_or_style, dict) else manifest_or_style)
    return style in STILL_NARRATION_STYLES


def zoom_direction(value) -> str:
    return value if value in ZOOM_DIRECTIONS else "alternate"


def scene_zoom(index: int, setting="alternate") -> str:
    setting = zoom_direction(setting)
    if setting != "alternate":
        return setting
    return "zoom_in" if index % 2 == 0 else "zoom_out"


def still_image_direction(style) -> str:
    return (
        "Still-image narration frame: one single full-frame illustration, "
        "not a comic page. Absolutely no panels, panel borders, speech "
        "bubbles, thought bubbles, captions, lettering, signage, labels "
        "or watermarks anywhere. Characters are not speaking to camera: "
        "natural closed or gently expressive mouths, no lip-sync pose, "
        "no narrator figure. Readable pose and emotion, bright readable "
        "faces, exactly the named cast and props, weather only outside "
        "the building, interior dry. Hand anatomy is exact: every "
        "character has exactly two arms and two hands, five separate "
        "fingers on each visible hand, no extra, missing or merged "
        "fingers and no extra limbs. When the action says a character "
        "holds, carries or grips a prop, that character's hand "
        "visibly wraps its handle or body with fingers in contact; "
        "the prop never floats beside or above the hand. The other "
        "hand's state is stated by the action (empty at the side, "
        "holding its named prop, or resting on a surface); simplify "
        "the pose rather than inventing limbs to fill the frame."
    )


def still_review_criteria() -> str:
    return (
        "Reject any panel borders or multi-panel layout, speech or "
        "thought bubbles, captions, lettering, signage or labels. "
        "Reject a substitute character whose face, hair, age, clothing "
        "or palette differs from the reference design. Reject wrong "
        "prop count or colour, duplicated characters/props, rain or "
        "water inside the room, and unrequested background figures. "
        "Count hands and arms on every character: reject extra or "
        "missing arms/hands and missing, merged or extra fingers on "
        "any visible hand. Reject a prop the action says is held, "
        "carried or gripped when no hand visibly grips its handle or "
        "body, when the hand is not in contact with it, or when the "
        "prop floats beside or above the character. Compare houses "
        "and buildings against the location reference: reject changed "
        "building count, wall/roof colour or shape, door/window "
        "count or position, position swaps, and extra or missing "
        "buildings."
    )


def narration_scene_frames(narration_seconds, fps) -> int:
    """Frames for one scene: measured narration + breath, with a floor."""
    seconds = max(MIN_SCENE_SECONDS,
                  LEAD_SECONDS + float(narration_seconds or 0) + BREATH_SECONDS)
    return int(math.ceil(seconds * int(fps)))


def layout_narration(scenes, groups, fps):
    """Place narration cues per scene without overlap.

    scenes: schedule dicts; groups: per-scene list of
    (cue, measured_seconds). Returns (counts, positions) where counts
    are frame counts per scene and positions are cue start offsets in
    seconds within each scene. Scene duration is derived from measured
    narration, never by speeding the voice up.
    """
    counts, positions = [], []
    for group in groups:
        cursor, starts = LEAD_SECONDS, []
        for _cue, seconds in group:
            if not math.isfinite(seconds) or seconds <= 0:
                raise ValueError("A narration clip has no usable duration.")
            starts.append(cursor)
            cursor += seconds + 0.35  # phrase gap, lines never overlap
        total = cursor - 0.35 + BREATH_SECONDS if group else MIN_SCENE_SECONDS
        counts.append(int(math.ceil(max(MIN_SCENE_SECONDS, total) * fps)))
        positions.append(starts)
    return counts, positions


def focal_point(scene) -> tuple[float, float]:
    """Safe focal point from staging placements, clamped to margins."""
    placements = ((scene or {}).get("staging") or {}).get("placements") or {}
    points = [p for p in placements.values() if isinstance(p, dict)]
    if points:
        p = points[0]
        try:
            x = float(p.get("x", 0.5))
            bottom = float(p.get("y", 0.9))
            height = float(p.get("h", 0.6))
            y = bottom - height * 0.78  # face area
        except (TypeError, ValueError):
            x, y = 0.5, 0.42
    else:
        x, y = 0.5, 0.42
    return (min(0.65, max(0.35, x)), min(0.60, max(0.30, y)))


def zoom_filter(width, height, frames, direction="zoom_in",
                focal=(0.5, 0.42), fps=24) -> str:
    """Smooth eased zoom over a still, safe-cropped around the focal point.

    The still is upscaled first so the crop never upscales beyond the
    source, then an animated crop + scale produces the move. Zoom is
    capped at MAX_ZOOM so faces/props near the edges are not cropped.
    A slight pan toward the focal point gives gentle parallax feel
    without fragile segmentation.
    """
    frames = max(2, int(frames))
    fx, fy = focal
    zoom = MAX_ZOOM - 1.0
    # progress p in [0,1] with smoothstep easing, via frame number `n`
    p = f"(n/{frames - 1})"
    eased = f"({p}*{p}*(3-2*{p}))"
    if direction == "zoom_out":
        scale_expr = f"(1+{zoom:.4f}*(1-{eased}))"
    else:
        scale_expr = f"(1+{zoom:.4f}*{eased})"
    # Upscale once, animate scale per frame, then a fixed-size crop
    # centred on the focal point (clamped inside the frame), then
    # downscale to delivery size. Crop w/h expressions are only
    # evaluated at init by FFmpeg, hence the animated-scale route.
    bw, bh = width * 3 // 2, height * 3 // 2
    cx = f"max(0\\,min(iw-{bw}\\,{fx:.3f}*iw-{bw // 2}))"
    cy = f"max(0\\,min(ih-{bh}\\,{fy:.3f}*ih-{bh // 2}))"
    return (f"scale={bw}:{bh}:flags=lanczos,"
            f"scale=w='trunc(iw*{scale_expr}/2)*2':"
            f"h='trunc(ih*{scale_expr}/2)*2':eval=frame:flags=bicubic,"
            f"crop={bw}:{bh}:x='{cx}':y='{cy}',"
            f"scale={width}:{height}:flags=lanczos,fps={fps},setsar=1")


def still_clip_command(image, audio, output, *, width, height, frames,
                       fps, direction="zoom_in", focal=(0.5, 0.42),
                       extra_frames=0):
    """FFmpeg command: still + narration slice -> zoom clip.

    extra_frames renders a held tail consumed by the crossfade in
    assembly, so the joined timeline keeps its exact frame count.
    """
    total = int(frames) + int(extra_frames)
    command = ["ffmpeg", "-nostdin", "-v", "error", "-y",
               "-loop", "1", "-framerate", str(fps), "-i", str(image)]
    if audio:
        command += ["-i", str(audio)]
    command += ["-vf", zoom_filter(width, height, total, direction, focal, fps),
                "-frames:v", str(total), "-r", str(fps)]
    if audio:
        command += ["-map", "0:v:0", "-map", "1:a:0", "-c:a", "aac",
                    "-b:a", "192k", "-af",
                    f"aresample=48000,aformat=channel_layouts=stereo,"
                    f"apad=whole_dur={total / fps:.6f},atrim=end={total / fps:.6f}"]
    else:
        command += ["-an"]
    command += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output)]
    return command


def crossfade_filter(count, durations, fade=CROSSFADE_SECONDS):
    """xfade/acrossfade filter graph joining still clips.

    Each clip except the last carries `fade` extra held frames, so the
    crossfade overlap consumes the tail and total duration equals the
    sum of scene durations. Returns (filter_complex, total_seconds).
    """
    if count < 1 or len(durations) != count:
        raise ValueError("Crossfade needs one duration per clip.")
    if count == 1:
        return "[0:v]null[vout];[0:a]anull[aout]", float(durations[0])
    parts, vlabel, alabel = [], "0:v", "0:a"
    offset = 0.0
    for i in range(1, count):
        # Transition occupies the last `fade` of the outgoing scene:
        # offset is cumulative duration minus fade, so total stays
        # sum(durations).  Offset at full cumulative extended the
        # timeline by fade per join and the frame cap then truncated
        # the payoff ending.
        offset += float(durations[i - 1]) - fade
        vout = "vout" if i == count - 1 else f"vx{i}"
        aout = "aout" if i == count - 1 else f"ax{i}"
        parts.append(f"[{vlabel}][{i}:v]xfade=transition=fade:"
                     f"duration={fade}:offset={offset:.6f}[{vout}]")
        parts.append(f"[{alabel}][{i}:a]acrossfade=d={fade}[{aout}]")
        vlabel, alabel = vout, aout
    return ";".join(parts), sum(float(d) for d in durations)
