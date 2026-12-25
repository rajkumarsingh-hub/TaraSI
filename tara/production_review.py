"""Conservative visual review of scene boundaries, identity and mouth motion."""
import json
from pathlib import Path


def frame_at(video, frame, target, stop, full_resolution=False):
    from tara.video_production import run
    target.parent.mkdir(parents=True, exist_ok=True)
    scale = "" if full_resolution else ",scale=768:768:force_original_aspect_ratio=decrease"
    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", video,
         "-vf", f"select=eq(n\\,{max(0, int(frame))})" + scale,
         "-frames:v", "1", target], stop)
    if not target.is_file():
        raise ValueError("The boundary frame could not be extracted.")
    return target


def assess(storyboards, images, instruction, score_names):
    from tara.video_production import encoded_image
    properties = {name: {"type": "integer", "minimum": 0, "maximum": 100} for name in score_names}
    properties.update(compatible={"type": "boolean"}, reason={"type": "string"})
    payload = {"model": storyboards.settings.model, "stream": False, "think": False,
               "format": {"type": "object", "properties": properties, "required": list(properties),
                          "additionalProperties": False}, "options": {"temperature": 0},
               "messages": [{"role": "user", "content": instruction +
               " Score each dimension 0 to 100 from visible evidence; use compatible=false when uncertain. "
               "Explain specific observations. Do not infer audio from images.",
               "images": [encoded_image(p, 512) for p in images]}]}
    value = json.loads(storyboards.vision_chat(payload, timeout=180)["message"]["content"])
    if not isinstance(value.get("compatible"), bool) or not isinstance(value.get("reason"), str):
        raise ValueError("The visual assessment was incomplete.")
    if any(type(value.get(n)) is not int or not 0 <= value[n] <= 100 for n in score_names):
        raise ValueError("The visual scores were incomplete.")
    return value


def boundary(storyboards, root, scenes, index, fps, stop):
    """Reuse a previous ending only when framing and physical state agree."""
    if index == 0:
        return None, {"status": "not_applicable"}
    before, current = scenes[index-1], scenes[index]
    scene_id = current["shot"].get("scene_id")
    same_scene = (scene_id and scene_id == before["shot"].get("scene_id")) or (
        current["shot"] == before["shot"] and current.get("parts", 1) > 1)
    if not same_scene or before.get("video_status") not in {"ready", "approved"}:
        return None, {"status": "cut"}
    try:
        last = frame_at(root / f"clip-{index-1}.mp4", before["end"]-before["start"]-1,
                        root / "boundaries" / f"end-{index-1}.png", stop, full_resolution=True)
        opening = root / f"scene-{index}.png"
        result = assess(storyboards, [last, opening],
            "First image is the previous clip's last frame; second is the approved next opening. "
            "Determine whether the FIRST image can directly replace the second without changing the "
            "requested camera, pose, lighting, object location, count or direction of motion. "
            "A deliberate cut or changed action is not compatible. Next shot: " +
            json.dumps(current["shot"], ensure_ascii=False), ["identity", "physical_continuity", "framing"])
        use = result["compatible"] and min(result[n] for n in ("identity", "physical_continuity", "framing")) >= 90
        return (last if use else None), {"status": "reused" if use else "separate_opening", **result}
    except InterruptedError:
        raise
    except Exception as exc:
        return None, {"status": "unavailable", "reason": str(exc)[:250]}


def identity_score(storyboards, root, scene, index, samples):
    refs = [root / "designs" / (ident + ".png") for ident in scene.get("design_ids", [])]
    refs = [p for p in refs if p.is_file()][:4]
    if not refs:
        return {"status": "unavailable", "reason": "No canonical references."}
    try:
        result = assess(storyboards, [*refs, *samples[:4]],
            f"First {len(refs)} images are canonical designs; remaining images are ordered samples "
            "of one animated shot. Compare visible identities, proportions, clothing, object shape, "
            "count and location. Check deformation, duplication, teleportation, disappearance and "
            "unexplained effects against the requested action. Shot: " + json.dumps(scene["shot"], ensure_ascii=False),
            ["identity", "physical_continuity"])
        return {"status": "estimated", **result}
    except Exception as exc:
        return {"status": "unavailable", "reason": str(exc)[:250]}


def mouth_score(storyboards, root, index, scene, intervals, fps, stop):
    """A visual timing proxy; it cannot establish phoneme level synchronization."""
    start, end = scene["start"]/fps, scene["end"]/fps
    active = [(max(a, start)-start, min(b, end)-start) for a, b in intervals if a < end and b > start]
    if not active:
        return {"status": "not_requested"}
    try:
        a, b = max(active, key=lambda pair: pair[1]-pair[0])
        positions = [a+(b-a)*i/7 for i in range(8)]
        frames = [frame_at(root / f"clip-{index}.mp4", min(scene["end"]-scene["start"]-1, round(t*fps)),
                           root / "boundaries" / f"mouth-{index}-{i}.png", stop)
                  for i, t in enumerate(positions)]
        result = assess(storyboards, frames,
            "These ordered frames sample the visible speaker during the planned dialogue interval. "
            "Assess whether the intended speaker is visible and mouth shapes change naturally across "
            "the interval. This is a visual proxy, not audio or phoneme verification. "
            "Shot: " + json.dumps(scene["shot"], ensure_ascii=False), ["mouth_motion", "speaker_visibility"])
        return {"status": "visual_proxy", **result}
    except InterruptedError:
        raise
    except Exception as exc:
        return {"status": "unavailable", "reason": str(exc)[:250]}
