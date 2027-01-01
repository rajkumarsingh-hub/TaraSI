"""Methods for video service, shared by the desktop and legacy service."""
from __future__ import annotations

from contextlib import nullcontext

import tara.service_dependencies as svc
from tara import host_jobs
from tara.atomic_io import atomic_write_json
from tara.video import MAX_VIDEO_GENERATION_SECONDS
from tara.video_export_gate import bind_review_to_output


def degraded_subsystems(soundscape: dict | None,
                        speech_review: dict | None) -> list[str]:
    """Named degraded subsystems for the export/quality record.

    These statuses downgrade quality to ``attention``; recording them
    explicitly keeps "a subsystem was down" distinct from "review ran
    and scored below threshold".
    """
    degraded = []
    if (soundscape or {}).get("status") in {"unverified", "unavailable"}:
        degraded.append(f"soundscape:{soundscape['status']}")
    if (speech_review or {}).get("status") in {
            "unavailable", "timing_mismatch", "duplicate", "extraneous"}:
        degraded.append(f"speech_review:{speech_review['status']}")
    return degraded


def preserve_stick_poster(project: dict, output_path) -> dict | None:
    """Copy the verified poster beside the export before cleanup.

    Export completion discards the scene-production folder, which
    deleted poster.png while state/UI still claimed it (only a
    270x480 library thumbnail survived).  The durable poster is a
    real 1080x1920 PNG next to the exported video, recorded on the
    export; returns None for non-stick projects / no valid poster.
    """
    from tara.stick_figure import is_stick_figure
    if not is_stick_figure(project.get("manifest") or {}):
        return None
    from tara.video_production import poster_file_valid, poster_size, root_for
    source = root_for(project["id"]) / "poster.png"
    if not poster_file_valid(source, project):
        return None
    output = svc.Path(output_path)
    target = output.with_name(output.stem + "-poster.png")
    svc.shutil.copyfile(source, target)
    if not poster_file_valid(target, project):
        target.unlink(missing_ok=True)
        return None
    width, height = poster_size(project)
    return {"path": str(target), "file": target.name,
            "width": width, "height": height}


def scene_review_passed(review) -> bool:
    """True when a scene review verdict is a pass.

    Deterministic stick/still scenes record "Passed: ... frame
    (deterministic)"; older records say "<mode> frame
    (deterministic)." with no prefix.  Both are passes -- treating
    the deterministic wording as a failure flipped every stick
    export to "Frame review is still below the approval threshold"
    even though no threshold review ran.
    """
    text = str(review or "").strip()
    return text.startswith("Passed:") or "(deterministic)" in text


def clean_frame_retry_command(command: list) -> list | None:
    """Copy a render command with a fresh seed + clean-frame correction.

    Returns None when the command carries no seed/prompt to change
    (e.g. an opaque runtime template): re-running it unchanged could
    reproduce the same burned-in text, so the caller must fail
    directly instead of pretending to retry.
    """
    if not isinstance(command, list) or "--seed" not in command \
            or "--prompt" not in command:
        return None
    updated = list(command)
    try:
        seed_index = updated.index("--seed") + 1
        updated[seed_index] = str(int(updated[seed_index]) + 7919)
    except (ValueError, IndexError):
        return None
    prompt_index = updated.index("--prompt") + 1
    if prompt_index >= len(updated):
        return None
    updated[prompt_index] = (
        str(updated[prompt_index])
        + "\n\nClean frame correction: plain unmarked surfaces edge to "
          "edge, no added lettering anywhere; clothing graphics only "
          "exactly as designed and nothing repeated elsewhere.")
    return updated


