"""Scene design and motion directions shared by planning and rendering."""
from contextlib import contextmanager
from pathlib import Path
import re
import tempfile


_DOMAINS = (
    (r"\b(plant|plants|tree|trees|garden|gardens|flower|flowers|forest|foliage|leaf|leaves|grass)\b",
     "Keep species, silhouettes, planting positions, terrain and scale stable. Show leaves and branches "
     "responding gently to the same wind when wind is present."),
    (r"\b(animal|animals|bird|birds|dog|dogs|cat|cats|horse|horses|butterfly|insect|fish|creature|creatures)\b",
     "Preserve species anatomy, limb or wing count, markings and scale. When movement is requested, "
     "use species appropriate gait, wing beats, flight paths, balance and ground contact; "
     "avoid sliding or changing anatomy."),
    (r"\b(water(?:s|ing|ed)?(?!\s+can\b)|spring|stream|river|rain|waterfall|ocean|wave|waves|pour|pouring|liquid|fountain)\b",
     "Preserve the requested state of water, including stillness or freezing. When flowing is requested, "
     "show it moving from its visible source along gravity, with coherent splashes, reflections and "
     "wet surfaces at impact. Keep source, direction and volume consistent."),
    (r"\b(bike|bicycle|bus|buses|car|cars|truck|train|vehicle|vehicles|motorcycle|scooter)\b",
     "Preserve vehicle shape, color, wheel count and scale. When traveling, wheels rotate, remain on the "
     "surface, and follow a continuous path; occupants and surroundings move consistently with the vehicle."),
    (r"\b(pen|paper|tool|tools|pencil|book|cup|can|container|bottle|bucket|hammer|brush|scissors|object|objects)\b",
     "Keep object shape, material, color and ownership stable. Show grasp, contact, weight and the "
     "object's path and final position when handled; do not let objects appear or disappear. "
     "Keep container contents contained unless the requested action releases them."),
    (r"\b(fantasy|magic|magical|imaginary|dragon|dragons|unicorn|alien|enchanted|sci.fi|floating island)\b",
     "Respect the imagined world's stated rules and design. Keep creature anatomy, scale, materials, "
     "effects and their source consistent; show effects developing through the requested action."),
)


def reference_description(labels, limit=4):
    labels = list(labels)
    groups = [[labels[i]] for i in range(len(labels))] if len(labels) <= limit else [
        labels[i::limit] for i in range(limit)]
    return "; ".join(f"reference {i+1}: {', '.join(group)}" for i, group in enumerate(groups))


def world_direction(text, action=None):
    """Add relevant physical cues without replacing the author's action or style."""
    text = str(text or "")
    from tara.video_styles import VIDEO_STYLES, style_direction
    for category in VIDEO_STYLES:
        text = text.replace(style_direction(category), "")
    cues = [direction for pattern, direction in _DOMAINS if re.search(pattern, text, re.I)]
    action = str(text if action is None else action)
    if re.search(r"\bwater(?:s|ing|ed)? (?:the |a |an )?(?:plants?|flowers?|garden|soil)\b", action, re.I):
        cues.append("For watering, connect the water to its specified source and show it reaching "
                    "the intended plants. Show wetting where appropriate to the surface.")
    if re.search(r"\b(?:walk|walking|step|stepping|wade|wading|move|moving)\b", action, re.I) and re.search(
            r"\b(?:water|puddle|pond|stream|river|shallow)\b", action, re.I):
        cues.append("Scale water response to the subject's speed and contact: slow walking through shallow "
                    "water makes small localized ripples and at most tiny low splashes at each footfall. "
                    "No spray, large splash, wave or airborne droplets unless the brief explicitly asks for it.")
    if re.search(r"\b(pour(?:s|ed|ing)?|decant(?:s|ed|ing)?|spill(?:s|ed|ing)?)\b", action, re.I):
        cues.append("For liquid transfer, connect the stream to the source opening and show it reaching "
                    "the intended destination or surface. Preserve container shape and show contact.")
    else:
        cues.append("Do not add unrequested actions or effects. Objects and materials should remain in "
                    "their requested state until the action changes them.")
    return ("Maintain the same world layout, scale, palette, lighting direction and object positions "
            "across shots until the story visibly changes them. Ground subjects in the setting with "
            "consistent perspective, contact shadows and occlusion. Follow the requested timing and "
            "show the action progressing naturally, including continuous or repeated movement when requested. " + " ".join(cues))


def expects_motion(action):
    """Identify explicit movement so a frozen result can be sent for review."""
    return bool(re.search(
        r"\b(walk(?:s|ing)?|run(?:s|ning)?|fly|flies|flying|pour(?:s|ing)?|"
        r"flow(?:s|ing)?|driv(?:e|es|ing)|ride(?:s|ing)?|wav(?:e|es|ing)|"
        r"water(?:s|ing)(?!\s+can\b)|jump(?:s|ing)?|fall(?:s|ing)?|turn(?:s|ing)?|"
        r"lift(?:s|ing)?|open(?:s|ing)?|clos(?:e|es|ing))\b", str(action or ""), re.I))


