"""Local Image Studio generation jobs, backed by Tara's image generator."""
from __future__ import annotations

import base64
import json
import re
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

from tara.policy import FolderPolicy
from tara.tools import Toolbox
from tara.video_slot import try_acquire_video_slot


class ImageStudioJobs:
    def __init__(self, settings, media_library, service=None):
        self.settings = settings
        self.media = media_library
        self.service = service
        self.lock = threading.Lock()
        self.jobs = {}

    def start(self, data):
        character_id = str(data.get("character_id") or "")
        mapping_preview = bool(character_id and data.get("mapping_preview_style"))
        analysis_id = ""
        video_reference = None
        scene_character_id = str(data.get("scene_character_id") or "")
        scene_character = None
        if scene_character_id:
            from tara.storyboard import storyboard_characters
            from tara.character_assets import character_image_references
            scene_character = next((c for c in storyboard_characters(self.settings) if c["id"] == scene_character_id), None)
            if not scene_character:
                raise ValueError("The selected character is unavailable.")
            data = {**data, "style": scene_character.get("storyboard_style") or "cinematic",
                    "reference_id": data.get("reference_id") or next(iter(character_image_references(scene_character, self.media)), "")}
        if character_id:
            from tara.video import video_characters
            profile = next((c for c in video_characters(self.settings) if c['id'] == character_id), None)
            if not profile:
                raise ValueError("Character configuration is unavailable.")
            analysis_id = "" if profile.get("identity_fields") else next((str(i) for i in profile.get("reference_images", [])
                                if (self.media.get(str(i)) or {}).get("source") == "uploaded"), "")
            identity = profile.get("identity_fields") or {}
            if identity:
                appearance = "; ".join(str(identity.get(key) or "") for key in
                    ("proportions", "face", "eyes", "hair", "clothing", "accessories", "palette"))
                appearance += "; smooth, clear forehead skin"
            else:
                appearance = "\n".join(line for line in profile["description"].splitlines()
                    if not line.lower().startswith(("reference scope:", "personality and expressions:",
                        "continuity and exclusions:", "pose guidance:")))
            poses = (
                "Full body in a three-quarter walking stride, one foot forward, arms swinging gently at the sides, looking slightly to the side with a curious expression.",
                "Full body in a playful crouch, knees bent, hands resting near the knees, head turned slightly toward the viewer.",
                "Three-quarter view, relaxed standing stance with hands loosely clasped at waist height and weight shifted onto one foot.",
                "Full body turning to look over one shoulder, feet in a natural stepping stance and arms relaxed near the sides.",
            )
            revision = int(profile.get("character_image_revision") or 0)
            reference_id = next((str(i) for i in profile.get("reference_images", [])
                                 if (self.media.get(str(i)) or {}).get("source") == "uploaded"), "")
            if not reference_id and profile.get("reference_video") and profile.get("reference_inference", "both") != "audio":
                from tara.character_references import prepare_video_reference, reference_path
                prepare_video_reference(self.media, profile["reference_video"], "video")
                video_reference = reference_path(profile["reference_video"], "frame.png")
            preview_style = None
            if mapping_preview:
                from tara.video_styles import video_style
                preview_style = video_style(data["mapping_preview_style"])
            data = {**data, "prompt": "Create an original full body character design portrait. "
                    "Use the first uploaded image as the primary identity reference. Preserve apparent age, "
                    "face shape, eyes, hair silhouette, skin complexion, clothing cut, exact garment colors, "
                    "graphics and accessories. Reinterpret only the rendering style when requested. "
                    "Design a natural standing pose suited to the character's features, with a distinct "
                    "three-quarter view and both feet visible. Do not copy the source pose, camera, "
                    "Keep paired sandals or clogs identical in shape, strap count, strap width, colors, "
                    "and decoration. Mirror their construction for the left and right foot: place each "
                    "button or ornament at the same anatomical side of each sandal, or centered on both; "
                    "never flip the detail to opposite sides. Keep all straps evenly spaced and attached "
                    "symmetrically on both shoes. "
                    "background or decorations. Use a simple contrasting studio backdrop, polished materials "
                    "and soft dimensional lighting. Approved identity and outfit: " + appearance[:3000],
                    "name": profile['name'], "style": preview_style or profile.get('storyboard_style') or 'cinematic',
                    "subject": "character", "aspect": "9:16",
                    "reference_id": reference_id}
        prompt = str(data.get("prompt") or "").strip()
        if not prompt or len(prompt) > 4000:
            raise ValueError("Enter an image prompt of up to 4,000 characters.")
        style = data.get("style", "cinematic")
        from tara.video_styles import STYLE_CATEGORIES, style_direction
        if style not in STYLE_CATEGORIES and not mapping_preview:
            raise ValueError("Choose a valid image style.")
        dimensions = {"1:1": (768, 768), "16:9": (1024, 576), "9:16": (576, 1024)}
        # The local generator supports dimensions in multiples of 64.
        dimensions.update({"16:9": (1024, 576), "9:16": (576, 1024)})
        ratio = data.get("aspect", "1:1")
        subject = data.get("subject", "scene")
        if subject not in {"scene", "character", "prop"}:
            raise ValueError("Choose a valid image type.")
        if subject != "scene":
            ratio = "9:16"
        if ratio not in dimensions:
            raise ValueError("Choose a valid aspect ratio.")
        width, height = dimensions[ratio]
        refs = []
        ref_id = data.get("reference_id")
        if ref_id:
            record = self.media.get(str(ref_id))
            if not record or record.get("kind") != "image":
                raise ValueError("Choose an image from the library as reference.")
            located = self.media.locate(str(ref_id))
            if not located:
                raise ValueError("The reference image is unavailable.")
            raw = located[0].read_bytes()
            if not raw.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
                with tempfile.TemporaryDirectory(prefix="tara-reference-") as directory:
                    converted = Path(directory) / "reference.png"
                    result = subprocess.run(["sips", "-s", "format", "png", str(located[0]), "--out", str(converted)],
                                            capture_output=True, timeout=30, check=False)
                    if result.returncode or not converted.is_file():
                        raise ValueError("Tara could not convert the reference image to PNG.")
                    raw = converted.read_bytes()
            refs = [base64.b64encode(raw).decode("ascii")]
        if video_reference:
            refs = [base64.b64encode(video_reference.read_bytes()).decode("ascii")]
        name = re.sub(r"[^\w .-]+", "", str(data.get("name") or "Image Studio")).strip(" .")[:100] or "Image Studio"
        if not name.lower().endswith(".png"):
            name += ".png"
        subject_prompt = " Isolated fully visible subject on a plain contrasting studio background." if subject != "scene" else ""
        from tara.prompt_conditioning import CLEAN_FRAME
        arguments = {"prompt": style_direction(style) + " " + prompt + subject_prompt + " " + CLEAN_FRAME, "path": name,
                     "width": width, "height": height, "reference_images": refs,
                     "mapping_preview": mapping_preview,
                     "transparent": subject != "scene", "character_id": character_id, "character_style": style,
                     "scene_character": scene_character, "analysis_id": analysis_id,
                     "video_reference_id": profile.get("reference_video") if video_reference else "",
                     "identity_image_ids": [str(i) for i in profile.get("reference_images", [])
                        if (self.media.get(str(i)) or {}).get("source") == "uploaded"]}
        from tara.video import selected_video_model
        from tara.image_model import image_model_status
        model = selected_video_model(self.settings.data)
        steps = {"analysis": bool(analysis_id or video_reference), "extract": bool(not image_model_status()["ready"] and model.get("generation_enabled") and
                 model.get("id") in {"ltx23_mlx_q4", "ltx25_mlx_q8"}), "cutout": subject != "scene"}
        with self.lock:
            job_id = uuid.uuid4().hex
            cancel = threading.Event()
            self.jobs[job_id] = {"id": job_id, "status": "queued", "started_at": time.time(), "cancel": cancel,
                                 "item_id": character_id or job_id, "item_name": name.removesuffix(".png"),
                                 "activity": "character_image" if character_id else "image",
                                 "stage": "prepare", "current_operation": "Preparing image request and references",
                                 "progress_percent": 2, "pipeline_steps": self._steps("prepare", **steps),
                                 "stage_started_at": time.time(), "stage_timings": {},
                                 "operation_log": [], "unit_progress": None}
            self._event(job_id, "generation_queued", "Image generation queued", status="queued")
        from tara.pipeline_scheduler import queue_for
        def run(slot):
            with self.lock:
                job = self.jobs.get(job_id)
                if not job or cancel.is_set():
                    return
                job["status"] = "running"
                self._event(job_id, "generation_started", "Image generation started", status="running")
                self._event(job_id, "stage_started", "Preparing image request and references", stage="prepare")
            self._run(job_id, arguments, cancel, steps, slot)
        queue_for(self.service).submit(job_id, "image", name.removesuffix(".png"), run)
        return self.get(job_id)

    @staticmethod
    def _steps(stage, analysis=False, extract=True, cutout=True):
        stages = [("prepare", "Prepare character and settings")]
        if analysis:
            stages.append(("analyze", "Analyze reference appearance"))
        stages += [("render", "Render image"), ("extract", "Extract still frame"),
                   ("cutout", "Remove background"), ("save", "Save PNG")]
        stages = [(key, label) for key, label in stages if (key != "extract" or extract) and (key != "cutout" or cutout)]
        index = next((i for i, (key, _) in enumerate(stages) if key == stage), len(stages))
        return [{"id": key, "label": label, "status": "complete" if i < index else
                 "active" if i == index else "waiting"} for i, (key, label) in enumerate(stages)]

    def _run(self, job_id, arguments, cancel, steps, slot):
        def progress(stage, fraction=None, units=None):
            percentages = {"prepare": 2, "analyze": 7, "render": 20, "extract": 78,
                           "cutout": 87, "save": 96, "complete": 100}
            percent = percentages.get(stage, 2)
            if stage == "render" and fraction is not None:
                percent = 20 + 55 * max(0, min(1, fraction))
            with self.lock:
                job = self.jobs[job_id]
                old_stage = job.get("stage")
                now = time.time()
                if stage != old_stage:
                    if old_stage and job.get("stage_started_at"):
                        elapsed = max(0.0, now - float(job["stage_started_at"]))
                        job.setdefault("stage_timings", {})[old_stage] = round(elapsed, 1)
                        self._event(job_id, "stage_completed", f"{self._stage_label(old_stage)} completed", stage=old_stage,
                                    elapsed_seconds=round(elapsed, 1))
                    job["stage_started_at"] = now
                    self._event(job_id, "stage_started", self._stage_label(stage), stage=stage)
                operation = self._stage_label(stage)
                if stage == "render" and fraction is not None:
                    operation = f"Rendering image · {round(max(0, min(1, fraction)) * 100)}% of render"
                job.update(stage=stage, progress_percent=max(job.get("progress_percent", 0), round(percent, 1)),
                           pipeline_steps=self._steps(stage, **steps), current_operation=operation,
                           updated_at=now)
                if stage == "render" and fraction is not None:
                    job["render_fraction"] = max(0.0, min(1.0, float(fraction)))
                if units:
                    job["unit_progress"] = units
                elif stage != "render":
                    job.pop("unit_progress", None)
                self._update_estimate(job, now)
                self._event(job_id, "progress", operation=operation, stage=stage,
                            progress_percent=job.get("progress_percent"), status=job.get("status"),
                            unit_progress=units or job.get("unit_progress"))
        try:
            with slot:
                if arguments.get("character_id") and not cancel.is_set():
                    from tara.video import video_characters
                    from tara.character_complexion import reference_skin_tone
                    profile = next((c for c in video_characters(self.settings)
                                    if c["id"] == arguments["character_id"]), None)
                    if profile:
                        tone = reference_skin_tone(self.media, profile) or profile.get("skin_tone_hex", "")
                        if tone:
                            arguments["skin_tone_hex"] = tone
                if arguments.get("video_reference_id") and not cancel.is_set():
                    from tara.character_references import analyze_character_video
                    progress("analyze")
                    guide, description = analyze_character_video(self.settings, self.media, arguments["video_reference_id"])
                    arguments["reference_images"] = arguments.get("reference_images") or [guide]
                    arguments["identity_guide"] = True
                    arguments["reference_identity"] = description
                elif arguments.get("analysis_id") and not cancel.is_set():
                    from tara.video_episodes import analyze_brief_images
                    progress("analyze")
                    try:
                        descriptions = analyze_brief_images(self.settings, [arguments["analysis_id"]], self.media,
                            instruction="Return JSON with a description string. Describe only the visible character's "
                            "facial features, hair, body proportions, clothing, colors and accessories. "
                            "Exclude pose, expression, camera angle, background, lighting and rendering style. "
                            "Do not infer identity or personal history.")
                        arguments["reference_identity"] = descriptions[0]["description"]
                    except Exception:
                        with self.lock:
                            self.jobs[job_id]["note"] = "Reference analysis was unavailable; the saved character description was used."
                if arguments.get("identity_image_ids") and not cancel.is_set():
                    from tara.video_episodes import analyze_brief_images
                    progress("analyze")
                    # Full-body uploaded images retain clothing and proportions. The video face
                    # guide is secondary and never supplies the output frame.
                    image_guides = []
                    for image_id in arguments["identity_image_ids"]:
                        located = self.media.locate(image_id)
                        if not located:
                            raise ValueError("The uploaded character image is unavailable.")
                        image_guides.append(base64.b64encode(located[0].read_bytes()).decode("ascii"))
                    arguments["reference_images"] = image_guides + (arguments.get("reference_images") or []
                        if arguments.get("video_reference_id") else [])
                    arguments["identity_guide"] = True
                    arguments["full_body_guide"] = True
                    try:
                        observed = analyze_brief_images(self.settings, arguments["identity_image_ids"][:1], self.media,
                            instruction="Return JSON with a description of the visible character's face, hair, skin "
                            "complexion, proportions, exact outfit colors, graphics and accessories. This uploaded "
                            "image is the primary identity reference. Exclude pose, background and lighting.")
                        arguments["reference_identity"] = ("Primary uploaded image: " + observed[0]["description"]
                            + ". Secondary video observations: " + arguments.get("reference_identity", ""))[:3000]
                    except Exception:
                        with self.lock:
                            self.jobs[job_id]["note"] = "Image analysis was unavailable; the uploaded image still guides identity."
                if cancel.is_set():
                    raise ValueError("Character image generation cancelled.")
                progress("render")
                tools = Toolbox(self.settings, FolderPolicy([]), None, lambda *args: False)
                result = tools.create_image(arguments, studio_library=self.media, cancel_event=cancel,
                                            progress_callback=progress)
            with self.lock:
                job = self.jobs[job_id]
                if result.startswith("TARA_STUDIO_IMAGE:"):
                    media = json.loads(result.split(":", 1)[1])
                    if arguments.get('character_id') and not arguments.get('mapping_preview'):
                        from tara.video import video_characters
                        profile = next((c for c in video_characters(self.settings)
                                        if c['id'] == arguments['character_id']), None)
                        if not profile:
                            raise ValueError('Character configuration was removed during generation.')
                        profile['character_image_id'] = media['id']
                        profile['character_image_revision'] = int(profile.get('character_image_revision') or 0) + 1
                        if arguments.get("skin_tone_hex"):
                            profile["skin_tone_hex"] = arguments["skin_tone_hex"]
                        profile.setdefault('storyboard_style', arguments['character_style'])
                        self.settings.save()
                    job.update(status="complete", media=media, stage="complete", progress_percent=100,
                               current_operation="Image saved to the media library", pipeline_steps=self._steps("complete", **steps))
                    self._event(job_id, "stage_completed", "Image saved to the media library", stage="save")
                    self._event(job_id, "generation_complete", "Image generation completed successfully", status="complete")
                else:
                    job.update(status="cancelled" if cancel.is_set() else "failed", error=result)
                    job["current_operation"] = "Image generation cancelled" if cancel.is_set() else "Image generation failed"
                    self._event(job_id, "generation_cancelled" if cancel.is_set() else "generation_failed",
                                job["current_operation"], status=job["status"], error=str(result)[:400])
                    job["pipeline_steps"] = [{**step, "status": job["status"] if step["status"] == "active" else step["status"]}
                                             for step in job.get("pipeline_steps", [])]
                job["finished_at"] = time.time()
        except Exception as exc:
            with self.lock:
                job = self.jobs[job_id]
                status = "cancelled" if cancel.is_set() else "failed"
                job.update(status=status, error=str(exc)[:400], finished_at=time.time())
                job["current_operation"] = "Image generation cancelled" if status == "cancelled" else "Image generation failed"
                self._event(job_id, "generation_cancelled" if status == "cancelled" else "generation_failed",
                            job["current_operation"], status=status, error=str(exc)[:400])
                job["pipeline_steps"] = [{**step, "status": status if step["status"] == "active" else step["status"]}
                                         for step in job.get("pipeline_steps", [])]

    def get(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                raise ValueError("Image generation job not found.")
            now = time.time()
            if job.get("status") in {"running", "cancelling"}:
                self._update_estimate(job, now)
            result = {key: value for key, value in job.items() if key != "cancel"}
            result["elapsed_seconds"] = round(max(0, now - float(job.get("started_at", now))), 1)
            return result

    @staticmethod
    def _stage_label(stage):
        return {"prepare": "Preparing image request and references", "analyze": "Analyzing character references",
                "render": "Rendering image with the selected model", "extract": "Extracting the final still frame",
                "cutout": "Removing the background", "save": "Saving image to the media library",
                "complete": "Image generation completed"}.get(stage, str(stage).replace("_", " ").title())

    def _event(self, job_id, event, operation, **fields):
        job = self.jobs.get(job_id)
        if job is None:
            return
        row = {"event": event, "timestamp": time.time(), "operation": operation, **fields}
        log = job.setdefault("operation_log", [])
        log.append(row)
        del log[:-200]
        store = getattr(self, "operation_log", None)
        if store:
            store.record(job.get("activity", "image"), job.get("item_id", job_id),
                         job.get("item_name", "Image generation"), event, job_id=job_id,
                         operation=operation, stage=fields.get("stage", job.get("stage")),
                         status=fields.get("status", job.get("status")),
                         progress_percent=job.get("progress_percent"),
                         error=fields.get("error") or job.get("error"), **{k:v for k,v in fields.items() if k not in {"error", "stage", "status", "progress_percent"}})

    def _update_estimate(self, job, now):
        if job.get("status") not in {"running", "cancelling"}:
            job["estimated_remaining_seconds"] = 0 if job.get("status") == "complete" else None
            return
        stage = str(job.get("stage") or "prepare")
        stages = job.get("pipeline_steps", [])
        weights = {"prepare": 5, "analyze": 12, "render": 58, "extract": 10, "cutout": 9, "save": 6}
        known = dict(job.get("stage_timings") or {})
        current_elapsed = max(0, now - float(job.get("stage_started_at") or now))
        current_fraction = 0.0
        if stage == "render" and job.get("unit_progress"):
            units = job["unit_progress"]
            total = max(1, int(units.get("total") or 0))
            current_fraction = max(0, min(0.98, int(units.get("completed") or 0) / total))
        elif stage == "render" and "render_fraction" in job:
            current_fraction = max(0, min(0.98, float(job["render_fraction"])))
        estimates = []
        for step in stages:
            key = step["id"]
            if step["status"] in {"complete", "skipped"}:
                continue
            weight = weights.get(key, 8)
            if key == stage:
                if key == "render":
                    fraction = max(current_fraction, max(0, min(0.95, (float(job.get("progress_percent") or 20) - 20) / 55)))
                    measured = current_elapsed / fraction if fraction > 0.03 else max(120, current_elapsed * 2.5)
                    estimates.append(max(2, measured * (1 - fraction)))
                else:
                    measured = known.get(key)
                    estimates.append(max(2, current_elapsed * 0.6 if measured is None else measured * 0.55))
            else:
                estimates.append(known.get(key, {"prepare": 5, "analyze": 25, "extract": 18, "cutout": 15, "save": 5}.get(key, 10)))
        job["estimated_remaining_seconds"] = max(2, round(sum(estimates))) if estimates else 2

    def cancel(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                raise ValueError("Image generation job not found.")
            if job["status"] == "queued":
                from tara.pipeline_scheduler import queue_for
                queue_for(self.service).cancel(job_id)
                job["cancel"].set()
                job.update(status="cancelled", error="Image generation cancelled while waiting.", finished_at=time.time())
            elif job["status"] == "running":
                job["cancel"].set()
                job["status"] = "cancelling"
        return self.get(job_id)
