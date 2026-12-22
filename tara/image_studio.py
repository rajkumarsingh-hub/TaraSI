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
    def __init__(self, settings, media_library):
        self.settings = settings
        self.media = media_library
        self.lock = threading.Lock()
        self.jobs = {}

    def start(self, data):
        character_id = str(data.get("character_id") or "")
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
            data = {**data, "prompt": "Create an original full body character design portrait. "
                    "Use the first uploaded image as the primary identity reference. Preserve apparent age, "
                    "face shape, eyes, hair silhouette, skin complexion, clothing cut, exact garment colors, "
                    "graphics and accessories. Reinterpret only the rendering style when requested. "
                    "Design a natural standing pose suited to the character's features, with a distinct "
                    "three-quarter view and both feet visible. Do not copy the source pose, camera, "
                    "background or decorations. Use a simple contrasting studio backdrop, polished materials "
                    "and soft dimensional lighting. Approved identity and outfit: " + appearance[:3000],
                    "name": profile['name'], "style": profile.get('storyboard_style') or 'cinematic',
                    "subject": "character", "aspect": "9:16",
                    "reference_id": reference_id}
        prompt = str(data.get("prompt") or "").strip()
        if not prompt or len(prompt) > 4000:
            raise ValueError("Enter an image prompt of up to 4,000 characters.")
        style = data.get("style", "cinematic")
        from tara.video_styles import STYLE_CATEGORIES, style_direction
        if style not in STYLE_CATEGORIES:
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
        arguments = {"prompt": style_direction(style) + " " + prompt + subject_prompt, "path": name,
                     "width": width, "height": height, "reference_images": refs,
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
            if any(job["status"] in {"running", "cancelling"} for job in self.jobs.values()):
                raise ValueError("An image is already being generated. Wait for it to finish or cancel it.")
            job_id = uuid.uuid4().hex
            cancel = threading.Event()
            self.jobs[job_id] = {"id": job_id, "status": "running", "started_at": time.time(), "cancel": cancel,
                                 "stage": "prepare", "progress_percent": 2, "pipeline_steps": self._steps("prepare", **steps)}
        threading.Thread(target=self._run, args=(job_id, arguments, cancel, steps), daemon=True).start()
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

    def _run(self, job_id, arguments, cancel, steps):
        def progress(stage, fraction=None, units=None):
            percentages = {"prepare": 2, "analyze": 7, "render": 20, "extract": 78,
                           "cutout": 87, "save": 96, "complete": 100}
            percent = percentages.get(stage, 2)
            if stage == "render" and fraction is not None:
                percent = 20 + 55 * max(0, min(1, fraction))
            with self.lock:
                job = self.jobs[job_id]
                job.update(stage=stage, progress_percent=max(job.get("progress_percent", 0), round(percent, 1)),
                           pipeline_steps=self._steps(stage, **steps))
                if units:
                    job["unit_progress"] = units
                elif stage != "render":
                    job.pop("unit_progress", None)
        try:
            slot = try_acquire_video_slot()
            if slot is None:
                raise ValueError("The local video or image generator is busy. Try again when it finishes.")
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
                    if arguments.get('character_id'):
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
                               pipeline_steps=self._steps("complete", **steps))
                else:
                    job.update(status="cancelled" if cancel.is_set() else "failed", error=result)
                    job["pipeline_steps"] = [{**step, "status": job["status"] if step["status"] == "active" else step["status"]}
                                             for step in job.get("pipeline_steps", [])]
                job["finished_at"] = time.time()
        except Exception as exc:
            with self.lock:
                job = self.jobs[job_id]
                status = "cancelled" if cancel.is_set() else "failed"
                job.update(status=status, error=str(exc)[:400], finished_at=time.time())
                job["pipeline_steps"] = [{**step, "status": status if step["status"] == "active" else step["status"]}
                                         for step in job.get("pipeline_steps", [])]

    def get(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                raise ValueError("Image generation job not found.")
            return {key: value for key, value in job.items() if key != "cancel"}

    def cancel(self, job_id):
        with self.lock:
            job = self.jobs.get(job_id)
            if not job:
                raise ValueError("Image generation job not found.")
            if job["status"] == "running":
                job["cancel"].set()
                job["status"] = "cancelling"
        return self.get(job_id)