class VideoServiceMixin:
    def import_recovered_video_exports(self, media) -> None:
        """Attach locally recovered renders described by one-use receipts."""
        import json
        import re
        from pathlib import Path
        from tara.video_tracks import probe_tracks

        receipts = svc.DATA_DIR / "recovery-imports"
        destination = self.settings.output_directories.get("videos")
        if not receipts.is_dir() or not destination:
            return
        root = Path(destination).expanduser().resolve()
        for receipt in receipts.glob("*.json"):
            try:
                data = json.loads(receipt.read_text())
                project_id = str(data.get("project_id") or "")
                filename = str(data.get("filename") or "")
                if not re.fullmatch(r"[a-f0-9-]{36}", project_id) or not re.fullmatch(r"[A-Za-z0-9_-]+-recovered-[a-f0-9]{8}\.mp4", filename):
                    continue
                path = (root / filename).resolve()
                if path.parent != root or not path.is_file():
                    continue
                project = self.video_projects.get(project_id)
                if not project or not any(t.get("codec_type") == "video" for t in probe_tracks(path)):
                    continue
                exports = project["manifest"].get("exports", [])
                if not any(item.get("path") == str(path) for item in exports):
                    # Fail closed: a recovered render is recorded only
                    # after the burned-in text check passes on the actual
                    # file. The receipt stays for a later retry otherwise.
                    from tara.video_text_check import (inspect_video_text,
                                                       requested_apparel_text)
                    text_check = inspect_video_text(
                        path, allowed_apparel_text=requested_apparel_text(
                            project.get("manifest") or {}))
                    if text_check.get("status") != "clear":
                        continue
                    from tara.generation_record import build_generation_record
                    self.video_projects.record_video_export(project_id, str(path),
                        bind_review_to_output(
                            {"status": "not_requested", "export_note": "Recovered from the saved prompt; this is a new render. Visual review was skipped (Fast recovery); burned-in text check passed.",
                             "pixel_text_check": text_check,
                             "burned_subtitles_detected": False}, str(path)), "", "",
                        execution_mode="fast",
                        generation_record=build_generation_record(
                            prompt=project.get("prompt"),
                            source="recovered_export"))
                existing = media.list("video").get("generated", [])
                if not any(item.get("filename") == filename for item in existing):
                    if not media.add_path(path, filename, "video", "generated"):
                        continue
                receipt.unlink()
            except Exception:
                svc.log_exception("service", "import_recovered_video_exports")

    def video_project_list(self) -> dict:
        projects = self.video_projects.list()
        # Older manifests can omit the start event after the operation log is
        # trimmed. Recover the recorded terminal duration for those projects.
        missing = {}
        for project in projects:
            state = (project.get("manifest") or {}).get("generation_state")
            if (isinstance(state, dict) and state.get("status") == "complete"
                    and state.get("job_id") and state.get("generation_duration_seconds") is None):
                missing[state["job_id"]] = state
        if missing:
            try:
                with (svc.DATA_DIR / "video-generation-runs.jsonl").open(encoding="utf-8") as log:
                    starts = {}
                    for line in log:
                        try:
                            row = svc.json.loads(line)
                        except ValueError:
                            continue
                        job_id = row.get("job_id")
                        if job_id not in missing:
                            continue
                        if row.get("event") == "generation_started":
                            starts[job_id] = row.get("timestamp")
                        elif row.get("event") == "generation_complete":
                            seconds = row.get("total_seconds")
                            if isinstance(seconds, (int, float)) and seconds >= 0:
                                missing[job_id].update(generation_duration_seconds=seconds,
                                    elapsed_seconds=seconds, started_at=starts.get(job_id),
                                    finished_at=row.get("timestamp"), estimated_remaining_seconds=0)
            except OSError:
                pass
        with self.lock:
            active = {
                job["project_id"]: job["job_id"]
                for job in self.video_jobs.values()
                if job.get("status") in {"queued", "running", "cancelling", "finalizing"}
            }
        for project in projects:
            project["active_job_id"] = active.get(project["id"], "")
        selected_model = svc.selected_video_model(self.settings.data)
        return {"projects": projects, "models": svc.model_registry(self.settings.data),
                "selected_model_id": selected_model["id"],
                "generation_enabled": bool(selected_model["generation_enabled"])}

    def _recover_interrupted_video_jobs(self) -> None:
        """Turn stale generating manifests into visible, retryable interruptions."""
        try:
            for project in self.video_projects.list():
                if project.get("status") != "generating":
                    continue
                manifest = project.get("manifest") if isinstance(project.get("manifest"), dict) else {}
                state = dict(manifest.get("generation_state") or {})
                state.update(
                    status="interrupted",
                    progress="Tara closed before this generation finished. The saved prompt is ready to run again.",
                    updated_at=svc.datetime.now(svc.timezone.utc).isoformat(timespec="seconds"),
                    estimated_remaining_seconds=None,
                )
                self.video_projects.set_generation_state(project["id"], state)
                self.video_projects.mark_video_generation_failed(project["id"])
        except (OSError, ValueError, RuntimeError):
            # Recovery must not prevent Tara from starting if a stale manifest
            # cannot be repaired; the project remains available for inspection.
            svc.log_exception("service", "_recover_interrupted_video_jobs:except:901")
            return

    def create_video_project(self, data: dict) -> dict:
        return svc.create_project(self.video_projects, self.settings, data, getattr(self, "media_library", None))

    def update_video_project(self, project_id: str, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Provide video project details.")
        if self.video_project_activity(project_id)["active"]:
            raise ValueError("Wait for the current generation to finish before editing this project.")
        output_path = str(self.settings.output_path("videos", "") or "")
        prepared = svc._attach_video_character_profiles(self.settings, data)
        current = self.video_projects.get(project_id)
        if current and not data.get("refresh_character_snapshots"):
            manifest = current.get("manifest", {})
            stored_ids = list(manifest.get("character_ids", []))
            stored_profiles = list(manifest.get("character_profiles", []))
            requested_ids = list(data.get("character_ids", []))
            if stored_profiles and requested_ids in (stored_ids, []):
                prepared["character_ids"] = stored_ids
                prepared["character_profiles"] = stored_profiles
        if current and not data.get("refresh_story_plan"):
            manifest = current.get("manifest", {})
            prepared["story_plan"] = manifest.get("story_plan")
            prepared["story_plan_prompt_original"] = manifest.get("story_plan_prompt_original", "")
        prepared = svc.resolve_brief_references(prepared, getattr(self, "media_library", None))
        prepared = svc.resolve_character_references(prepared, getattr(self, "media_library", None))
        prepared = svc.resolve_episode_reference(self.settings, prepared, getattr(self, "media_library", None))
        return self.video_projects.update(project_id, prepared, output_path)

    def save_video_subtitles(self, project_id: str, export_index: int, content: str) -> dict:
        project = self.video_projects.get(project_id)
        if project is None:
            raise ValueError("That saved video project was not found.")
        exports = project["manifest"].get("exports", [])
        if export_index < 0 or export_index >= len(exports):
            raise ValueError("Choose a generated video version first.")
        export = exports[export_index]
        if export.get("execution_mode") == "fast":
            raise ValueError("Fast mode videos do not support subtitles.")
        if export.get("created_by", "tara") == "external":
            raise ValueError("Subtitle editing is available for videos generated by Tara.")
        if not svc._project_subtitles_enabled(project):
            raise ValueError("Subtitles are disabled for this project. Enable them in the project first.")
        video_path = svc.Path(str(export.get("path") or "")).expanduser()
        if not video_path.is_file():
            raise ValueError("The video file is not available at its saved location.")
        track = svc.validate_srt(content)
        svc.ensure_selectable_tracks(video_path, track)
        subtitle_path = str(video_path) if track else ""
        score = svc.subtitle_track_score(project, track)
        updated = self.video_projects.update_export_subtitles(project_id, export_index, track, subtitle_path, score)
        return {"project": updated, "export": updated["manifest"]["exports"][export_index]}

    def delete_video_project(self, project_id: str, delete_media_files: bool = False) -> dict:
        project = self.video_projects.get(project_id)
        if project is None:
            self.video_projects.delete(project_id)  # raises the store's not-found error
        if project["status"] not in {"draft", "generated"}:
            self.video_projects.delete(project_id)  # raises the active-job error

        media_to_delete: list[svc.Path] = []
        skipped_media: list[str] = []
        if delete_media_files:
            references = []
            for export in project["manifest"].get("exports", []):
                if isinstance(export, dict) and export.get("path"):
                    references.append(str(export["path"]))
                if isinstance(export, dict) and export.get("subtitle_path"):
                    references.append(str(export["subtitle_path"]))
            for asset in project["manifest"].get("assets", []):
                if isinstance(asset, str):
                    references.append(asset)
                elif isinstance(asset, dict):
                    value = asset.get("path") or asset.get("file_path")
                    if value:
                        references.append(str(value))

            roots = []
            for value in (self.settings.output_directories.get("videos", ""), self.settings.data.get("video_working_directory") or svc.DATA_DIR / "video-work"):
                if value:
                    root = svc.Path(value).expanduser().resolve()
                    if root not in roots:
                        roots.append(root)
            for raw_path in dict.fromkeys(references):
                candidate = svc.Path(raw_path).expanduser()
                if candidate.suffix.lower() not in svc.VIDEO_MEDIA_SUFFIXES or not candidate.is_absolute():
                    skipped_media.append(raw_path)
                    continue
                if candidate.is_symlink():
                    skipped_media.append(raw_path)
                    continue
                resolved = candidate.resolve()
                if not any(svc._path_is_within(resolved, root) for root in roots):
                    skipped_media.append(raw_path)
                    continue
                if resolved.is_file():
                    media_to_delete.append(resolved)

        self.video_projects.delete(project_id)
        production = getattr(self, "video_production", None)
        if production:
            production.discard(project_id)
        deleted_media: list[str] = []
        failed_media: list[str] = []
        for path in media_to_delete:
            try:
                path.unlink()
                deleted_media.append(str(path))
            except OSError:
                svc.log_exception("service", "delete_video_project:except:1000")
                failed_media.append(str(path))
        return {"deleted": True, "id": project_id, "deleted_media_files": deleted_media, "kept_media_files": skipped_media, "failed_media_files": failed_media}

    def video_project_activity(self, project_id: str) -> dict:
        from tara.video_production import root_for
        root = str(root_for(project_id))
        production = getattr(self, "video_production", None)
        with (production.lock if production else nullcontext()):
            with self.lock:
                kinds = []
                if project_id in self._planning_video_projects:
                    kinds.append("prompt")
                if production and root in production.jobs:
                    kinds.append("scenes")
                if any(j.get("project_id") == project_id and (
                       j.get("status") in {"queued", "running", "cancelling", "finalizing"} or
                       (key in self._video_job_finished and not self._video_job_finished[key].is_set()))
                       for key, j in self.video_jobs.items()):
                    kinds.append("video")
                if project_id in self._resetting_video_projects:
                    kinds.append("cleanup")
                # Review is a pause between jobs, not an active generation.
                phase = "running" if kinds else "idle"
                pipeline = None
                if production:
                    from tara.video_production import read_state, scene_pipeline
                    state = read_state(svc.Path(root)) or {}
                    active_job = next((j for j in reversed(list(self.video_jobs.values()))
                        if j.get("project_id") == project_id and j.get("status") in
                        {"queued", "running", "cancelling", "finalizing"}), None)
                    if "prompt" in kinds:
                        state = {"pipeline_stage": "planning", "status": "working",
                                 "message": "Generating the story and prompt…"}
                    elif active_job and active_job.get("kind", "generation") == "generation" and state:
                        job_phase = active_job.get("phase")
                        percent = float(active_job.get("progress_percent") or 0)
                        # Unified pipeline: keep the stage the production
                        # code itself recorded (assembly/sound/sync/lipdub/
                        # lip_check/quality); percent only fills gaps.
                        recorded = state.get("pipeline_stage")
                        stage = (recorded if recorded in {"assembly", "sound", "sync",
                                 "lipdub", "lip_check", "quality", "export"}
                                 else "export" if percent >= 98
                                 else "quality" if job_phase == "review" or percent >= 94
                                 else "sound" if job_phase == "export" else "assembly")
                        state = {**state, "pipeline_stage": stage, "status": "working",
                                 "message": active_job.get("progress") or "Assembling the final video…"}
                    elif not state and not kinds:
                        project = self.video_projects.get(project_id)
                        manifest = (project or {}).get("manifest") or {}
                        timing = manifest.get("production_timing") or {}
                        if project and project.get("status") == "generated" and timing.get("scenes"):
                            state = {"pipeline_stage": "complete", "status": "complete",
                                     "message": "Final video exported.", "scenes": [
                                         {"image_status": "approved", "video_status": "approved"}
                                         for _ in timing["scenes"]]}
                    if state:
                        pipeline = scene_pipeline(state)
                    if not kinds and state.get("status") in {"reference_review", "image_review", "video_review", "ready"}:
                        phase = "review"
                return {"active": bool(kinds), "operations": kinds, "phase": phase, "scene_pipeline": pipeline}

    def reset_video_generation(self, project_id: str, clear_prompt: bool = False) -> dict:
        """Delete this project's generated outputs and scratch work before a fresh run."""
        with self._video_reset_lock:
            production = getattr(self, "video_production", None)
            with (production.lock if production else nullcontext()):
                with self.lock:
                    if self.video_project_activity(project_id)["active"]:
                        raise ValueError("Wait for the current generation to finish before starting again.")
                    self._resetting_video_projects.add(project_id)
            try:
                return self._reset_video_generation(project_id, clear_prompt)
            finally:
                with self.lock:
                    self._resetting_video_projects.discard(project_id)

    def _reset_video_generation(self, project_id: str, clear_prompt: bool) -> dict:
        import filecmp
        from pathlib import Path
        from tara.video_workspace import discard_prepared_speech, discard_video_workspaces
        from tara.video_text_check import discard_video_text_evidence
        project = self.video_projects.get(project_id)
        if not project:
            raise ValueError("That saved video project was not found.")
        if project["status"] not in {"draft", "generated"}:
            raise ValueError("Stop the active video generation before starting fresh.")
        roots = [Path(p).expanduser().resolve() for p in
                 (self.settings.output_directories.get("videos"), project.get("output_path")) if p]
        paths = []
        for export in project["manifest"].get("exports", []):
            if not isinstance(export, dict) or export.get("created_by", "tara") != "tara" or not export.get("path"):
                continue
            path = Path(export["path"]).expanduser()
            if (not path.is_absolute() or path.is_symlink() or path.suffix.lower() not in svc.VIDEO_MEDIA_SUFFIXES
                    or not any(svc._path_is_within(path.resolve(), root) for root in roots)):
                raise ValueError("A generated export is outside the configured video folders. Move it back before starting fresh.")
            paths.append(path)
        production = getattr(self, "video_production", None)
        if production:
            production.discard_and_wait(project_id)
        discard_video_workspaces(project_id)
        discard_prepared_speech(project_id)
        discard_video_text_evidence(project_id)
        library = getattr(self, "media_library", None)
        if library and paths:
            generated = library.list("video").get("generated", [])
            binned = [m for m in library.list("bin").get("items", [])
                      if m.get("kind") == "video" and m.get("source") == "generated"]
            for item in generated + binned:
                matching = [p for p in paths if p.name == item["filename"]]
                if not matching:
                    continue
                located = library.locate(item["id"])
                if not located:
                    continue
                copy = located[0]
                original = matching[0]
                # Match bytes when available, so an unrelated library item is never removed by name alone.
                if original.is_file() and not filecmp.cmp(original, copy, shallow=False):
                    continue
                if item in generated:
                    library.move_to_bin(item["id"])
                library.delete_permanently(item["id"])
        for path in dict.fromkeys(paths):
            path.unlink(missing_ok=True)
        updated = self.video_projects.reset_generated_video(project_id, clear_prompt)
        with self.lock:
            for job_id, job in list(self.video_jobs.items()):
                if job.get("project_id") == project_id and job.get("status") not in {"queued", "running", "cancelling", "finalizing"}:
                    self.video_jobs.pop(job_id, None)
                    self._video_job_finished.pop(job_id, None)
        return {"project": updated}

    def generate_video_prompt(self, data: dict) -> str:
        project_id = str(data.get("project_id") or "") if isinstance(data, dict) else ""
        return self._run_video_planner(project_id, lambda request: svc.generate_video_prompt(self.settings, request), data)

    def generate_video_story_plan(self, data: dict) -> dict:
        project_id = str(data.get("project_id") or "") if isinstance(data, dict) else ""
        return self._run_video_planner(project_id, self._generate_video_story_plan, data)

    def _run_video_planner(self, project_id, operation, data):
        if not project_id:
            return operation(data)
        production = getattr(self, "video_production", None)
        with (production.lock if production else nullcontext()):
            with self.lock:
                if not self.video_projects.get(project_id):
                    raise ValueError("That saved video project was not found.")
                if self.video_project_activity(project_id)["active"]:
                    raise ValueError("Wait for the current generation to finish before generating a prompt.")
                self._planning_video_projects.add(project_id)
        try:
            return operation(data)
        finally:
            with self.lock:
                self._planning_video_projects.discard(project_id)

    def _generate_video_story_plan(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Provide a video brief.")
        from tara.video_episodes import analyze_brief_images, analyze_episode_source, brief_video_ids
        media = getattr(self, "media_library", None)
        sources = brief_video_ids(data)
        contexts = [analyze_episode_source(self.settings, source, media)["profile"] for source in sources]
        images = analyze_brief_images(self.settings, data.get("brief_reference_image_ids") or [], media)
        if images and data.get("character_ids"):
            cast = svc._attach_video_character_profiles(self.settings, data)
            anchors = svc.resolve_character_references(cast, media).get("character_reference_ids") or {}
            associations = data.get("reference_characters") or {}
            if not isinstance(associations, dict):
                raise ValueError("Choose valid characters for reference images.")
            profiles = {profile["id"]: profile["name"] for profile in cast["character_profiles"]}
            for image in images:
                linked = associations.get(image["image_id"])
                if linked and (not isinstance(linked, str) or linked not in profiles):
                    raise ValueError("Reference images must be linked to a selected character.")
                names = [profiles[linked]] if linked else [name for name, ids in anchors.items() if image["image_id"] in ids]
                if names:
                    image["character_names"] = names
        data = {**data, "episode_reference": contexts, "reference_images_context": images}
        plan = svc.generate_video_story_plan(self.settings, data)
        profiles = [
            item for item in svc.video_characters(self.settings)
            if item["id"] in set(data.get("character_ids", []))
        ]
        return {"story_plan": plan, "prompt": svc.render_video_story_plan(plan, profiles)}

    def generate_video_section_prompt(self, data: dict) -> dict:
        project_id = str(data.get("project_id") or "") if isinstance(data, dict) else ""
        return self._run_video_planner(project_id, self._generate_video_section_prompt, data)

    def _generate_video_section_prompt(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Provide a generated project and section brief.")
        project = self.video_projects.get(str(data.get("project_id", "")))
        if project is None or project["status"] != "generated":
            raise ValueError("Choose a Tara-generated video project before planning a section.")
        try:
            export_index = int(data.get("export_index", -1))
            start, end = float(data.get("start", -1)), float(data.get("end", -1))
        except (TypeError, ValueError):
            svc.log_exception("service", "generate_video_section_prompt:except:1024")
            raise ValueError("Enter valid section times in seconds.") from None
        if not svc.math.isfinite(start) or not svc.math.isfinite(end) or start < 0 or end <= start or end - start > 5:
            raise ValueError("Choose a valid section up to 5 seconds long.")
        exports = project["manifest"].get("exports", [])
        if export_index < 0 or export_index >= len(exports) or exports[export_index].get("created_by", "tara") != "tara":
            raise ValueError("Choose a video generated and recorded by Tara.")
        project = dict(svc._video_export_context(project, exports[export_index]))
        brief = str(data.get("prompt", "")).strip()
        if len(brief) < 3 or len(brief) > 4000:
            raise ValueError("Describe the desired section in 3 to 4,000 characters.")
        context = (
            "Write a self-contained story plan for the selected section only. Preserve the structured shot order, scene "
            "details, dialogue, and cast in existing_story_plan, and use the following text prompt as additional visual context:\n"
            + project["prompt"][:8000]
            + f"\n\nThe selected section lasts {end-start:.2f} seconds. "
            + "The section must lead naturally from the existing scene and use the same character designs. "
            + f"User's requested change: {brief}"
        )
        profiles = project["manifest"].get("character_profiles", [])
        story_plan = project["manifest"].get("story_plan")
        plan = svc.generate_video_story_plan(
            self.settings,
            {"prompt": context, "target_duration": end - start, "aspect_ratio": project["aspect_ratio"], "frame_rate": project["frame_rate"], "existing_story_plan": story_plan,
             "visual_style": project["manifest"].get("visual_style"),
             "category": None if project["manifest"].get("character_video") else project["manifest"].get("category")},
            character_profiles=profiles,
            minimum_duration=0.25,
        )
        return {"story_plan": plan, "prompt": svc.render_video_story_plan(plan, profiles)}

    def video_character_list(self) -> dict:
        from tara.character_voice import voice_profile
        return {"characters": [{**item, "voice_profile": voice_profile(item)}
                               for item in svc.video_characters(self.settings)]}

    def video_language_settings(self) -> dict:
        # Video language availability follows Tara's language catalog, not the
        # installed macOS TTS voices. Video dialogue/narration is generated
        # from the selected language instructions, independently of voice setup.
        available = list(svc.LANGUAGES)
        supported = [code for code in self.settings.data.get("video_supported_languages", []) if code in available]
        default_language = str(self.settings.data.get("video_default_language", "")).lower()
        if default_language not in supported:
            default_language = ""
        return {"available_languages": available, "supported_languages": supported, "default_language": default_language}

    def set_video_supported_language(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Choose a language from Tara's language catalog.")
        code = str(data.get("language", "")).strip().lower()
        enabled = data.get("enabled") is True
        make_default = data.get("default") is True
        available = self.video_language_settings()["available_languages"]
        if code not in available:
            raise ValueError("Choose a language from Tara's language catalog.")
        supported = {value for value in self.settings.data.get("video_supported_languages", []) if value in available}
        if enabled or make_default:
            supported.add(code)
        else:
            supported.discard(code)
        self.settings.data["video_supported_languages"] = sorted(supported)
        if make_default:
            self.settings.data["video_default_language"] = code
        elif not enabled and self.settings.data.get("video_default_language") == code:
            self.settings.data["video_default_language"] = next(iter(sorted(supported)), "")
            if not self.settings.data["video_default_language"]:
                self.settings.data.pop("video_default_language", None)
        elif enabled and self.settings.data.get("video_default_language") not in supported:
            self.settings.data["video_default_language"] = code
        self.settings.save()
        return self.video_language_settings()

    def video_character_bin(self) -> dict:
        return {"characters": svc.video_character_bin(self.settings)}

    def save_video_character(self, data: dict) -> dict:
        from tara.character_references import prepare_video_reference
        reference_video = str(data.get("reference_video") or "")
        if reference_video:
            prepare_video_reference(self.media_library, reference_video, data.get("reference_inference") or "both")
        return svc.save_video_character(self.settings, data)

    def start_character_video_generation(self, character_id: str) -> dict:
        from tara.character_video import DEFAULT_GUIDANCE, character_video_duration, dialogue_from_guidance
        from tara.character_assets import character_image_id
        character = next((item for item in svc.video_characters(self.settings) if item["id"] == character_id), None)
        if character is None:
            raise ValueError("That saved character was not found.")
        model = svc.selected_video_model(self.settings.data)
        if model["id"] != "ltx25_mlx_q8" or not model["generation_enabled"]:
            raise ValueError("Select an enabled LTX-2.5 model to generate a speaking character video.")
        if not character_image_id(character, self.media_library):
            raise ValueError("Generate the character image before generating its video.")
        specs = character.get("video_specs") if isinstance(character.get("video_specs"), dict) else {}
        guidance = character.get("video_guidance") or DEFAULT_GUIDANCE
        dialogue = dialogue_from_guidance(guidance)
        if not dialogue:
            raise ValueError("Add a spoken line to the character's video guidance, for example: Dialogue: Hello.")
        duration = character_video_duration(dialogue, character)
        prompt = (
            f"Create a clean character reference video featuring only {character['name']}. "
            f"Visual identity: {character['description']}. "
            f"Character acting and dialogue style: {character.get('dialogue_style') or 'natural, expressive, and consistent'}. "
            f"Character voice: {character.get('voice_name') or 'none'}. "
            f"Voice direction: {character.get('voice_description') or 'none'}. "
            f"Character video guidance (authoritative for action, setting and camera): {guidance} "
            "Keep the same face, body proportions, colors, clothing, and accessories throughout. "
            "Follow the guidance exactly; do not add actions, settings or characters it does not request."
        )
        project = self.create_video_project({
            "title": f"Character - {character['name']}", "mode": "script", "prompt": prompt,
            "target_duration": duration, "aspect_ratio": specs.get("aspect_ratio", "9:16"),
            "frame_rate": specs.get("frame_rate", "24"), "resolution": specs.get("resolution", "576p"),
            "character_ids": [character_id], "generation_flow": "fast",
            "character_video": True, "character_video_dialogue": dialogue, "lip_synced": True,
            "visual_style": {"cartoon": "cinematic_cartoon_3d", "cinematic": "cinematic_stylized_3d",
                             "realistic": "photorealistic_3d",
                             "comic": "comic_book"}.get(character.get("storyboard_style"), "cinematic_stylized_3d"),
        })
        job = self.start_video_generation(project["id"], character_id=character_id, execution_mode="fast")
        return {**job, "project_id": project["id"]}

    def delete_video_character(self, character_id: str) -> dict:
        svc.delete_video_character(self.settings, character_id)
        return {"deleted": True, "id": character_id}

    def move_video_character_to_bin(self, character_id: str) -> dict:
        svc.move_video_character_to_bin(self.settings, character_id)
        return {"moved": True, "id": character_id}

    def restore_video_character(self, character_id: str) -> dict:
        return {"character": svc.restore_video_character(self.settings, character_id)}

    def permanently_delete_video_character(self, character_id: str) -> dict:
        svc.permanently_delete_video_character(self.settings, character_id)
        return {"deleted": True, "id": character_id}

    def set_video_settings(self, data: dict) -> dict:
        return svc.save_video_settings(self.settings, data, svc.DATA_DIR)

    def acknowledge_video25_model_terms(self, accepted: bool) -> dict:
        if accepted is not True:
            raise ValueError("Review and accept the LTX-2.x Community License before enabling LTX-2.5.")
        model = next(item for item in svc.model_registry(self.settings.data) if item["id"] == "ltx25_mlx_q8")
        if not model["weights_available"]:
            raise ValueError("Download and verify the LTX-2.5 model pack before accepting its use in Tara.")
        self.settings.data["ltx25_terms_acknowledged"] = svc.time.time()
        self.settings.save()
        return {"acknowledged": True}

    def acknowledge_video_model_terms(self, data: dict) -> dict:
        return svc.acknowledge_model_terms(self.settings, data)

    def start_video_generation(self, project_id: str, character_id: str = "", comparison: bool = False, execution_mode: str = "current", generation_policy: str = "resume", scene_production: bool = False) -> dict:
        if not self._video_reset_lock.acquire(blocking=False):
            raise ValueError("A video reset is in progress. Wait for cleanup to finish.")
        try:
            production = getattr(self, "video_production", None)
            with (production.lock if production else nullcontext()):
                if self.video_project_activity(project_id)["active"]:
                    raise ValueError("Wait for the current generation to finish before generating another video.")
                return self._start_video_generation(project_id, character_id, comparison, execution_mode, generation_policy, scene_production)
        finally:
            self._video_reset_lock.release()

    def _start_video_generation(self, project_id: str, character_id: str = "", comparison: bool = False, execution_mode: str = "current", generation_policy: str = "resume", scene_production: bool = False) -> dict:
        if generation_policy not in {"resume", "fresh"}:
            raise ValueError("Choose resume or fresh generation.")
        if execution_mode == "auto":
            execution_mode = "current"
        if not isinstance(execution_mode, str) or execution_mode not in {"current", "fast"}:
            raise ValueError("Choose a supported generation flow.")
        fast = execution_mode == "fast"
        project = self.video_projects.get(project_id)
        if project is None:
            raise ValueError("That saved project was not found.")
        if scene_production and not (getattr(self, "video_production", None) and self.video_production.approved(project)):
            raise ValueError("The scene review is out of date. Prepare and approve the scenes again.")
        if project["manifest"].get("visual_style") in {"culinary_stylized_3d", "culinary_photorealistic_3d"}:
            manifest = project["manifest"]
            if manifest.get("input_mode") == "video_prompt":
                if not str(project.get("prompt") or "").strip():
                    raise ValueError("Provide the culinary script before generating the video.")
                if len(manifest.get("character_ids") or []) != 1:
                    raise ValueError("Choose one chef for the culinary video.")
            else:
                plan = manifest.get("story_plan") or {}
                if not plan.get("shots") or not plan.get("dialogues"):
                    raise ValueError("Provide the culinary script before generating the video.")
            from tara.video_segments import validate_culinary_speech
            validate_culinary_speech(project)
        with self.lock:
            if any(job["project_id"] == project_id and job["status"] in {"queued", "running", "cancelling", "finalizing"}
                   for job in self.video_jobs.values()):
                raise ValueError("This project already has a video generation job in progress.")
        if project["manifest"].get("character_video"):
            fast = True
            execution_mode = "fast"
        selected_runtime = svc.selected_video_model(self.settings.data)["id"].startswith("runtime:")
        if selected_runtime:
            from tara.video_segments import needs_scene_render
            if fast or comparison or float(project["target_duration"]) > MAX_VIDEO_GENERATION_SECONDS or needs_scene_render(project):
                raise ValueError("This configured video runtime supports single clips only. Select LTX for scene assembly, Fast mode or comparisons.")
        if comparison and (project["status"] != "generated" or float(project["target_duration"]) > 15):
            raise ValueError("Comparison runs require a generated project of at most 15 seconds.")
        if project["status"] != "draft" and not comparison:
            raise ValueError("Only a saved draft can be generated.")
        output_directory = self.settings.output_directories.get("videos", "")
        if not output_directory:
            raise ValueError("Choose a writable Videos export location in Tara Settings before generating a video.")
        safe_title = svc.re.sub(r"[^A-Za-z0-9_-]+", "-", project["title"]).strip("-")[:48] or "video"
        output_path = svc.Path(output_directory).expanduser() / f"{safe_title}-{svc.uuid.uuid4().hex[:8]}.mp4"
        render_manifest = svc.resolve_character_references(project["manifest"], getattr(self, "media_library", None))
        render_manifest = svc.resolve_episode_reference(self.settings, render_manifest, getattr(self, "media_library", None))
        render_project = {**project, "status": "draft", "manifest": render_manifest}
        from tara.scene_speech import prepare_scene_speech
        production = getattr(self, "video_production", None)
        scene_approved = bool(production and production.approved(render_project)) and not comparison
        from tara.still_narration import is_still_narration
        from tara.stick_figure import is_stick_figure
        if is_stick_figure(render_manifest):
            # LTX guard, fail direct: stick scenes are drawn
            # deterministically; there is no model fallback route.
            if render_manifest.get("character_video") or comparison or fast:
                raise ValueError(
                    "Stick figure animation is drawn deterministically "
                    "with narration; it never uses LTX, LipDub, Fast or "
                    "comparison model flows. Prepare and approve the "
                    "stick scenes, then export.")
            if not scene_approved:
                raise ValueError(
                    "Stick figure scenes are not approved yet. Prepare "
                    "the stick scenes, approve them, then export the "
                    "video. Tara will not fall back to LTX.")
        if is_still_narration(render_manifest) and not scene_approved:
            raise ValueError(
                "This visual style uses still images with narration and "
                "zoom animation. Prepare the reference sheets and scene "
                "images, approve them, then export the video.")
        from tara.video_segments import needs_scene_render
        needs_assembly = bool(scene_approved or float(render_project["target_duration"]) > MAX_VIDEO_GENERATION_SECONDS
                             or needs_scene_render(render_project))
        if (not scene_approved and not comparison and
                render_manifest.get("input_mode") == "video_prompt" and
                render_manifest.get("voice_style") == "song" and
                render_manifest.get("lip_synced_requested")):
            raise ValueError("Sung video prompts need reviewed scene images and animations so Tara can prepare and verify one continuous lyric performance. Prepare and approve the scenes, then export the video.")
        if scene_approved and execution_mode == "fast":
            raise ValueError("Use the standard generation flow to export approved scenes.")
        if svc.selected_video_model(self.settings.data)["id"] == "ltx25_mlx_q8" and not scene_approved:
            render_project = prepare_scene_speech(render_project)
        if fast:
            manifest = dict(render_project["manifest"])
            plan = dict(manifest.get("story_plan") or {})
            if not manifest.get("lip_synced_requested"):
                plan["dialogues"] = []
            if not manifest.get("narration_requested"):
                plan["narration"] = []
            manifest.update(subtitles_requested=False, story_plan=plan)
            render_project["manifest"] = manifest
        if float(render_project["target_duration"]) > MAX_VIDEO_GENERATION_SECONDS:
            from tara.video_segments import video_segments
            _, _, first_clip = next(video_segments(render_project))
            command = svc.video_generation_command(self.settings.data, first_clip, output_path)
        else:
            command = svc.video_generation_command(self.settings.data, render_project, output_path)
        if fast:
            manifest = render_project["manifest"]
            audio_options = {
                "synchronized character dialogue": bool(manifest.get("lip_synced_requested")),
                "off screen narration": bool(manifest.get("narration_requested")),
                "ambient sound": bool(manifest.get("ambience_requested")),
            }
            enabled = ", ".join(name for name, active in audio_options.items() if active) or "none"
            disabled = ", ".join(name for name, active in audio_options.items() if not active) or "none"
            prompt_index = command.index("--prompt") + 1
            command[prompt_index] = (
                f"Fast mode audio constraints. Enabled: {enabled}. Disabled: {disabled}. "
                "Use only enabled audio types. No subtitles, captions or on screen text.\n\n"
                + command[prompt_index]
            )
            from tara.video_rules import enforce_rule_block, rule_type_for_manifest
            command[prompt_index] = enforce_rule_block(command[prompt_index], rule_type_for_manifest(manifest))
            if not any(audio_options.values()) and "--no-audio" not in command:
                command.append("--no-audio")
        job_id = host_jobs.create("video")
        selected_model = svc.selected_video_model(self.settings.data)
        if fast and selected_model["id"] != "ltx25_mlx_q8" and any(
            render_project["manifest"].get(key) for key in ("narration_requested", "lip_synced_requested")
        ):
            raise ValueError("Select LTX-2.5 to generate the requested audio in Fast mode.")
        if comparison and selected_model["id"] != "ltx25_mlx_q8":
            raise ValueError("Select LTX-2.5 for both comparison flows in Settings.")
        from tara.video_comparison import comparison_fingerprint
        fingerprint = comparison_fingerprint(project, selected_model["id"])
        width, height = svc.video_dimensions(render_project)
        frame_count = svc.video_output_frame_count(float(project["target_duration"]), int(project["frame_rate"]))
        started_clock = svc.time.monotonic()
        started_wall = svc.time.time()
        started_at = svc.datetime.fromtimestamp(started_wall, svc.timezone.utc).isoformat(timespec="milliseconds")
        baseline = svc._video_generation_baseline(width, height, frame_count, int(project["frame_rate"]))
        if not baseline:
            render_estimate = max(60.0, frame_count / 24 * 45 * (width * height / (576 * 320)) ** 0.7)
            baseline = (render_estimate, max(30.0, render_estimate * 0.12))
        if fast and baseline:
            baseline = (baseline[0], min(baseline[1], 5.0))
        # One progress contract: scene-production export reports the
        # unified applicable stages (scene_pipeline), never the legacy
        # prepare/load-model/render/review/export list. Stick export in
        # particular must never show "Load video model".
        unified_steps = None
        preflight_estimate = None
        if scene_approved and production:
            approved_state = production.approved(render_project)
            if approved_state:
                from tara.video_production import scene_pipeline
                pipe = scene_pipeline(approved_state[1], render_project)
                unified_steps = [
                    {"id": step["id"], "label": step["label"],
                     "status": "active" if step["status"] in
                     {"active", "review", "ready"} else step["status"]}
                    for step in pipe["steps"]]
                preflight_estimate = (pipe.get("preflight") or {}).get(
                    "estimated_seconds")
        job = {"job_id": job_id, "project_id": project_id, "kind": "generation", "execution_mode": execution_mode, "character_id": character_id, "character_video": bool(project["manifest"].get("character_video")), "scene_production": bool(scene_approved), "needs_assembly": needs_assembly, "model_name": selected_model["name"], "cancel_requested": False, "status": "queued", "phase": "prepare", "current_operation": "Preparing project", "progress_percent": 2, "pipeline_steps": unified_steps if unified_steps is not None else svc._video_pipeline_state("prepare", 2, fast), "operation_log": [], "progress": "Queued approved-scene assembly and export." if scene_approved else f"Queued local {selected_model['name']} generation.", "output_path": str(output_path), "started_at": started_at, "elapsed_seconds": 0.0, "estimated_remaining_seconds": (preflight_estimate if preflight_estimate else max(30.0, float(project["target_duration"]) * 2)) if scene_approved else (baseline[0] + baseline[1] if baseline else None), "frame_count": frame_count}
        with self.lock:
            if any(item["project_id"] == project_id and item["status"] in {"queued", "running", "cancelling", "finalizing"} for item in self.video_jobs.values()):
                raise ValueError("This project already has a video generation job in progress.")
            if generation_policy == "fresh":
                from tara.video_workspace import discard_prepared_speech, discard_video_workspaces
                from tara.video_text_check import discard_video_text_evidence
                discard_video_workspaces(project_id)
                discard_prepared_speech(project_id)
                discard_video_text_evidence(project_id)
            self.video_projects.mark_video_generating(project_id)
            self.video_jobs[job_id] = job
            self._video_run_metrics[job_id] = {
                "project_id": project_id,
                "item_id": character_id or project_id,
                "item_name": str(project.get("name") or project.get("title") or
                    ((project["manifest"].get("character_profiles") or [{}])[0].get("name") or "Character video")
                     if project["manifest"].get("character_video") else "Video project"),
                "activity": "character_video" if project["manifest"].get("character_video") else "video",
                "execution_mode": execution_mode,
                "story_fingerprint": svc.hashlib.sha256(" ".join(project["prompt"].split()).encode("utf-8")).hexdigest(),
                "approach": "prompt_only" if fast else "post_generation_review",
                "started_at": started_at,
                "started_clock": started_clock,
                "started_wall": started_wall,
                "stage_started": {"prepare": started_clock},
                "stage_seconds": {},
                "width": width,
                "height": height,
                "frame_count": frame_count,
                "model_id": selected_model["id"],
                "comparison_fingerprint": fingerprint,
                "baseline_render_seconds": baseline[0] if baseline else None,
                "baseline_post_render_seconds": baseline[1] if baseline else None,
                "render_progress_fraction": 0.0,
                "project_duration_seconds": float(project["target_duration"]),
                "frame_rate": int(project["frame_rate"]),
                "resource_stop_event": svc.threading.Event(),
                "resource_previous_stats": {},
            }
        self._video_run_event(job_id, "generation_started", width=width, height=height, frame_count=frame_count, model_id=selected_model["id"], current_operation="Preparing project")
        self._video_run_event(job_id, "job_prepared", width=width, height=height, frame_count=frame_count, frame_rate=int(project["frame_rate"]), duration_seconds=float(project["target_duration"]), model_id=selected_model["id"])
        try:
            try:
                self._sample_video_resources(job_id)
                with self.lock:
                    stop_event = self._video_run_metrics[job_id]["resource_stop_event"]
                svc.threading.Thread(target=self._video_resource_sampler, args=(job_id, stop_event), daemon=True, name=f"tara-video-resources-{job_id[:8]}").start()
            except Exception as resource_exc:
                svc.log_exception("service", "start_video_generation:except:1694")
                self._video_run_event(job_id, "resource_sampler_start_error", error_type=type(resource_exc).__name__)
            self._start_queued_video_job(job_id, self._run_video_generation, job_id, command, output_path, render_project)
        except Exception as exc:
            svc.log_exception("service", "start_video_generation:except:1697")
            elapsed_seconds = round(max(0, svc.time.time() - started_wall), 3)
            with self.lock:
                job.update(status="failed", phase="failed", current_operation="Generation failed to start", progress=f"Could not start local generation after {svc._format_elapsed(elapsed_seconds)}: {exc}", elapsed_seconds=elapsed_seconds, generation_duration_seconds=elapsed_seconds, estimated_remaining_seconds=0)
            self.video_projects.mark_video_generation_failed(project_id)
            self._video_run_event(job_id, "generation_failed", error_type=type(exc).__name__, failure_detail=str(exc))
            self._persist_video_pipeline_state(job_id, force=True)
            raise
        return {"job_id": job_id, "status": job["status"], "execution_mode": execution_mode, "started_at": started_at, "elapsed_seconds": 0, "estimated_remaining_seconds": job["estimated_remaining_seconds"], "frame_count": frame_count, "frame_rate": int(project["frame_rate"])}

    def start_video_section_update(self, data: dict) -> dict:
        return self._submit_video_update(data, self._start_video_section_update)

    def _submit_video_update(self, data, operation):
        project_id = str(data.get("project_id") or "") if isinstance(data, dict) else ""
        if not self._video_reset_lock.acquire(blocking=False):
            raise ValueError("A video reset is in progress. Wait for cleanup to finish.")
        try:
            production = getattr(self, "video_production", None)
            with (production.lock if production else nullcontext()):
                if self.video_project_activity(project_id)["active"]:
                    raise ValueError("Wait for the current generation to finish.")
                return operation(data)
        finally:
            self._video_reset_lock.release()

    def _start_video_section_update(self, data: dict) -> dict:
        if not isinstance(data, dict):
            raise ValueError("Provide a generated project and section details.")
        if data.get("review_only") is True:
            return self._start_video_reanalysis(data)
        project_id = str(data.get("project_id", ""))
        project = self.video_projects.get(project_id)
        if project is None or project["status"] != "generated":
            raise ValueError("Only Tara-generated videos in Saved projects can be updated.")
        try:
            export_index = int(data.get("export_index", -1))
            start, end = float(data.get("start", -1)), float(data.get("end", -1))
        except (TypeError, ValueError):
            svc.log_exception("service", "start_video_section_update:except:1719")
            raise ValueError("Enter valid start and end times in seconds.") from None
        prompt = str(data.get("prompt", "")).strip()
        story_plan = data.get("story_plan")
        if not isinstance(story_plan, dict) or not isinstance(story_plan.get("shots"), list) or not story_plan["shots"]:
            raise ValueError("Generate a structured Tara section plan before updating the video.")
        exports = project["manifest"].get("exports", [])
        if export_index < 0 or export_index >= len(exports) or exports[export_index].get("created_by", "tara") != "tara":
            raise ValueError("Choose a video generated and recorded by Tara.")
        project = svc._video_export_context(project, exports[export_index])
        source = svc.Path(exports[export_index].get("path", "")).expanduser().resolve()
        export_root = svc.Path(self.settings.output_directories.get("videos", "")).expanduser().resolve()
        if not svc.math.isfinite(start) or not svc.math.isfinite(end) or start < 0 or end <= start or end - start > 5 or len(prompt) < 3 or len(prompt) > 20_000:
            raise ValueError("Choose a valid section up to 5 seconds and enter a replacement visual description.")
        try:
            plan_duration = float(story_plan.get("duration_seconds"))
        except (TypeError, ValueError):
            svc.log_exception("service", "start_video_section_update:except:1735")
            raise ValueError("The structured section plan is missing its duration.") from None
        if abs(plan_duration - (end - start)) > 0.05:
            raise ValueError("The structured section plan does not match the selected time range. Generate it again.")
        try:
            source.relative_to(export_root)
        except ValueError:
            svc.log_exception("service", "start_video_section_update:except:1741")
            raise ValueError("The selected export is outside Tara's configured Videos library.") from None
        if source.suffix.lower() != ".mp4" or not source.is_file():
            raise ValueError("The selected Tara video export is missing or is not an MP4.")
        selected_model = svc.selected_video_model(self.settings.data)
        if not selected_model["generation_enabled"]:
            raise ValueError(selected_model["message"])
        try:
            probe = svc.subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height,r_frame_rate", "-of", "json", str(source)], capture_output=True, text=True, check=True, timeout=30)
            metadata = svc.json.loads(probe.stdout)
        except (OSError, svc.subprocess.SubprocessError, ValueError) as exc:
            raise ValueError("Could not inspect the selected video. Check that FFprobe is installed and the file is readable.") from exc
        duration = float(metadata.get("format", {}).get("duration", 0))
        if duration <= 0 or end > duration:
            raise ValueError("The selected section must fit within the generated video duration.")
        profile_lines = []
        for profile in project["manifest"].get("character_profiles", []):
            if isinstance(profile, dict) and profile.get("name") and profile.get("description"):
                profile_lines.append(f"- {profile['name']}: {profile['description']}")
                if profile.get("dialogue_style"):
                    profile_lines.append(f"  Dialogue style: {profile['dialogue_style']}")
        character_locks = "\n".join(profile_lines) if profile_lines else "Use the character bible in the original story plan without changing character designs."
        section_generation_prompt = (
            "Render only this generated, time-coded section plan, preserving every shot and dialogue cue. "
            "Structured storyboard data:\n" + svc.json.dumps(story_plan, ensure_ascii=False)[:8000]
            + "\n\nRendered section plan:\n" + prompt[:7000] + "\n\nConfigured character locks:\n" + character_locks[:5000]
            + "\n\nOriginal story and art-direction context:\n" + project["prompt"][:3500]
            + "\nKeep continuity with adjacent shots, established cast, wardrobe, setting, and camera style."
        )
        streams = [s for s in metadata.get("streams", []) if s.get("width") and s.get("height")]
        if not streams:
            raise ValueError("Could not read the video dimensions from this Tara export.")
        project["frame_rate"] = svc._parse_frame_rate(streams[0].get("r_frame_rate"), project["frame_rate"])
        project["aspect_ratio"] = "16:9" if int(streams[0]["width"]) >= int(streams[0]["height"]) else "9:16"
        project["width"], project["height"] = int(streams[0]["width"]), int(streams[0]["height"])
        outdir = source.parent
        output_path = outdir / f"{source.stem}-section-update-{svc.uuid.uuid4().hex[:8]}.mp4"
        job_id = host_jobs.create("video")
        job = {"job_id": job_id, "project_id": project_id, "kind": "section_update", "cancel_requested": False, "status": "queued", "progress": "Queued section update; the original video will be preserved.", "output_path": str(output_path)}
        with self.lock:
            if any(item["project_id"] == project_id and item["status"] in {"queued", "running", "cancelling", "finalizing"} for item in self.video_jobs.values()):
                raise ValueError("This project already has a video job in progress.")
            self.video_jobs[job_id] = job
        args = (job_id, project, export_index, source, start, end, prompt, output_path, duration, int(streams[0]["width"]), int(streams[0]["height"]), section_generation_prompt, story_plan, bool(data.get("story_plan_text_edited", False)))
        try:
            self._start_queued_video_job(job_id, self._run_video_section_update, *args)
        except Exception as exc:
            svc.log_exception("service", "start_video_section_update:except:1784")
            with self.lock: job.update(status="failed", progress=f"Could not start section update: {exc}")
            raise ValueError(f"Could not start the section update: {exc}") from exc
        return {"job_id": job_id, "status": "queued"}

    def start_video_reanalysis(self, data: dict) -> dict:
        return self._submit_video_update(data, self._start_video_reanalysis)

    def _start_video_reanalysis(self, data: dict) -> dict:
        """Review a saved export against its frozen prompt and settings."""
        project = self.video_projects.get(str(data.get("project_id", "")))
        if not project or project["status"] != "generated":
            raise ValueError("Choose a Tara-generated video project.")
        try:
            index = int(data.get("export_index", -1))
        except (TypeError, ValueError):
            svc.log_exception("service", "start_video_reanalysis:except:1796")
            raise ValueError("Choose a generated video version.") from None
        exports = project["manifest"].get("exports", [])
        if index < 0 or index >= len(exports) or exports[index].get("created_by", "tara") != "tara":
            raise ValueError("Choose a generated video version.")
        source = svc.Path(exports[index].get("path", "")).expanduser().resolve()
        root = svc.Path(self.settings.output_directories.get("videos", "")).expanduser().resolve()
        if not source.is_relative_to(root) or source.suffix.lower() != ".mp4" or not source.is_file():
            raise ValueError("The saved video is missing or outside Tara's Videos library.")
        context = svc._video_export_context(project, exports[index])
        policy = (exports[index].get("generation_snapshot") or {}).get("review_policy") or exports[index].get("quality_review") or {}
        output = source.with_name(f"{source.stem}-review-{svc.uuid.uuid4().hex[:8]}.mp4")
        job_id = host_jobs.create("video")
        job = {"job_id": job_id, "project_id": project["id"], "kind": "reanalysis", "cancel_requested": False,
               "status": "queued", "progress": "Queued review of the saved video.", "output_path": str(output)}
        with self.lock:
            if any(item["project_id"] == project["id"] and item["status"] in {"queued", "running", "cancelling", "finalizing"} for item in self.video_jobs.values()):
                raise ValueError("This project already has a video job in progress.")
            self.video_jobs[job_id] = job
        def run():
            try:
                with self.lock:
                    job["status"] = "running" if not job.get("cancel_requested") else "cancelling"
                self._check_video_cancelled(job_id)
                svc.shutil.copyfile(source, output)
                review = self._review_updated_video(job_id, context, output, context["prompt"], policy)
                self._check_video_cancelled(job_id)
                svc._record_video_review(review)
                if not review.get("review_complete") and not review.get("unapproved_timestamps"):
                    review["unapproved_timestamps"] = [{"start_seconds": 0, "end_seconds": context["target_duration"]}]
                svc._record_subtitle_review(review)
                track = (svc.validate_srt(exports[index].get("subtitle_track") or "")
                         if svc._project_subtitles_enabled(context) else "")
                from tara.video_rules import requested_video_audio
                tracks = svc.ensure_selectable_tracks(output, track or None, requested_video_audio(context.get("manifest") or {}))
                from tara.video_tracks import verify_export_streams
                from tara.video_text_check import (requested_apparel_text,
                                                   require_text_free_video,
                                                   text_check_policy)
                verify_export_streams(output, svc._project_subtitles_enabled(context))
                review["pixel_text_check"] = require_text_free_video(
                    output, lambda: self._check_video_cancelled(job_id),
                    requested_apparel_text(context.get("manifest") or {}),
                    policy=text_check_policy(context.get("manifest") or {}))
                review["burned_subtitles_detected"] = False
                bind_review_to_output(review, str(output))
                review["audio_track_source"] = tracks["audio_source"]
                self._begin_video_commit(job_id)
                updated = self.video_projects.record_video_reanalysis(project["id"], index, str(output), review, track)
                with self.lock:
                    job.update(status="complete", progress="Review saved as a new version. Original preserved.", exports=updated["manifest"]["exports"])
            except svc.VideoJobCancelled:
                svc.log_exception("service", "start_video_reanalysis.run:except:1835")
                output.unlink(missing_ok=True)
                self._finish_video_cancel(job_id)
            except Exception as exc:
                svc.log_exception("service", "start_video_reanalysis.run:except:1838")
                output.unlink(missing_ok=True)
                with self.lock:
                    job.update(status="failed", progress=str(exc)[-1500:])
        self._start_queued_video_job(job_id, run)
        return {"job_id": job_id, "status": "queued"}

    def _start_queued_video_job(self, job_id, function, *args):
        """Submit video work to the process-wide generation queue."""
        from tara.pipeline_scheduler import queue_for
        with self.lock:
            self._video_job_finished[job_id] = svc.threading.Event()
            self._video_job_store.save(self.video_jobs[job_id])
            completed = [key for key, job in self.video_jobs.items()
                         if job.get("status") in {"complete", "failed", "cancelled"}]
            for key in completed[:-100]:
                self.video_jobs.pop(key, None)
                self._video_job_finished.pop(key, None)

        def run(_slot):
            try:
                with self.lock:
                    job = self.video_jobs.get(job_id)
                    if not job or job.get("cancel_requested"):
                        self._finish_video_cancel(job_id)
                        return
                    job["status"] = "running"
                    self._video_job_store.save(job)
                host_jobs.transition(job_id, "running")
                function(*args)
            except Exception as exc:
                svc.log_exception("service", "_start_queued_video_job")
                with self.lock:
                    job = self.video_jobs.get(job_id)
                    if job:
                        job.update(status="failed", progress=f"Could not run the video job: {exc}")
                if job and job.get("kind", "generation") == "generation":
                    try:
                        self.video_projects.mark_video_generation_failed(job["project_id"])
                    except Exception:
                        svc.log_exception("service", "_start_queued_video_job:restore")
            finally:
                with self.lock:
                    job = self.video_jobs.get(job_id)
                    if job:
                        status = job.get("status")
                        if status in {"complete", "failed", "cancelled"}:
                            host_jobs.transition(job_id, status)
                        self._video_job_store.save(job)
                    self._video_job_finished[job_id].set()

        job = self.video_jobs[job_id]
        project = self.video_projects.get(job.get("project_id", ""))
        name = (project or {}).get("title") or ("Character video" if job.get("character_video") else "Video project")
        queue_for(self).submit(job_id, "video", name, run)

    def _run_video_section_update(self, job_id, project, export_index, source, start, end, prompt, output_path, duration, width, height, generation_prompt=None, story_plan=None, story_plan_text_edited=False):
        generation_prompt = generation_prompt or prompt
        with self.lock:
            if job_id not in self.video_jobs: return
            self.video_jobs[job_id].update(status="running" if not self.video_jobs[job_id].get("cancel_requested") else "cancelling", progress="Extracting a frame from the selected Tara video…")
        try:
            self._check_video_cancelled(job_id)
            svc.validate_video_rules(self.settings, project, generation_prompt,
                                 cancelled=lambda: bool(self.video_jobs.get(job_id, {}).get("cancel_requested")))
            self._check_video_cancelled(job_id)
            work_root = svc.Path(self.settings.data.get("video_working_directory") or svc.DATA_DIR).expanduser()
            work_root.mkdir(parents=True, exist_ok=True)
            with svc.tempfile.TemporaryDirectory(prefix="tara-video-section-", dir=str(work_root)) as tmp:
                tmp = svc.Path(tmp)
                frame, generated, normalized = tmp / "reference.png", tmp / "section.mp4", tmp / "section-normalized.mp4"
                svc.subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-i", str(source), "-frames:v", "1", "-y", str(frame)], check=True, capture_output=True, timeout=120)
                command = svc.video_section_update_command(self.settings.data, project, source, start, end, generation_prompt, frame, generated)
                process = svc.subprocess.Popen(command, stdout=svc.subprocess.PIPE, stderr=svc.subprocess.STDOUT, text=True, bufsize=1, start_new_session=True)
                self._register_video_process(job_id, process)
                tail = []
                assert process.stdout is not None
                for line in process.stdout:
                    msg = line.strip()
                    if msg:
                        tail = (tail + [msg])[-8:]
                        with self.lock:
                            if job_id in self.video_jobs: self.video_jobs[job_id]["progress"] = msg[:400]
                code = process.wait()
                self._clear_video_process(job_id, process)
                self._check_video_cancelled(job_id)
                if code or not generated.is_file(): raise RuntimeError("\n".join(tail[-4:]) or f"LTX exited with status {code}.")
                fps = project["frame_rate"]
                svc.subprocess.run(["ffmpeg", "-v", "error", "-i", str(generated), "-vf", f"fps={fps},scale={width}:{height},setsar=1", "-t", str(end-start), "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-y", str(normalized)], check=True, capture_output=True, timeout=1800)
                self._check_video_cancelled(job_id)
                pieces = []
                inputs = []
                if start > 0:
                    pieces.append(f"[0:v]trim=duration={start},setpts=PTS-STARTPTS[a];")
                    inputs.append("[a]")
                inputs.append("[1:v]")
                if end < duration:
                    pieces.append(f"[0:v]trim=start={end}:duration={duration-end},setpts=PTS-STARTPTS[c];")
                    inputs.append("[c]")
                filtergraph = "".join(pieces) + "".join(inputs) + f"concat=n={len(inputs)}:v=1:a=0[outv]"
                svc.subprocess.run(["ffmpeg", "-v", "error", "-i", str(source), "-i", str(normalized), "-filter_complex", filtergraph, "-map", "[outv]", "-map", "0:a?", "-c:v", "libx264", "-crf", "18", "-preset", "medium", "-c:a", "aac", "-y", str(output_path)], check=True, capture_output=True, timeout=1800)
            self._check_video_cancelled(job_id)
            quality_review = self._review_updated_video(job_id, project, output_path, generation_prompt)
            svc._record_video_review(quality_review)
            if svc._project_subtitles_enabled(project):
                svc._record_subtitle_review(quality_review)
            saved_track = svc.validate_srt(project.get("manifest", {}).get("exports", [])[export_index].get("subtitle_track", ""))
            from tara.video_rules import requested_video_audio
            track_result = svc.ensure_selectable_tracks(output_path, saved_track if svc._project_subtitles_enabled(project) else None,
                                                    requested_video_audio(project.get("manifest") or {}))
            from tara.video_tracks import verify_export_streams
            from tara.video_text_check import (requested_apparel_text,
                                               require_text_free_video,
                                               text_check_policy)
            verify_export_streams(output_path, svc._project_subtitles_enabled(project))
            quality_review["pixel_text_check"] = require_text_free_video(
                output_path, lambda: self._check_video_cancelled(job_id),
                requested_apparel_text(project.get("manifest") or {}),
                policy=text_check_policy(project.get("manifest") or {}))
            quality_review["embedded_tracks"] = ["video"] + (["audio"] if track_result["audio_source"] in {"rendered", "silent_fallback"} else []) + (["subtitle"] if track_result["subtitle_source"] == "embedded" else [])
            bind_review_to_output(quality_review, str(output_path))
            quality_review["burned_subtitles_detected"] = False
            quality_review["audio_track_source"] = track_result["audio_source"]
            self._begin_video_commit(job_id)
            from tara.generation_record import build_generation_record
            from tara.video import DEFAULT_VIDEO_SEED
            updated = self.video_projects.record_video_segment_update(project["id"], export_index, str(output_path), start, end, prompt, quality_review=quality_review, story_plan=story_plan, story_plan_text_edited=story_plan_text_edited, subtitle_track=saved_track if svc._project_subtitles_enabled(project) else "", generation_record=build_generation_record(model=svc.selected_video_model(self.settings.data), seed=DEFAULT_VIDEO_SEED, prompt=generation_prompt, source="video_segment_update", params={"start": start, "end": end, "width": width, "height": height}))
            state = " Updated video needs attention." if quality_review.get("status") == "attention" else ""
            with self.lock: self.video_jobs[job_id].update(status="complete", progress="Updated video saved as a new Tara version. Original preserved." + state, output_path=str(output_path), exports=updated["manifest"]["exports"], quality_review=quality_review)
        except (svc.VideoJobCancelled, InterruptedError):
            svc.log_exception("service", "_run_video_section_update:except:1902")
            self._finish_video_cancel(job_id)
        except Exception as exc:
            svc.log_exception("service", "_run_video_section_update:except:1904")
            process = self._video_processes.get(job_id)
            if process is not None:
                self._clear_video_process(job_id, process)
            try:
                svc.Path(output_path).unlink(missing_ok=True)
            except OSError:
                svc.log_exception("service", "_run_video_section_update:except:1910")
                pass
            with self.lock:
                if job_id in self.video_jobs: self.video_jobs[job_id].update(status="failed", progress=str(exc)[-1500:])

    def _review_updated_video(self, job_id, project, output_path, prompt, review_policy=None):
        """Apply the configured reviewer/retake policy to a section-updated Tara export."""
        catalog = svc.capability_model_catalog(self.settings, svc.available_ollama_model_info(self.settings))
        capability = next((item for item in catalog["capabilities"] if item["id"] == "video_quality_review"), {})
        selected = str(capability.get("selected") or "")
        threshold, limit = int(catalog.get("review_approval_percent", 95)), int(catalog.get("review_max_iterations", 3))
        if isinstance(review_policy, dict):
            saved_threshold = review_policy.get("approval_percent")
            if isinstance(saved_threshold, int) and not isinstance(saved_threshold, bool) and 0 <= saved_threshold <= 100:
                threshold = saved_threshold
            saved_limit = review_policy.get("max_attempts", review_policy.get("max_iterations"))
            if isinstance(saved_limit, int) and not isinstance(saved_limit, bool) and 1 <= saved_limit <= 10:
                limit = min(3, saved_limit)
            saved_model = review_policy.get("model")
            if isinstance(saved_model, str) and saved_model.startswith(("ollama:", "llama.cpp:")):
                selected = saved_model
        result = {"status": "unavailable", "frames_checked": 0, "transitions_checked": 0, "anomalies": [], "repair_attempts": 0, "approval_percent": threshold, "max_iterations": limit}
        if not selected.startswith(("ollama:", "llama.cpp:")):
            return result
        model = selected.split(":", 1)[1] if selected.startswith("ollama:") else selected
        def progress(message):
            self._check_video_cancelled(job_id)
            with self.lock:
                if job_id in self.video_jobs: self.video_jobs[job_id]["progress"] = message
        try:
            progress("Reviewing the updated video frame by frame…")
            cast_context = svc.video_cast_context(project)
            result = svc.review_video_file(output_path, prompt, model, self._model_provider_host(model), progress, threshold, cast_context,
                                       video_type=svc.rule_type_for_manifest(project.get("manifest") or {}),
                                       visual_style=(project.get("manifest") or {}).get("visual_style"),
                                       story_plan=(project.get("manifest") or {}).get("story_plan"), review_mode="targeted")
            self._check_video_cancelled(job_id)
            result = self._select_video_versions(job_id, output_path, project, prompt, model, threshold,
                                                 limit, cast_context, progress, result)
            if result.get("anomalies"):
                result["status"] = "attention"
            elif result.get("repair_attempts", 0):
                result["status"] = "repaired"
        except (svc.VideoReviewError, OSError, ValueError, svc.subprocess.SubprocessError) as exc:
            svc.log_exception("service", "_review_updated_video:except:2016")
            result.update(status="attention" if isinstance(result.get("score"), int) else "unavailable", approval_percent=threshold, max_iterations=limit, error=str(exc)[:800])
        return result

    def _select_video_versions(self, job_id, output_path, project, prompt, model, threshold,
                               limit, cast_context, progress, initial, track_stages=False):
        """Select each unit from its original and at most two independently scored retakes."""
        from tara.diagnostics import LoggedProcess
        from tara.video_versions import select_scored_versions

        def check_cancel():
            self._check_video_cancelled(job_id)

        def unit_action(action, window, version, detail=None):
            start, end = int(window["start_pixel_frame"]), int(window["end_pixel_frame"])
            detail = detail or {"completed": 0, "total": end - start, "unit": "frames",
                                "start_frame": start, "end_frame": end}
            data = {**detail, "kind": "review" if action == "Reviewing" else "retake",
                    "version": version, "target_start_frame": start, "target_end_frame": end}
            with self.lock:
                job = self.video_jobs.get(job_id)
                if job is not None:
                    job["unit_progress"] = data
                    job["frame_progress"] = data
                    job["current_operation"] = f"{action} version {version} · frames {start + 1}–{end}"
            if track_stages:
                self._video_run_event(job_id, "unit_progress", action=action, **data)

        def generate(base, window, version):
            check_cancel()
            start = int(window["start_pixel_frame"])
            dest = work / f"retake-{start}-{version}.mp4"
            evidence = "; ".join(str(e) for e in window.get("evidence", [])[:8])
            directive = (
                "Never render subtitles, captions, dialogue or narration text into frames. "
                "Preserve the original cast, clothing, setting, props and camera continuity. "
                "Repair only this temporal window. Review evidence: " + evidence[:1800] + "\n\n"
            )
            from tara.video_rules import rule_type_for_manifest
            from tara.video import _ltx_scene_description
            from tara.scene_speech import visual_only_prompt
            scene = _ltx_scene_description(project, project.get("manifest") or {})
            command = svc.video_retake_command(self.settings.data, base, int(window["start_frame"]),
                                           int(window["end_frame"]), directive + visual_only_prompt(
                                               scene or prompt, project.get("manifest") or {})[:20000 - len(directive)], dest,
                                           svc.rule_type_for_manifest(project.get("manifest") or {}))
            command.extend(["--seed", str(4100 + version)])
            progress(f"Generating version {version} of the flagged video section…")
            unit_action("Generating", window, version)
            if track_stages:
                self._video_run_stage(job_id, "retake_render", "start", iteration=version - 1)
            process = LoggedProcess(command, "video_retake")
            self._register_video_process(job_id, process)
            try:
                while process.poll() is None:
                    check_cancel()
                    svc.time.sleep(0.25)
            finally:
                if process.poll() is None:
                    try:
                        svc.os.killpg(process.pid, svc.signal.SIGTERM)
                        process.wait(timeout=3)
                    except (ProcessLookupError, svc.subprocess.TimeoutExpired):
                        if process.poll() is None:
                            svc.os.killpg(process.pid, svc.signal.SIGKILL)
                            process.wait()
                self._clear_video_process(job_id, process)
                if track_stages:
                    self._video_run_stage(job_id, "retake_render", "finish", iteration=version - 1,
                                          exit_code=process.returncode)
            check_cancel()
            return dest if process.returncode == 0 and dest.is_file() and dest.stat().st_size else None

        def score(path, window, baseline, version):
            check_cancel()
            from tara.video_versions import conform_retake
            conform_retake(path, baseline)
            check_cancel()
            progress("Scoring the new version of the flagged section once…")
            unit_action("Reviewing", window, version, {"completed": 0, "total": 0, "unit": "pairs",
                                                       "start_frame": int(window["start_pixel_frame"]),
                                                       "end_frame": int(window["end_pixel_frame"])})
            if track_stages:
                self._video_run_stage(job_id, "retake_review", "start")
            try:
                return svc.review_video_file(path, prompt, model, self._model_provider_host(model), progress,
                                         threshold, cast_context,
                                         [(int(window["start_pixel_frame"]), int(window["end_pixel_frame"]))], baseline,
                                         original_video=output_path,
                                         visual_style=(project.get("manifest") or {}).get("visual_style"),
                                         video_type=svc.rule_type_for_manifest(project.get("manifest") or {}),
                                         story_plan=(project.get("manifest") or {}).get("story_plan"),
                                         on_detail=lambda detail: unit_action("Reviewing", window, version, detail))
            finally:
                if track_stages:
                    self._video_run_stage(job_id, "retake_review", "finish")

        root = svc.Path(self.settings.data.get("video_working_directory") or svc.DATA_DIR / "video-work").expanduser()
        root.mkdir(parents=True, exist_ok=True)
        with svc.tempfile.TemporaryDirectory(prefix="tara-video-versions-", dir=str(root)) as temp:
            work = svc.Path(temp)
            try:
                result, regions, history, attempts = select_scored_versions(
                    output_path, initial, threshold, limit, generate, score, check_cancel)
            finally:
                with self.lock:
                    if job_id in self.video_jobs:
                        self.video_jobs[job_id].pop("unit_progress", None)
                        self.video_jobs[job_id]["frame_progress"] = None
                    if job_id in self._video_run_metrics:
                        self._video_run_metrics[job_id]["review_frames_total"] = 0
            result.update(repair_attempts=attempts, max_iterations=limit, version_selection=history,
                          best_regions=[{k: v for k, v in region.items() if k != "source_path"} for region in regions])
            result["final_review"] = {key: result[key] for key in (
                "status", "score", "prompt_match_score", "prompt_match_threshold", "approval_percent",
                "frames_checked", "transitions_checked", "anomalies")}
            if regions:
                check_cancel()
                progress("Assembling selected video sections…")
                assembled = work / "selected.mp4"
                resolution = initial["resolution"]
                svc.stitch_best_regions(output_path, regions, assembled, initial.get("frame_count", initial["frames_checked"]),
                                    initial["frame_rate"], resolution["width"], resolution["height"])
                check_cancel()
                staged = output_path.with_name(f".{output_path.stem}.reviewed-{job_id}.mp4")
                try:
                    svc.shutil.copy2(assembled, staged)
                    svc.os.replace(staged, output_path)
                finally:
                    staged.unlink(missing_ok=True)
            return result

    def _score_video_audio(self, path: svc.Path, requested: bool) -> tuple[int | None, dict]:
        from tara.video_tracks import score_video_audio
        return score_video_audio(path, requested)

    def _render_long_video(self, job_id, project, output_path):
        production = getattr(self, "video_production", None)
        if production and production.approved(project):
            self._set_video_progress(job_id, "render", 20, "Assembling approved scene animations…")
            production.assemble(project, output_path, lambda: self._check_video_cancelled(job_id), self.settings)
            return None
        from tara.production_contract import guard_model_route
        guard_model_route(project.get("manifest") or {}, "ltx")
        from tara.video_tracks import conform_video_length

        fps = int(project["frame_rate"])
        width, height = svc.video_dimensions(project)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        from tara.video_workspace import video_render_workspace
        from tara.ltx_session import LTXSession
        model = svc.selected_video_model(self.settings.data)
        with video_render_workspace(output_path, project, model) as root, LTXSession(svc.DATA_DIR) as session:
            paths = []
            def run(command):
                self._check_video_cancelled(job_id)
                if "--model" in command and command[1] != "-c" and session.try_render(command, lambda: self._check_video_cancelled(job_id)):
                    return
                code, tail = self._run_video_process_with_progress(job_id, command)
                self._check_video_cancelled(job_id)
                if code:
                    raise RuntimeError("\n".join(tail[-4:]) or "Video section processing failed.")
            from tara.video_segments import (culinary_dialogue_text, scene_at_frame, location_at_frame,
                                             is_culinary_direct, relay_video_segments)
            culinary = is_culinary_direct(project["manifest"])
            previous_frame = None
            identity_frame = None
            location_frames = {}
            anchors = project["manifest"].get("character_reference_ids") or {}
            refs = {svc.Path(str(p)).stem: svc.Path(str(p)) for p in
                    project["manifest"].get("reference_image_paths") or []}
            cast = (project["manifest"].get("story_plan") or {}).get("characters") or []
            has_cast = bool(cast or project["manifest"].get("character_profiles"))
            cast_names = {str(c.get("name")) for c in
                          [*cast, *(project["manifest"].get("character_profiles") or [])]
                          if isinstance(c, dict) and c.get("name")}
            anchored_cast = bool(cast_names) and all(anchors.get(name) for name in cast_names)
            relay_enabled = svc.selected_video_model(self.settings.data)["id"] == "ltx25_mlx_q8"
            scene_ids = project["manifest"].get("brief_reference_image_ids") or []
            from tara.ltx_speed import culinary_scene_seconds
            scene_limit = (culinary_scene_seconds(project["manifest"].get("resolution"))
                           if culinary and relay_enabled else 20)
            segments = list(relay_video_segments(project, relay_enabled and len(scene_ids) <= 1,
                                                 max_culinary_seconds=scene_limit))
            early_reviewer = ""
            early_review_threshold = 95
            try:
                catalog = svc.capability_model_catalog(self.settings, svc.available_ollama_model_info(self.settings))
                capability = next((item for item in catalog["capabilities"] if item["id"] == "video_quality_review"), {})
                early_reviewer = str(capability.get("selected") or "")
                early_review_threshold = int(catalog.get("review_approval_percent", 95))
            except (KeyError, TypeError, ValueError, RuntimeError, OSError):
                early_reviewer = ""
            prefetched = set()
            # Independent locations can overlap only after a serial measurement.
            # Never overlap clips that need the previous frame, speech, or a
            # generated identity anchor. The normal loop handles all other cases.
            if (relay_enabled and not culinary and len(segments) >= 3
                    and not any(project["manifest"].get(k) for k in
                                ("lip_synced_requested", "narration_requested", "ambience_requested"))
                    and (not has_cast or anchored_cast)
                    and not any(clip.get("relay_segments") for _, _, clip in segments)
                    and not any((root / f"section-{i:03d}.ready").exists() for i in range(len(segments)))):
                locations = [location_at_frame(project, start) for start, _, _ in segments]
                independent = (all(locations) and len(set(locations)) == len(locations) and
                    all(scene_at_frame(project, start) == scene_at_frame(project, end - 1)
                        for start, end, _ in segments))
                if independent:
                    from tara.ltx_parallel import render_independent
                    commands = [svc.video_generation_command(self.settings.data, clip, root / f"section-{i:03d}.mp4")
                                for i, (_, _, clip) in enumerate(segments)]
                    prefetched = render_independent(commands, svc.DATA_DIR,
                        lambda: self._check_video_cancelled(job_id),
                        lambda done, total, active: self._set_video_progress(job_id, "render",
                            5 + 70 * done / total, f"Rendering independent scenes · {done}/{total} complete · {active} active…"))
            audio_driven = culinary and relay_enabled and bool(project["manifest"].get("lip_synced_requested"))
            voices = {}
            from tara.scene_speech import uses_scene_speech, scene_speech
            separate_speech = relay_enabled and not culinary and uses_scene_speech(project["manifest"])
            speech_guides = {}
            if separate_speech:
                for index, (start, end, clip) in enumerate(segments):
                    guide, mixed = scene_speech(clip["manifest"], (end - start) / fps,
                                                root / f"speech-{index:03d}", run, self.settings)
                    speech_guides[index] = guide
                    if mixed is None:
                        mixed = root / f"speech-{index:03d}" / "mix.wav"
                        run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
                             "anullsrc=r=48000:cl=mono", "-t", str((end - start) / fps), str(mixed)])
                    voices[index] = mixed
            if audio_driven:
                from tara.culinary_narration import make_scene_voice
                if not any(culinary_dialogue_text(clip["prompt"]) for _, _, clip in segments):
                    raise ValueError("Add a DIALOGUE section to each speaking culinary scene.")
                spoken = []
                for index, (start, end, clip) in enumerate(segments):
                    voice = root / f"voice-{index:03d}.wav"
                    line = make_scene_voice(culinary_dialogue_text(clip["prompt"]), project["manifest"],
                                            (end - start) / fps, voice, run, self.settings)
                    voices[index] = voice
                    if line:
                        spoken.append({"time_seconds": start / fps, "text": line, "speaker": "Chef"})
                with self.lock:
                    self.video_jobs[job_id]["culinary_spoken_cues"] = spoken
            for index, (start, end, clip) in enumerate(segments):
                path = root / f"section-{index:03d}.mp4"
                if separate_speech:
                    clip = {**clip, "manifest": {**clip["manifest"], "separate_scene_speech": True}}
                self._set_video_progress(job_id, "render", 5 + 70 * start / (float(project["target_duration"]) * fps),
                                         f"Rendering section {index + 1}…")
                if culinary:
                    scene_index = clip["manifest"].get("culinary_scene_index", index)
                    scene_part = clip["manifest"].get("culinary_scene_part", 0)
                    scene_id = scene_ids[scene_index] if scene_index < len(scene_ids) and not scene_part else None
                    clip = {**clip, "manifest": {**clip["manifest"],
                            "culinary_scene_frame_id": scene_id,
                            "culinary_continuation": previous_frame is not None and not scene_id,
                            "culinary_audio_driven": audio_driven}}
                # Keep an identity guide independent of the changing location or
                # preceding frame. Culinary scene frames also need a stable face.
                identity_path = None
                generated_identity = False
                if culinary:
                    anchor_id = next((ids[0] for ids in anchors.values() if ids and ids[0] in refs), None)
                    anchor_id = anchor_id or (scene_ids[0] if scene_ids else None)
                    identity_path = refs.get(anchor_id)
                    if identity_path and identity_path.stem == scene_id:
                        identity_path = None
                elif index and has_cast and not anchors and identity_frame:
                    identity_path, generated_identity = identity_frame, True
                if identity_path:
                    clip = {**clip, "manifest": {**clip["manifest"],
                            "continuity_identity_path": str(identity_path),
                            "continuity_generated_identity": generated_identity}}
                location = None if culinary else location_at_frame(project, start)
                if location and location in location_frames and previous_frame is None:
                    clip = {**clip, "manifest": {**clip["manifest"],
                            "continuity_location_path": str(location_frames[location])}}
                def scene_command(render_clip, seed):
                    command = svc.video_generation_command(self.settings.data, render_clip, path)
                    if separate_speech:
                        command = [arg for arg in command if arg != "--no-audio"]
                        if speech_guides[index]:
                            from tara.character_video import _A2V_WITH_AUDIO_CONTEXT
                            from pathlib import Path
                            command[1] = "a2v"
                            command = [str(Path(command[0]).with_name("python")), "-c",
                                       _A2V_WITH_AUDIO_CONTEXT, *command[1:], "--audio", str(speech_guides[index])]
                        else:
                            command.append("--no-audio")
                    elif audio_driven:
                        command[1] = "a2v"
                        command = [arg for arg in command if arg != "--no-audio"]
                        command.extend(["--audio", str(voices[index])])
                    for prompt, latent_frames in render_clip.get("relay_segments", []):
                        command.extend(["--segment", prompt, str(latent_frames)])
                    # video_generation_command already carries the base
                    # seed; replace it with this scene's seed, never
                    # duplicate the flag.
                    if "--seed" in command:
                        command[command.index("--seed") + 1] = str(seed)
                    else:
                        command.extend(["--seed", str(seed)])
                    if culinary:
                        if previous_frame is not None and not scene_id:
                            command.extend(["--image", str(previous_frame), "0", "1.0", "replace"])
                    else:
                        if previous_frame is not None:
                            command.extend(["--image", str(previous_frame), "0", "1.0", "replace"])
                    return command
                ready = path.with_suffix(".ready")
                if not (ready.is_file() and path.is_file() and path.stat().st_size):
                    ready.unlink(missing_ok=True)
                    requested = str(clip["manifest"].get("resolution") or "320p")
                    levels = {"576p": ["576p", "448p", "320p"], "448p": ["448p", "320p", "320p"]}.get(
                        requested, [requested] * 3)
                    level_index = 0
                    for attempt in range(3):
                        level = levels[level_index]
                        render_clip = {**clip, "manifest": {**clip["manifest"], "resolution": level}}
                        command = scene_command(render_clip, 4100 + index * 137 + attempt * 7919)
                        if attempt or index not in prefetched:
                            path.unlink(missing_ok=True)
                        try:
                            if attempt or index not in prefetched:
                                run(command)
                        except RuntimeError as exc:
                            if (attempt == 2 or "--model" not in command or
                                    not svc.re.search(r"GPU Timeout|Command buffer execution failed|kIOGPUCommandBufferCallbackErrorTimeout|out of memory|insufficient memory", str(exc), svc.re.I)):
                                raise
                            level_index = min(2, level_index + 1)
                            self._set_video_progress(job_id, "render", None,
                                f"Metal could not render section {index + 1}; retrying at {levels[level_index]}…")
                            for _ in range(20 * (attempt + 1)):
                                self._check_video_cancelled(job_id)
                                svc.time.sleep(0.25)
                            continue
                        if not path.is_file() or not path.stat().st_size:
                            raise RuntimeError(f"Video section {index + 1} was not created.")
                        conform_video_length(path, end - start, fps, run_command=run, width=width, height=height)
                        from tara.video_text_check import inspect_video_text, requested_apparel_text
                        text_check = inspect_video_text(
                            path, lambda: self._check_video_cancelled(job_id),
                            requested_apparel_text(project.get("manifest") or project))
                        if text_check["status"] == "unavailable":
                            raise RuntimeError("Scene text inspection is unavailable. Restore Tara's text checker before exporting.")
                        if text_check["status"] == "text_detected":
                            if attempt == 2:
                                from tara.video_text_check import save_video_text_evidence
                                evidence = save_video_text_evidence(path, text_check, project["id"], job_id)
                                detail = f" Detector: {text_check.get('reason', 'unknown')}"
                                if text_check.get("text"):
                                    detail += f"; recognized {text_check['text']!r} at confidence {text_check.get('confidence', 'unknown')}."
                                raise RuntimeError(
                                    f"Visible text remains in section {index + 1} after three attempts.{detail} "
                                    + (f"Frame and detector evidence: {evidence}." if evidence else ""))
                            self._set_video_progress(job_id, "render", None,
                                f"Visible text detected in section {index + 1}; rendering a clean version…")
                            continue
                        ready.touch()
                        break
                if (index == 0 and self.video_jobs.get(job_id, {}).get("execution_mode") != "fast"
                        and early_reviewer.startswith(("ollama:", "llama.cpp:"))):
                    review_path = root / "section-000.review.json"
                    try:
                        cached_review = (svc.json.loads(review_path.read_text(encoding="utf-8"))
                                         if review_path.is_file() else None)
                        early_review = (cached_review.get("result") if isinstance(cached_review, dict)
                                        and cached_review.get("reviewer") == early_reviewer
                                        and cached_review.get("threshold") == early_review_threshold else None)
                    except (OSError, ValueError):
                        early_review = None
                    if not isinstance(early_review, dict):
                        review_model = (early_reviewer.split(":", 1)[1]
                                        if early_reviewer.startswith("ollama:") else early_reviewer)
                        with self.lock:
                            if job_id in self.video_jobs:
                                self.video_jobs[job_id]["current_operation"] = "Reviewing the first generated scene"
                        self._video_run_event(job_id, "first_scene_review_started", operation="Reviewing the first generated scene")
                        try:
                            early_review = svc.review_video_file(
                                path, clip["prompt"], review_model, self._model_provider_host(review_model),
                                lambda message: self._set_video_operation(job_id, "Reviewing first scene · " + message),
                                early_review_threshold, svc.video_cast_context(clip),
                                check_cancel=lambda: self._check_video_cancelled(job_id),
                                video_type=svc.rule_type_for_manifest(clip.get("manifest") or {}),
                                visual_style=(clip.get("manifest") or {}).get("visual_style"),
                                story_plan=(clip.get("manifest") or {}).get("story_plan"),
                                review_mode="targeted")
                            atomic_write_json(review_path, {"reviewer": early_reviewer,
                                "threshold": early_review_threshold, "result": early_review},
                                ensure_ascii=False, indent=2)
                        except (svc.VideoReviewError, OSError, ValueError, svc.subprocess.SubprocessError) as exc:
                            self._video_run_event(job_id, "first_scene_review_unavailable", error_type=type(exc).__name__)
                            early_review = None
                        if early_review is not None:
                            flagged = bool(early_review.get("anomalies")) or (
                                isinstance(early_review.get("score"), int)
                                and early_review["score"] < early_review_threshold)
                            if flagged:
                                details = "; ".join(str(item.get("reason") or item.get("description") or item)
                                                     for item in early_review.get("anomalies", [])[:3]
                                                     if isinstance(item, dict)) or "visual quality fell below the review threshold"
                                self._video_run_event(job_id, "first_scene_review_failed", score=early_review.get("score"),
                                                      prompt_match_score=early_review.get("prompt_match_score"),
                                                      anomalies=len(early_review.get("anomalies", [])))
                                raise RuntimeError(
                                    f"Tara stopped after reviewing the first scene, before rendering later scenes. "
                                    f"Review score {early_review.get('score', 'unavailable')}% "
                                    f"(required {early_review_threshold}%). {details[:500]} "
                                    f"The first scene and review details are available in {root}.")
                            self._video_run_event(job_id, "first_scene_review_passed", score=early_review.get("score"),
                                                  prompt_match_score=early_review.get("prompt_match_score"))
                paths.append(path)
                if not culinary and identity_frame is None and has_cast and not anchors:
                    shots = (project["manifest"].get("story_plan") or {}).get("shots") or []
                    visible_starts = [max(start, round(float(s["start_seconds"]) * fps)) for s in shots
                                      if isinstance(s, dict) and s.get("characters") and
                                      round(float(s["start_seconds"]) * fps) < end and
                                      round(float(s["end_seconds"]) * fps) > start]
                    if visible_starts:
                        identity_frame = root / "identity-anchor.png"
                        offset = (min(visible_starts) - start) / fps
                        run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(offset),
                             "-i", str(path), "-frames:v", "1", str(identity_frame)])
                if location and location not in location_frames:
                    location_frame = root / f"location-{index:03d}.png"
                    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(path),
                         "-frames:v", "1", str(location_frame)])
                    location_frames[location] = location_frame
                same_location = (not culinary and scene_at_frame(project, end - 1) is not None
                                 and scene_at_frame(project, end - 1) == scene_at_frame(project, end))
                previous_frame = None
                if (culinary or same_location) and end < round(float(project["target_duration"]) * fps):
                    previous_frame = root / f"continuity-{index:03d}.png"
                    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-sseof", "-0.12",
                         "-i", str(path), "-an", "-update", "1", str(previous_frame)])
                    if not previous_frame.is_file():
                        raise RuntimeError("Could not preserve the previous culinary scene frame.")
            listing = root / "sections.txt"
            listing.write_text("".join(
                f"file '{path.name}'\nduration {(end - start) / fps:.9f}\n"
                for path, (start, end, _) in zip(paths, segments)), encoding="utf-8")

            def attach_scene_voices(video):
                if not (audio_driven or separate_speech):
                    return
                # AAC scene files can contain encoder padding. Concatenate the
                # exact length PCM inputs to prevent speech drifting at cuts.
                voice_list = root / "voices.txt"
                entries = []
                for i in range(len(segments)):
                    voice = voices[i]
                    if not voice.is_file():
                        raise RuntimeError(f"Speech audio for section {i + 1} is missing.")
                    # FFmpeg resolves concat paths relative to the list file.
                    entries.append(f"file '{voice.relative_to(root).as_posix()}'\n")
                voice_list.write_text("".join(entries), encoding="utf-8")
                staged = root / "voice-aligned.mp4"
                run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(video),
                     "-f", "concat", "-safe", "1", "-i", str(voice_list),
                     "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
                     "-c:a", "aac", "-b:a", "192k", "-t",
                     str(float(project["target_duration"])), "-movflags", "+faststart", str(staged)])
                svc.os.replace(staged, video)
            # Preserve the renderer's frames when the sections have compatible streams.
            # Verify the assembled timeline before accepting a stream copy.
            from fractions import Fraction
            import json
            copied = root / "assembled-copy.mp4"
            copy_valid = False
            try:
                def streams(path):
                    result = svc.subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)],
                                                capture_output=True, text=True, check=True, timeout=30)
                    return json.loads(result.stdout)["streams"]
                def signature(rows):
                    keys = ("codec_type", "codec_name", "profile", "width", "height", "pix_fmt",
                            "sample_rate", "channels", "time_base", "extradata_size")
                    return [tuple(row.get(key) for key in keys) for row in rows
                            if row.get("codec_type") in ("video", "audio")]
                signatures = [signature(streams(path)) for path in paths]
                if all(value == signatures[0] for value in signatures):
                    run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "1",
                         "-i", str(listing), "-map", "0:v:0", "-map", "0:a?", "-c", "copy",
                         "-movflags", "+faststart", str(copied)])
                    video = next(row for row in streams(copied) if row.get("codec_type") == "video")
                    if (int(video.get("nb_frames", 0)) == round(float(project["target_duration"]) * fps)
                            and Fraction(video["avg_frame_rate"]) == fps
                            and video.get("width") == width and video.get("height") == height):
                        copy_valid = True
            except (OSError, ValueError, KeyError, StopIteration, svc.subprocess.SubprocessError, RuntimeError):
                self._check_video_cancelled(job_id)
            if copy_valid:
                svc.os.replace(copied, output_path)
                attach_scene_voices(output_path)
                return root
            run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "1",
                 "-i", str(listing), "-map", "0:v:0", "-map", "0:a?", "-vf", f"fps={fps}",
                 "-frames:v", str(round(float(project["target_duration"]) * fps)), "-c:v", "libx264",
                 "-preset", "veryfast", "-crf", "18", "-c:a", "aac", "-b:a", "192k",
                 "-movflags", "+faststart", str(output_path)])
            attach_scene_voices(output_path)
            return root

    def _run_video_generation(self, job_id: str, command: list[str], output_path: svc.Path, project: dict) -> None:
        with self.lock:
            job = self.video_jobs.get(job_id)
            if not job:
                return
        render_succeeded = False
        export_verified = False
        direct_single_clip = False
        early_text_check = None
        # Measured character-speech duration. Authoritative for every
        # downstream step; the planned target_duration is only an estimate
        # and re-fetching the stored project must never resurrect it.
        measured_character_duration: float | None = None
        speech_workspace = None
        render_root = None
        try:
            self._check_video_cancelled(job_id)
            from tara.scene_speech import prepare_speech_timeline, uses_scene_speech
            production = getattr(self, "video_production", None)
            scene_approved = bool(production and production.approved(project))
            if (not scene_approved and svc.selected_video_model(self.settings.data)["id"] == "ltx25_mlx_q8"
                    and uses_scene_speech(project["manifest"])):
                from tara.video_workspace import prepared_speech_workspace
                speech_workspace = prepared_speech_workspace(project, svc.selected_video_model(self.settings.data))
                self._set_video_progress(job_id, "prepare", 3, "Preparing and timing character speech…")
                def run_speech(args):
                    self._check_video_cancelled(job_id)
                    with svc.tempfile.TemporaryFile() as errors:
                        process = svc.subprocess.Popen(args, stdin=svc.subprocess.DEVNULL,
                            stdout=svc.subprocess.DEVNULL, stderr=errors, start_new_session=True)
                        self._register_video_process(job_id, process)
                        try:
                            while process.poll() is None:
                                self._check_video_cancelled(job_id)
                                svc.time.sleep(0.2)
                            self._check_video_cancelled(job_id)
                            if process.returncode:
                                errors.seek(0)
                                raise RuntimeError(errors.read()[-600:].decode(errors="replace") or "Speech preparation failed.")
                        finally:
                            if process.poll() is None:
                                self._terminate_video_process(job_id, process)
                            self._clear_video_process(job_id, process)
                project = prepare_speech_timeline(project, speech_workspace, run_speech, self.settings)
            before_props = project
            if not scene_approved:
                project = svc.prepare_prop_continuity(project)
            if (speech_workspace or project is not before_props) and float(project["target_duration"]) <= MAX_VIDEO_GENERATION_SECONDS and "--prompt" in command:
                updated = svc.video_generation_command(self.settings.data, project, output_path)
                if "--prompt" in updated:
                    prefix = ""
                    if job.get("execution_mode") == "fast":
                        m = project["manifest"]
                        options = (("synchronized character dialogue", m.get("lip_synced_requested")),
                                   ("off screen narration", m.get("narration_requested")),
                                   ("ambient sound", m.get("ambience_requested")))
                        enabled = ", ".join(k for k, v in options if v) or "none"
                        disabled = ", ".join(k for k, v in options if not v) or "none"
                        prefix = (f"Fast mode audio constraints. Enabled: {enabled}. Disabled: {disabled}. "
                                  "Use only enabled audio types. No subtitles, captions or on screen text.\n\n")
                    command[command.index("--prompt") + 1] = prefix + updated[updated.index("--prompt") + 1]
            self._set_video_progress(job_id, "prepare", 3, "Checking video preparation…")
            if not scene_approved:
                svc.validate_video_rules(self.settings, project,
                                     cancelled=lambda: bool(self.video_jobs.get(job_id, {}).get("cancel_requested")))
            self._check_video_cancelled(job_id)
            self._video_run_stage(job_id, "prepare", "finish")
            character_video = bool(project["manifest"].get("character_video"))
            if character_video:
                self._set_video_progress(job_id, "prepare", 5, "Prepare character image for animation…")
            elif scene_approved:
                # Approved scenes only need assembly/export; no video
                # model is loaded on this route (stick or otherwise).
                self._set_video_progress(job_id, "render", 5, "Assembling approved scenes…")
            else:
                from tara.production_contract import guard_model_route
                guard_model_route(project["manifest"], "load_model")
                self._video_run_stage(job_id, "load_model", "start")
                self._set_video_progress(job_id, "load_model", 5, f"Loading local {job.get('model_name', 'LTX')} model weights…")
            output_path.parent.mkdir(parents=True, exist_ok=True)
            render_stage_started = not character_video and not scene_approved
            if render_stage_started:
                self._video_run_stage(job_id, "ltx_render", "start")
            from tara.video_segments import needs_scene_render
            from tara.scene_speech import uses_scene_speech
            if project["manifest"].get("character_video"):
                import subprocess
                import tempfile
                from tara.character_video import render_character_video
                def run_character_command(args):
                    env = None
                    if "--model" in args:
                        from tara.ltx_speed import render_environment
                        env = render_environment(args, svc.DATA_DIR)
                        env["LTX2_VAE_DECODE_BUDGET_GB"] = "2"
                    with tempfile.TemporaryFile() as errors:
                        process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                                   stderr=errors, start_new_session=True, env=env)
                        self._register_video_process(job_id, process)
                        try:
                            while process.poll() is None:
                                self._check_video_cancelled(job_id)
                                svc.time.sleep(0.2)
                            self._check_video_cancelled(job_id)
                            if process.returncode:
                                errors.seek(0)
                                # Keep enough stderr for the whole
                                # traceback: 600 bytes cut the LipDub
                                # failure mid-frame and the actual
                                # exception line was never recorded.
                                raise RuntimeError(errors.read()[-8000:].decode(errors="replace") or "Character video command failed.")
                        finally:
                            if process.poll() is None:
                                self._terminate_video_process(job_id, process)
                            self._clear_video_process(job_id, process)
                def character_duration_ready(seconds: float) -> None:
                    nonlocal measured_character_duration
                    from tara.lip_sync_timing import apply_measured_duration
                    # Persist durably and keep the local copy authoritative.
                    # The old code mutated a fresh get() dict and discarded
                    # it, so export re-fetched the planned duration and
                    # conform padded the trimmed clip back to the plan
                    # (6.000s out for speech ending at 3.48s). A failed
                    # persist must abort before the expensive render, not
                    # silently produce a padded export.
                    self.video_projects.set_target_duration(job["project_id"], float(seconds))
                    measured_character_duration = apply_measured_duration(project, float(seconds))
                    with self.lock:
                        current = self.video_jobs.get(job_id)
                        metrics = self._video_run_metrics.get(job_id)
                        if current:
                            current["frame_count"] = svc.video_output_frame_count(seconds, int(project["frame_rate"]))
                        if metrics:
                            metrics["frame_count"] = svc.video_output_frame_count(seconds, int(project["frame_rate"]))
                            metrics["project_duration_seconds"] = float(seconds)
                def character_progress(message, fraction):
                    nonlocal render_stage_started
                    lowered = message.casefold()
                    if "load video model" in lowered:
                        self._video_run_stage(job_id, "load_model", "start")
                        self._set_video_progress(job_id, "load_model", 18, message)
                    elif "animation stage" in lowered:
                        metrics = self._video_run_metrics.get(job_id, {})
                        if metrics.get("stage_started", {}).get("load_model") is not None:
                            self._video_run_stage(job_id, "load_model", "finish")
                        if not render_stage_started:
                            self._video_run_stage(job_id, "ltx_render", "start")
                            render_stage_started = True
                        self._set_video_progress(job_id, "render", 10 + 65 * fraction, message)
                    else:
                        self._set_video_progress(job_id, "prepare" if not ("assemble video" in lowered or "synchronize voice" in lowered or "ready for review" in lowered) else "render",
                                                 5 + 65 * fraction, message)
                character_records = render_character_video(project, svc.selected_video_model(self.settings.data), output_path,
                    run_character_command, character_progress, duration_ready=character_duration_ready,
                    cancel_check=lambda: self._check_video_cancelled(job_id), job_id=job_id)
                self._video_run_metrics.setdefault(job_id, {})[
                    "character_generation_records"] = character_records or []
                return_code, tail = 0, []
            elif (scene_approved or float(project["target_duration"]) > MAX_VIDEO_GENERATION_SECONDS or needs_scene_render(project)
                  or (svc.selected_video_model(self.settings.data)["id"] == "ltx25_mlx_q8"
                      and uses_scene_speech(project["manifest"]))):
                render_root = self._render_long_video(job_id, project, output_path)
                return_code, tail = 0, []
            else:
                direct_single_clip = True
                return_code, tail = self._run_video_process_with_progress(job_id, command)
            if render_stage_started:
                self._video_run_stage(job_id, "ltx_render", "finish", exit_code=return_code)
            if character_video and self._video_run_metrics.get(job_id, {}).get("stage_started", {}).get("load_model") is not None:
                self._video_run_stage(job_id, "load_model", "finish")
            self._check_video_cancelled(job_id)
            if return_code != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
                raise RuntimeError("\n".join(tail[-4:]) or f"LTX-2.3 exited with status {return_code}.")
            render_succeeded = True
            if direct_single_clip:
                # Early pixel-text check on the single-clip path,
                # immediately after render and before conform, visual
                # review/retakes, speech, soundscape and mux. Text in
                # the first seconds costs one re-render with a fresh
                # seed + clean-frame correction, not a whole
                # generation discovered at export. Conform/scale cannot
                # introduce text, so checking the raw clip is sound;
                # the final whole-file check remains as backstop.
                from tara.video_text_check import (VideoTextCheckError,
                                                   early_text_action,
                                                   inspect_video_text,
                                                   requested_apparel_text)
                apparel = requested_apparel_text(project.get("manifest") or {})
                self._set_video_progress(
                    job_id, "render", 76,
                    "Checking rendered frames for visible text…")
                early_text_check = inspect_video_text(
                    output_path,
                    lambda: self._check_video_cancelled(job_id), apparel)
                if early_text_action(early_text_check, 1) == "retry":
                    retry_command = clean_frame_retry_command(command)
                    seconds = float(early_text_check.get("seconds") or 0)
                    if retry_command is None:
                        raise VideoTextCheckError(
                            f"Visible text detected near {seconds:.1f}s in "
                            "the rendered clip and this render command "
                            "cannot be retried with a fresh seed. The "
                            "video was not saved.")
                    self._set_video_progress(
                        job_id, "render", 76,
                        f"Visible text near {seconds:.1f}s; re-rendering "
                        "the clip with a clean frame…")
                    command = retry_command
                    return_code, tail = self._run_video_process_with_progress(
                        job_id, command)
                    self._check_video_cancelled(job_id)
                    if return_code != 0 or not output_path.is_file() \
                            or output_path.stat().st_size == 0:
                        raise RuntimeError(
                            "\n".join(tail[-4:])
                            or f"LTX exited with status {return_code} on "
                               "the clean-frame re-render.")
                    early_text_check = inspect_video_text(
                        output_path,
                        lambda: self._check_video_cancelled(job_id), apparel)
                if early_text_action(early_text_check, 0) != "proceed":
                    if early_text_check.get("status") == "text_detected":
                        raise VideoTextCheckError(
                            "Visible text detected near "
                            f"{float(early_text_check.get('seconds') or 0):.1f}s "
                            "in the rendered clip after a clean-frame "
                            "re-render. The video was not saved; generate "
                            "again to obtain a clean frame.")
                    raise VideoTextCheckError(
                        "Tara could not verify that the rendered clip is "
                        "free of visible text "
                        f"({early_text_check.get('reason') or 'checker unavailable'}). "
                        "The video was not saved. Restore the local text "
                        "checker and try again.")
            def apply_measured_scene_duration(proj):
                """Narration-measured scene timeline wins over planned target.

                Stick/comic timelines are measured from TTS (e.g. 31.13s
                for a 10s plan). Conforming/speech-reviewing against the
                plan truncated narration and blocked export with missing
                lines, so every downstream step uses the measured scene
                duration when approved scenes exist.
                """
                if not scene_approved or not production:
                    return proj
                try:
                    _root, _state = production.approved(proj)
                except Exception:
                    return proj
                fps_local = int(proj["frame_rate"])
                measured = float(_state.get("duration") or 0)
                ends = [int(sc.get("end") or 0) for sc in _state.get("scenes") or []]
                if ends:
                    measured = max(measured, max(ends) / fps_local)
                timing = (proj.get("manifest") or {}).get("production_timing") or {}
                timing_ends = [int(sc.get("end") or 0) for sc in timing.get("scenes") or []]
                if timing_ends:
                    measured = max(measured, max(timing_ends) / fps_local)
                if measured > float(proj["target_duration"]):
                    proj["target_duration"] = measured
                return proj
            from tara.video_tracks import conform_video_length
            def run_conform(command):
                with svc.tempfile.TemporaryFile() as errors:
                    process = svc.subprocess.Popen(command, stdin=svc.subprocess.DEVNULL, stdout=svc.subprocess.DEVNULL,
                                               stderr=errors, start_new_session=True)
                    self._register_video_process(job_id, process)
                    try:
                        while process.poll() is None:
                            self._check_video_cancelled(job_id)
                            svc.time.sleep(0.2)
                        self._check_video_cancelled(job_id)
                        if process.returncode:
                            errors.seek(0)
                            raise svc.subprocess.CalledProcessError(process.returncode, command, stderr=errors.read()[-1000:])
                    finally:
                        if process.poll() is None:
                            self._terminate_video_process(job_id, process)
                        self._clear_video_process(job_id, process)
            with self.lock:
                project = self.video_projects.get(self.video_jobs[job_id]["project_id"])
            if project is None:
                raise RuntimeError("That saved project was not found after rendering.")
            apply_measured_scene_duration(project)
            if character_video:
                # Never conform a character clip to the planned estimate:
                # conform clones the last frame and pads silence to reach
                # its frame budget, recreating the silent tail.
                from tara.lip_sync_timing import (apply_measured_duration,
                                                  character_export_frame_count)
                if measured_character_duration is None:
                    raise RuntimeError(
                        "Character speech duration was not measured; refusing "
                        "to export against the planned duration.")
                apply_measured_duration(project, measured_character_duration)
                export_frames = character_export_frame_count(
                    float(project["target_duration"]),
                    measured_character_duration, int(project["frame_rate"]))
            else:
                export_frames = svc.video_output_frame_count(
                    float(project["target_duration"]), int(project["frame_rate"]))
            conform_video_length(output_path, export_frames,
                                 int(project["frame_rate"]), run_command=run_conform,
                                 width=svc.video_dimensions(project)[0],
                                 height=svc.video_dimensions(project)[1])
            from tara.video import video_export_dimensions
            display_width, display_height = video_export_dimensions(project)
            if (display_width, display_height) != svc.video_dimensions(project):
                staged = output_path.with_name(f".{output_path.stem}-{svc.uuid.uuid4().hex}.mp4")
                try:
                    scale = (f"scale={display_width}:{display_height}:force_original_aspect_ratio=increase:"
                             f"force_divisible_by=2:flags=lanczos,crop={display_width}:{display_height},setsar=1")
                    run_conform(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(output_path),
                                 "-map", "0:v:0", "-map", "0:a?", "-vf", scale, "-c:v", "libx264",
                                 "-preset", "veryfast", "-crf", "18", "-c:a", "copy",
                                 "-movflags", "+faststart", str(staged)])
                    svc.os.replace(staged, output_path)
                finally:
                    staged.unlink(missing_ok=True)
            with self.lock:
                if job_id in self.video_jobs:
                    total_frames = int(self._video_run_metrics.get(job_id, {}).get("frame_count", 0))
                    self.video_jobs[job_id]["frame_progress"] = {"kind": "rendered", "completed": total_frames, "total": total_frames}
            self._set_video_progress(job_id, "render", 76, "Video frames generated. Preparing export…" if self.video_jobs[job_id].get("execution_mode") == "fast" else "Video frames generated. Preparing visual review…")
            project_id = self.video_jobs[job_id]["project_id"]
            project = self.video_projects.get(project_id)
            if project is None:
                raise RuntimeError("That saved project was not found after rendering.")
            apply_measured_scene_duration(project)
            if character_video:
                # Soundscape, speech review, tracks and the export record
                # below all read target_duration from this re-fetched copy.
                from tara.lip_sync_timing import apply_measured_duration
                apply_measured_duration(project, measured_character_duration)
            include_subtitles = self.video_jobs[job_id].get("execution_mode") != "fast" and svc._project_subtitles_enabled(project)
            subtitle_track = ""
            subtitle_path = ""
            fast = self.video_jobs[job_id].get("execution_mode") == "fast"
            if fast:
                approval_percent = 0
                quality_review = {"status": "not_requested", "frames_checked": 0, "transitions_checked": 0,
                                  "anomalies": [], "repair_attempts": 0}
                self._video_run_event(job_id, "review_skipped", operation="Fast mode: visual review and retakes skipped")
            elif scene_approved:
                _, production_state = production.approved(project)
                reviews = [s.get("video_review", "") for s in production_state["scenes"]]
                image_reviews = [s.get("image_review", "") for s in production_state["scenes"]]
                speech_reviews = [s.get("audio_review", {}).get("status", "unavailable") for s in production_state["scenes"]]
                sound_reviews = [s.get("soundscape", {}).get("status", "not_requested") for s in production_state["scenes"]]
                passed = (all(scene_review_passed(r) for r in reviews + image_reviews)
                          and all(r in {"verified", "not_requested", "deferred_to_export"} for r in speech_reviews)
                          and all(r in {"mixed", "not_requested"} for r in sound_reviews))
                quality_review = {"status": "passed" if passed else "attention",
                                  "frames_checked": len(reviews) * 5, "transitions_checked": 0,
                                  "anomalies": [], "repair_attempts": 0, "scene_reviews": reviews,
                                  "scene_image_reviews": image_reviews, "scene_speech_reviews": speech_reviews,
                                  "scene_soundscape_reviews": sound_reviews,
                                  "approval_percent": 0, "user_approved_scenes": True,
                                  "attention_reasons": (
                                      [] if passed else
                                      [r for r in reviews + image_reviews
                                       if not scene_review_passed(r)]
                                      + [f"speech:{r}" for r in speech_reviews
                                         if r not in {"verified", "not_requested", "deferred_to_export"}]
                                      + [f"soundscape:{r}" for r in sound_reviews
                                         if r not in {"mixed", "not_requested"}]),
                                  "outcome": ((production_state["scenes"][-1].get("outcome")
                                               if production_state.get("scenes") else None)
                                              or None),
                                  "poster": production_state.get("poster")}
                approval_percent = 0
                self._video_run_event(job_id, "review_complete", operation="Using approved scene animations")
            else:
                catalog = svc.capability_model_catalog(self.settings, svc.available_ollama_model_info(self.settings))
                review_capability = next((item for item in catalog["capabilities"] if item["id"] == "video_quality_review"), {})
                selected_review_model = str(review_capability.get("selected") or "")
                approval_percent = int(catalog.get("review_approval_percent", 95))
                max_iterations = int(catalog.get("review_max_iterations", 3))
                quality_review = {"status": "unavailable", "frames_checked": 0, "transitions_checked": 0, "anomalies": [], "repair_attempts": 0, "approval_percent": approval_percent, "max_iterations": max_iterations}
                if selected_review_model.startswith(("ollama:", "llama.cpp:")):
                    review_model = selected_review_model.split(":", 1)[1] if selected_review_model.startswith("ollama:") else selected_review_model
                    self._video_run_event(job_id, "reviewer_configured", model=review_model, approval_percent=approval_percent, max_iterations=max_iterations)
                    self._video_run_stage(job_id, "initial_review", "start")
                    last_review_bucket = -1
                    def update_review_progress(message):
                        nonlocal last_review_bucket
                        self._check_video_cancelled(job_id)
                        match = svc.re.search(r"(?:video frames|key moments:)\s+(\d+)/(\d+)", message, svc.re.I)
                        if match:
                            completed, total = int(match.group(1)), max(1, int(match.group(2)))
                            with self.lock:
                                metrics = self._video_run_metrics.get(job_id)
                                if metrics is not None:
                                    metrics["review_frames_done"] = completed
                                    metrics["review_frames_total"] = total
                                    metrics["review_progress_clock"] = svc.time.monotonic()
                                job = self.video_jobs.get(job_id)
                                if job is not None:
                                    job["frame_progress"] = {"kind": "review", "completed": completed, "total": total}
                            percent = 78 + 13 * min(1.0, completed / total)
                            bucket = min(10, int(completed / total * 10))
                            if bucket > last_review_bucket:
                                last_review_bucket = bucket
                                self._video_run_event(job_id, "review_progress", operation="Review generated frames", frames_completed=completed, frames_total=total, progress_percent=round(completed / total * 100, 1))
                        else:
                            percent = None
                        self._set_video_progress(job_id, "review", percent, message)
                    def initial_detail(detail):
                        with self.lock:
                            job = self.video_jobs.get(job_id)
                            if job is not None:
                                data = {**detail, "kind": "review", "version": 1}
                                job["unit_progress"] = data
                                job["frame_progress"] = data
                                job["current_operation"] = f"Reviewing original · frames {detail['start_frame'] + 1}–{detail['end_frame']}"
                    try:
                        self._set_video_progress(job_id, "review", 78, "Reviewing adjacent video frames with Tara’s local vision model…")
                        cast_context = svc.video_cast_context(project)
                        quality_review = svc.review_video_file(output_path, project["prompt"], review_model, self._model_provider_host(review_model), update_review_progress, approval_percent, cast_context,
                            on_detail=initial_detail, video_type=svc.rule_type_for_manifest(project.get("manifest") or {}),
                            visual_style=(project.get("manifest") or {}).get("visual_style"),
                            story_plan=(project.get("manifest") or {}).get("story_plan"), review_mode="targeted")
                        with self.lock:
                            if job_id in self.video_jobs:
                                self.video_jobs[job_id].pop("unit_progress", None)
                        self._video_run_stage(job_id, "initial_review", "finish", frames_checked=quality_review.get("frames_checked", 0), transitions_checked=quality_review.get("transitions_checked", 0), score=quality_review.get("score"), prompt_match_score=quality_review.get("prompt_match_score"), prompt_match_threshold=approval_percent)
                        self._video_run_event(job_id, "initial_review_complete", anomalies=len(quality_review.get("anomalies", [])))
                        quality_review = self._select_video_versions(
                            job_id, output_path, project, project["prompt"], review_model, approval_percent,
                            max_iterations, cast_context, update_review_progress, quality_review, track_stages=True,
                        )
                        if quality_review.get("anomalies"):
                            quality_review["status"] = "attention"
                            if quality_review["repair_attempts"] >= max_iterations and not quality_review.get("repair_error"):
                                quality_review["repair_error"] = f"The clip still scored below the approval requirements after {max_iterations} versions; best-scoring frames were retained."
                        elif quality_review["repair_attempts"] and quality_review.get("object_provenance_status") != "unverified":
                            quality_review["status"] = "repaired"
                    except (svc.VideoReviewError, OSError, ValueError, svc.subprocess.SubprocessError) as review_exc:
                        svc.log_exception("service", "_run_video_generation:except:2256")
                        self._video_run_close_open_stages(job_id)
                        self._video_run_event(job_id, "review_error", error_type=type(review_exc).__name__)
                        had_score = isinstance(quality_review.get("score"), int)
                        quality_review.update(
                            status="attention" if had_score else "unavailable",
                            frames_checked=quality_review.get("frames_checked", 0),
                            transitions_checked=quality_review.get("transitions_checked", 0),
                            anomalies=quality_review.get("anomalies", []),
                            repair_attempts=quality_review.get("repair_attempts", 0),
                            approval_percent=approval_percent,
                            max_iterations=max_iterations,
                            error=str(review_exc)[:800],
                        )
                else:
                    self._video_run_event(job_id, "reviewer_unavailable", selected_model=selected_review_model or None, approval_percent=approval_percent, max_iterations=max_iterations)
                    # Fail closed: the export gate in record_video_export
                    # will block this export. Do not save an unreviewed
                    # clip as if it were reviewed (2026-12-13 post-mortem).
                    self._set_video_progress(job_id, "review", 91, "Visual review is unavailable; export will be blocked…")
                svc._record_video_review(quality_review, approval_percent)
                if svc._subtitle_track_has_cues(subtitle_track):
                    if quality_review.get("status") == "unavailable":
                        # Captions remain a selectable track, but an
                        # unavailable reviewer now blocks export at the
                        # gate; record why the subtitle review is missing.
                        quality_review["subtitle_free_review_status"] = "unavailable"
                        quality_review["subtitle_free_review_note"] = "The visual reviewer could not verify the frames; captions remain in a separate track."
                    else:
                        svc._record_subtitle_review(quality_review)
            if not fast and not scene_approved \
                    and quality_review.get("status") == "unavailable":
                raise RuntimeError(
                    "Export blocked: visual review was unavailable. "
                    "Restore the local vision reviewer, or explicitly "
                    "choose Fast mode, before exporting. The unreviewed "
                    "video was not saved.")
            from tara.video_rules import requested_video_audio
            audio_requested = requested_video_audio(project["manifest"])
            if scene_approved:
                approved_scenes = production.approved(project)[1]["scenes"]
                audio_requested = audio_requested or any(r.get("use_audio") for s in approved_scenes for r in s.get("references", []))
            from tara.video_speech_review import aligned_subtitles, repair_duplicate_speech, review_video_speech
            from tara.video_segments import culinary_speech_manifest, is_culinary_direct
            if scene_approved:
                from tara.video_production import speech_manifest as production_speech_manifest
                speech_manifest = production_speech_manifest(project)
            else:
                speech_manifest = culinary_speech_manifest(project)
            spoken = self.video_jobs[job_id].get("culinary_spoken_cues")
            if spoken:
                speech_manifest = {**speech_manifest, "story_plan": {
                    **(speech_manifest.get("story_plan") or {}), "dialogues": spoken}}
            if (not scene_approved and not fast and is_culinary_direct(project["manifest"])
                    and project["manifest"].get("narration_requested")
                    and not project["manifest"].get("lip_synced_requested")):
                from tara.culinary_narration import mix_culinary_narration
                mix_culinary_narration(output_path, speech_manifest, float(project["target_duration"]), run_conform, self.settings)
            from tara.stick_figure import is_stick_figure as _is_stick_fmt
            from tara.stick_growth import caption_format as _cap_fmt
            _wordless = bool(_is_stick_fmt(project.get("manifest") or {})
                             and _cap_fmt((project.get("manifest") or {})
                                          .get("stick_caption_format"))
                             != "narration")
            speech_review = ({"status": "not_requested",
                              "reason": "wordless stick format"}
                             if fast or _wordless else review_video_speech(
                output_path, speech_manifest, float(project["target_duration"])))
            if not scene_approved:
                speech_review = repair_duplicate_speech(output_path, speech_manifest, float(project["target_duration"]), speech_review)
            self._video_run_stage(job_id, "subtitle_track", "start", requested=include_subtitles)
            if include_subtitles:
                self._set_video_progress(job_id, "export", 90, "Preparing subtitles…")
                subtitle_track = svc.build_subtitle_track(project)
            if not svc._subtitle_track_has_cues(subtitle_track):
                subtitle_track = ""
            self._video_run_stage(job_id, "subtitle_track", "finish", cues=len(subtitle_track.splitlines()) if subtitle_track else 0, requested=include_subtitles)
            if subtitle_track and speech_review["status"] != "not_requested":
                subtitle_track = aligned_subtitles(speech_manifest, speech_review, float(project["target_duration"]))
            from tara.soundscape import mix_soundscape
            from tara import stable_audio
            ambient_model = (self.settings.data.get("model_capabilities") or {}).get(
                "ambient_audio", "stable_audio_3_small_sfx" if stable_audio.ready() else "")
            self._set_video_progress(job_id, "export", 91, "Mixing scene sounds…")
            try:
                if scene_approved:
                    reports = [s.get("soundscape") or {"status": "unverified"} for s in approved_scenes]
                    if not project["manifest"].get("ambience_requested"):
                        soundscape = {"status": "not_requested"}
                    elif any(r.get("status") in {"unverified", "unavailable"} for r in reports):
                        soundscape = {"status": "unverified", "reason": "Some scene sound mixes need attention."}
                    else:
                        soundscape = {"status": "mixed", "sounds": sorted({s for r in reports for s in r.get("sounds", [])}),
                                      "method": "Approved scene audio"}
                else:
                    soundscape = mix_soundscape(output_path, speech_manifest, float(project["target_duration"]),
                                                run_command=run_conform, check_cancel=lambda: self._check_video_cancelled(job_id),
                                                use_stable_audio=ambient_model == "stable_audio_3_small_sfx")
            except (svc.VideoJobCancelled, InterruptedError):
                raise
            except (OSError, ValueError, RuntimeError, svc.subprocess.SubprocessError):
                svc.log_exception("soundscape", "video_export_mix")
                soundscape = {"status": "unavailable", "reason": "Scene sound mixing failed."}
            self._video_run_stage(job_id, "final_export", "start")
            self._set_video_progress(job_id, "export", 92, "Finalizing the video and selectable tracks…")
            self._video_run_stage(job_id, "mux_tracks", "start", subtitle_requested=bool(subtitle_track))
            if fast:
                from tara.video_tracks import finalize_fast_video
                track_result = finalize_fast_video(output_path, audio_requested)
            else:
                track_result = svc.ensure_selectable_tracks(output_path, subtitle_track or None, audio_requested)
            from tara.video_tracks import verify_video_export
            if self.video_jobs.get(job_id, {}).get("character_video"):
                self._set_video_progress(job_id, "export", 93, "Reviewing video and audio tracks…")
            self._set_video_progress(job_id, "export", 94, "Checking finished video frames for visible text…")
            from tara.video_text_check import (requested_apparel_text,
                                               text_check_policy)
            text_check = verify_video_export(output_path, bool(include_subtitles),
                lambda: self._check_video_cancelled(job_id),
                requested_apparel_text(project.get("manifest") or {}),
                policy=text_check_policy(project.get("manifest") or {}))
            from tara.video_text_check import VideoTextCheckError
            if text_check.get("stream_check", {}).get("status") != "clear":
                raise VideoTextCheckError("The finished video has unexpected tracks and was not saved.")
            if text_check.get("status") == "text_detected":
                from tara.video_text_check import save_video_text_evidence
                evidence = save_video_text_evidence(output_path, text_check, project["id"], job_id)
                detail = f" Detector: {text_check.get('reason', 'unknown')}"
                if text_check.get("text"):
                    detail += f"; recognized {text_check['text']!r} at confidence {text_check.get('confidence', 'unknown')}."
                raise VideoTextCheckError(
                    f"Visible text detected near {text_check.get('seconds', 0):.1f}s. "
                    "The video was not saved." + detail + " "
                    + (f"Frame and detector evidence: {evidence}." if evidence else ""))
            if text_check.get("status") != "clear":
                raise VideoTextCheckError(
                    "Tara could not verify that the video is free of visible text. "
                    "The video was not saved. Restore the local text checker and try again.")
            export_verified = True
            if self.video_jobs.get(job_id, {}).get("character_video"):
                self._set_video_progress(job_id, "export", 95, "Finalizing export…")
            self._video_run_stage(job_id, "mux_tracks", "finish", audio_source=track_result.get("audio_source"), subtitle_source=track_result.get("subtitle_source"))
            if not fast:
                self._video_run_stage(job_id, "audio_review", "start", audio_requested=audio_requested)
            audio_score, audio_review = (None, {"status": "not_requested"}) if fast else self._score_video_audio(output_path, audio_requested or track_result["audio_source"] == "rendered")
            if not fast:
                self._video_run_stage(job_id, "audio_review", "finish", audio_score=audio_score, audio_present=bool(audio_review.get("present")))
            self._set_video_progress(job_id, "export", 96, "Checking audio and subtitle tracks…")
            audio_review["track_source"] = track_result["audio_source"]
            audio_review["single_file"] = True
            audio_review["speech_status"] = speech_review["status"]
            if soundscape["status"] in {"unverified", "unavailable"}:
                # Format-aware verdict: a captions-only/music-only
                # export whose activeness score is present at measured
                # loudness in range HAS a verified soundscape, even
                # when no ambience cue was planned/rendered per scene
                # (the -14.39 LUFS captions-only attention defect).
                # Narration verifies through speech.  Only missing /
                # silent / out-of-range audio stays attention.
                from tara.soundscape import export_soundscape_verdict
                _verdict = export_soundscape_verdict(
                    project.get("manifest") or {},
                    approved_scenes if scene_approved else [],
                    audio_review, speech_review)
                if _verdict["status"] == "verified":
                    soundscape = {**soundscape, **_verdict}
                    # No stale "need attention" reason beside a
                    # verified verdict; per-scene reviews align.
                    soundscape.pop("reason", None)
                    from tara.soundscape import (
                        align_scene_soundscape_reviews)
                    if quality_review.get("scene_soundscape_reviews"):
                        quality_review["scene_soundscape_reviews"] = \
                            align_scene_soundscape_reviews(
                                quality_review[
                                    "scene_soundscape_reviews"],
                                _verdict)
            audio_review["soundscape"] = soundscape
            if soundscape["status"] in {"unverified", "unavailable"}:
                # Never overwrite not_requested/unavailable: the export
                # gate must see whether visual review actually ran.
                if quality_review.get("status") in {"passed", "repaired"}:
                    quality_review["status"] = "attention"
                audio_score = None
            _manifest = project.get("manifest") or {}
            from tara.stick_figure import is_stick_figure as _is_stick
            _stick_tts = bool(_is_stick(_manifest)
                              or _manifest.get("separate_scene_speech")
                              or _manifest.get("prepared_speech_files"))
            if speech_review["status"] == "mismatch" and _stick_tts:
                # Tara synthesised narration from the exact cue text and
                # measured it; ASR mishearing short lines must not block
                # export. Record degraded, do not fail closed.
                if quality_review.get("status") in {"passed", "repaired"}:
                    quality_review["status"] = "attention"
            elif speech_review["status"] == "mismatch" and not fast:
                # A missing spoken/sung line is not acceptable output
                # (a sung line was once dropped). Fail closed
                # so the scene is regenerated instead of exported.
                missing = speech_review.get("missing_lines") or []
                raise RuntimeError(
                    "Export blocked: spoken lines do not match the script"
                    + (": missing " + "; ".join(missing) if missing else "")
                    + ". Regenerate the scene; the mismatched video was not saved.")
            if speech_review["status"] in {"unavailable", "timing_mismatch", "duplicate", "extraneous"}:
                if quality_review.get("status") in {"passed", "repaired"}:
                    quality_review["status"] = "attention"
            quality_review["embedded_tracks"] = ["video"] + (["audio"] if track_result["audio_source"] in {"rendered", "silent_fallback"} else []) + (["subtitle"] if track_result["subtitle_source"] == "embedded" else [])
            quality_review["burned_subtitles_detected"] = False if text_check.get("status") == "clear" else None
            quality_review["pixel_text_check"] = text_check
            if early_text_check is not None:
                quality_review["early_text_check"] = early_text_check
            # Explicit degraded record: soundscape/speech subsystems
            # that did not verify are named here and on the export
            # gate decision, not hidden inside "attention".
            quality_review["degraded"] = degraded_subsystems(
                soundscape, speech_review)
            if quality_review.get("attention_reasons") is not None:
                from tara.soundscape import dedupe_attention_reasons
                quality_review["attention_reasons"] = \
                    dedupe_attention_reasons(
                        quality_review["attention_reasons"],
                        soundscape.get("status"))
                if not quality_review["attention_reasons"] \
                        and not quality_review["degraded"] \
                        and quality_review.get("status") == "attention" \
                        and speech_review["status"] not in {
                            "unavailable", "timing_mismatch", "duplicate",
                            "extraneous", "mismatch"}:
                    quality_review["status"] = "passed"
            audio_review["degraded"] = list(quality_review["degraded"])
            bind_review_to_output(quality_review, str(output_path))
            if not fast and (text_check.get("status") != "clear" or text_check.get("stream_check", {}).get("status") != "clear"):
                quality_review["status"] = "attention"
            subtitle_score = (svc.subtitle_track_score(project, subtitle_track)
                              if subtitle_track and speech_review["status"] in {"verified", "timing_mismatch"} else None)
            quality_review.update(audio_score=audio_score, audio_review=audio_review,
                                  subtitle_score=subtitle_score,
                                  subtitle_review_method="On-device speech alignment" if subtitle_score is not None else "Speech alignment unverified or no subtitles requested.")
            # Advisory lip-sync timing score; never blocks export and
            # does not certify lip sync (see lip_sync_verification).
            from tara.lip_sync_verification import score_transcript_timing
            speech_cues = speech_review.get("cues") or []
            quality_review["lip_sync_verification"] = score_transcript_timing(
                [cue.get("planned") for cue in speech_cues],
                [cue.get("start") for cue in speech_cues])
            self._begin_video_commit(job_id)
            if subtitle_track and track_result.get("subtitle_source") == "embedded":
                subtitle_path = str(output_path)
            self._video_run_stage(job_id, "save_project_export", "start")
            from tara.generation_record import build_generation_record
            final_prompt = project.get("prompt")
            command_seed = None
            if isinstance(command, list) and "--prompt" in command:
                final_prompt = command[command.index("--prompt") + 1]
            if isinstance(command, list) and "--seed" in command:
                try:
                    command_seed = int(command[command.index("--seed") + 1])
                except (ValueError, IndexError):
                    command_seed = None
            selected_model = svc.selected_video_model(self.settings.data)
            if str(selected_model.get("id") or "").startswith("runtime:"):
                command_seed = None  # runtime templates may not take a seed
            metrics = self._video_run_metrics.get(job_id, {})
            segment_records = metrics.get("character_generation_records") or []
            if scene_approved:
                segment_records = [
                    scene.get("generation_record") or {}
                    for scene in production.approved(project)[1]["scenes"]]
            generation_record = build_generation_record(
                model=selected_model, seed=command_seed,
                seeds=[record.get("seed") for record in segment_records
                       if isinstance(record, dict)],
                prompt=final_prompt, source="video_generation",
                started_at=metrics.get("started_wall"),
                params={"execution_mode": "fast" if fast else "current",
                        "scene_approved": bool(scene_approved),
                        "target_duration": project.get("target_duration"),
                        "aspect_ratio": project.get("aspect_ratio"),
                        "frame_rate": project.get("frame_rate"),
                        "resolution": (project.get("manifest") or {}).get("resolution"),
                        "width": metrics.get("width"),
                        "height": metrics.get("height"),
                        "frame_count": metrics.get("frame_count")})
            poster_record = preserve_stick_poster(project, output_path)
            if poster_record:
                quality_review["poster"] = poster_record
            self.video_projects.record_video_export(project_id, str(output_path), quality_review,
                                                    subtitle_track, str(subtitle_path) if subtitle_track else "",
                                                    comparison=self._comparison_metrics(job_id),
                                                    generation_record=generation_record,
                                                    **({"execution_mode": "fast"} if fast else {}))
            self._set_video_progress(job_id, "export", 98, "Saving the generated video to your library…")
            generated_media = None
            try:
                from tara.media_library import register_generated_file
                library = getattr(self, "media_library", None)
                generated_media = (library.add_path(output_path, output_path.name, "video", "generated")
                                   if library else register_generated_file(output_path, output_path.name, "video"))
            except Exception:
                svc.log_exception("service", "_run_video_generation:except:2317")
                pass
            if poster_record:
                try:
                    from tara.media_library import register_generated_file
                    library = getattr(self, "media_library", None)
                    poster_path = svc.Path(poster_record["path"])
                    if library:
                        library.add_path(poster_path, poster_path.name,
                                         "image", "generated")
                    else:
                        register_generated_file(poster_path,
                                                poster_path.name, "image")
                except Exception:
                    svc.log_exception("service", "poster_library_register")
            character_id = str(self.video_jobs.get(job_id, {}).get("character_id") or "")
            if character_id and generated_media:
                with self.lock:
                    profiles = svc.video_characters(self.settings)
                    for profile in profiles:
                        if profile["id"] == character_id:
                            profile["generated_media_id"] = generated_media["id"]
                    self.settings.data["video_characters"] = profiles
                    self.settings.save()
            if not fast:
                self.settings.data["video_generation_validated"] = True
            self.settings.save()
            self._video_run_stage(job_id, "save_project_export", "finish", export_recorded=True)
            self._video_run_stage(job_id, "final_export", "finish")
            with self.lock:
                score_text = f" Continuity {quality_review['score']}/100 (threshold {quality_review['approval_percent']}%)." if isinstance(quality_review.get("score"), int) else ""
                prompt_text = f" Prompt match {quality_review['prompt_match_score']}% (required {approval_percent}%; model estimate)." if isinstance(quality_review.get("prompt_match_score"), int) else ""
                status_text = {"passed": "Frame review passed.", "repaired": f"Frame review passed after {quality_review.get('repair_attempts', 0)} retake(s).", "attention": ("Approved scenes exported; a scene check needs attention, inspect the saved clip." if quality_review.get("user_approved_scenes") else "Frame review is still below the approval threshold; inspect the saved clip."), "unavailable": "Local frame review was unavailable; inspect the saved clip.", "not_requested": "Fast mode: visual review and retakes skipped."}.get(quality_review.get("status"), "Frame review completed.")
                if quality_review.get("object_provenance_status") == "unverified":
                    status_text = "Object continuity could not be verified in every checked window; inspect the saved clip."
                if text_check.get("status") == "text_detected":
                    status_text += " Text may be visible in the rendered frames; inspect the saved clip."
                elif text_check.get("status") == "unavailable":
                    status_text += " The text check was unavailable; inspect the saved clip."
                track_scores = f" Audio {quality_review['audio_score']}/100." if isinstance(quality_review.get("audio_score"), int) else ""
                track_scores += f" Subtitles {quality_review['subtitle_score']}/100." if isinstance(quality_review.get("subtitle_score"), int) else ""
                status_text += score_text + prompt_text + track_scores
                metrics = self._video_run_metrics[job_id]
                metrics["finished_wall"] = svc.time.time()
                elapsed_seconds = round(max(0, metrics["finished_wall"] - metrics["started_wall"]), 3)
                total_frames = int(self._video_run_metrics[job_id].get("frame_count", 0))
                self.video_jobs[job_id].update(status="complete", phase="complete", current_operation="Generation complete", progress_percent=100, pipeline_steps=self._job_pipeline_steps(self.video_jobs[job_id], "complete", 100, fast), progress=f"Video generated in {svc._format_elapsed(elapsed_seconds)}. {status_text}", output_path=str(output_path), quality_review=quality_review, elapsed_seconds=elapsed_seconds, generation_duration_seconds=elapsed_seconds, estimated_remaining_seconds=0, frame_progress={"kind": "rendered", "completed": total_frames, "total": total_frames})
                self._video_run_event(job_id, "generation_complete", quality_status=quality_review.get("status"), score=quality_review.get("score"), prompt_match_score=quality_review.get("prompt_match_score"), audio_score=quality_review.get("audio_score"), subtitle_score=quality_review.get("subtitle_score"), subtitle_free_review_status=quality_review.get("subtitle_free_review_status"), prompt_match_threshold=approval_percent, transitions_checked=quality_review.get("transitions_checked", 0), repair_attempts=quality_review.get("repair_attempts", 0))
            self._persist_video_pipeline_state(job_id, force=True)
            if scene_approved:
                production.discard(project_id)
            from tara.video_workspace import discard_prepared_speech
            discard_prepared_speech(project_id)
            from tara.video_workspace import discard_video_workspaces
            from tara.video_text_check import discard_video_text_evidence
            try:
                discard_video_workspaces(project_id)
                discard_video_text_evidence(project_id)
            except Exception:
                svc.log_exception("service", "completed_video_workspace_cleanup")
        except (svc.VideoJobCancelled, InterruptedError):
            svc.log_exception("service", "_run_video_generation:except:2344")
            self._finish_video_cancel(job_id)
        except Exception as exc:
            svc.log_exception("service", "_run_video_generation:except:2346")
            if (render_succeeded and export_verified and job.get("execution_mode") == "fast"
                    and (locals().get("text_check") or {}).get("status") == "clear"
                    and output_path.is_file() and output_path.stat().st_size > 0):
                # A completed Fast render is valuable even when optional
                # postprocessing or bookkeeping fails. export_verified is
                # set only after the burned-in text check reported clear,
                # so carry that actual result into the gate; never record
                # an unverified pixel-text status here.
                verified_text_check = locals().get("text_check") or {}
                review = bind_review_to_output(
                    {"status": "not_requested",
                     "pixel_text_check": verified_text_check,
                     "burned_subtitles_detected": False,
                     "degraded": ["postprocessing:incomplete"],
                     "export_note": "Rendered video saved; postprocessing was incomplete: " + str(exc)[:300]},
                    str(output_path))
                try:
                    saved = self.video_projects.get(job["project_id"])
                    exports = (saved or {}).get("manifest", {}).get("exports", [])
                    if not any(entry.get("path") == str(output_path) for entry in exports):
                        self.video_projects.record_video_export(job["project_id"], str(output_path), review,
                                                                "", "", execution_mode="fast")
                except Exception:
                    svc.log_exception("service", "_run_video_generation:record_fallback")
                try:
                    if not locals().get("generated_media"):
                        from tara.media_library import register_generated_file
                        library = getattr(self, "media_library", None)
                        if library:
                            library.add_path(output_path, output_path.name, "video", "generated")
                        else:
                            register_generated_file(output_path, output_path.name, "video")
                except Exception:
                    svc.log_exception("service", "_run_video_generation:index_fallback")
                with self.lock:
                    metrics = self._video_run_metrics.get(job_id, {})
                    elapsed = round(max(0, svc.time.time() - metrics["started_wall"]), 3) if metrics.get("started_wall") else 0
                    job.update(status="complete", phase="complete", current_operation="Render saved",
                               progress_percent=100, output_path=str(output_path), quality_review=review,
                               progress="Video saved. Optional postprocessing needs attention.",
                               elapsed_seconds=elapsed, generation_duration_seconds=elapsed, estimated_remaining_seconds=0,
                               pipeline_steps=self._job_pipeline_steps(job, "complete", 100, True))
                self._video_run_event(job_id, "generation_complete", quality_status="attention")
                self._persist_video_pipeline_state(job_id, force=True)
                if scene_approved:
                    production.discard(project_id)
                from tara.video_workspace import discard_prepared_speech
                discard_prepared_speech(job["project_id"])
                from tara.video_workspace import discard_video_workspaces
                from tara.video_text_check import discard_video_text_evidence
                try:
                    discard_video_workspaces(job["project_id"])
                    discard_video_text_evidence(job["project_id"])
                except Exception:
                    svc.log_exception("service", "completed_video_workspace_cleanup")
                return
            process = self._video_processes.get(job_id)
            if process is not None:
                self._clear_video_process(job_id, process)
            # Do not leave an unreviewed or un-muxed candidate looking like an export.
            try:
                output_path.unlink(missing_ok=True)
            except OSError:
                svc.log_exception("service", "_run_video_generation:except:2353")
                pass
            self.video_projects.mark_video_generation_failed(self.video_jobs[job_id]["project_id"])
            with self.lock:
                if job_id in self.video_jobs:
                    metrics = self._video_run_metrics.get(job_id, {})
                    elapsed_seconds = round(max(0, svc.time.time() - metrics["started_wall"]), 3) if metrics.get("started_wall") else float(self.video_jobs[job_id].get("elapsed_seconds", 0))
                    self.video_jobs[job_id].update(status="failed", phase="failed", current_operation="Generation failed", pipeline_steps=self._job_pipeline_steps(self.video_jobs[job_id], "failed", float(self.video_jobs[job_id].get("progress_percent", 0)), self.video_jobs[job_id].get("execution_mode") == "fast"), progress=f"Generation failed after {svc._format_elapsed(elapsed_seconds)}. {exc}", elapsed_seconds=elapsed_seconds, generation_duration_seconds=elapsed_seconds, estimated_remaining_seconds=None)
            self._video_run_close_open_stages(job_id)
            self._video_run_event(job_id, "generation_failed", error_type=type(exc).__name__, failure_detail=str(exc))
            self._persist_video_pipeline_state(job_id, force=True)
    def _set_video_operation(self, job_id: str, operation: str) -> None:
        """Update the visible operation without changing render progress or stage."""
        with self.lock:
            job = self.video_jobs.get(job_id)
            if job is not None:
                job["current_operation"] = str(operation)[:160]

    def _scene_pipeline_steps(self, job):
        """Unified applicable stages for a scene-production job.

        Returns None when no production state is readable; callers then
        keep the job's existing unified steps instead of falling back to
        the legacy load-model list.
        """
        production = getattr(self, "video_production", None)
        if not production or not job.get("project_id"):
            return None
        try:
            from tara.video_production import read_state, root_for, scene_pipeline
            state = read_state(root_for(job["project_id"]))
            if not state:
                return None
            project = self.video_projects.get(job["project_id"])
            pipe = scene_pipeline(state, project)
            return [{"id": step["id"], "label": step["label"],
                     "status": "active" if step["status"] in
                     {"active", "review", "ready"} else step["status"]}
                    for step in pipe["steps"]]
        except Exception:
            return None

    def _job_pipeline_steps(self, job, phase, percent=0, fast=False):
        """The one pipeline-step owner for a job.

        Scene-production jobs always report unified applicable stages;
        only direct model generations use the legacy coarse list.
        """
        if job.get("scene_production"):
            steps = self._scene_pipeline_steps(job) or [
                step for step in job.get("pipeline_steps") or []
                if step.get("id") != "load_model"]
            if phase == "complete":
                return [{**step, "status": "complete"} for step in steps]
            if phase in {"failed", "cancelled"}:
                return [{**step, "status": phase
                         if step.get("status") == "active" else step.get("status")}
                        for step in steps]
            return steps
        return svc._video_pipeline_state(phase, int(percent), fast)

    def _set_video_progress(self, job_id: str, phase: str, percent: float | None, message: str) -> None:
        with self.lock:
            job = self.video_jobs.get(job_id)
            if not job:
                return
            phase_order = {"prepare": 0, "load_model": 1, "render": 2, "review": 3, "export": 4, "complete": 5}
            current_phase = str(job.get("phase", "prepare"))
            if phase in phase_order and current_phase in phase_order and phase_order[phase] < phase_order[current_phase]:
                phase = current_phase
            current_percent = float(job.get("progress_percent", 0))
            percent = current_percent if percent is None else max(current_percent, min(99.0, max(0.0, float(percent))))
            if phase == "complete":
                percent = 100
            if job.get("cancel_requested"):
                job["status"] = "cancelling"
            elif job.get("status") == "queued":
                job["status"] = "running"
            metrics = self._video_run_metrics.get(job_id)
            if metrics and phase == "render":
                metrics.setdefault("render_started_clock", svc.time.monotonic())
            elif metrics and phase == "review":
                metrics.setdefault("review_started_clock", svc.time.monotonic())
            elif metrics and phase == "export":
                metrics.setdefault("export_started_clock", svc.time.monotonic())
            lowered = message.casefold()
            if job.get("scene_production"):
                # One progress contract: assembly/export of approved
                # scenes has no load-model stage, and the operation is
                # the production message itself, not a legacy label.
                if phase == "load_model":
                    phase = "render"
                operation = message[:160]
            elif job.get("character_video"):
                operation = message[:160]
            elif phase == "render":
                if job.get("character_id") and "animate scenes" in lowered:
                    operation = message[:160]
                elif job.get("character_id") and any(term in lowered for term in ("voice", "speech", "dialogue", "recognition", "synthesiz")):
                    operation = message[:160]
                else:
                    operation = next((label for needle, label in (("denois", "Denoising video latents"), ("upscal", "Upscaling video latents"), ("decod", "Decoding generated media"), ("encod", "Encoding prompt or media"), ("prompt", "Encoding prompt"), ("load", "Loading model components"), ("writ", "Writing candidate video")) if needle in lowered), "Generating video frames")
            elif phase == "load_model":
                operation = "Loading video model"
            elif phase == "review":
                operation = "Reviewing frames and continuity"
                if "assembl" in lowered:
                    operation = "Assembling selected sections"
                elif "retake" in lowered or "regenerat" in lowered:
                    operation = "Regenerating flagged frames"
                elif "recheck" in lowered or "rechecking" in lowered:
                    operation = "Checking assembled retakes"
            elif phase == "export":
                operation = "Finalizing and verifying export"
                if "subtitle" in lowered:
                    operation = "Building subtitle track"
                elif "audio" in lowered or "track" in lowered:
                    operation = "Verifying audio and subtitle tracks"
                elif "saving" in lowered:
                    operation = "Saving video to library"
            elif phase == "prepare":
                operation = "Preparing project"
            else:
                operation = message[:160]
            steps = self._job_pipeline_steps(
                job, phase, percent, job.get("execution_mode") == "fast")
            job.update(phase=phase, current_operation=operation, progress_percent=percent, pipeline_steps=steps, progress=message[:500])
        self._video_run_event(job_id, "progress", operation=operation, progress_percent=percent, stage=phase)
        self._persist_video_pipeline_state(job_id)

    def _persist_video_pipeline_state(self, job_id: str, *, force: bool = False) -> None:
        with self.lock:
            job = self.video_jobs.get(job_id)
            metrics = self._video_run_metrics.get(job_id)
            if not job:
                return
            now = svc.time.monotonic()
            phase = str(job.get("phase", "prepare"))
            percent = float(job.get("progress_percent", 0))
            if metrics:
                previous = metrics.get("last_manifest_checkpoint")
                if not force and previous and previous[0] == phase and now - previous[1] < 8 and abs(percent - previous[2]) < 2:
                    return
                metrics["last_manifest_checkpoint"] = (phase, now, percent)
                elapsed = max(0.0, float(metrics.get("finished_wall") or svc.time.time()) - float(metrics.get("started_wall", svc.time.time())))
            elif force:
                elapsed = max(0.0, float(job.get("generation_duration_seconds", job.get("elapsed_seconds", 0)) or 0))
            else:
                return
            state = {
                "job_id": job_id,
                "execution_mode": str(job.get("execution_mode", "current")),
                "status": str(job.get("status", "running")),
                "phase": phase,
                "progress": str(job.get("progress", ""))[:500],
                "progress_percent": round(percent, 1),
                "pipeline_steps": job.get("pipeline_steps", []),
                "current_operation": job.get("current_operation", ""),
                "operation_log": job.get("operation_log", [])[-500:],
                "resource_snapshot": job.get("resource_snapshot"),
                "frame_progress": job.get("frame_progress"),
                "elapsed_seconds": round(elapsed, 3),
                "generation_duration_seconds": job.get("generation_duration_seconds") if job.get("status") in {"complete", "failed", "cancelled"} else None,
                "started_at": metrics.get("started_at") if metrics else job.get("started_at"),
                "finished_at": metrics.get("finished_at") if metrics else job.get("finished_at"),
                "estimated_remaining_seconds": job.get("estimated_remaining_seconds"),
                "updated_at": svc.datetime.now(svc.timezone.utc).isoformat(timespec="seconds"),
            }
            project_id = str(job.get("project_id", ""))
        if project_id:
            try:
                self.video_projects.set_generation_state(project_id, state)
            except (OSError, ValueError, RuntimeError):
                svc.log_exception("service", "_persist_video_pipeline_state:except:2454")
                pass

    def _run_video_process_with_progress(self, job_id: str, command: list[str]) -> tuple[int, list[str]]:
        """Run the renderer on a pseudo-terminal so its real step progress reaches the API."""
        master, slave = svc.pty.openpty()
        process = None
        tail: list[str] = []
        pending = ""
        load_model_finished = False
        last_logged_render_bucket = -1
        from tara.ltx_speed import render_environment
        env = render_environment(command, svc.DATA_DIR) if "--model" in command else dict(svc.os.environ)
        env.setdefault("TERM", "dumb")
        env.setdefault("COLUMNS", "120")
        try:
            process = svc.subprocess.Popen(
                command, stdin=svc.subprocess.DEVNULL, stdout=slave, stderr=slave,
                bufsize=0, start_new_session=True, env=env,
            )
            svc.os.close(slave)
            self._register_video_process(job_id, process)
            self._set_video_progress(job_id, "load_model", 5, "Launching the local generation pipeline…")

            def finish_model_loading() -> None:
                nonlocal load_model_finished
                if load_model_finished:
                    return
                self._video_run_stage(job_id, "load_model", "finish")
                load_model_finished = True

            def accept_line(raw: str) -> None:
                nonlocal last_logged_render_bucket
                message = svc.re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", raw).strip()
                if not message:
                    return
                tail.append(message)
                del tail[:-12]
                percent_match = svc.re.search(r"(\d{1,3}(?:\.\d+)?)%\|", message)
                step_match = svc.re.search(r"\b(\d+)\s*/\s*(\d+)\s*\[", message)
                if not percent_match and not step_match:
                    svc.log_event("ltx", "renderer_output", "line", job_id=job_id, text=message)
                lowered = message.casefold()
                sample_fraction = None
                if percent_match:
                    sample_fraction = max(0.0, min(1.0, float(percent_match.group(1)) / 100))
                if step_match and int(step_match.group(2)) > 0:
                    sample_fraction = max(0.0, min(1.0, int(step_match.group(1)) / int(step_match.group(2))))
                if sample_fraction is not None and ("denois" in lowered or step_match):
                    finish_model_loading()
                    bucket = min(20, int(sample_fraction * 20))
                    if bucket > last_logged_render_bucket:
                        last_logged_render_bucket = bucket
                        self._video_run_event(job_id, "render_progress", operation="Denoise video latents", progress_percent=round(sample_fraction * 100, 1))
                    with self.lock:
                        metrics = self._video_run_metrics.get(job_id)
                        if metrics:
                            metrics["render_progress_fraction"] = max(float(metrics.get("render_progress_fraction", 0)), sample_fraction)
                            metrics["render_progress_observed"] = True
                            if step_match and int(step_match.group(2)) > 0:
                                job = self.video_jobs.get(job_id)
                                if job is not None:
                                    job["unit_progress"] = {"kind": "render_estimate", "unit": "steps",
                                        "completed": int(step_match.group(1)), "total": int(step_match.group(2))}
                            eta = svc._parse_duration_seconds(message)
                            if eta is not None and ("<" in message or svc.re.search(r"remaining", message, svc.re.I)):
                                metrics["renderer_eta_seconds"] = eta
                    self._set_video_progress(job_id, "render", 12 + sample_fraction * 62, message)
                elif svc.re.search(r"remaining", message, svc.re.I) and (eta := svc._parse_duration_seconds(message)) is not None:
                    with self.lock:
                        metrics = self._video_run_metrics.get(job_id)
                        if metrics:
                            metrics["renderer_eta_seconds"] = eta
                    self._set_video_progress(job_id, "render", 12, message)
                elif message.startswith("[") and "]" in message:
                    label = message[1:message.find("]")].casefold()
                    if "load" in label:
                        self._video_run_event(job_id, "renderer_operation", operation="Load model components")
                        self._set_video_progress(job_id, "load_model", 8, message)
                    elif "decod" in label:
                        self._video_run_event(job_id, "renderer_operation", operation="Decode generated media")
                        finish_model_loading()
                        with self.lock:
                            metrics = self._video_run_metrics.get(job_id)
                            if metrics is not None:
                                metrics["render_postprocess_started"] = True
                                metrics["renderer_eta_seconds"] = None
                            job = self.video_jobs.get(job_id)
                            if job is not None:
                                job["estimated_remaining_seconds"] = max(5.0, float((metrics or {}).get("baseline_post_render_seconds") or 15.0))
                                job["frame_progress"] = None
                        self._set_video_progress(job_id, "render", 75, message)
                    elif "denois" in lowered or "encod" in lowered or "prompt" in lowered:
                        finish_model_loading()
                        operation = "Encode prompt" if "prompt" in lowered or "encod" in lowered else "Denoise video latents"
                        self._video_run_event(job_id, "renderer_operation", operation=operation)
                        self._set_video_progress(job_id, "render", 12, message)
                    else:
                        with self.lock:
                            if job_id in self.video_jobs:
                                self.video_jobs[job_id]["progress"] = message[:500]

            while True:
                self._check_video_cancelled(job_id)
                readable, _, _ = svc.select.select([master], [], [], 0.25)
                if readable:
                    try:
                        chunk = svc.os.read(master, 8192)
                    except OSError:
                        svc.log_exception("service", "_run_video_process_with_progress:except:2557")
                        break
                    if not chunk:
                        break
                    pending += chunk.decode("utf-8", errors="replace")
                    pieces = svc.re.split(r"[\r\n]", pending)
                    pending = pieces.pop()
                    for piece in pieces:
                        accept_line(piece)
                elif process.poll() is not None:
                    break
            if pending:
                accept_line(pending)
            return_code = process.wait()
            finish_model_loading()
            return return_code, tail
        except BaseException:
            svc.log_exception("service", "_run_video_process_with_progress:except:2573")
            if process is not None and process.poll() is None:
                self._terminate_video_process(job_id, process)
                process.wait()
            raise
        finally:
            if process is not None:
                self._clear_video_process(job_id, process)
            for descriptor in (master, slave):
                try:
                    svc.os.close(descriptor)
                except OSError:
                    svc.log_exception("service", "_run_video_process_with_progress:except:2584")
                    pass

    def _video_resource_sampler(self, job_id: str, stop_event: svc.threading.Event) -> None:
        """Sample host and worker resources during video work, then exit with the job."""
        while not stop_event.wait(15):
            try:
                self._sample_video_resources(job_id)
            except Exception as exc:
                svc.log_exception("service", "_video_resource_sampler:except:2592")
                self._video_run_event(job_id, "resource_sample_error", error_type=type(exc).__name__)

    def _sample_video_resources(self, job_id: str) -> None:
        with self.lock:
            metrics = self._video_run_metrics.get(job_id)
            job = self.video_jobs.get(job_id)
            if metrics is None or job is None:
                return
            phase = str(job.get("phase", "prepare"))
            renderer = self._video_processes.get(job_id)
            renderer_pid = renderer.pid if renderer and renderer.poll() is None else None
            previous = dict(metrics.get("resource_previous_stats", {}))
        now = svc.time.monotonic()
        process_rows = {"worker": svc._process_resource_stats(svc.os.getpid())}
        if renderer_pid:
            process_rows["renderer"] = svc._process_resource_stats(renderer_pid)
        snapshot = {
            "sampled_at": svc.datetime.now(svc.timezone.utc).isoformat(timespec="milliseconds"),
            "phase": phase,
            "cpu_count": svc.os.cpu_count(),
            "gpu_memory_mb": None,
            "gpu_memory_method": "not exposed by the active local runtime",
            "processes": {},
        }
        snapshot.update(svc._system_memory_snapshot())
        for name, stats in process_rows.items():
            if not stats:
                continue
            prior = previous.get(name)
            elapsed = now - float(prior["sampled_clock"]) if prior else 0.0
            cpu_percent = None
            if prior and elapsed > 0:
                cpu_percent = round(max(0.0, stats["cpu_seconds"] - float(prior["cpu_seconds"])) / elapsed * 100, 1)
            snapshot["processes"][name] = {"rss_mb": stats["rss_mb"], "cpu_percent_interval": cpu_percent}
            stats["sampled_clock"] = now
        with self.lock:
            metrics = self._video_run_metrics.get(job_id)
            job = self.video_jobs.get(job_id)
            if metrics is None or job is None:
                return
            metrics["resource_previous_stats"] = process_rows
            observations = metrics.setdefault("comparison_resources", {"sample_count": 0})
            observations["sample_count"] += 1
            available = snapshot.get("available_estimate_mb")
            if isinstance(available, (int, float)):
                observations["min_available_mb"] = min(observations.get("min_available_mb", available), available)
            for name, row in snapshot["processes"].items():
                rss = row.get("rss_mb")
                if isinstance(rss, (int, float)):
                    key = f"peak_{name}_rss_mb"
                    observations[key] = max(observations.get(key, rss), rss)
            job["resource_snapshot"] = snapshot
        # Keep samples available to the scheduler and resource display without
        # filling the operation log with periodic telemetry.

    def _comparison_metrics(self, job_id):
        with self.lock:
            metrics = self._video_run_metrics.get(job_id) or {}
            stages = dict(metrics.get("stage_seconds") or {})
            now = svc.time.monotonic()
            for name, since in (metrics.get("stage_started") or {}).items():
                stages[name] = stages.get(name, 0) + max(0, now - since)
            return {"fingerprint": metrics.get("comparison_fingerprint"), "model_id": metrics.get("model_id"),
                    "total_seconds": round(max(0, metrics.get("finished_wall", svc.time.time()) - metrics.get("started_wall", svc.time.time())), 3),
                    "prepare_seconds": stages.get("prepare"), "render_seconds": stages.get("ltx_render"),
                    "review_seconds": sum(stages.get(k, 0) for k in ("initial_review", "retake_render", "retake_review", "assembled_review")),
                    "export_seconds": stages.get("final_export"),
                    "resources": dict(metrics.get("comparison_resources") or {}),
                    "basis": "Wall time through export registration; media indexing may finish afterward."}

    def _video_run_event(self, job_id: str, event: str, **fields) -> None:
        """Append privacy-conscious operation diagnostics; never make logging a render dependency."""
        with self.lock:
            metrics = self._video_run_metrics.get(job_id)
            if metrics is None:
                return
            safe_fields = {
                key: value for key, value in fields.items()
                if (not any(token in key.casefold() for token in ("content", "token", "secret", "password", "credential", "path", "body"))
                    and not ("prompt" in key.casefold() and key not in {"prompt_match_score", "prompt_match_threshold"}))
                and key not in {"error", "message", "command", "stdout", "stderr"}
            }
            svc.log_event("video_pipeline", event, "recorded", job_id=job_id,
                      project_id=metrics["project_id"], details=safe_fields)
            row = {
                "schema_version": 1,
                "event": event,
                "timestamp": svc.datetime.now(svc.timezone.utc).isoformat(timespec="milliseconds"),
                "job_id": job_id,
                "project_id": metrics["project_id"],
                "execution_mode": metrics.get("execution_mode", "current"),
                "story_fingerprint": metrics["story_fingerprint"],
                "approach": metrics["approach"],
                "project_duration_seconds": metrics["project_duration_seconds"],
                "frame_rate": metrics["frame_rate"],
                "stage_seconds": dict(metrics["stage_seconds"]),
                **safe_fields,
            }
            if event == "generation_started":
                row["timestamp"] = metrics["started_at"]
            if event in {"generation_complete", "generation_failed", "generation_cancelled"}:
                metrics.setdefault("finished_wall", svc.time.time())
                row["total_seconds"] = round(max(0, metrics["finished_wall"] - metrics["started_wall"]), 3)
                row["timestamp"] = svc.datetime.fromtimestamp(metrics["finished_wall"], svc.timezone.utc).isoformat(timespec="milliseconds")
                metrics["finished_at"] = row["timestamp"]
            try:
                svc.DATA_DIR.mkdir(parents=True, exist_ok=True)
                with (svc.DATA_DIR / "video-generation-runs.jsonl").open("a", encoding="utf-8") as log:
                    log.write(svc.json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
            except OSError:
                svc.log_exception("service", "_video_run_event:except:2695")
                pass
            job = self.video_jobs.get(job_id)
            if job is not None:
                if event in {"generation_complete", "generation_failed", "generation_cancelled"}:
                    job.update(started_at=metrics["started_at"], finished_at=metrics["finished_at"],
                               elapsed_seconds=row["total_seconds"], generation_duration_seconds=row["total_seconds"],
                               estimated_remaining_seconds=0 if event == "generation_complete" else None)
                operation_log = job.setdefault("operation_log", [])
                operation_log.append({key: row[key] for key in ("event", "timestamp") if key in row} | safe_fields)
                del operation_log[:-500]
            store = getattr(self, "operation_log", None)
            if store:
                details = dict(safe_fields)
                stage_status = ("complete" if event.endswith(("_finish", "_complete")) else
                                "running" if event.endswith(("_start", "_started")) else fields.get("status", "running"))
                details.update(job_id=job_id, project_id=metrics["project_id"], stage=fields.get("stage"),
                    status=("complete" if event == "generation_complete" else "failed" if event == "generation_failed" else "cancelled" if event == "generation_cancelled" else stage_status),
                    failure_detail=fields.get("failure_detail"))
                store.record(metrics.get("activity", "video"), metrics.get("item_id", metrics["project_id"]),
                    metrics.get("item_name", "Video generation"), event, **details)
            if event in {"generation_complete", "generation_failed", "generation_cancelled"}:
                stop_event = metrics.get("resource_stop_event")
                if isinstance(stop_event, svc.threading.Event):
                    stop_event.set()
                self._video_run_metrics.pop(job_id, None)
        self._persist_video_pipeline_state(job_id)

    def _video_run_stage(self, job_id: str, stage: str, action: str, **fields) -> None:
        with self.lock:
            metrics = self._video_run_metrics.get(job_id)
            if metrics is None:
                return
            if action == "start":
                metrics["stage_started"][stage] = svc.time.monotonic()
            elif action == "finish":
                started = metrics["stage_started"].pop(stage, None)
                if started is not None:
                    elapsed = round(svc.time.monotonic() - started, 3)
                    metrics["stage_seconds"][stage] = round(metrics["stage_seconds"].get(stage, 0.0) + elapsed, 3)
                    fields["elapsed_seconds"] = elapsed
        fields.setdefault("stage", stage)
        fields.setdefault("stage_action", action)
        self._video_run_event(job_id, f"{stage}_{action}", **fields)

    def _video_run_close_open_stages(self, job_id: str) -> None:
        with self.lock:
            metrics = self._video_run_metrics.get(job_id)
            open_stages = list(metrics.get("stage_started", {})) if metrics else []
        for stage in open_stages:
            self._video_run_stage(job_id, stage, "finish", interrupted=True)

    def video_job(self, job_id: str) -> dict | None:
        with self.lock:
            job = self.video_jobs.get(job_id)
            if not job:
                saved = self._video_job_store.get(job_id)
                if saved:
                    saved["progress"] = "Saved job history. Open the project for its video versions."
                return saved
            snapshot = dict(job)
            snapshot["processing_mode"] = "serial" if job.get("status") in {"queued", "running"} else "idle"
            snapshot["processing_measuring"] = False
            metrics = self._video_run_metrics.get(job_id)
            if metrics and job.get("status") not in {"complete", "failed", "cancelled"}:
                elapsed = max(0.0, svc.time.time() - metrics["started_wall"])
                phase = str(job.get("phase", "prepare"))
                if phase == "render":
                    render_started = float(metrics.get("render_started_clock", metrics["started_clock"]))
                    render_elapsed = max(0.0, svc.time.monotonic() - render_started)
                    baseline_render = metrics.get("baseline_render_seconds")
                    fraction = float(metrics.get("render_progress_fraction", 0.0))
                    postprocessing = bool(metrics.get("render_postprocess_started"))
                    observed_fraction = fraction
                    if postprocessing:
                        fraction = max(fraction, 0.94)
                    elif baseline_render:
                        fraction = max(fraction, min(0.94, render_elapsed / max(1.0, float(baseline_render))))
                    elif metrics.get("renderer_eta_seconds") is not None and render_elapsed > 0:
                        renderer_eta = max(0.0, float(metrics["renderer_eta_seconds"]))
                        fraction = max(fraction, min(0.94, render_elapsed / (render_elapsed + renderer_eta)))
                    remaining_render = max(0.0, float(baseline_render) * (1 - fraction)) if baseline_render and not postprocessing else None
                    renderer_eta = None if postprocessing else metrics.get("renderer_eta_seconds")
                    total_frames = int(metrics.get("frame_count", 0))
                    job["frame_progress"] = None if postprocessing else job.get("unit_progress")
                    if renderer_eta is not None:
                        remaining_render = min(remaining_render, float(renderer_eta)) if remaining_render is not None else float(renderer_eta)
                    elif fraction > 0.02 and remaining_render is None:
                        remaining_render = render_elapsed * (1 - fraction) / fraction
                    if postprocessing:
                        job["progress_percent"] = max(float(job.get("progress_percent", 75)), 75.0)
                        job["pipeline_steps"] = self._job_pipeline_steps(job, "render", int(job["progress_percent"]), job.get("execution_mode") == "fast")
                        job["estimated_remaining_seconds"] = max(5.0, float(metrics.get("baseline_post_render_seconds") or 15.0))
                    elif remaining_render is not None:
                        estimated_post = float(metrics.get("baseline_post_render_seconds") or 0)
                        if job.get("execution_mode") == "fast":
                            estimated_post = 5.0
                        elif not estimated_post:
                            estimated_total_render = float(baseline_render or (render_elapsed + remaining_render))
                            estimated_post = max(30.0, estimated_total_render * 0.12)
                        metrics["estimated_post_render_seconds"] = estimated_post
                        # Time-based estimates are useful for ETA, but are not
                        # completed work. Advance the bar only on renderer evidence.
                        if metrics.get("render_progress_observed"):
                            job["progress_percent"] = max(float(job.get("progress_percent", 12)), min(74.0, 12 + observed_fraction * 64))
                        job["pipeline_steps"] = self._job_pipeline_steps(job, "render", int(job["progress_percent"]), job.get("execution_mode") == "fast")
                        job["estimated_remaining_seconds"] = remaining_render + estimated_post
                elif phase == "review":
                    review_elapsed = max(0.0, svc.time.monotonic() - float(metrics.get("review_started_clock", svc.time.monotonic())))
                    post = max(1.0, float(metrics.get("baseline_post_render_seconds") or metrics.get("estimated_post_render_seconds") or 60.0))
                    # Pairwise visual review has no reliable duration bound; do
                    # not turn an expired render-based estimate into a false 0s.
                    job["estimated_remaining_seconds"] = max(5.0, post - review_elapsed, review_elapsed * 0.15)
                    if metrics.get("review_frames_total"):
                        frames_done = int(metrics.get("review_frames_done", 0))
                        frames_total = int(metrics["review_frames_total"])
                        review_fraction = min(1.0, frames_done / max(1, frames_total))
                        job["progress_percent"] = max(float(job.get("progress_percent", 78)), min(91.0, 78 + review_fraction * 13))
                        job["pipeline_steps"] = self._job_pipeline_steps(job, "review", int(job["progress_percent"]), job.get("execution_mode") == "fast")
                        job["frame_progress"] = job.get("unit_progress") or {"kind": "review", "completed": frames_done, "total": frames_total}
                elif phase == "export":
                    export_elapsed = max(0.0, svc.time.monotonic() - float(metrics.get("export_started_clock", svc.time.monotonic())))
                    post = max(1.0, float(metrics.get("baseline_post_render_seconds") or metrics.get("estimated_post_render_seconds") or 60.0))
                    fraction = min(0.95, export_elapsed / post)
                    job["progress_percent"] = max(float(job.get("progress_percent", 92)), min(98.0, 92 + fraction * 6))
                    job["pipeline_steps"] = self._job_pipeline_steps(job, "export", job["progress_percent"], job.get("execution_mode") == "fast")
                    job["estimated_remaining_seconds"] = max(5.0, post - export_elapsed, export_elapsed * 0.15)
                snapshot["elapsed_seconds"] = round(elapsed, 1)
                snapshot["estimated_remaining_seconds"] = job.get("estimated_remaining_seconds")
                snapshot["progress_percent"] = job.get("progress_percent", snapshot.get("progress_percent"))
                snapshot["pipeline_steps"] = job.get("pipeline_steps", snapshot.get("pipeline_steps"))
                snapshot["frame_progress"] = job.get("frame_progress", snapshot.get("frame_progress"))
                snapshot["current_operation"] = job.get("current_operation", snapshot.get("current_operation", ""))
                snapshot["operation_log"] = list(job.get("operation_log", []))[-500:]
                snapshot["resource_snapshot"] = job.get("resource_snapshot")
            return snapshot

    def cancel_video_job(self, job_id: str) -> dict:
        """Request cancellation and return immediately while the worker stops its process."""
        queued = False
        with self.lock:
            job = self.video_jobs.get(job_id)
            if job is None:
                raise ValueError("That video job was not found or has expired.")
            if job.get("status") == "cancelling":
                return dict(job)
            if job.get("status") not in {"queued", "running"}:
                raise ValueError("Only a queued or running video job can be cancelled.")
            queued = job.get("status") == "queued"
            host_jobs.cancel(job_id)
            job["cancel_requested"] = True
            job["status"] = "cancelling"
            job["current_operation"] = "Stopping generation safely"
            job["progress"] = "Cancellation requested. Stopping the local process…"
            process = self._video_processes.get(job_id)
            snapshot = dict(job)
        if queued:
            from tara.pipeline_scheduler import queue_for
            if queue_for(self).cancel(job_id):
                self._finish_video_cancel(job_id)
                host_jobs.transition(job_id, "cancelled")
                with self.lock:
                    finished = self._video_job_finished.get(job_id)
                    if finished:
                        finished.set()
                return dict(self.video_jobs.get(job_id, snapshot))
        self._video_run_event(job_id, "cancellation_requested", current_operation="Stopping generation safely")
        if process is not None:
            try:
                svc.threading.Thread(target=self._terminate_video_process, args=(job_id, process), daemon=True, name=f"tara-video-cancel-{job_id[:8]}").start()
            except Exception:
                svc.log_exception("service", "cancel_video_job:except:2827")
                self._terminate_video_process(job_id, process)
        return snapshot

    def _terminate_video_process(self, job_id: str, process: svc.subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        try:
            svc.os.killpg(process.pid, svc.signal.SIGTERM)
        except (AttributeError, OSError):
            svc.log_exception("service", "_terminate_video_process:except:2836")
            try:
                process.terminate()
            except (AttributeError, OSError):
                svc.log_exception("service", "_terminate_video_process:except:2839")
                pass
        try:
            process.wait(timeout=3)
        except (svc.subprocess.TimeoutExpired, TypeError):
            svc.log_exception("service", "_terminate_video_process:except:2843")
            try:
                svc.os.killpg(process.pid, svc.signal.SIGKILL)
            except (AttributeError, OSError):
                svc.log_exception("service", "_terminate_video_process:except:2846")
                try:
                    process.kill()
                except (AttributeError, OSError):
                    svc.log_exception("service", "_terminate_video_process:except:2849")
                    pass
        with self.lock:
            if self._video_processes.get(job_id) is process:
                self._video_processes.pop(job_id, None)

    def _register_video_process(self, job_id: str, process: svc.subprocess.Popen) -> None:
        with self.lock:
            self._video_processes[job_id] = process
            cancel_requested = bool(self.video_jobs.get(job_id, {}).get("cancel_requested"))
        if cancel_requested:
            try:
                svc.threading.Thread(target=self._terminate_video_process, args=(job_id, process), daemon=True).start()
            except Exception:
                svc.log_exception("service", "_register_video_process:except:2862")
                self._terminate_video_process(job_id, process)

    def _clear_video_process(self, job_id: str, process: svc.subprocess.Popen) -> None:
        with self.lock:
            if self._video_processes.get(job_id) is process:
                self._video_processes.pop(job_id, None)

    def _check_video_cancelled(self, job_id: str) -> None:
        with self.lock:
            if self.video_jobs.get(job_id, {}).get("cancel_requested"):
                raise svc.VideoJobCancelled("Video job cancelled by the user.")

    def _begin_video_commit(self, job_id: str) -> None:
        """Atomically close the cancellation window before publishing the completed export."""
        with self.lock:
            job = self.video_jobs.get(job_id)
            if job is None:
                raise svc.VideoJobCancelled("Video job is no longer active.")
            if job.get("cancel_requested"):
                raise svc.VideoJobCancelled("Video job cancelled by the user.")
            host_jobs.transition(job_id, "finalizing")
            job.update(status="finalizing", progress="Generation complete; saving the video to Saved projects…")

    def _finish_video_cancel(self, job_id: str) -> None:
        with self.lock:
            job = self.video_jobs.get(job_id)
            if not job:
                return
            project_id = job["project_id"]
            output_path = svc.Path(job["output_path"])
            kind = job.get("kind", "generation")
            self._video_processes.pop(job_id, None)
        try:
            output_path.unlink(missing_ok=True)
        except OSError:
            svc.log_exception("service", "_finish_video_cancel:except:2896")
            pass
        if kind == "generation":
            try:
                self.video_projects.mark_video_generation_failed(project_id)
            except ValueError:
                svc.log_exception("service", "_finish_video_cancel:except:2901")
                pass
        with self.lock:
            if job_id in self.video_jobs:
                note = "Generation cancelled; the project is a draft again." if kind == "generation" else "Section update cancelled; the original video is preserved."
                metrics = self._video_run_metrics.get(job_id, {})
                elapsed_seconds = round(max(0, svc.time.time() - metrics["started_wall"]), 3) if metrics.get("started_wall") else float(self.video_jobs[job_id].get("elapsed_seconds", 0))
                current = self.video_jobs[job_id]
                current.update(status="cancelled", phase="cancelled", current_operation="Generation cancelled", pipeline_steps=self._job_pipeline_steps(current, "cancelled", float(current.get("progress_percent", 0)), current.get("execution_mode") == "fast"), progress=f"{note} Elapsed {svc._format_elapsed(elapsed_seconds)}.", output_path="", elapsed_seconds=elapsed_seconds, generation_duration_seconds=elapsed_seconds, estimated_remaining_seconds=None)
        if kind == "generation":
            self._video_run_close_open_stages(job_id)
            self._video_run_event(job_id, "generation_cancelled")
            self._persist_video_pipeline_state(job_id, force=True)
