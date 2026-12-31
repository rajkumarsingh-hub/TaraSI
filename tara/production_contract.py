"""One production contract for every New Video pipeline.

Phosphene/LTX-Desktop learnings, applied generically to deterministic
(stick/still) and model (LTX) pipelines alike:

- preflight: estimate frames/time and draft size before starting, warn
  when the request is heavy for the machine instead of discovering it
  mid-render;
- progress: real-unit counts with elapsed/ETA/heartbeat, one owner
  (``record_pipeline_stage`` in video_production) for stage state;
- retake/extend: re-render only the named scene, keep the rest;
- route guard: a deterministic style (stick figure) can never be routed
  to LTX/LipDub/load-video-model work -- fail direct with a clear reason
  instead of silently falling back to the model pipeline.
"""
from __future__ import annotations

import time

# Routes that load or run a video model. Stick-figure production is
# deterministic drawing + measured narration; none of these may run for it.
MODEL_ROUTES = frozenset({
    "ltx", "lipdub", "lip_sync", "load_model", "model",
    "character_video", "animate_model", "video_model",
})


def guard_model_route(manifest_or_style, route):
    """Fail direct if a stick-figure generation is routed to model work."""
    from tara.stick_figure import is_stick_figure

    if is_stick_figure(manifest_or_style) and str(route).lower() in MODEL_ROUTES:
        raise ValueError(
            "Stick figure animation is drawn deterministically with "
            "narration; it never uses LTX, LipDub or a video model. "
            "Prepare and approve the stick scenes, then export.")
    return True


def _scene_seconds(scene, fps):
    if isinstance(scene, dict):
        if scene.get("duration") is not None:
            return max(0.0, float(scene["duration"]))
        if scene.get("end") is not None and scene.get("start") is not None:
            return max(0.0, (float(scene["end"]) - float(scene["start"])) / fps)
        return 3.0
    return max(0.0, float(getattr(scene, "duration", 3.0) or 3.0))


def preflight(scenes, width, height, fps=24, ram_gb=24, render_fps=12.0,
              planned_duration=None, measured_narration_seconds=None):
    """Estimate fit/time before rendering; never silently downscale.

    ``draft`` is the small size a draft pass should use; the final render
    keeps the requested size (draft-small, finish kept scenes only).
    """
    fps = max(1, int(fps))
    width, height = max(1, int(width)), max(1, int(height))
    frames = sum(max(1, int(round(_scene_seconds(s, fps) * fps)))
                 for s in scenes)
    estimated = frames / max(1.0, float(render_fps))
    warnings = []
    if width * height > 576 * 1024 and ram_gb <= 24:
        warnings.append(
            "Above 576p on 24GB: draft first, finish kept scenes only.")
    # Plan vs measured narration: narration-measured timelines win at
    # export, so warn before rendering when they diverge materially
    # from the planned duration instead of surprising at export.
    measured = measured_narration_seconds
    if measured is None:
        measured = sum(_scene_seconds(s, fps) for s in scenes)
    duration_warning = None
    if planned_duration:
        planned = float(planned_duration)
        if planned > 0 and abs(float(measured) - planned) > max(1.0, planned * 0.10):
            duration_warning = (
                f"Measured narration is {float(measured):.1f}s but the "
                f"plan is {planned:.1f}s; the export follows the "
                "measured narration timeline.")
            warnings.append(duration_warning)
    if estimated > 600:
        warnings.append(
            f"Estimated render time is about {estimated / 60:.0f} minutes; "
            "consider a shorter script or lower resolution.")
    draft_w = min(320, width)
    draft_h = max(2, round(draft_w * height / width / 2) * 2)
    return {"scenes": len(scenes), "frames": frames,
            "planned_duration": (float(planned_duration)
                                 if planned_duration else None),
            "measured_narration_seconds": round(float(measured), 2),
            "duration_warning": duration_warning,
            "estimated_seconds": round(estimated, 1),
            "fits": width * height <= 576 * 1024 or ram_gb > 24,
            "warnings": warnings,
            "draft": {"width": draft_w, "height": draft_h}}


class Progress:
    """Real-unit progress with elapsed/ETA/heartbeat for one stage."""

    def __init__(self, total, stage="render", started=None):
        self.total = max(1, int(total))
        self.done = 0
        self.stage = stage
        self.t0 = time.monotonic() if started is None else started

    def update(self, done):
        self.done = max(0, min(self.total, int(done)))
        elapsed = max(0.0, time.monotonic() - self.t0)
        rate = self.done / elapsed if elapsed > 0 and self.done else 0
        eta = (self.total - self.done) / rate if rate else None
        return {"stage": self.stage, "done": self.done, "total": self.total,
                "fraction": round(self.done / self.total, 4),
                "percent": round(100 * self.done / self.total, 1),
                "elapsed_seconds": round(elapsed, 1),
                "eta_seconds": round(eta, 1) if eta is not None else None,
                "heartbeat": round(elapsed, 1)}


def elapsed_eta(started_at, fraction, now=None):
    """Elapsed/ETA seconds for a stage started at ``started_at`` (epoch)."""
    if not started_at:
        return None, None
    elapsed = max(0.0, (time.time() if now is None else now) - float(started_at))
    fraction = float(fraction or 0)
    eta = elapsed * (1 - fraction) / fraction if 0 < fraction < 1 else (
        0.0 if fraction >= 1 else None)
    return round(elapsed, 1), (round(eta, 1) if eta is not None else None)


def retake_plan(scenes, index, extend_seconds=0.0):
    """Retake (and optionally extend) one scene; keep every other scene."""
    if not 0 <= index < len(scenes):
        raise ValueError("Scene index out of range")
    if extend_seconds and float(extend_seconds) < 0:
        raise ValueError("Extend seconds cannot be negative")
    plan = [dict(s) if isinstance(s, dict) else s for s in scenes]
    if extend_seconds:
        scene = plan[index]
        if isinstance(scene, dict):
            scene["duration"] = _scene_seconds(scene, 24) + float(extend_seconds)
    return {"retake": [index],
            "keep": [i for i in range(len(scenes)) if i != index],
            "extend_seconds": float(extend_seconds or 0),
            "scenes": plan}
