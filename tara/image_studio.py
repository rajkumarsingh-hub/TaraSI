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
        prompt = str(data.get("prompt") or "").strip()
        if not prompt or len(prompt) > 4000:
            raise ValueError("Enter an image prompt of up to 4,000 characters.")
        style = data.get("style", "cinematic")
        styles = {
            "cartoon": "Cinematic cartoon 3D render, playful shapes and exaggerated expressions.",
            "cinematic": "Cinematic stylized 3D render, designed shapes, polished materials and cinematic lighting.",
            "realistic": "Photorealistic image, natural materials and high quality camera realism.",
        }
        if style not in styles:
            raise ValueError("Choose a valid image style.")
        dimensions = {"1:1": (768, 768), "16:9": (1024, 576), "9:16": (576, 1024)}
        # The local generator supports dimensions in multiples of 64.
        dimensions.update({"16:9": (1024, 576), "9:16": (576, 1024)})
        ratio = data.get("aspect", "1:1")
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
        name = re.sub(r"[^\w .-]+", "", str(data.get("name") or "Image Studio")).strip(" .")[:100] or "Image Studio"
        if not name.lower().endswith(".png"):
            name += ".png"
        arguments = {"prompt": styles[style] + " " + prompt, "path": name,
                     "width": width, "height": height, "reference_images": refs}
        with self.lock:
            if any(job["status"] in {"running", "cancelling"} for job in self.jobs.values()):
                raise ValueError("An image is already being generated. Wait for it to finish or cancel it.")
            job_id = uuid.uuid4().hex
            cancel = threading.Event()
            self.jobs[job_id] = {"id": job_id, "status": "running", "started_at": time.time(), "cancel": cancel}
        threading.Thread(target=self._run, args=(job_id, arguments, cancel), daemon=True).start()
        return self.get(job_id)

    def _run(self, job_id, arguments, cancel):
        try:
            slot = try_acquire_video_slot()
            if slot is None:
                raise ValueError("The local video or image generator is busy. Try again when it finishes.")
            with slot:
                tools = Toolbox(self.settings, FolderPolicy([]), None, lambda *args: False)
                result = tools.create_image(arguments, studio_library=self.media, cancel_event=cancel)
            with self.lock:
                job = self.jobs[job_id]
                if result.startswith("TARA_STUDIO_IMAGE:"):
                    job.update(status="complete", media=json.loads(result.split(":", 1)[1]))
                else:
                    job.update(status="cancelled" if cancel.is_set() else "failed", error=result)
                job["finished_at"] = time.time()
        except Exception as exc:
            with self.lock:
                self.jobs[job_id].update(status="cancelled" if cancel.is_set() else "failed",
                                         error=str(exc)[:400], finished_at=time.time())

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