@contextmanager
def conditioned_references(paths, labels=(), limit=4):
    """Pass every design reference to the renderer, grouping only when needed.

    Sheets are conditioning inputs; the generation prompt requests a single scene.
    """
    from PIL import Image, ImageDraw, ImageOps
    paths = [Path(p) for p in paths]
    if any(not p.is_file() for p in paths):
        raise ValueError("A mapped scene reference is missing. Restore it or map it again.")
    with tempfile.TemporaryDirectory(prefix="tara-scene-guides-") as directory:
        root = Path(directory)
        if len(paths) <= limit:
            normalized = []
            for index, path in enumerate(paths):
                # Composite transparent character portraits before passing them to RGB models.
                dest = root / f"reference-{index}.png"
                with Image.open(path) as im:
                    rgba = im.convert("RGBA")
                    background = Image.new("RGB", rgba.size, "#b8b4ad")
                    background.paste(rgba, mask=rgba.getchannel("A"))
                    background.save(dest)
                normalized.append(dest)
            yield normalized
            return
        groups = [list(range(i, len(paths), limit)) for i in range(limit)]
        sheets = []
        for group_index, group in enumerate(groups):
            columns = min(3, max(1, int(len(group) ** .5 + .999)))
            rows = (len(group) + columns - 1) // columns
            cell = 384
            sheet = Image.new("RGB", (columns * cell, rows * (cell + 26)), "#dedbd5")
            draw = ImageDraw.Draw(sheet)
            for position, index in enumerate(group):
                x, y = position % columns * cell, position // columns * (cell + 26)
                with Image.open(paths[index]) as im:
                    thumb = ImageOps.contain(im.convert("RGBA"), (cell - 12, cell - 12))
                sheet.paste(thumb, (x + (cell-thumb.width)//2, y + (cell-thumb.height)//2), thumb)
                label = str(labels[index] if index < len(labels) else f"Reference {index+1}")
                draw.text((x+8, y+cell+3), label[:55].encode("ascii", "replace").decode(), fill="#222222")
            dest = root / f"sheet-{group_index}.png"
            sheet.save(dest)
            sheets.append(dest)
        yield sheets


@contextmanager
def scene_layout_guide(paths, labels, width, height, placements=None):
    """Build one spatial guide for LTX, whose keyframes otherwise blend whole frames.

    The guide is only a renderer input. FLUX receives the original references.
    """
    from PIL import Image, ImageOps, ImageChops, ImageDraw
    import math
    paths = [Path(p) for p in paths]
    location = next((i for i, label in enumerate(labels) if str(label).startswith("Location: ")), None)
    if location is None:
        with conditioned_references(paths, labels) as guides:
            yield guides
        return
    with tempfile.TemporaryDirectory(prefix="tara-layout-") as directory:
        root = Path(directory)
        with Image.open(paths[location]) as image:
            canvas = ImageOps.fit(image.convert("RGB"), (width, height)).convert("RGBA")
        subjects = [i for i in range(len(paths)) if i != location
                    and not str(labels[i]).startswith("Previous scene:")]
        characters = [i for i in subjects if not str(labels[i]).startswith("Object: ")]
        objects = [i for i in subjects if i not in characters]
        for group, is_character in ((characters, True), (objects, False)):
            for position, index in enumerate(group):
                with Image.open(paths[index]) as source:
                    foreground = source.convert("RGBA")
                if foreground.getchannel("A").getextrema()[0] >= 250:
                    rgb = foreground.convert("RGB")
                    corners = [rgb.getpixel(point) for point in
                               ((0, 0), (rgb.width-1, 0), (0, rgb.height-1), (rgb.width-1, rgb.height-1))]
                    if all(max(abs(a-b) for a, b in zip(corners[0], c)) < 12 for c in corners[1:]):
                        diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, corners[0]))
                        channels = diff.split()
                        distance = ImageChops.lighter(ImageChops.lighter(channels[0], channels[1]), channels[2])
                        mask = distance.point(lambda value: 0 if value < 24 else 255)
                        for point in ((0, 0), (rgb.width-1, 0), (0, rgb.height-1), (rgb.width-1, rgb.height-1)):
                            if mask.getpixel(point) == 0:
                                ImageDraw.floodfill(mask, point, 128)
                        foreground.putalpha(mask.point(lambda value: 0 if value == 128 else 255))
                    else:
                        from tara.cutout import make_cutout
                        cut = root / f"cut-{index}.png"
                        try:
                            make_cutout(paths[index], cut)
                        except ValueError:
                            # Some references cannot be segmented. Retain the
                            # direct guides and let the visual review decide.
                            with conditioned_references(paths, labels) as guides:
                                yield guides
                            return
                        with Image.open(cut) as source:
                            foreground = source.convert("RGBA")
                bounds = foreground.getchannel("A").getbbox()
                if not bounds:
                    raise ValueError(f"Could not isolate {labels[index]} for scene staging.")
                foreground = foreground.crop(bounds)
                name = str(labels[index]).removeprefix("Object: ")
                placement = (placements or {}).get(name, {})
                def coordinate(key, default):
                    try:
                        value = float(placement[key])
                        return min(1.0, max(0.0, value)) if math.isfinite(value) else default
                    except (KeyError, TypeError, ValueError, OverflowError):
                        return default
                center = coordinate("x", (position + 1) / (len(group) + 1) if is_character else
                                    .62 + .30 * (position + 1) / (len(group) + 1))
                bottom = coordinate("y", .92 if is_character else .83) * height
                target_height = max(1, round(coordinate("h", .72 if is_character else .27) * height))
                max_size = (int(width * .42), int(height * .72)) if is_character else (
                    int(width * .22), int(height * .27))
                max_size = (max_size[0], min(height, target_height))
                foreground.thumbnail(max_size, Image.Resampling.LANCZOS)
                # Enlarge small reference cutouts to their intended staging size.
                scale = min(max_size[0] / foreground.width, max_size[1] / foreground.height)
                if scale > 1:
                    foreground = foreground.resize((round(foreground.width * scale), round(foreground.height * scale)),
                                                   Image.Resampling.LANCZOS)
                x = max(0, min(width - foreground.width, round(width * center - foreground.width / 2)))
                y = max(0, min(height - foreground.height, round(bottom - foreground.height)))
                canvas.alpha_composite(foreground, (x, y))
        guide = root / "layout.png"
        canvas.convert("RGB").save(guide)
        yield [guide]
