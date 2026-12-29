"""Persistent, local storyboard production. Assets are immutable and content addressed."""
from __future__ import annotations

import hashlib
from functools import lru_cache
import json
import os
from pathlib import Path
import re
import select
import signal
import pty
import shutil
import subprocess
import threading
import time
import uuid

from tara.config import DATA_DIR
from tara.diagnostics import log_exception
from tara.model_providers import provider_for_model
from tara.video import (selected_video_model, video_characters, save_video_character,
                        video_frame_count, video_dimensions, video_export_dimensions)
from tara.video_slot import try_acquire_video_slot
from tara.ltx_speed import render_environment
from tara.video_styles import STYLE_CATEGORIES, style_direction

STYLES = {key: style_direction(category) for key, category in STYLE_CATEGORIES.items()}
SCENE_REVIEW_CHECKS = ("style", "identity", "location", "props", "interaction", "no_duplicates")
MOTION_REVIEW_CHECKS = ("style", "identity", "continuity", "action", "physical_motion")


def review_schema(checks):
    properties = {key: {"type": "boolean"} for key in ("passed", *checks)}
    properties["reason"] = {"type": "string"}
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


def review_verdict(value, checks):
    """A bare approval or missing evidence cannot approve generated media."""
    if not isinstance(value, dict) or not isinstance(value.get("passed"), bool):
        raise ValueError("Invalid visual review response.")
    reason = value.get("reason")
    if not isinstance(reason, str) or len(reason.strip()) < 12 or any(
            not isinstance(value.get(key), bool) for key in checks):
        raise ValueError("Visual review did not provide all required checks and evidence.")
    failed = [key for key in checks if not value[key]]
    return value["passed"] and not failed, (reason + (" Checks failed: " + ", ".join(failed) if failed else ""))[:600]


WEIGHTS = {"planning": 8, "characters": 12, "locations": 10, "images": 20,
           "review": 10, "animation": 35, "export": 5}
DAY = 86400
ROOT = DATA_DIR / "storyboards"


class StoryboardCancelled(Exception):
    pass


def _id():
    return uuid.uuid4().hex


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


@lru_cache(maxsize=128)
def _asset_thumbnail(path, modified, size):
    if Path(path).suffix.lower() in {'.mp4', '.mov', '.webm'}:
        result = subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-i', path, '-frames:v', '1',
                                 '-vf', 'scale=480:480:force_original_aspect_ratio=decrease',
                                 '-f', 'image2pipe', '-vcodec', 'mjpeg', '-'], capture_output=True, timeout=30)
        if result.returncode or not result.stdout:
            raise ValueError('Could not prepare the video thumbnail.')
        return result.stdout
    from tara.media_library import _image_thumbnail
    source = Path(path)
    data, _, _ = _image_thumbnail(source.read_bytes(), source.suffix.lower())
    return data


def _atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = path.with_suffix("." + _id() + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _schema():
    def obj(**fields):
        return {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}
    def arr(item, n):
        return {"type": "array", "items": item, "maxItems": n}
    s = {"type": "string"}
    char = obj(name=s, identity=s, outfit=s, voice_hint=s)
    place = obj(name=s, description=s)
    line = obj(speaker=s, text=s)
    shot = obj(location=s, characters=arr(s, 8), props=arr(s, 24), action=s, camera=s,
               lighting=s, sound=s, duration_seconds={"type": "number"},
               dialogue=arr(line, 8), narration=s)
    return obj(characters=arr(char, 8), locations=arr(place, 40), props=arr(place, 80), shots=arr(shot, 120))


def validate_plan(plan):
    if not isinstance(plan, dict) or not isinstance(plan.get("shots"), list) or not plan["shots"]:
        raise ValueError("The blueprint needs at least one shot.")
    for key in ("characters", "locations", "props"):
        if not isinstance(plan.get(key), list):
            raise ValueError(f"The blueprint needs a {key} list.")
        names = [str(x.get("name") or "").strip() for x in plan[key] if isinstance(x, dict)]
        if len(names) != len(plan[key]) or any(not n for n in names) or len(set(n.casefold() for n in names)) != len(names):
            raise ValueError(f"Each entry in {key} needs a unique name.")
    chars = {x["name"] for x in plan["characters"]}
    locations = {x["name"] for x in plan["locations"]}
    props = {x["name"] for x in plan["props"]}
    if len(plan["shots"]) > 120 or len(chars) > 8:
        raise ValueError("Use at most 120 shots and 8 characters.")
    for shot in plan["shots"]:
        if not isinstance(shot, dict) or not isinstance(shot.get("action"), str) or not shot["action"].strip():
            raise ValueError("Every shot needs an action.")
        duration = float(shot.get("duration_seconds", 0))
        if not 1 <= duration <= 20:
            raise ValueError("Each shot must last 1–20 seconds; split longer shots.")
        if shot.get("location") not in locations or not set(shot.get("characters", [])).issubset(chars) or not set(shot.get("props", [])).issubset(props):
            raise ValueError("A shot refers to an undeclared character, location or prop.")
        for line in shot.get("dialogue", []):
            if line.get("speaker") not in chars or not str(line.get("text") or "").strip():
                raise ValueError("Dialogue needs a named character and text.")
    return plan


def reconcile_generated_plan(plan):
    """Resolve spelling/case differences and include entities named only in shots."""
    if not isinstance(plan, dict):
        return plan
    indexes = {}
    for kind in ("characters", "locations", "props"):
        entries = plan.get(kind)
        if not isinstance(entries, list):
            return plan
        index = {}
        clean = []
        for entry in entries:
            if not isinstance(entry, dict):
                return plan
            name = str(entry.get("name") or "").strip()
            key = " ".join(name.casefold().split())
            if key and key not in index:
                entry["name"] = name
                index[key] = name
                clean.append(entry)
        plan[kind] = clean
        indexes[kind] = index

    def resolve(kind, value):
        if not isinstance(value, str) or not value.strip():
            return value
        name = value.strip()
        key = " ".join(name.casefold().split())
        if key not in indexes[kind]:
            indexes[kind][key] = name
            entry = ({"name": name, "identity": "", "outfit": "", "voice_hint": ""}
                     if kind == "characters" else {"name": name, "description": ""})
            plan[kind].append(entry)
        return indexes[kind][key]

    for shot in plan.get("shots", []):
        if not isinstance(shot, dict):
            continue
        if not shot.get("location") and len(plan["locations"]) == 1:
            shot["location"] = plan["locations"][0]["name"]
        shot["location"] = resolve("locations", shot.get("location"))
        for kind in ("characters", "props"):
            if isinstance(shot.get(kind), list):
                shot[kind] = list(dict.fromkeys(resolve(kind, name) for name in shot[kind] if isinstance(name, str) and name.strip()))
        for line in shot.get("dialogue", []):
            if isinstance(line, dict):
                line["speaker"] = resolve("characters", line.get("speaker"))
    return plan


def storyboard_characters(settings):
    style_map = {"cartoon": "cartoon", "cinematic_cartoon_3d": "cartoon",
                 "cinematic": "cinematic", "cinematic_stylized_3d": "cinematic",
                 "realistic": "realistic", "photorealistic_3d": "realistic",
                 "culinary_stylized_3d": "cinematic", "culinary_photorealistic_3d": "realistic",
                 "comic": "comic", "comic_book": "comic"}
    result = []
    for profile in video_characters(settings):
        specs = profile.get("video_specs") or {}
        style = profile.get("storyboard_style") or style_map.get(specs.get("style")) or "cinematic"
        result.append({**profile, "storyboard_style": style if style in STYLES else "cinematic"})
    return result


class StoryboardService:
    def __init__(self, service, media):
        self.service, self.settings, self.media = service, service.settings, media
        self.lock = threading.RLock()
        self.busy = set()
        self.deleted = set()
        self.cancel_events = {}
        self.worker = threading.local()

    def display_characters(self):
        from tara.character_assets import character_image_id
        return [{**profile, "character_image_id": character_image_id(profile, self.media)}
                for profile in storyboard_characters(self.settings)]
        ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
        (ROOT / "projects").mkdir(exist_ok=True)
        (ROOT / "assets").mkdir(exist_ok=True)

    def _path(self, ident):
        if not re.fullmatch(r"[a-f0-9]{32}", str(ident)):
            raise ValueError("Invalid storyboard ID.")
        return ROOT / "projects" / (ident + ".json")

    def load(self, ident):
        try:
            return json.loads(self._path(ident).read_text())
        except FileNotFoundError:
            raise ValueError("Storyboard project not found.") from None

    def save(self, p):
        with self.lock:
            if p["id"] in self.deleted:
                raise ValueError("This storyboard was deleted.")
            _atomic(self._path(p["id"]), p)

    def check_cancelled(self):
        token = getattr(self.worker, "cancel", None)
        if token and token.is_set():
            raise StoryboardCancelled()

    def chat(self, payload, timeout, model=None):
        token = getattr(self.worker, "cancel", None)
        if not token:
            return provider_for_model(self.settings, model).chat(payload, timeout=timeout)
        self.check_cancelled()
        parts = []
        provider = provider_for_model(self.settings, model)
        for event in provider.stream_chat({**payload, "stream": True}, timeout=timeout, cancelled=token.is_set):
            self.check_cancelled()
            parts.append(str((event.get("message") or {}).get("content") or ""))
        self.check_cancelled()
        return {"message": {"content": "".join(parts)}}

    def vision_chat(self, payload, timeout):
        from tara.video import capability_model_catalog
        selected = getattr(self.worker, "vision_model", None)
        if selected is None:
            catalog = capability_model_catalog(self.settings)
            selected = next((str(c.get("selected") or "") for c in catalog["capabilities"]
                             if c["id"] == "video_quality_review"), "")
            self.worker.vision_model = selected
        if not selected.startswith(("ollama:", "llama.cpp:")):
            raise ValueError("Choose an installed vision model for scene review.")
        if selected.startswith("llama.cpp:"):
            from tara.runtime import vision_llama_provider
            token = getattr(self.worker, "cancel", None)
            with vision_llama_provider(self.settings, selected, token.is_set if token else lambda: False) as provider:
                self.check_cancelled()
                if not token:
                    return provider.chat(payload, timeout=timeout)
                parts = []
                for event in provider.stream_chat(payload, timeout=timeout, cancelled=token.is_set):
                    self.check_cancelled()
                    parts.append(str((event.get("message") or {}).get("content") or ""))
                self.check_cancelled()
                return {"message": {"content": "".join(parts)}}
        model = selected.removeprefix("ollama:")
        if selected.startswith("ollama:"):
            # Some models advertise a very large context. Reserve only what
            # the sampled frames need on a shared-memory Mac.
            options = {**(payload.get("options") or {}), "num_ctx": 16384, "num_predict": 1200}
            payload = {**payload, "options": options, "keep_alive": 0}
        try:
            return self.chat({**payload, "model": model}, timeout, model=model)
        finally:
            if selected.startswith("ollama:"):
                # Explicitly release the model before LTX starts. Some Ollama
                # versions retain a streamed model despite keep_alive=0.
                try:
                    provider_for_model(self.settings, model).generate(
                        {"model": model, "keep_alive": 0}, timeout=5)
                except Exception as exc:
                    log_exception("storyboard", "release_ollama_model", exc)

    def event(self, p, stage, message, done=None, total=None):
        self.check_cancelled()
        with self.lock:
            if done is not None and total:
                p["progress"][stage] = min(1, max(0, done / total))
            p["activity"] = message
            p["events"].append({"time": time.time(), "stage": stage, "message": message})
            p["events"] = p["events"][-2000:]
            p["percent"] = round(sum(WEIGHTS[k] * p["progress"].get(k, 0) for k in WEIGHTS), 1)
            self.save(p)

    def launch(self, p, function, recover_status=None, job_kind=None):
        with self.lock:
            if p["id"] in self.deleted or not self._path(p["id"]).is_file():
                raise ValueError("This storyboard was deleted.")
            if p["id"] in self.busy:
                raise ValueError("This storyboard is already running.")
            self.busy.add(p["id"])
            token = threading.Event()
            self.cancel_events[p["id"]] = token
            p["job_kind"] = job_kind or ""
            p["status"] = "running"
            p["run_started_at"] = time.time()
            p.pop("run_finished_at", None)
            p.pop("last_run_seconds", None)
            p.pop("error", None)
            self.save(p)
        def run():
            self.worker.cancel = token
            self.worker.vision_model = None
            try:
                function(p)
                self.check_cancelled()
            except StoryboardCancelled:
                self.worker.cancel = None
                p["status"] = recover_status or "cancelled"
                self.event(p, "cancelled", "Generation cancelled. Completed assets are saved.")
            except Exception as exc:
                self.worker.cancel = None
                if token.is_set():
                    p["status"] = recover_status or "cancelled"
                    self.event(p, "cancelled", "Generation cancelled. Completed assets are saved.")
                else:
                    p["error"] = str(exc)[:1200]
                    p["status"] = recover_status or "failed"
                    self.event(p, "error", p["error"])
            finally:
                with self.lock:
                    self.worker.cancel = None
                    p["run_finished_at"] = time.time()
                    p["last_run_seconds"] = round(p["run_finished_at"] - p["run_started_at"], 1)
                    self.save(p)
                    self.busy.discard(p["id"])
                    self.cancel_events.pop(p["id"], None)
        threading.Thread(target=run, daemon=True).start()
        return p

    def assets(self):
        f = ROOT / "assets.json"
        return json.loads(f.read_text()) if f.exists() else {}

    def asset_image(self, key, thumbnail=False):
        if len(key) != 64 or any(c not in '0123456789abcdef' for c in key):
            raise ValueError('Storyboard image is unavailable.')
        asset = self.assets().get(key)
        if not asset or asset['kind'] not in {'image', 'video'} or not Path(asset['path']).is_file():
            raise ValueError('Storyboard image is unavailable.')
        path = Path(asset['path'])
        if thumbnail:
            stat = path.stat()
            return _asset_thumbnail(str(path), stat.st_mtime_ns, stat.st_size), 'image/jpeg'
        import mimetypes
        return path.read_bytes(), mimetypes.guess_type(path.name)[0] or 'image/png'

    def legacy_asset_types(self):
        names = {}
        paths = {}
        for project in (ROOT / 'projects').glob('*.json'):
            try:
                p = json.loads(project.read_text())
                for character in (p.get('plan') or {}).get('characters', []):
                    name = character.get('name', '').casefold()
                    for suffix in ('', ' three-quarter', ' side', ' reference'):
                        names[name + suffix] = 'character'
                for name, path in (p.get('world_refs') or {}).items():
                    paths[str(path)] = 'prop' if name.startswith('props:') else 'location'
            except (OSError, ValueError, TypeError):
                continue
        return names, paths

    @staticmethod
    def image_tile_ratio(path):
        # Storyboard stills are PNGs. Read their dimensions without decoding
        # the image so older assets keep their actual orientation in the grid.
        import struct
        try:
            with Path(path).open('rb') as stream:
                header = stream.read(24)
            if header[:8] == b'\x89PNG\r\n\x1a\n' and len(header) == 24:
                width, height = struct.unpack('>II', header[16:24])
                if width and height:
                    ratio = width / height
                    return min(('9:16', '1:1', '16:9'), key=lambda r: abs(
                        ratio - {'9:16': 9/16, '1:1': 1, '16:9': 16/9}[r]))
        except OSError:
            pass
        return None

    def touch(self, key):
        with self.lock:
            assets = self.assets()
            if key in assets:
                assets[key]["last_used_at"] = time.time()
                _atomic(ROOT / "assets.json", assets)

    def cleanup(self):
        with self.lock:
            assets = self.assets()
            now = time.time()
            removed = []
            for key, asset in list(assets.items()):
                if (not asset.get("pinned") and now - asset["last_used_at"] > 30 * DAY
                        and not self.busy and asset.get("owned")):
                    Path(asset["path"]).unlink(missing_ok=True)
                    removed.append(key)
                    del assets[key]
            if removed:
                _atomic(ROOT / "assets.json", assets)
            return removed

    def register(self, key, path, kind, label):
        with self.lock:
            assets = self.assets()
            assets[key] = {"path": str(path), "kind": kind, "label": label,
                           "last_used_at": time.time(), "owned": True}
            _atomic(ROOT / "assets.json", assets)
        return str(path)

    def cached(self, key):
        item = self.assets().get(key)
        if item and not item.get("deleted_at") and Path(item["path"]).is_file():
            self.touch(key)
            return item["path"]
        return None

    def plan(self, p):
        generated = False
        if p["mode"] == "blueprint":
            try:
                plan = json.loads(p["script"])
            except json.JSONDecodeError:
                generated = True
                plan = self.ask_plan(p, blueprint=True)
        else:
            generated = True
            plan = self.ask_plan(p, blueprint=False)
        for attempt in range(2):
            try:
                if generated:
                    plan = reconcile_generated_plan(plan)
                plan = self.validate_for_project(p, plan)
                break
            except (ValueError, TypeError, KeyError) as exc:
                if not generated or attempt:
                    raise ValueError(f"Story plan could not be mapped: {exc} Edit the story or blueprint and retry.") from exc
                self.event(p, "planning", "Correcting story references")
                plan = self.ask_plan(p, blueprint=p["mode"] == "blueprint", repair=(plan, str(exc)))
        p["plan"] = plan
        p["mapping"] = {"characters": {}, "locations": {}, "props": {}}
        p["shots"] = [{"status": "pending"} for _ in plan["shots"]]
        p["status"] = "mapping"
        self.event(p, "planning", "Story plan ready for character and location mapping", 1, 1)

    def validate_for_project(self, p, plan):
        plan = validate_plan(plan)
        limit = 60 if p["aspect"] == "9:16" else 600
        if sum(float(s["duration_seconds"]) for s in plan["shots"]) > limit:
            raise ValueError(f"This aspect ratio supports up to {limit} seconds.")
        return plan

    def ask_plan(self, p, blueprint, repair=None):
        instruction = (
            "Convert the supplied blueprint into the JSON schema. Preserve exact dialogue, scene order, "
            "actions and timings. Fill only missing production details. "
            if blueprint else
            "Expand the brief into a complete coherent storyboard. Specify all characters, locations, "
            "props, action, camera, lighting, sound and dialogue. "
        )
        payload = {"model": self.settings.model, "stream": False, "think": False, "format": _schema(),
                   "options": {"temperature": 0.2, "num_predict": 12000},
                   "messages": [{"role": "system", "content": instruction +
                    "Use exact declared names in shot references. Each shot lasts 1–20 seconds. "
                    "Split longer actions into shots. Keep dialogue short enough for the shot. "
                    "Use empty lists or strings for unused fields. No subtitles or on-screen text. "
                    "Respect colors explicitly specified in the story. Otherwise choose distinct, "
                    "coordinated colors for clothing, props and locations that fit the selected visual style. "
                    "For a brief, write dialogue and narration in the selected spoken language: " + p["language"] +
                    ". Preserve supplied blueprint dialogue exactly. Visual style: " + STYLES[p["style"]]},
                    {"role": "user", "content": p["script"]}]}
        if repair:
            payload["messages"].extend([
                {"role": "assistant", "content": json.dumps(repair[0], ensure_ascii=False)},
                {"role": "user", "content": "Correct this plan to satisfy the schema and validation: " + repair[1] +
                 ". Use exactly the same names in every reference as in the declared lists. Preserve the story."}])
        response = self.chat(payload, timeout=600)
        return json.loads(response["message"]["content"])

    def work_progress(self, p, stage, completed, total, detail, fraction=0):
        self.check_cancelled()
        with self.lock:
            p["progress"][stage] = min(1, (completed + fraction) / max(1, total))
            p["activity_progress"] = {"stage": stage, "completed": completed, "total": total,
                                      "fraction": fraction, "detail": detail}
            p["percent"] = round(sum(WEIGHTS[k] * p["progress"].get(k, 0) for k in WEIGHTS), 1)
            self.save(p)

    def run_cmd(self, command, on_progress=None):
        self.check_cancelled()
        env = render_environment(command, DATA_DIR) if "--model" in command else None
        if not on_progress:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                       env=env, start_new_session=True)
            started = time.monotonic()
            try:
                while True:
                    self.check_cancelled()
                    if time.monotonic() - started > 3600:
                        raise TimeoutError("Media command exceeded one hour.")
                    try:
                        stdout, stderr = process.communicate(timeout=0.5)
                        break
                    except subprocess.TimeoutExpired:
                        continue
                if process.returncode:
                    raise RuntimeError((stderr or stdout or "Media command failed")[-1200:])
                return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
            finally:
                self.stop_process(process)
        master, slave = pty.openpty()
        process = None
        tail = ""
        pending = ""
        last_fraction = 0.0
        last_update = 0.0
        started = time.monotonic()
        try:
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=slave, stderr=slave,
                                       env=env, start_new_session=True)
            os.close(slave)
            slave = -1
            while True:
                self.check_cancelled()
                if time.monotonic() - started > 3600:
                    raise TimeoutError("LTX generation exceeded one hour.")
                ready, _, _ = select.select([master], [], [], 0.5)
                if ready:
                    try:
                        chunk = os.read(master, 8192).decode("utf-8", errors="replace")
                    except OSError:
                        break
                    if not chunk:
                        break
                    tail = (tail + chunk)[-4000:]
                    pending = (pending + chunk)[-12000:]
                    parts = re.split(r"[\r\n]", pending)
                    pending = parts.pop()
                    for part in parts:
                        match = re.search(r"\b(\d+)\s*/\s*(\d+)\s*\[", part)
                        percent = re.search(r"(\d{1,3}(?:\.\d+)?)%\|", part)
                        value = (int(match.group(1)) / int(match.group(2))
                                 if match and int(match.group(2)) else
                                 float(percent.group(1)) / 100 if percent else None)
                        if value is not None:
                            # Multiple renderer phases can each start at zero. Never move backwards.
                            fraction = min(0.98, max(last_fraction, value * 0.95))
                            now = time.monotonic()
                            if fraction > last_fraction and now - last_update >= 0.8:
                                last_fraction, last_update = fraction, now
                                on_progress(fraction, "Rendering · " + part.strip()[-100:])
                elif process.poll() is not None:
                    break
            code = process.wait(timeout=10)
            if code:
                raise RuntimeError((tail or "LTX generation failed")[-1200:])
        finally:
            os.close(master)
            if slave != -1:
                os.close(slave)
            if process:
                self.stop_process(process)

    @staticmethod
    def stop_process(process):
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
        except ProcessLookupError:
            pass

    def image(self, p, key, label, prompt, refs=(), variant=0, work=None, strengths=None,
              asset_type=None, reference_labels=(), scene_layout=False, placements=None):
        from tara.image_model import image_model_status, render_local_image
        from tara.world_visuals import conditioned_references, reference_description, scene_layout_guide
        import base64
        asset_type = asset_type or ("character" if key == "characters" else "scene")
        subject = asset_type in {"character", "prop"}
        width, height = (576, 1024) if subject or p["aspect"] == "9:16" else (1024, 576)
        refs = [Path(ref) for ref in refs]
        if any(not ref.is_file() for ref in refs):
            raise ValueError("A mapped reference image is missing. Restore it or map it again.")
        ref_versions = [(str(ref), ref.stat().st_size, ref.stat().st_mtime_ns) for ref in refs]
        backends = (["flux"] if image_model_status()["ready"] else []) + ["ltx"]
        if work:
            self.work_progress(p, key, work[0], work[1], f"Preparing {label}")
        base_prompt = (STYLES[p["style"]] + ". Single full frame storyboard still. No text or borders. "
            "Use a coordinated palette suited to this visual style and scene. Give clothing and "
            "props distinct colors where unspecified; preserve explicitly specified colors and "
            "reference designs. " + ("Isolated single subject, fully visible, centered on a plain contrasting studio background. " if subject else "") + prompt)
        if refs:
            base_prompt += ("\nDesign references: " + reference_description(reference_labels or
                [f"Reference {i+1}" for i in range(len(refs))]) + ". Use every referenced design in one coherent scene. "
                "Reference sheets and labels are guides only; never reproduce panels, labels or borders.")
        callback = (lambda fraction, detail: self.work_progress(
            p, key, work[0], work[1], f"{label} · {detail}", fraction)) if work else None
        for backend in backends:
            cache_key = _digest(["world-image-v8", backend, asset_type, scene_layout, placements, STYLES[p["style"]], p["aspect"],
                                 p["resolution"], base_prompt, ref_versions, variant])
            existing = self.cached(cache_key)
            if existing:
                self.event(p, key, f"Reused {label}")
                return existing, cache_key
            target = ROOT / "assets" / (cache_key + ".png")
            tmp = ROOT / "assets" / (cache_key + ".mp4")
            self.event(p, key, f"Generating {label} with {backend.upper()}")
            slot = try_acquire_video_slot()
            if slot is None:
                raise ValueError("The local GPU is busy. Retry when the other generation finishes.")
            try:
                guide_context = (scene_layout_guide(refs, reference_labels, width, height, placements)
                                 if backend == "ltx" and scene_layout else
                                 conditioned_references(refs, reference_labels))
                with guide_context as guides, slot:
                    if backend == "flux":
                        encoded = [base64.b64encode(path.read_bytes()).decode("ascii") for path in guides]
                        def flux_progress(stage, fraction=None, units=None):
                            if callback:
                                callback(fraction or 0, "FLUX rendering")
                        result = render_local_image(base_prompt, encoded, target, width, height,
                            getattr(self.worker, "cancel", None), flux_progress)
                        self.check_cancelled()
                        if result.returncode or not target.is_file():
                            raise RuntimeError((result.stderr or "FLUX did not create an image.")[-600:])
                    else:
                        model = selected_video_model(self.settings.data)
                        if model["id"] != "ltx25_mlx_q8" or not model["generation_enabled"]:
                            raise ValueError("Storyboard images require FLUX or the installed LTX-2.5 MLX model.")
                        ltx_prompt = (base_prompt.split("\nDesign references:")[0] +
                            "\nThe guides show reference designs and approximate positions. Render a unified scene "
                            "with natural contact, perspective and lighting. Follow the action and framing above."
                            if scene_layout and refs else base_prompt)
                        command = [model["runtime_path"], "generate", "--model", model["model_path"], "--distilled",
                            "--low-ram", "--no-audio", "--height", str(height), "--width", str(width), "--frames", "17",
                            "--frame-rate", "24", "--output", str(tmp), "--prompt", ltx_prompt]
                        if variant:
                            command += ["--seed", str(int(cache_key[:8], 16) % 2147483647)]
                        for i, ref in enumerate(guides):
                            # LTX keyframes constrain the whole frame, unlike FLUX edits.
                            # Strong guides can copy a reference instead of staging the scene.
                            strength = strengths[i] if strengths and i < len(strengths) else 0.45 if scene_layout else 0.3
                            # Guide frames belong inside the generated timeline. Negative
                            # positions can pull the first decoded frame toward a reference.
                            frame = round(16 * (i + 1) / len(guides))
                            command += ["--image", str(ref), str(frame), str(strength), "guide"]
                        try:
                            self.run_cmd(command, callback)
                        except RuntimeError as exc:
                            if "metal" not in str(exc).lower() or "timeout" not in str(exc).lower():
                                raise
                            self.event(p, key, f"GPU timed out for {label}; retrying with a shorter prompt.")
                            from tara.video_styles import VIDEO_STYLES, STYLE_CATEGORIES
                            category = VIDEO_STYLES[STYLE_CATEGORIES[p["style"]]][0]
                            command[command.index("--prompt") + 1] = (
                                f"Polished {category}. Single coherent full frame scene. " + prompt +
                                ". Use the reference designs without copying their backgrounds or layout.")
                            tmp.unlink(missing_ok=True)
                            self.run_cmd(command, callback)
                        self.run_cmd(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(tmp),
                                      "-frames:v", "1", str(target)])
                    if not target.is_file():
                        raise RuntimeError("The image renderer did not create a PNG.")
                if subject:
                    from tara.cutout import make_cutout
                    make_cutout(target, target)
                self.register(cache_key, target, "image", label)
                with self.lock:
                    assets = self.assets()
                    assets[cache_key].update(style=p["style"], asset_type=asset_type, image_backend=backend,
                        aspect_ratio="9:16" if subject else p["aspect"])
                    _atomic(ROOT / "assets.json", assets)
                return str(target), cache_key
            except StoryboardCancelled:
                target.unlink(missing_ok=True)
                raise
            except (OSError, RuntimeError, ValueError) as exc:
                target.unlink(missing_ok=True)
                self.check_cancelled()
                if backend == "flux" and "ltx" in backends:
                    self.event(p, key, f"FLUX failed for {label}; trying LTX: {str(exc)[:180]}")
                    continue
                raise
            finally:
                tmp.unlink(missing_ok=True)
        raise RuntimeError("No storyboard image renderer is available.")

    def character_references(self, profile, style):
        from tara.character_assets import character_image_references
        refs = [self.media.locate(x) for x in character_image_references(profile, self.media)]
        paths = [str(r[0]) for r in refs if r and r[1].startswith("image/")]
        if paths:
            return paths
        media_id = profile.get("generated_media_id")
        located = self.media.locate(media_id) if media_id else None
        if not located:
            raise ValueError(f"{profile['name']} has no available reference image or video.")
        if located[1].startswith("image/"):
            return [str(located[0])]
        if not located[1].startswith("video/"):
            raise ValueError("Character reference must be an image or video.")
        key = _digest(["character-frame-v1", media_id, style])
        cached = self.cached(key)
        if not cached:
            target = ROOT / "assets" / (key + ".png")
            self.run_cmd(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(located[0]), "-frames:v", "1", str(target)])
            self.register(key, target, "image", profile["name"] + " reference")
            cached = str(target)
        return [cached]

    def create_character(self, p, character, choice, work):
        name = character["name"]
        prompt = (f"Character reference for {name}. {character.get('identity', '')}. "
                  f"Outfit: {character.get('outfit', '')}. Full body, clear face, neutral pose, plain studio backdrop.")
        records, refs = [], []
        image = None
        for index, view in enumerate(("front", "three-quarter", "side")):
            step = (work[0] + index, work[1])
            if view == "front":
                image, _ = self.image(p, "characters", name, prompt, work=step)
                view_image = image
            else:
                view_image, _ = self.image(p, "characters", f"{name} {view}",
                    prompt + f" Show the same character in {view} view.", [image], work=step)
            record = self.media.add_path(Path(view_image), filename=f"{name}-{view}-{_id()[:6]}.png", kind="image")
            if not record:
                raise ValueError("Could not save the character reference.")
            records.append(record)
            refs.append(str(self.media.locate(record["id"])[0]))
            self.work_progress(p, "characters", work[0] + index + 1, work[1], f"Saved {name} {view}")
        self.check_cancelled()
        profile = save_video_character(self.settings, {
            "name": f"{name} ({p['style']}) {_id()[:4]}",
            "description": (character.get("identity", "") + ". Outfit: " + character.get("outfit", "")).strip(),
            "reference_images": [r["id"] for r in records], "character_image_id": records[0]["id"],
            "voice_name": choice.get("voice") or "",
            "voice_description": character.get("voice_hint", ""), "voice_language": p["language"],
            "storyboard_style": p["style"], "video_specs": {"style": p["style"]}})
        profile["storyboard_style"] = p["style"]
        self.settings.save()
        return profile, refs

    def prepare(self, p):
        plan, mapping = p["plan"], p["mapping"]
        chars = storyboard_characters(self.settings)
        p["character_refs"] = {}
        char_total = sum(1 if mapping["characters"].get(c["name"], {}).get("id") else 3 for c in plan["characters"])
        char_done = 0
        for i, character in enumerate(plan["characters"]):
            name = character["name"]
            choice = mapping["characters"].get(name, {})
            cid = choice.get("id")
            if cid:
                self.work_progress(p, "characters", char_done, char_total, f"Mapping {name}")
                profile = next((c for c in chars if c["id"] == cid), None)
                if not profile or (profile.get("storyboard_style") or "") != p["style"]:
                    raise ValueError(f"{name}: choose a character in the selected visual style.")
                refs = self.character_references(profile, p["style"])
            else:
                profile, refs = self.create_character(p, character, choice, (char_done, char_total))
                char_done += 3
                mapping["characters"][name] = {**choice, "id": profile["id"], "voice": profile.get("voice_name") or ""}
                chars = storyboard_characters(self.settings)
            voices = self.voices(p["language"])
            if voices and not mapping["characters"].get(name, {}).get("voice"):
                chosen = profile.get("voice_name")
                if chosen not in voices:
                    from tara.character_voice import choose_character_voice
                    chosen, _ = choose_character_voice(self.settings, profile.get("description", name),
                        profile.get("voice_description", ""), p["language"])
                mapping["characters"][name] = {**mapping["characters"].get(name, {}),
                    "voice": chosen if chosen in voices else voices[i % len(voices)]}
            if not cid and mapping["characters"].get(name, {}).get("voice"):
                profile["voice_name"] = mapping["characters"][name]["voice"]
                self.settings.save()
            elif cid and not profile.get("voice_name") and mapping["characters"].get(name, {}).get("voice"):
                stored = next((c for c in video_characters(self.settings) if c["id"] == cid), None)
                if stored:
                    stored["voice_name"] = mapping["characters"][name]["voice"]
                    self.settings.save()
            p["character_refs"][name] = refs
            if cid:
                char_done += 1
            self.work_progress(p, "characters", char_done, char_total, f"Mapped {name}")
            self.event(p, "characters", f"Mapped character {name}")
        if not plan["characters"]:
            self.event(p, "characters", "No visible characters required", 1, 1)
        p["world_refs"] = {}
        items = [("locations", x) for x in plan["locations"]] + [("props", x) for x in plan["props"]]
        for i, (kind, item) in enumerate(items):
            name = item["name"]
            choice = mapping[kind].get(name, {})
            key = choice.get("asset")
            asset = self.assets().get(key) if key else None
            if asset and asset["kind"] == "image" and asset.get("style") == p["style"] and Path(asset["path"]).is_file():
                path = asset["path"]
                self.touch(key)
                self.event(p, "locations", f"Reused {name}")
            elif choice.get("media_id"):
                located = self.media.locate(choice["media_id"])
                if not located or not located[1].startswith("image/"):
                    raise ValueError(f"Mapped image for {name} is unavailable.")
                path = str(located[0])
            else:
                path, key = self.image(p, "locations", name, f"{kind}: {name}. {item.get('description', '')}. "
                                       "Render the entire environment or object in the selected visual style. "
                                       "For stylized animation use designed geometry and materials throughout.",
                                       work=(i, len(items)), asset_type="prop" if kind == "props" else "location")
                mapping[kind][name] = {"asset": key}
            p["world_refs"][kind + ":" + name] = path
            self.event(p, "locations", f"Mapped {name}", i + 1, len(items))
        if not items:
            self.event(p, "locations", "No additional world assets required", 1, 1)
        self.finish_scenes(p)

    def finish_scenes(self, p):
        self.make_scenes(p)
        if p.get("shots") and all(s.get("status") in {"passed", "approved"} and s.get("review_version", 0) >= 3 for s in p["shots"]):
            self.render(p)

    def make_scenes(self, p):
        from tara.world_visuals import world_direction
        shots = p["plan"]["shots"]
        for i, shot in enumerate(shots):
            entry = p["shots"][i]
            if entry.get("status") in {"passed", "approved", "needs_review", "failed"} and entry.get("image") and Path(entry["image"]).is_file():
                continue
            location = next(x for x in p["plan"]["locations"] if x["name"] == shot["location"])
            characters = [c for c in p["plan"]["characters"] if c["name"] in shot.get("characters", [])]
            props = [x for x in p["plan"]["props"] if x["name"] in shot.get("props", [])]
            refs = [p["character_refs"][c["name"]][0] for c in characters]
            labels = [c["name"] for c in characters]
            refs += [p["world_refs"]["locations:" + shot["location"]]]
            labels.append("Location: " + shot["location"])
            refs += [p["world_refs"]["props:" + name] for name in shot.get("props", [])]
            labels += ["Object: " + name for name in shot.get("props", [])]
            if i and shots[i-1]["location"] == shot["location"]:
                previous = p["shots"][i-1].get("image")
                if previous and Path(previous).is_file():
                    refs.append(previous)
                    labels.append("Previous scene: layout and continuity only")
            if not entry.get("staging"):
                self.event(p, "images", f"Planning spatial staging for scene {i+1}")
                entry["staging"] = self.plan_staging(p, shot, characters, location, props, refs)
                self.save(p)
            staging = entry["staging"]
            prompt = (f"One continuous shot in the selected style in {location['name']}. {location.get('description', '')}. "
                f"Scene blocking: {staging['start']}. "
                f"Action in progress: {shot['action']}. "
                f"Camera framing: {shot.get('camera', '')}. Lighting: {shot.get('lighting', '')}. "
                "Subject appearance: " + "; ".join(f"{c['name']}: {c.get('identity', '')}, {c.get('outfit', '')}" for c in characters)
                + ". Objects: " + "; ".join(f"{x['name']}: {x.get('description', '')}" for x in props)
                + ". All subjects share the same perspective, scale and lighting, positioned as the action requires. "
                "Show physical contact with the relevant objects, natural shadows and occlusion. "
                "Subjects are inside the setting performing the planned action, unless the shot is object-only. Single full frame, "
                "no collage, inset, split screen, isolated portrait or pasted layers. "
                "Use the previous scene only for layout and design continuity; honor the new camera and action. "
                + world_direction(" ".join([shot["action"], location["name"], location.get("description", ""),
                                            *[x["name"] + " " + x.get("description", "") for x in props]]),
                                  action=shot["action"]))
            path, key = self.image(p, "images", f"shot {i+1}", prompt, refs=refs,
                reference_labels=labels, variant=entry.get("revision", 0), work=(i, len(shots)), scene_layout=True,
                placements=staging.get("placements"))
            entry.update(image=path, asset=key, status="needs_review")
            self.event(p, "images", f"Scene image {i+1} saved", sum(bool(s.get("image")) for s in p["shots"]), len(shots))
            self.review(p, i)
            if (entry.get("review_passed") is False and not entry.get("auto_retry") and
                    not entry.get("review_unavailable")):
                entry["auto_retry"] = True
                entry["revision"] = entry.get("revision", 0) + 1
                correction = entry.get("review", "")
                self.event(p, "images", f"Correcting scene {i+1}: {correction[:160]}")
                path, key = self.image(p, "images", f"shot {i+1}", prompt +
                    "\nCorrect the following visible issue: " + correction, refs=refs, reference_labels=labels,
                    variant=entry["revision"], work=(i, len(shots)), scene_layout=True,
                    placements=staging.get("placements"))
                entry.update(image=path, asset=key, status="needs_review")
                self.review(p, i)
        ready = all(s["status"] in {"passed", "approved"} and s.get("review_version", 0) >= 3 for s in p["shots"])
        if not ready:
            p["status"] = "review"
        self.event(p, "review", "Scene images ready for approval" if not ready else "Scene images approved",
                   sum(s["status"] in {"passed", "approved"} for s in p["shots"]), len(shots))

    def plan_staging(self, p, shot, characters, location, props, refs):
        import base64
        names = [c["name"] for c in characters] + [location["name"]] + [x["name"] for x in props]
        details = {"visual_style": STYLES[p["style"]], "shot": shot, "characters": characters,
                   "location": location, "props": props}
        payload = {"model": self.settings.model, "stream": False, "think": False, "format": "json",
                   "options": {"temperature": 0.1}, "messages": [{"role": "user",
                   "content": "The images are design references in this order: " + ", ".join(names) +
                   ". They are NOT separate layers or separate shots. Study their visible appearance. "
                   "Plan one coherent shot where the planned subjects occupy the location and interact with any planned props. "
                   "Return JSON with strings start and motion, and a placements object keyed by character or prop name. "
                   "Each placement has normalized x (center), y (bottom), and h (height), from 0 to 1. "
                   "Place held objects at the intended contact point. In start, describe the visible appearance "
                   "of each subject using only its planned identity/appearance details, the location geometry and recognizable "
                   "details, prop appearance, screen positions, relative scale, pose, contact points and lighting. "
                   "Place the action at a plausible moment already in progress. In motion, describe the "
                   "successive movements of the subjects and any props through the shot, the result "
                   "of the action and camera movement. Preserve the requested action; do not invent dialogue. "
                   "Shot details: " + json.dumps(details, ensure_ascii=False),
                   "images": [base64.b64encode(Path(path).read_bytes()).decode() for path in refs]}]}
        try:
            result = json.loads(self.vision_chat(payload, timeout=180)["message"]["content"])
            if not all(isinstance(result.get(k), str) and result[k].strip() for k in ("start", "motion")):
                raise ValueError("Missing staging details")
            staging = {k: result[k].strip()[:4000] for k in ("start", "motion")}
            placements = result.get("placements")
            if isinstance(placements, dict):
                staging["placements"] = placements
            return staging
        except StoryboardCancelled:
            raise
        except Exception as exc:
            log_exception("storyboard", "vision_staging", exc)
            self.event(p, "images", "Vision staging unavailable; using the planned action and direct references.")
            return {"start": str(shot["action"]), "motion": str(shot["action"])}

    def review(self, p, i):
        entry = p["shots"][i]
        try:
            import base64
            shot = p["plan"]["shots"][i]
            refs = [p["character_refs"][name][0] for name in shot.get("characters", [])]
            refs += [p["world_refs"]["locations:" + shot["location"]]]
            refs += [p["world_refs"]["props:" + name] for name in shot.get("props", [])]
            previous = ""
            if i and p["plan"]["shots"][i-1]["location"] == shot["location"]:
                previous = p["shots"][i-1].get("image", "")
            if previous and Path(previous).is_file():
                refs.append(previous)
            # A still can verify staging, not motion or sound. Those are
            # supplied to the animation and audio stages.
            visual = {"visual_style": STYLES[p["style"]], "location": shot["location"], "characters": shot.get("characters", []),
                      "props": shot.get("props", []), "action": shot["action"],
                      "framing": shot.get("camera", ""), "lighting": shot.get("lighting", "")}
            reference_names = shot.get("characters", []) + [shot["location"]] + shot.get("props", [])
            payload = {"model": self.settings.model, "stream": False, "think": False, "format": review_schema(SCENE_REVIEW_CHECKS),
                       "options": {"temperature": 0}, "messages": [{"role": "user",
                       "content": "Inspect the FIRST image only as the proposed scene. The other images are identity, "
                       "location and prop references in this order: " + ", ".join(reference_names) +
                       ("; the final image is the previous scene for continuity" if previous else "") +
                       ". Compare character faces and outfits to the character references, and check visible "
                       "props, location, action pose, framing and lighting. Reject a different identity or "
                       "missing interaction even if the background matches. "
                       "Fail if there are ghosted or doubled objects, blended reference frames, visible cutout edges, "
                       "or a character looks pasted onto the location, floats, has mismatched scale or light, "
                       "or is standing apart from an object they should be physically handling. "
                       "Require believable contact, perspective, shadows and occlusion within one scene. "
                       "Also check that the entire scene, including the background and objects, matches the requested "
                       "visual style. For stylized 3D, a photographic or live action background fails even if "
                       "the character is stylized. "
                       "A still cannot verify camera movement, sound, spoken dialogue or lip sync. "
                       "Do not fail the still for those; they are created during animation and audio synthesis. "
                       "Return each required boolean: style, identity, location, props, interaction, "
                       "no_duplicates, and passed. Mark any uncertain check false. Give concrete visible "
                       "evidence in reason, including any duplicated or missing objects. Scene: " +
                       json.dumps(visual, ensure_ascii=False),
                       "images": [base64.b64encode(Path(path).read_bytes()).decode()
                                  for path in [entry["image"], *refs]]}]}
            result = json.loads(self.vision_chat(payload, timeout=180)["message"]["content"])
            passed, reason = review_verdict(result, SCENE_REVIEW_CHECKS)
            entry["review_passed"] = passed
            entry["review_unavailable"] = False
            entry["review_version"] = 3
            entry["status"] = "passed" if entry["review_passed"] else "needs_review"
            entry["review"] = reason
        except StoryboardCancelled:
            raise
        except Exception as exc:
            entry["status"] = "needs_review"
            entry["review_passed"] = False
            entry["review_version"] = 3
            entry["review_unavailable"] = True
            entry["review"] = ("Visual review unavailable; manual approval required. " + str(exc)[:180])
        self.event(p, "review", f"Scene {i+1}: {entry['status']} · {entry['review']}")

    def voices(self, language):
        if not shutil.which("say"):
            return []
        result = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, timeout=15)
        code = language.lower().split("-")[0]
        return [m.group(1).strip() for line in result.stdout.splitlines()
                if (m := re.match(r"^(.+?)\s+([a-z]{2})_[A-Z]{2}\s+#", line)) and m.group(2) == code]

    def shot_audio(self, p, shot, dest, directory):
        from tara.culinary_narration import hindi_for_speech
        from tara.character_voice import voice_modulation, modulation_filter
        duration = float(shot["duration_seconds"])
        lines = list(shot.get("dialogue") or [])
        if shot.get("narration"):
            lines.append({"speaker": "", "text": shot["narration"]})
        ff = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
        if not lines:
            self.run_cmd(ff + ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", str(duration), str(dest)])
            return False
        voices = self.voices(p["language"])
        profiles = {c["id"]: c for c in video_characters(self.settings)}
        weights = [max(1, len(x["text"].split())) for x in lines]
        offset, filters, inputs = 0.0, [], []
        for j, line in enumerate(lines):
            speaker = line.get("speaker", "")
            choice = p["mapping"]["characters"].get(speaker, {})
            profile = profiles.get(choice.get("id"), {})
            voice = choice.get("voice") or profile.get("voice_name") or (voices[0] if voices else "")
            if not profile.get("voice_reference_video_id") and voice not in voices:
                raise ValueError(f"Voice {voice} is not installed for the selected language.")
            text = line["text"]
            if p["language"].lower().startswith("hi"):
                text = hindi_for_speech(text, self.settings)
            if profile.get("voice_reference_video_id"):
                from tara.character_references import synthesize_reference_voice
                audio = directory / f"line-{j}.wav"
                synthesize_reference_voice(text, profile["voice_reference_video_id"], audio,
                                           self.run_cmd, profile.get("name"),
                                           character_profile=profile)
            else:
                source, audio = directory / f"line-{j}.txt", directory / f"line-{j}.aiff"
                source.write_text(text, encoding="utf-8")
                _, rate = voice_modulation(profile)
                self.run_cmd(["say", "-v", voice, "-r", str(rate), "-f", str(source), "-o", str(audio)])
            seconds = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=nw=1:nk=1", str(audio)], capture_output=True, text=True, check=True,
                timeout=30).stdout)
            available = duration * weights[j] / sum(weights)
            speed = max(1.0, seconds / max(0.01, available - 0.12))
            if speed > 1.35:
                raise ValueError("Dialogue is too long for a shot. Increase its duration in the blueprint or shorten the dialogue.")
            inputs += ["-i", str(audio)]
            modulation = "aresample=48000" if profile.get("voice_reference_video_id") else modulation_filter(profile)
            filters.append(f"[{j}:a]{modulation},atempo={speed:.6f},adelay={round(offset*1000)}:all=1[a{j}]")
            offset += available
        labels = "".join(f"[a{i}]" for i in range(len(lines)))
        filters.append(f"{labels}amix=inputs={len(lines)}:normalize=0,apad,atrim=duration={duration}[out]")
        self.run_cmd(ff + inputs + ["-filter_complex", ";".join(filters), "-map", "[out]", "-ar", "48000", "-ac", "1", str(dest)])
        return True

    def add_ambience(self, voice, shot, folder):
        from tara.soundscape import render_soundscape
        aliases = {"birds": r"birds?|birdsong", "wind": r"wind|breeze", "insects": r"insects?|crickets?|bees?",
                   "leaves": r"leaves|foliage", "rain": r"rain", "water": r"stream|river|waterfall",
                   "room": r"room tone|indoor ambience", "traffic": r"traffic", "footsteps": r"footsteps",
                   "chopping": r"chopping|slicing", "sizzle": r"sizzle|sizzling", "utensils": r"utensils|clinking",
                   "appliance": r"blender|mixer", "pouring": r"pouring", "impact": r"impact|thud",
                   "door": r"door", "fire": r"fire crackling", "thunder": r"thunder"}
        duration = float(shot["duration_seconds"])
        cues = [{"sound": sound, "start_seconds": 0, "end_seconds": duration, "level": "soft"}
                for sound, pattern in aliases.items() if re.search(r"\b(?:" + pattern + r")\b", shot["sound"], re.I)]
        if not cues:
            return
        bed, mixed = folder / "bed.wav", folder / "mixed.wav"
        if not render_soundscape(bed, cues, duration):
            return
        self.run_cmd(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(voice), "-i", str(bed),
            "-filter_complex", "[0:a][1:a]amix=inputs=2:normalize=0,alimiter=limit=0.95:latency=1[out]",
            "-map", "[out]", "-ar", "48000", "-ac", "1", "-t", str(duration), str(mixed)])
        mixed.replace(voice)

    def check_scene_motion(self, path, index):
        # A low pixel difference is evidence for review, not proof of failure:
        # a locked shot can intentionally hold still.
        from PIL import Image, ImageChops, ImageStat
        result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path),
            "-vf", "fps=4,scale=96:96,format=gray", "-f", "rawvideo", "-"],
            capture_output=True, timeout=60)
        size = 96 * 96
        if result.returncode or len(result.stdout) < size * 2:
            raise ValueError(f"Scene {index+1} could not be checked for motion.")
        frames = [Image.frombytes("L", (96, 96), result.stdout[n:n+size])
                  for n in range(0, len(result.stdout) - size + 1, size)]
        changes = [ImageStat.Stat(ImageChops.difference(a, b)).mean[0]
                   for a, b in zip(frames, frames[1:])]
        return max(changes, default=0) >= 0.35

    def review_scene_animation(self, p, index, path, folder):
        """Review ordered samples for the requested action, not just pixel change."""
        import base64
        shot = p["plan"]["shots"][index]
        entry = p["shots"][index]
        try:
            for old in folder.glob("review-*.jpg"):
                old.unlink()
            probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=nb_frames,duration,r_frame_rate", "-of", "json", str(path)],
                capture_output=True, text=True, check=True, timeout=30)
            stream = json.loads(probe.stdout)["streams"][0]
            count = int(stream.get("nb_frames") or round(float(stream["duration"]) * p["fps"]))
            if count < 2:
                raise ValueError("The clip has fewer than two frames.")
            indices = sorted({round(i * (count - 1) / 4) for i in range(5)})
            expression = "+".join(f"eq(n\\,{n})" for n in indices)
            pattern = folder / "review-%02d.jpg"
            result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(path),
                "-vf", f"select={expression},scale=512:512:force_original_aspect_ratio=decrease",
                "-fps_mode", "vfr", "-q:v", "3", str(pattern)], capture_output=True, timeout=60)
            samples = sorted(folder.glob("review-*.jpg"))
            if result.returncode or len(samples) != len(indices):
                raise ValueError("Could not sample the rendered frames.")
            images = [Path(entry["image"]), *samples]
            payload = {"model": self.settings.model, "stream": False, "think": False, "format": review_schema(MOTION_REVIEW_CHECKS),
                "options": {"temperature": 0}, "messages": [{"role": "user",
                "content": "Review the first image as the approved scene design. Remaining images are ordered "
                "samples of the generated animation at frame indices " + str(indices) + ". "
                "Check the intended action and its progression, subject identity, selected visual style across "
                "the entire world, location and prop continuity, physical contact, anatomy, paths and motion. "
                "Camera motion alone does not establish that the action happened. Reject teleporting, "
                "disappearing objects, impossible contact or an action that never happens. Allow deliberate "
                "holds and cuts. Do not infer motion between samples when evidence is insufficient. "
                "Return each required boolean: style, identity, continuity, action, physical_motion, "
                "and passed. Mark any uncertain check false. Give concrete visible evidence or corrections in reason. "
                + json.dumps({"style": STYLES[p["style"]], "shot": shot,
                    "motion": (entry.get("staging") or {}).get("motion")}, ensure_ascii=False),
                "images": [base64.b64encode(image.read_bytes()).decode("ascii") for image in images]}]}
            value = json.loads(self.vision_chat(payload, timeout=180)["message"]["content"])
            passed, reason = review_verdict(value, MOTION_REVIEW_CHECKS)
            return {"status": "passed" if passed else "needs_review",
                    "reason": reason, "sample_frames": indices}
        except StoryboardCancelled:
            raise
        except Exception as exc:
            return {"status": "needs_review", "unavailable": True,
                    "reason": "Animation visual review unavailable: " + str(exc)[:250]}

    def review_scene_audio(self, p, folder):
        """Use Qwen2-Audio once per batch when a complete local model is available."""
        from tara.audio_scene_review import review_runtime
        runtime = review_runtime()
        if not runtime:
            return
        jobs = []
        for i, (entry, shot) in enumerate(zip(p["shots"], p["plan"]["shots"])):
            sound = str(shot.get("sound") or "").strip()
            audio = self.cached(entry.get("audio_key", ""))
            if sound and audio and not entry.get("audio_review"):
                jobs.append({"index": i, "audio": audio, "sound": sound})
        if not jobs:
            return
        slot = try_acquire_video_slot()
        if slot is None:
            self.event(p, "animation", "Audio review deferred because the local GPU is busy.")
            for job in jobs:
                entry = p["shots"][job["index"]]
                review = entry.get("animation_review") or {}
                entry["animation_review"] = {**review, "status": "needs_review",
                    "reason": str(review.get("reason") or "") + " Audio review deferred: local GPU busy."}
            self.save(p)
            return
        try:
            source, output = folder / "audio-jobs.json", folder / "audio-review.json"
            source.write_text(json.dumps(jobs))
            self.event(p, "animation", "Reviewing scene sound with local Qwen2-Audio")
            with slot:
                self.run_cmd([str(runtime[0]), str(runtime[1]), "--checkpoint", str(runtime[2]),
                              "--jobs", str(source), "--output", str(output)])
            results = json.loads(output.read_text())
            for result in results:
                i = result.get("index")
                if not isinstance(i, int) or i not in {job["index"] for job in jobs}:
                    continue
                entry = p["shots"][i]
                entry["audio_review"] = result
                if result.get("present") is False or result.get("unavailable"):
                    review = entry.get("animation_review") or {}
                    entry["animation_review"] = {**review, "status": "needs_review",
                        "reason": str(review.get("reason") or "") + " Audio: " + str(result.get("evidence") or "Requested sounds not found.")}
            self.save(p)
        except StoryboardCancelled:
            raise
        except Exception as exc:
            self.event(p, "animation", "Optional audio review unavailable: " + str(exc)[:180])
            for job in jobs:
                entry = p["shots"][job["index"]]
                review = entry.get("animation_review") or {}
                entry["animation_review"] = {**review, "status": "needs_review",
                    "reason": str(review.get("reason") or "") + " Audio review unavailable."}
            self.save(p)

    def render(self, p):
        from tara.world_visuals import world_direction
        legacy = [i for i, s in enumerate(p["shots"]) if s.get("review_version", 0) < 3]
        if legacy:
            for i in legacy:
                p["shots"][i]["status"] = "needs_review"
            p["status"] = "review"
            self.event(p, "review", "Scene style needs a new review before animation")
            return
        model = selected_video_model(self.settings.data)
        if model["id"] != "ltx25_mlx_q8" or not model["generation_enabled"]:
            raise ValueError("Storyboard animation requires the installed LTX-2.5 MLX model.")
        spec = {"aspect_ratio": p["aspect"], "manifest": {"resolution": p["resolution"]}}
        width, height = video_dimensions(spec)
        export_width, export_height = video_export_dimensions(spec)
        fps = p["fps"]
        shots = p["plan"]["shots"]
        import tempfile
        with tempfile.TemporaryDirectory(prefix="render-", dir=ROOT) as tmp:
            root = Path(tmp)
            videos, audios = [], []
            for i, shot in enumerate(shots):
                entry = p["shots"][i]
                image = Path(entry["image"])
                if not image.is_file():
                    raise ValueError(f"Scene {i+1} image expired. Regenerate the scene first.")
                if entry.get("asset"):
                    self.touch(entry["asset"])
                key = _digest(["animation-world-v6", entry.get("animation_revision", 0), entry.get("asset"), shot, entry.get("staging"), STYLES[p["style"]], p["resolution"],
                               p["aspect"], fps, p["language"], p["mapping"]["characters"], model["model_path"]])
                video_key, audio_key = key + "-video", key + "-audio"
                video = self.cached(video_key)
                audio = self.cached(audio_key)
                generated = not video or not audio
                if not video or not audio:
                    folder = root / str(i)
                    folder.mkdir()
                    voice = folder / "voice.wav"
                    speaking = self.shot_audio(p, shot, voice, folder)
                    duration = round(float(shot["duration_seconds"]) * fps) / fps
                    motion = entry.get("staging", {}).get("motion") or shot["action"]
                    world = world_direction(" ".join([shot["action"], motion, shot["location"], *shot.get("props", [])]),
                                            action=motion)
                    command = [model["runtime_path"], "a2v" if speaking else "generate",
                        "--model", model["model_path"], "--distilled", "--low-ram",
                        "--height", str(height), "--width", str(width), "--frames",
                        str(video_frame_count(duration, fps)), "--frame-rate", str(fps),
                        "--output", str(folder / "raw.mp4"), "--image", str(image), "0", "1.0", "replace",
                        "--prompt", STYLES[p["style"]] + ". Maintain the exact identity, clothing, setting and props of the approved frame. "
                        + f"Action: {shot['action']}. Motion over the shot: {motion}. "
                        + f"Camera movement: {shot.get('camera', '')}. Lighting: {shot.get('lighting', '')}. "
                        + "Continue the action from the starting pose. Move the subjects and any objects through "
                        + "the environment with realistic contact, weight and changing poses. Keep the setting stable. "
                        + world + " Natural motion, no subtitles, text or watermarks."]
                    if entry.get("animation_revision"):
                        command += ["--seed", str(3000 + i * 137 + entry["animation_revision"])]
                    if speaking:
                        # The audio VAE needs context beyond the snapped video frame count.
                        from tara.character_video import _A2V_WITH_AUDIO_CONTEXT
                        padded = folder / "speech-context.wav"
                        frames = video_frame_count(duration, fps)
                        self.run_cmd(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(voice),
                            "-af", "apad", "-t", str(frames / fps + 0.5), str(padded)])
                        command = [str(Path(model["runtime_path"]).with_name("python")), "-c",
                                   _A2V_WITH_AUDIO_CONTEXT, *command[1:], "--audio", str(padded)]
                    elif not shot.get("sound"):
                        command.append("--no-audio")
                    from tara.scene_speech import visual_only_prompt
                    from tara.video import with_clean_frame_directive
                    prompt_index = command.index("--prompt") + 1
                    command[prompt_index] = with_clean_frame_directive(visual_only_prompt(
                        command[prompt_index], {"story_plan": {"shots": [shot]}}))
                    self.event(p, "animation", f"Animating scene {i+1}/{len(shots)}", i, len(shots))
                    slot = try_acquire_video_slot()
                    if slot is None:
                        raise ValueError("The local GPU is busy. Resume when the other generation finishes.")
                    raw = folder / "raw.mp4"
                    for attempt in range(3):
                        acquired = slot if attempt == 0 else try_acquire_video_slot()
                        if acquired is None:
                            raise ValueError("The local GPU is busy. Resume when it is available.")
                        for gpu_attempt in range(2):
                            try:
                                with acquired:
                                    self.run_cmd(command, lambda fraction, detail: self.work_progress(
                                        p, "animation", i, len(shots), f"Scene {i+1} · {detail}", fraction))
                                break
                            except RuntimeError as exc:
                                if gpu_attempt or "metal" not in str(exc).lower() or "timeout" not in str(exc).lower():
                                    raise
                                self.event(p, "animation", f"GPU timed out on scene {i+1}; retrying with a shorter prompt.")
                                from tara.video_styles import VIDEO_STYLES, STYLE_CATEGORIES
                                category = VIDEO_STYLES[STYLE_CATEGORIES[p["style"]]][0]
                                command[command.index("--prompt") + 1] = (
                                    f"Polished {category}. Preserve the approved frame's identity, design and setting. "
                                    f"Action: {shot['action']}. Motion: {motion}. Camera: {shot.get('camera', '')}. "
                                    + world[:900])
                                command[command.index("--prompt") + 1] = with_clean_frame_directive(visual_only_prompt(
                                    command[command.index("--prompt") + 1], {"story_plan": {"shots": [shot]}}))
                                raw.unlink(missing_ok=True)
                                acquired = try_acquire_video_slot()
                                if acquired is None:
                                    raise ValueError("The local GPU is busy. Resume when it is available.") from exc
                        from tara.video_text_check import inspect_video_text, VideoTextCheckError
                        text_check = inspect_video_text(raw)
                        entry["pixel_text_check"] = text_check
                        if text_check["status"] != "clear":
                            if text_check["status"] == "text_detected" and attempt < 2:
                                self.event(p, "animation", f"Visible text in scene {i+1}; retrying with a new seed.")
                                if "--seed" in command:
                                    command[command.index("--seed") + 1] = str(5200 + i * 137 + attempt * 7919)
                                else:
                                    command += ["--seed", str(5200 + i * 137 + attempt * 7919)]
                                raw.unlink(missing_ok=True)
                                continue
                            raise VideoTextCheckError(
                                f"Scene {i+1} could not be verified free of visible text. "
                                "The storyboard was not exported.")
                        motion_visible = self.check_scene_motion(raw, i)
                        self.event(p, "animation", f"Reviewing action in scene {i+1}")
                        assessment = self.review_scene_animation(p, i, raw, folder)
                        from tara.world_visuals import expects_motion
                        if not motion_visible and expects_motion(shot.get("action")):
                            assessment = {**assessment, "status": "needs_review",
                                "reason": "No visible motion detected for the requested action. " + assessment["reason"]}
                        if assessment["status"] == "passed" or assessment.get("unavailable") or attempt >= 1:
                            break
                        self.event(p, "animation", f"Correcting scene {i+1} motion: {assessment['reason'][:140]}")
                        prompt_index = command.index("--prompt") + 1
                        command[prompt_index] += "\nCorrect this observed action issue: " + assessment["reason"]
                        if "--seed" in command:
                            command[command.index("--seed") + 1] = str(4100 + i * 137)
                        else:
                            command += ["--seed", str(4100 + i * 137)]
                        raw.unlink(missing_ok=True)
                    entry["animation_review"] = assessment
                    from tara.generation_record import build_generation_record
                    scene_seed = None
                    if "--seed" in command:
                        try:
                            scene_seed = int(command[command.index("--seed") + 1])
                        except (ValueError, IndexError):
                            scene_seed = None
                    entry["generation_record"] = build_generation_record(
                        model=model, seed=scene_seed,
                        prompt=command[command.index("--prompt") + 1]
                        if "--prompt" in command else shot.get("action", ""),
                        source="storyboard_scene",
                        params={"scene_index": i, "fps": fps,
                                "duration_seconds": duration})
                    self.save(p)
                    if not speaking and shot.get("sound"):
                        self.run_cmd(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(folder / "raw.mp4"),
                            "-map", "0:a:0", "-af", f"apad,atrim=duration={duration:.6f}", "-ar", "48000", "-ac", "1", str(voice)])
                    rendered = folder / "video.mp4"
                    self.run_cmd(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(folder / "raw.mp4"),
                        "-an", "-vf", f"fps={fps},scale={export_width}:{export_height}:force_original_aspect_ratio=increase,crop={export_width}:{export_height},setsar=1,tpad=stop_mode=clone:stop_duration=1,trim=duration={duration:.6f},setpts=PTS-STARTPTS",
                        "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p", str(rendered)])
                    if speaking and shot.get("sound"):
                        self.add_ambience(voice, shot, folder)
                    dest_video, dest_audio = ROOT / "assets" / (key + ".mp4"), ROOT / "assets" / (key + ".wav")
                    shutil.copyfile(rendered, dest_video)
                    shutil.copyfile(voice, dest_audio)
                    video = self.register(video_key, dest_video, "video", f"{p['title']} scene {i+1}")
                    audio = self.register(audio_key, dest_audio, "audio", f"{p['title']} scene {i+1}")
                if not generated and entry.get("clip_key") != video_key:
                    folder = root / f"review-{i}"
                    folder.mkdir()
                    entry["animation_review"] = self.review_scene_animation(p, i, Path(video), folder)
                entry.update(clip_key=video_key, audio_key=audio_key)
                videos.append(video)
                audios.append(audio)
                self.event(p, "animation", f"Scene {i+1} animation saved", i+1, len(shots))
            self.review_scene_audio(p, root)
            pending = [i + 1 for i, entry in enumerate(p["shots"])
                       if (entry.get("animation_review") or {}).get("status") not in {"passed", "approved"}]
            if pending:
                p["status"] = "animation_review"
                self.event(p, "animation", "Review animation scenes: " + ", ".join(map(str, pending)))
                return
            self.event(p, "export", "Assembling scenes")
            # Normalize paths in concat manifests through local links.
            for i, (v, a) in enumerate(zip(videos, audios)):
                (root / f"v{i}.mp4").symlink_to(v)
                (root / f"a{i}.wav").symlink_to(a)
            (root / "videos.txt").write_text("".join(f"file 'v{i}.mp4'\n" for i in range(len(videos))))
            (root / "audios.txt").write_text("".join(f"file 'a{i}.wav'\n" for i in range(len(audios))))
            destination = self.settings.output_directories.get("videos")
            if not destination:
                raise ValueError("Configure a video output directory in Tara settings.")
            out = Path(destination).expanduser()
            out.mkdir(parents=True, exist_ok=True)
            name = re.sub(r"[^\w -]+", "", p["title"]).strip()[:80] or "Storyboard"
            revision = len(p.get("previous_versions") or [])
            suffix = f"-v{revision + 1}" if revision else ""
            final = out / f"{name}-{p['id'][:8]}{suffix}.mp4"
            staged = root / "final.mp4"
            self.run_cmd(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(root / "videos.txt"),
                "-f", "concat", "-safe", "0", "-i", str(root / "audios.txt"), "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(staged)])
            info = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(staged)],
                                  capture_output=True, text=True, check=True, timeout=30)
            metadata = json.loads(info.stdout)
            streams = metadata.get("streams", [])
            expected = sum(round(float(s["duration_seconds"]) * fps) / fps for s in shots)
            if not any(s.get("codec_type") == "video" for s in streams) or not any(s.get("codec_type") == "audio" for s in streams):
                raise ValueError("Export is missing a video or audio stream.")
            if abs(float(metadata["format"]["duration"]) - expected) > 0.25:
                raise ValueError("Export duration differs from the planned scene durations.")
            from tara.video_text_check import require_text_free_video
            self.event(p, "export", "Checking assembled video for visible text")
            # Fail closed: pending/unavailable animation review already
            # returned above; manual approval is the explicit user
            # override and is recorded on the export gate decision.
            text_check = require_text_free_video(staged)
            from tara.generation_record import (
                append_generation_record, build_generation_record)
            from tara.video_export_gate import (bind_review_to_output,
                                               evaluate_export_gate)
            manual = [i + 1 for i, entry in enumerate(p["shots"])
                      if (entry.get("animation_review") or {}).get("status") == "approved"]
            gate = evaluate_export_gate(
                bind_review_to_output(
                    {"status": "passed", "pixel_text_check": text_check,
                     "burned_subtitles_detected": False}, str(final)),
                output_path=str(final))
            if manual:
                gate["override_used"] = True
                gate["reasons"].append(
                    f"scenes {manual} approved manually by user")
            p["export_gate"] = gate
            append_generation_record(p, build_generation_record(
                model=selected_video_model(self.settings.data),
                seeds=[(entry.get("generation_record") or {}).get("seed")
                       for entry in p["shots"]],
                prompt="\n".join(str(s.get("action") or "") for s in shots),
                source="storyboard_export",
                params={"scenes": len(shots), "fps": fps,
                        "manual_approved_scenes": manual}))
            self.event(p, "export", "Export streams and duration verified")
            shutil.copyfile(staged, final)
            record = self.media.add_path(final, filename=final.name, kind="video")
            p["output"] = str(final)
            p["media_id"] = record["id"] if record else ""
            p["status"] = "complete"
            self.event(p, "export", "Final video exported", 1, 1)

    def handle(self, data):
        action = data.get("action")
        if action in {"check_delete", "delete"}:
            ident = data.get("id")
            with self.lock:
                path = self._path(ident)
                if ident in self.busy:
                    raise ValueError("Cancel or finish generation before deleting this storyboard.")
                if not path.is_file():
                    raise ValueError("Storyboard project not found.")
                if action == "delete":
                    path.unlink()
                    self.deleted.add(ident)
                return {"id": ident, "deleted": action == "delete"}
        if action == "summaries":
            projects = []
            for path in (ROOT / "projects").glob("*.json"):
                try:
                    p = json.loads(path.read_text())
                    projects.append({k: p.get(k) for k in ("id", "title", "status", "percent", "activity", "created_at")})
                except (OSError, ValueError):
                    continue
            return {"projects": sorted(projects, key=lambda x: x.get("created_at") or 0, reverse=True)}
        if action == "asset_list":
            kind = data.get("kind", "image")
            if kind not in {"image", "video"}:
                raise ValueError("Invalid asset type.")
            names, paths = self.legacy_asset_types()
            result = []
            for key, item in self.assets().items():
                if item['kind'] != kind or item.get('deleted_at') or not Path(item['path']).is_file():
                    continue
                asset_type = item.get('asset_type') or paths.get(item['path']) or names.get(item['label'].casefold(), 'scene')
                aspect = ('9:16' if asset_type in {'character', 'prop'} else
                          item.get('aspect_ratio') or (self.image_tile_ratio(item['path']) if kind == 'image' else None) or '16:9')
                result.append({'key': key, 'label': item['label'], 'style': item.get('style'),
                               'last_used_at': item['last_used_at'], 'asset_type': asset_type, 'aspect_ratio': aspect})
            return {'assets': result}
        if action == "asset_bin":
            return {"assets": [{"id": key, "name": item["label"], "deleted_at": item["deleted_at"], "kind": item["kind"]}
                               for key, item in self.assets().items() if item.get("deleted_at")]}
        if action in {'media_frame', 'asset_frame'}:
            from tara.image_focus import frame
            if action == 'media_frame':
                located = self.media.locate(str(data.get('id') or ''))
                if not located or not located[1].startswith('image/'):
                    raise ValueError('Image is unavailable.')
                path = located[0]
            else:
                asset = self.assets().get(str(data.get('key') or ''))
                if not asset or asset['kind'] != 'image' or asset.get('deleted_at'):
                    raise ValueError('Image is unavailable.')
                path = asset['path']
            return frame(path, data.get('aspect', '1:1'))
        if action in {"media_cutout", "asset_cutout"}:
            from tara.cutout import make_cutout
            import tempfile
            if action == "asset_cutout":
                asset = self.assets().get(str(data.get("key") or ""))
                if not asset or asset['kind'] != 'image' or asset.get('deleted_at'):
                    raise ValueError("Image is unavailable.")
                source, name = Path(asset['path']), asset['label']
            else:
                located = self.media.locate(str(data.get("id") or ""))
                if not located or not located[1].startswith("image/"):
                    raise ValueError("Image is unavailable.")
                source, name = located[0], str(data.get("name") or "Subject")
            with tempfile.TemporaryDirectory(prefix="tara-subject-") as directory:
                output = Path(directory) / "cutout.png"
                make_cutout(source, output)
                record = self.media.add_path(output, filename=name + " transparent.png", kind="image")
            return {"media": record}
        if action in {"asset_trash", "asset_restore", "asset_delete"}:
            key = str(data.get("key") or "")
            with self.lock:
                assets = self.assets()
                item = assets.get(key)
                if not item:
                    raise ValueError("Storyboard asset is unavailable.")
                if self.busy:
                    raise ValueError("Wait for storyboard generation to finish before removing assets.")
                if action == "asset_trash":
                    item["deleted_at"] = time.time()
                elif action == "asset_restore":
                    item.pop("deleted_at", None)
                else:
                    if not item.get("deleted_at"):
                        raise ValueError("Move the asset to the Bin first.")
                    path = Path(item["path"]).resolve()
                    if item.get("owned") and path.is_relative_to((ROOT / "assets").resolve()):
                        path.unlink(missing_ok=True)
                    del assets[key]
                _atomic(ROOT / "assets.json", assets)
            return {"ok": True}
        if action == "asset_preview":
            import base64
            key = str(data.get("key") or "")
            asset = self.assets().get(key)
            if not asset or asset["kind"] != "image" or not Path(asset["path"]).is_file():
                raise ValueError("Storyboard image is unavailable.")
            self.touch(key)
            content = Path(asset["path"]).read_bytes()
            if data.get("thumbnail"):
                import io
                from PIL import Image
                with Image.open(io.BytesIO(content)) as image:
                    image.thumbnail((480, 480))
                    output = io.BytesIO()
                    image.save(output, format="PNG")
                    content = output.getvalue()
            return {"image": "data:image/png;base64," + base64.b64encode(content).decode()}
        if action == "list":
            self.cleanup()
            projects = []
            for path in (ROOT / "projects").glob("*.json"):
                try:
                    p = json.loads(path.read_text())
                    projects.append({k: p.get(k) for k in ("id", "title", "status", "percent", "created_at")})
                except (OSError, ValueError):
                    continue
            return {"projects": sorted(projects, key=lambda x: x.get("created_at") or 0, reverse=True),
                    "characters": self.display_characters(), "assets": self.assets()}
        if action == "create":
            title, script = str(data.get("title") or "").strip(), str(data.get("script") or "").strip()
            style, aspect, resolution = data.get("style"), data.get("aspect"), data.get("resolution")
            fps, mode = int(data.get("fps") or 24), data.get("mode")
            if not title or not script or len(script) > 100000 or style not in STYLES or aspect not in {"16:9", "9:16"} or resolution not in {"320p", "448p", "576p"} or fps not in {24, 25, 30} or mode not in {"blueprint", "brief"}:
                raise ValueError("Complete the project settings and script.")
            ident = str(data.get("id") or _id())
            if self._path(ident).exists():
                raise ValueError("This storyboard already exists.")
            p = {"id": ident, "title": title[:120], "script": script, "style": style, "aspect": aspect,
                 "resolution": resolution, "fps": fps, "language": str(data.get("language") or "en")[:12],
                 "mode": mode, "status": "planning", "progress": {}, "percent": 0, "events": [], "created_at": time.time()}
            self.event(p, "planning", "Planning story")
            if data.get("draft"):
                p["status"] = "draft"
                self.event(p, "planning", "Draft saved")
                return {"project": p}
            return {"project": self.launch(p, self.plan)}
        if action == "voices":
            return {"voices": self.voices(str(data.get("language") or "en")[:12])}
        if action == "assign_style":
            style = data.get("style")
            if style not in STYLES:
                raise ValueError("Invalid visual style.")
            profile = next((c for c in video_characters(self.settings) if c["id"] == data.get("character_id")), None)
            if not profile or profile.get("storyboard_style") not in (None, "", style):
                raise ValueError("Choose an unclassified character.")
            profile["storyboard_style"] = style
            self.settings.save()
            return {"characters": self.display_characters()}
        p = self.load(data.get("id"))
        if action in {"animation_preview", "approve_animation", "retry_animation"}:
            i = int(data.get("index", -1))
            if not 0 <= i < len(p.get("shots", [])):
                raise ValueError("Choose an animation scene.")
            entry = p["shots"][i]
            if action == "animation_preview":
                import base64
                import tempfile
                video = self.cached(entry.get("clip_key", ""))
                audio = self.cached(entry.get("audio_key", ""))
                if not video or not audio:
                    raise ValueError("This animation is unavailable. Retry the scene.")
                with tempfile.TemporaryDirectory(prefix="tara-animation-preview-") as directory:
                    output = Path(directory) / "preview.mp4"
                    result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", video,
                        "-i", audio, "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
                        "-shortest", "-movflags", "+faststart", str(output)], capture_output=True, timeout=60)
                    if result.returncode or not output.is_file():
                        raise ValueError("Could not prepare the animation preview.")
                    return {"video": "data:video/mp4;base64," + base64.b64encode(output.read_bytes()).decode()}
            if p["id"] in self.busy or p.get("status") != "animation_review":
                raise ValueError("Wait for animation generation to finish.")
            review = entry.get("animation_review") or {}
            if review.get("status") != "needs_review":
                raise ValueError("This animation does not need approval.")
            if action == "retry_animation":
                entry["animation_revision"] = entry.get("animation_revision", 0) + 1
                entry.pop("animation_review", None)
                entry.pop("audio_review", None)
                entry.pop("clip_key", None)
                entry.pop("audio_key", None)
            else:
                if not self.cached(entry.get("clip_key", "")):
                    raise ValueError("This animation expired. Retry the scene.")
                review["status"] = "approved"
            return {"project": self.launch(p, self.render)}
        if action == "cancel":
            with self.lock:
                token = self.cancel_events.get(p["id"])
                if token:
                    token.set()
                    p["status"] = "cancelling"
                    p["activity"] = "Stopping generation"
                    self.save(p)
                return {"project": p}
        if action == "preview":
            import base64
            i = int(data.get("index", -1))
            if not 0 <= i < len(p.get("shots", [])):
                raise ValueError("Invalid scene.")
            entry = p["shots"][i]
            path = Path(entry.get("image") or "")
            if not path.is_file() or not entry.get("asset") or not self.cached(entry["asset"]):
                raise ValueError("Scene image expired. Regenerate it.")
            return {"image": "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()}
        if action == "status":
            if p["id"] not in self.busy and p["status"] != "complete":
                changed = False
                for entry in p.get("shots", []):
                    if entry.get("image") and not Path(entry["image"]).is_file():
                        entry["status"] = "needs_review"
                        entry["review"] = "Scene image expired. Regenerate this scene."
                        changed = True
                if changed:
                    p["status"] = "review"
                    self.save(p)
            if p["status"] in {"running", "cancelling"} and p["id"] not in self.busy:
                p["status"] = "interrupted"
                self.save(p)
            return {"project": p}
        with self.lock:
            if p["id"] in self.busy:
                raise ValueError("Wait for the current stage to finish.")
            if action in {"update_draft", "start_plan"}:
                if p.get("status") != "draft" and not (p.get("status") in {"failed", "interrupted", "cancelled"} and not p.get("plan")):
                    raise ValueError("Only drafts or failed story plans can be changed here.")
                title, script = str(data.get("title") or "").strip(), str(data.get("script") or "").strip()
                style, aspect, resolution = data.get("style"), data.get("aspect"), data.get("resolution")
                fps, mode = int(data.get("fps") or 24), data.get("mode")
                if not title or not script or len(script) > 100000 or style not in STYLES or aspect not in {"16:9", "9:16"} or resolution not in {"320p", "448p", "576p"} or fps not in {24, 25, 30} or mode not in {"blueprint", "brief"}:
                    raise ValueError("Complete the project settings and script.")
                p.update(title=title[:120], script=script, style=style, aspect=aspect, resolution=resolution,
                         fps=fps, mode=mode, language=str(data.get("language") or "en")[:12])
                if action == "start_plan":
                    return {"project": self.launch(p, self.plan)}
                p["status"] = "draft"
                p.pop("error", None)
                self.event(p, "planning", "Draft saved")
                return {"project": p}
            if action == "update_plan":
                if p.get("status") != "mapping":
                    raise ValueError("Edit the plan before preparing assets.")
                p["plan"] = self.validate_for_project(p, data.get("plan"))
                p["shots"] = [{"status": "pending"} for _ in p["plan"]["shots"]]
                p["mapping"] = {"characters": {}, "locations": {}, "props": {}}
                self.event(p, "planning", "Story plan updated", 1, 1)
                return {"project": p}
            if action == "reopen_mapping":
                if not p.get("plan") or p.get("status") not in {"complete", "review", "failed", "interrupted", "cancelled"}:
                    raise ValueError("This storyboard cannot be revised right now.")
                previous = {k: p.get(k) for k in ("mapping", "shots", "character_refs", "world_refs", "output", "media_id", "progress", "status")}
                p.setdefault("previous_versions", []).append(previous)
                p["shots"] = [{"status": "pending"} for _ in p["plan"]["shots"]]
                for key in ("character_refs", "world_refs", "output", "media_id", "error", "activity_progress"):
                    p.pop(key, None)
                p["progress"] = {"planning": 1}
                p["status"] = "mapping"
                self.event(p, "mapping", "Cast reopened for a new version")
                return {"project": p}
            if action == "prepare":
                mapping = data.get("mapping") or {}
                p["mapping"] = {k: mapping.get(k, {}) for k in ("characters", "locations", "props")}
                return {"project": self.launch(p, self.prepare)}
            if action == "generate_character":
                if p.get("status") != "mapping":
                    raise ValueError("Generate characters before starting scene production.")
                name = str(data.get("name") or "")
                character = next((c for c in p["plan"]["characters"] if c["name"] == name), None)
                if not character:
                    raise ValueError("Choose a character from the story.")
                mapping = data.get("mapping") or p.get("mapping") or {}
                profiles = {c["id"]: c for c in storyboard_characters(self.settings)}
                names = {c["name"] for c in p["plan"]["characters"]}
                for key, choice in (mapping.get("characters") or {}).items():
                    cid = choice.get("id")
                    if key not in names or (cid and (cid not in profiles or profiles[cid].get("storyboard_style") != p["style"])):
                        raise ValueError("Choose characters in the storyboard's visual style.")
                p["mapping"] = {k: mapping.get(k, {}) for k in ("characters", "locations", "props")}
                description = str(data.get("description") or "").strip()[:4000]
                def generate_one(project):
                    design = {**character, "identity": description or character.get("identity", "")}
                    choice = project["mapping"]["characters"].get(name, {})
                    profile, _ = self.create_character(project, design, choice, (0, 3))
                    character["identity"] = design["identity"]
                    project["mapping"]["characters"][name] = {**choice, "id": profile["id"], "voice": profile.get("voice_name") or ""}
                    self.event(project, "characters", f"Generated and mapped {name}")
                    project["status"] = "mapping"
                return {"project": self.launch(p, generate_one, recover_status="mapping", job_kind="character")}
            if action == "save_mapping":
                if p.get("status") != "mapping":
                    raise ValueError("Cast can be changed before asset generation.")
                mapping = data.get("mapping") or {}
                profiles = {c["id"]: c for c in storyboard_characters(self.settings)}
                names = {c["name"] for c in p["plan"]["characters"]}
                for name, choice in (mapping.get("characters") or {}).items():
                    cid = choice.get("id")
                    if name not in names or (cid and (cid not in profiles or profiles[cid].get("storyboard_style") != p["style"])):
                        raise ValueError("Choose characters in the storyboard's visual style.")
                p["mapping"] = {k: mapping.get(k, {}) for k in ("characters", "locations", "props")}
                self.event(p, "mapping", "Cast and locations saved")
                return {"project": p}
            if action == "recheck":
                i = int(data.get("index", -1))
                if not 0 <= i < len(p.get("shots", [])) or not p["shots"][i].get("image"):
                    raise ValueError("Choose an existing scene image.")
                def recheck(project):
                    self.review(project, i)
                    project["status"] = "review"
                return {"project": self.launch(p, recheck)}
            if action in {"approve", "regenerate"}:
                i = int(data.get("index", -1))
                if not 0 <= i < len(p.get("shots", [])) or not p["shots"][i].get("image"):
                    raise ValueError("Choose an existing scene image.")
                entry = p["shots"][i]
                flagged_override = (entry.get("review_version", 0) < 3 or
                    (entry.get("status") == "approved" and entry.get("review_passed") is False))
                if entry["status"] in {"passed", "approved"} and not (action == "regenerate" and flagged_override):
                    raise ValueError("Approved scenes are preserved.")
                if action == "approve":
                    if not Path(p["shots"][i]["image"]).is_file():
                        raise ValueError("This scene image expired. Regenerate it first.")
                    p["shots"][i]["status"] = "approved"
                    self.event(p, "review", f"Scene {i+1} approved manually",
                               sum(s["status"] in {"passed", "approved"} for s in p["shots"]), len(p["shots"]))
                    if all(s.get("status") in {"passed", "approved"} and s.get("review_version", 0) >= 3 for s in p["shots"]):
                        return {"project": self.launch(p, self.render)}
                    return {"project": p}
                revision = p["shots"][i].get("revision", 0) + 1
                p["shots"][i] = {"status": "pending", "revision": revision}
                self.event(p, "images", f"Regenerating scene {i+1} · revision {revision}")
                return {"project": self.launch(p, self.finish_scenes)}
            if action == "render":
                if not p.get("shots") or any(s.get("status") not in {"passed", "approved"} for s in p["shots"]):
                    raise ValueError("Approve all scene images before animation.")
                return {"project": self.launch(p, self.render)}
            if action == "resume":
                if not p.get("plan"):
                    return {"project": self.launch(p, self.plan)}
                characters = p.get("character_refs") or {}
                world = p.get("world_refs") or {}
                required_world = [kind + ":" + item["name"] for kind in ("locations", "props") for item in p["plan"][kind]]
                if (any(not characters.get(c["name"]) or not all(Path(path).is_file() for path in characters[c["name"]])
                        for c in p["plan"]["characters"]) or
                    any(key not in world or not Path(world[key]).is_file() for key in required_world)):
                    return {"project": self.launch(p, self.prepare)}
                if p.get("shots") and all(s.get("status") in {"passed", "approved"} for s in p["shots"]):
                    return {"project": self.launch(p, self.render)}
                if p.get("character_refs") and p.get("world_refs"):
                    return {"project": self.launch(p, self.finish_scenes)}
                return {"project": self.launch(p, self.prepare)}
        raise ValueError("Unknown storyboard action.")
