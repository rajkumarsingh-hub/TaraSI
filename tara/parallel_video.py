"""Lease-scoped LTX-2.5 render adapter. Review and export are separate tasks."""

from __future__ import annotations

from tara.diagnostics import LoggedProcess, log_exception, log_event, trace_operation

import os
import re
import shutil
import signal
import sys
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from tara.broker_client import parallel_lease_action, request_parallel_task_asset, request_storage_operation as _request_storage_operation
from tara.video import video_cast_context, video_frame_count, video_output_frame_count, video_generation_command
from tara.video_rules import rule_type_for_manifest


def request_storage_operation(domain, operation, payload):
    context = {key: payload[key] for key in ("run_id", "task_id") if key in payload}
    log_event("parallel_video", f"broker.{operation}", "started", **context)
    try:
        response = _request_storage_operation(domain, operation, payload)
    except Exception as exc:
        log_exception("parallel_video", f"broker.{operation}", exc, **context)
        raise
    log_event("parallel_video", f"broker.{operation}", "finished",
              ok=bool(response.get("ok")), code=response.get("code"), **context)
    return response


def _progress_reporter(scope: dict):
    last = [-1, 0.0, None]
    def report(percent: float, detail=None):
        bucket = min(100, max(0, int(percent)))
        now = time.monotonic()
        signature = (detail.get("completed"), detail.get("total")) if detail else None
        if (bucket <= last[0] and signature == last[2]) or (bucket < 100 and now - last[1] < 2):
            return
        last[:] = [max(bucket, last[0]), now, signature]
        payload = {**scope, "percent": bucket}
        if detail:
            payload["review_measurement"] = {"frame_detail": detail}
        request_storage_operation("parallel", "progress", payload)
    return report


def _render_profile_reporter(scope):
    def report(phase, seconds):
        try:
            request_storage_operation("parallel", "progress", {
                **scope, "profile": {"phase": phase, "seconds": seconds},
            })
        except Exception as exc:
            # Profiling must not interrupt a render or block draining its output.
            log_exception("parallel_video", "render_profile", exc)
    return report


def _gpu_reporter(scope):
    last = [0.0]
    def report(sample):
        now = time.monotonic()
        if sample is None or now - last[0] < 15:
            return
        last[0] = now
        try:
            request_storage_operation("parallel", "progress", {**scope, "gpu_sample": sample})
        except Exception as exc:
            log_exception("parallel_video", "gpu_sample", exc)
    return report


@trace_operation
def prepare_parallel(project: dict, settings, cancelled=None) -> dict:
    """Preflight the same LTX command and freeze the installed review policy."""
    from tara.video import available_ollama_model_info, capability_model_catalog, prepare_prop_continuity, resolve_character_references, validate_video_rules
    from tara.scene_audio import scene_audio_plan
    from tara.video_comparison import comparison_fingerprint

    if not settings.output_directories.get("videos"):
        raise ValueError("Choose a Videos export location in Tara Settings first.")
    local = dict(settings.data)
    local["model_capabilities"] = {**(local.get("model_capabilities") or {}), "video_generation": "ltx25_mlx_q8"}
    manifest = resolve_character_references(project.get("manifest") or {})
    snapshot = prepare_prop_continuity({**project, "status": "draft", "manifest": manifest})
    command = video_generation_command(local, snapshot, Path("candidate.mp4"))
    validate_video_rules(settings, snapshot, cancelled=cancelled)
    catalog = capability_model_catalog(settings, available_ollama_model_info(settings))
    review = next((item for item in catalog["capabilities"] if item["id"] == "video_quality_review"), {})
    model = str(review.get("selected") or "")
    if not model.startswith(("ollama:", "llama.cpp:")):
        model = ""
    duration = float(project["target_duration"])
    frames = video_output_frame_count(duration, int(project["frame_rate"]))
    story = (project.get("manifest") or {}).get("story_plan") or {}
    scenes = story.get("scenes") or []
    shots = {str(shot.get("id")) for shot in story.get("shots", []) if isinstance(shot, dict)}
    scene_execution_ready = bool(scenes) and all(
        isinstance(scene, dict) and bool(scene.get("shot_ids"))
        and all(str(shot_id) in shots for shot_id in scene["shot_ids"]) for scene in scenes
    )
    if (len(manifest.get("character_profiles") or []) > 1
        or len(manifest.get("brief_reference_image_ids") or []) > 1
        or len(manifest.get("brief_reference_video_ids") or []) > 1):
        scene_execution_ready = False
    schedule = []
    cursor = 0
    previous_time = 0.0
    for index, scene in enumerate(scenes):
        if not isinstance(scene, dict):
            raise ValueError("The saved scene timeline is invalid.")
        start, end = float(scene["start_seconds"]), float(scene["end_seconds"])
        if abs(start - previous_time) > 0.05 or end <= start or end > duration + 0.05:
            raise ValueError("The saved scene timeline has a gap, overlap, or out-of-range scene.")
        stop = frames if index == len(scenes) - 1 and abs(end - duration) <= 0.05 else round(end / duration * frames)
        if not cursor < stop <= frames:
            raise ValueError("A scene is too short for the selected frame rate.")
        schedule.append({"scene_id": f"scene-{index + 1}", "start_frame": cursor,
                         "end_frame_exclusive": stop, "title": str(scene.get("title") or "")[:200]})
        cursor, previous_time = stop, end
    if schedule and (cursor != frames or abs(previous_time - duration) > 0.05):
        raise ValueError("The saved scenes do not cover the complete video.")
    if not schedule:
        schedule = [{"scene_id": "scene-1", "start_frame": 0, "end_frame_exclusive": frames, "title": ""}]
    return {
        "reference_image_paths": manifest.get("reference_image_paths") or [],
        "character_reference_ids": manifest.get("character_reference_ids") or {},
        "comparison_fingerprint": comparison_fingerprint(project, "ltx25_mlx_q8"),
        "timeline": {"duration_ms": round(float(project["target_duration"]) * 1000),
                     "frame_rate": int(project["frame_rate"]),
                     "width": int(command[command.index("--width") + 1]),
                     "height": int(command[command.index("--height") + 1]),
                     "frame_count": frames},
        "review_policy": {"kind": "review_policy", "model": model,
                          "approval_percent": int(catalog["review_approval_percent"]),
                          "max_attempts": int(catalog["review_max_iterations"])},
        "scene_schedule": schedule,
        "scene_execution_ready": scene_execution_ready,
        "scene_audio_plan": scene_audio_plan(project),
        "output_directory": str(Path(settings.output_directories["videos"]).expanduser().resolve()),
    }


def _broker(operation: str, payload: dict) -> dict:
    response = request_storage_operation("parallel", operation, payload)
    if not response.get("ok"):
        code = str(response.get("code") or "unavailable")
        error = RuntimeError("The parallel video broker could not complete the operation.")
        error.broker_code = code if re.fullmatch(r"[a-z0-9_]{1,60}", code) else "unavailable"
        raise error
    return response


def _stop_process(process: subprocess.Popen | None) -> None:
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        log_exception("parallel_video", "_stop_process:except:110")
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            log_exception("parallel_video", "_stop_process:except:113")
            pass
        process.wait()


@trace_operation
def execute_render(payload: dict, settings: dict, cancelled: threading.Event) -> dict:
    """Render one leased full clip. Never publish a candidate as a final export."""
    task, lease = payload.get("task"), payload.get("lease")
    if not isinstance(task, dict) or not isinstance(lease, dict) or task.get("kind") != "generate_full_clip":
        raise ValueError("Invalid parallel render task.")
    run_id, task_id = task["run_id"], task["task_id"]
    lease_id, token = lease["lease_id"], lease["token"]
    scope = {"run_id": run_id, "task_id": task_id, "lease_id": lease_id, "token": token}
    started = int(time.time())
    finished = threading.Event()
    lost = threading.Event()
    heartbeat_state = [time.monotonic()]

    def heartbeat() -> None:
        while not finished.is_set():
            response = parallel_lease_action("heartbeat", lease_id, token)
            if not response.get("ok") or response.get("status") != "active":
                lost.set()
                return
            heartbeat_state[0] = time.monotonic()
            finished.wait(8)

    threading.Thread(target=heartbeat, daemon=True, name="tara-parallel-heartbeat").start()
    process = None
    output = None
    speech_temp = None
    from tara.mlx_telemetry import MlxTelemetry
    telemetry = MlxTelemetry()
    gpu_report = _gpu_reporter(scope)
    report = _progress_reporter(scope)
    try:
        profile = _render_profile_reporter(scope)
        handoff_started = time.monotonic()
        project = policy = None
        image_paths = []
        for reference in task.get("input_refs", []):
            if cancelled.is_set() or lost.is_set():
                raise InterruptedError
            asset = request_parallel_task_asset(
                run_id, task_id, reference["asset_id"], reference["content_hash"], lease_id, token
            )
            if not asset.get("ok"):
                raise RuntimeError("A shared task asset could not be resolved.")
            content = asset.get("content")
            if isinstance(content, dict) and content.get("kind") == "project_snapshot":
                if project is not None:
                    raise ValueError("The task has multiple project snapshots.")
                project = content.get("project")
            elif isinstance(content, dict) and content.get("kind") == "output_policy":
                policy = content
            if asset.get("file_path") and (asset.get("media") or {}).get("kind") == "image":
                image_paths.append(asset["file_path"])
        profile("asset_handoff", time.monotonic() - handoff_started)
        if not isinstance(project, dict):
            raise ValueError("The task has no project snapshot.")
        project = dict(project)
        manifest = dict(project.get("manifest") or {})
        original_images = manifest.get("reference_image_paths") or []
        if original_images and len(image_paths) != len(original_images):
            raise ValueError("Reference images must be included as scoped media assets.")
        manifest["reference_image_paths"] = image_paths
        project.update(manifest=manifest, status="draft")
        from tara.scene_speech import prepare_scene_speech
        project = prepare_scene_speech(project)
        from tara.video import prepare_prop_continuity
        project = prepare_prop_continuity(project)
        manifest = project["manifest"]
        expected_frames = task["target"]["end_frame_exclusive"]
        if video_output_frame_count(float(project["target_duration"]), int(project["frame_rate"])) != expected_frames:
            raise ValueError("The project frame count does not match the frozen task.")
        local_settings = dict(settings)
        local_settings["model_capabilities"] = {
            **(settings.get("model_capabilities") or {}), "video_generation": "ltx25_mlx_q8"
        }
        output = Path(_broker("artifact_prepare", scope)["output_path"])
        def check_cancel():
            if cancelled.is_set() or lost.is_set() or time.monotonic() - heartbeat_state[0] > 20:
                raise InterruptedError

        def run_conform(command):
            with tempfile.TemporaryFile() as errors:
                worker = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                          stderr=errors, start_new_session=True)
                try:
                    while worker.poll() is None:
                        check_cancel()
                        cancelled.wait(0.2)
                    check_cancel()
                    if worker.returncode:
                        errors.seek(0)
                        raise subprocess.CalledProcessError(worker.returncode, command, stderr=errors.read()[-1000:])
                finally:
                    _stop_process(worker)

        from tara.scene_speech import prepare_speech_timeline, uses_scene_speech
        if uses_scene_speech(manifest):
            from types import SimpleNamespace
            speech_temp = tempfile.TemporaryDirectory(prefix="tara-parallel-speech-")
            project = prepare_speech_timeline(project, Path(speech_temp.name) / "timed", run_conform,
                                              SimpleNamespace(**local_settings))
            manifest = project["manifest"]
        scene_policy = (policy or {}).get("scene_execution")
        if isinstance(scene_policy, dict) and scene_policy.get("mode") == "qualified_scenes":
            from tara.scene_rendering import render_qualified_scenes
            def scene_progress(operation, percent):
                request_storage_operation("parallel", "progress", {
                    **scope, "operation": operation, "percent": percent})
            render_qualified_scenes(project, local_settings, scene_policy, output,
                                    check_cancel, _stop_process, scene_progress, profile, telemetry, gpu_report)
        else:
            from tara.scene_speech import uses_scene_speech, scene_speech
            speech_mix = None
            if uses_scene_speech(manifest):
                from types import SimpleNamespace
                from tara.character_video import _A2V_WITH_AUDIO_CONTEXT
                if speech_temp is None:
                    speech_temp = tempfile.TemporaryDirectory(prefix="tara-parallel-speech-")
                guide, speech_mix = scene_speech(manifest, float(project["target_duration"]),
                    Path(speech_temp.name), run_conform, SimpleNamespace(**local_settings))
                project = {**project, "manifest": {**manifest, "separate_scene_speech": True}}
            command = video_generation_command(local_settings, project, output)
            if speech_mix:
                command = [arg for arg in command if arg != "--no-audio"]
                if guide:
                    command[1] = "a2v"
                    command = [str(Path(command[0]).with_name("python")), "-c",
                               _A2V_WITH_AUDIO_CONTEXT, *command[1:], "--audio", str(guide)]
                else:
                    command.append("--no-audio")
            command, gpu_path = telemetry.wrap(command)
            check_cancel()
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, start_new_session=True)
            progress = [0.0]
            render_detail = [None]
            def read_output():
                from tara.render_profile import render_phase_sample
                pending = b""
                assert process.stdout is not None
                with process.stdout:
                    for chunk in iter(lambda: os.read(process.stdout.fileno(), 4096), b""):
                        parts = re.split(rb"[\r\n]", pending + chunk)
                        pending = parts.pop()[-4096:]
                        for line in parts:
                            sample = render_phase_sample(line.decode("utf-8", errors="replace"))
                            if sample:
                                profile(*sample)
                            clean = re.sub(rb"\x1b\[[0-?]*[ -/]*[@-~]", b"", line)
                            match = re.search(rb"Denoising[^\r\n]*?(\d{1,3}(?:\.\d+)?)%\|", clean, re.I)
                            steps = re.search(rb"Denoising[^\r\n]*?\|\s*(\d+)/(\d+)", clean, re.I)
                            if steps and 0 <= int(steps.group(1)) <= int(steps.group(2)) and int(steps.group(2)) > 0:
                                render_detail[0] = {"kind": "render_estimate", "unit": "steps",
                                    "completed": int(steps.group(1)), "total": int(steps.group(2)),
                                    "start_frame": 0, "end_frame": expected_frames, "version": 1,
                                    "target_start_frame": 0, "target_end_frame": expected_frames}
                                progress[0] = max(progress[0], min(100.0, 100 * int(steps.group(1)) / int(steps.group(2))))
                            if match:
                                progress[0] = max(progress[0], min(95.0, float(match.group(1))))
                            elif line.strip():
                                log_event("ltx", "renderer_output", "line",
                                          run_id=run_id, task_id=task_id,
                                          text=line.decode("utf-8", errors="replace"))
                    if pending.strip():
                        log_event("ltx", "renderer_output", "line", run_id=run_id,
                                  task_id=task_id, text=pending.decode("utf-8", errors="replace"))
            reader = threading.Thread(target=read_output, daemon=True, name="tara-render-output")
            reader.start()
            while process.poll() is None:
                report(progress[0], render_detail[0])
                gpu_report(telemetry.sample([gpu_path]))
                check_cancel()
                cancelled.wait(0.25)
            reader.join(timeout=5)
            if process.returncode != 0:
                raise RuntimeError("LTX-2.5 did not produce a candidate.")
            from tara.video_tracks import conform_video_length
            conform_video_length(output, expected_frames, int(project["frame_rate"]), run_command=run_conform,
                                 width=int(command[command.index("--width") + 1]),
                                 height=int(command[command.index("--height") + 1]))
            if speech_mix:
                staged = Path(speech_temp.name) / "speech-video.mp4"
                run_conform(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(output),
                             "-i", str(speech_mix), "-map", "0:v:0", "-map", "1:a:0",
                             "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                             "-movflags", "+faststart", str(staged)])
                shutil.copyfile(staged, output)
        if not output.is_file() or output.stat().st_size == 0:
            raise RuntimeError("LTX-2.5 did not produce a candidate.")
        if cancelled.is_set() or lost.is_set():
            raise InterruptedError
        reference = _broker("artifact_commit", scope)["asset_ref"]
        result = {
            "schema_version": 1, "run_id": run_id, "task_id": task_id,
            "lease_id": lease_id, "lease_token": token, "idempotency_key": task["idempotency_key"],
            "plan_ref": task["plan_ref"], "status": "succeeded",
            "started_at_unix_seconds": started, "finished_at_unix_seconds": int(time.time()),
            "covered_range": {key: task["target"][key] for key in ("start_frame", "end_frame_exclusive")},
            "output_refs": [reference],
        }
        _broker("result_submit", result)
        return {"status": "succeeded", "output_refs": [reference]}
    except InterruptedError:
        log_exception("parallel_video", "execute_render:except:232")
        _stop_process(process)
        parallel_lease_action("stop_ack", lease_id, token)
        return {"status": "cancelled"}
    except Exception:
        log_exception("parallel_video", "execute_render:except:236")
        _stop_process(process)
        if output is not None:
            output.unlink(missing_ok=True)

        if not cancelled.is_set() and not lost.is_set():
            failure = {
                "schema_version": 1, "run_id": run_id, "task_id": task_id,
                "lease_id": lease_id, "lease_token": token, "idempotency_key": task["idempotency_key"],
                "plan_ref": task["plan_ref"], "status": "failed",
                "started_at_unix_seconds": started, "finished_at_unix_seconds": int(time.time()),
                "error": {"code": "ltx_render_failed", "retryable": False},
            }
            request_storage_operation("parallel", "result_submit", failure)
        raise
    finally:
        finished.set()
        _stop_process(process)
        telemetry.close()
        if speech_temp:
            speech_temp.cleanup()
        if output is not None:
            output.unlink(missing_ok=True)


@trace_operation
def execute_review(payload: dict, settings, cancelled: threading.Event) -> dict:
    """Review the leased render without modifying or publishing its candidate."""
    from tara.video_review import PROMPT_MATCH_THRESHOLD, review_video_file, review_coverage_complete, transition_passes_approval

    task, lease = payload.get("task"), payload.get("lease")
    if not isinstance(task, dict) or not isinstance(lease, dict) or task.get("kind") != "review_full_clip":
        raise ValueError("Invalid parallel review task.")
    run_id, task_id = task["run_id"], task["task_id"]
    lease_id, token = lease["lease_id"], lease["token"]
    scope = {"run_id": run_id, "task_id": task_id, "lease_id": lease_id, "token": token}
    started = int(time.time())
    report = _progress_reporter(scope)
    finished, lost = threading.Event(), threading.Event()
    heartbeat_at = [time.monotonic()]
    work = None
    output = None
    progress_scale = [1.0]
    failure_stage = "inputs"

    def heartbeat():
        while not finished.is_set():
            response = parallel_lease_action("heartbeat", lease_id, token)
            if not response.get("ok") or response.get("status") != "active":
                lost.set()
                return
            heartbeat_at[0] = time.monotonic()
            finished.wait(8)

    def check_cancel(_message=None):
        if cancelled.is_set() or lost.is_set() or time.monotonic() - heartbeat_at[0] > 20:
            raise InterruptedError
        if isinstance(_message, str):
            match = re.search(r"video frames\s+(\d+)/(\d+)", _message, re.I)
            if match and int(match.group(2)):
                report(progress_scale[0] * 100 * int(match.group(1)) / int(match.group(2)))

    def stage(operation, attempt, percent, measurement=None):
        request_storage_operation("parallel", "progress", {
            **scope, "operation": operation, "attempt": attempt, "percent": int(percent),
            "review_measurement": measurement or {}})

    threading.Thread(target=heartbeat, daemon=True, name="tara-review-heartbeat").start()
    try:
        project = policy = output_policy = None
        image_paths = []
        for reference in task.get("input_refs", []):
            check_cancel()
            asset = request_parallel_task_asset(run_id, task_id, reference["asset_id"], reference["content_hash"], lease_id, token)
            if not asset.get("ok"):
                raise RuntimeError("A review input could not be resolved.")
            content = asset.get("content")
            if isinstance(content, dict) and content.get("kind") == "project_snapshot":
                project = content.get("project")
            elif isinstance(content, dict) and content.get("kind") == "review_policy":
                policy = content
            elif isinstance(content, dict) and content.get("kind") == "output_policy":
                output_policy = content
            if asset.get("file_path") and (asset.get("media") or {}).get("kind") == "image":
                image_paths.append(asset["file_path"])
        if not isinstance(project, dict) or not isinstance(policy, dict):
            raise ValueError("The frozen review inputs are incomplete.")
        threshold = policy.get("approval_percent")
        model = policy.get("model")
        if isinstance(threshold, bool) or not isinstance(threshold, int) or not 0 <= threshold <= 100:
            raise ValueError("The frozen review policy is invalid.")
        if isinstance(model, str) and model.startswith("ollama:"):
            model = model.split(":", 1)[1]
            host = settings.ollama_host
        elif isinstance(model, str) and model.startswith("llama.cpp:"):
            host = str(settings.data.get("llama_cpp_host") or "http://127.0.0.1:11435")
        else:
            model, host = "", ""
        failure_stage = "candidate"
        candidate = _broker("dependency_candidate", scope)
        check_cancel()
        source = Path(candidate["file_path"])
        attempts = policy.get("max_attempts", 1)
        if isinstance(attempts, bool) or not isinstance(attempts, int) or not 1 <= attempts <= 10:
            raise ValueError("The frozen retake limit is invalid.")
        progress_scale[0] = 0.65 if attempts > 1 else 1.0
        review_percent = [0.0]
        def review_progress(message=None):
            check_cancel(message)
            if isinstance(message, str):
                match = re.search(r"(?:video frames|key moments:)\s+(\d+)/(\d+)", message, re.I)
                if match and int(match.group(2)):
                    review_percent[0] = max(review_percent[0], progress_scale[0] * 100 * int(match.group(1)) / int(match.group(2)))

        def review_schedule(mode, measurement):
            stage(mode, 0, review_percent[0], measurement)

        failure_stage = "review"
        review_available = True
        scene_policy = (output_policy or {}).get("scene_execution") or {}
        seam_frames = ([int(s["start_frame"]) for s in scene_policy["scene_schedule"][1:]]
                       if scene_policy.get("mode") == "qualified_scenes" else [])
        try:
            if not model:
                raise ValueError("No local reviewer is configured.")
            review = review_video_file(source, project["prompt"], model, host,
                                       review_progress, threshold, video_cast_context(project),
                                       visual_style=(project.get("manifest") or {}).get("visual_style"),
                                       parallel_review=True, on_schedule=review_schedule, check_cancel=check_cancel,
                                       video_type=rule_type_for_manifest(project.get("manifest") or {}),
                                       seam_frames=seam_frames,
                                       story_plan=(project.get("manifest") or {}).get("story_plan"), review_mode="targeted",
                                       on_detail=lambda d: stage("review", 0, int(progress_scale[0] * 100 * d["completed"] / max(1, d["total"])),
                                                                 {"frame_detail": {**d, "version": 1, "kind": "review"}}))
        except InterruptedError:
            log_exception("parallel_video", "execute_review:except:357")
            raise
        except Exception:
            log_exception("parallel_video", "execute_review:except:359")
            check_cancel()
            review_available = False
            review = {"score": 0, "prompt_match_score": 0, "status": "attention",
                      "frames_checked": 0, "transitions_checked": 0, "transitions": [], "repair_windows": []}
        check_cancel()
        work = tempfile.TemporaryDirectory(prefix="tara-retakes-")
        adjustments = []
        best_path, used = source, 0
        if review_available:
            try:
                best_path, review, used = _repair_reviewed_clip(
                    source, review, project, settings.data, model, host, threshold,
                    attempts, Path(work.name), check_cancel, stage, adjustments, seam_frames,
                )
            except InterruptedError:
                log_exception("parallel_video", "execute_review:except:374")
                raise
            except Exception:
                log_exception("parallel_video", "execute_review:except:376")
                check_cancel()
                adjustments.clear()
        check_cancel()
        continuity = None
        seam_history = []
        scene_policy = (output_policy or {}).get("scene_execution") or {}
        if scene_policy.get("mode") == "qualified_scenes":
            from tara.scene_continuity import boundary_summary_from_review
            continuity = boundary_summary_from_review(review, scene_policy["scene_schedule"], threshold)
            if not continuity["passed"]:
                review = {**review, "status": "attention", "score": min(review["score"], continuity["score"])}
        check_cancel()
        frames = review.get("frame_count", review.get("frames_checked", 0))
        expected = task["target"]["end_frame_exclusive"] - task["target"]["start_frame"]
        if review_available and (frames != expected or not review_coverage_complete(review)):
            review_available = False
            review = {"score": 0, "prompt_match_score": 0, "status": "attention",
                      "frames_checked": 0, "transitions_checked": 0, "transitions": [], "repair_windows": []}
        frames = expected
        rows = review.get("transitions") or []
        approved = (review_available and review.get("status") == "passed" and review["score"] >= threshold
                    and review["prompt_match_score"] >= threshold and review_coverage_complete(review)
                    and all(transition_passes_approval(row, threshold) for row in rows))
        result = {"schema_version": 1, "run_id": run_id, "task_id": task_id,
                  "lease_id": lease_id, "lease_token": token, "idempotency_key": task["idempotency_key"],
                  "plan_ref": task["plan_ref"], "status": "succeeded", "started_at_unix_seconds": started,
                  "finished_at_unix_seconds": int(time.time()),
                  "review": {"score": review["score"], "prompt_match_score": review["prompt_match_score"],
                             "approval_percent": threshold, "prompt_match_threshold": threshold,
                             "review_mode": review.get("review_mode", "full"),
                             "planned_pairs": len(review.get("planned_pair_indices") or []),
                             "object_provenance_status": review.get("object_provenance_status"),
                             "transitions_checked": review["transitions_checked"], "review_available": review_available, "approved": approved,
                             # Honest status: a down reviewer is
                             # "unavailable", not merely "attention";
                             # the export gate blocks on it.
                             "status": "passed" if approved else "attention" if review_available else "unavailable"},
                  "repair": {"attempts": used, "seam_history": seam_history, "adjusted_ranges": adjustments, "unresolved_ranges": ([{"start": 0, "end": frames}] if not review_available else []) + [
                      {"start": w["start_pixel_frame"], "end": w["end_pixel_frame"]}
                      for w in review.get("repair_windows", [])] + [
                      {"start": r["frame"], "end": min(frames, r["frame"] + 2)}
                      for r in review.get("anomalies", []) if r.get("review_confirmation") == "uncertain"] + [
                      {"start": max(0, s["frame"] - 1), "end": min(frames, s["frame"] + 1)}
                      for s in (continuity or {}).get("seams", []) if not s["passed"]]}}
        if continuity is not None:
            result["continuity"] = continuity
        if best_path != source:
            output = Path(_broker("artifact_prepare", scope)["output_path"])
            shutil.copyfile(best_path, output)
            check_cancel()
            result["output_refs"] = [_broker("artifact_commit", scope)["asset_ref"]]
        failure_stage = "submit"
        _broker("result_submit", result)
        return {"status": "succeeded", "approved": approved}
    except InterruptedError:
        log_exception("parallel_video", "execute_review:except:447")
        parallel_lease_action("stop_ack", lease_id, token)
        return {"status": "cancelled"}
    except Exception as exc:
        log_exception("parallel_video", "execute_review:except:450")
        if not cancelled.is_set() and not lost.is_set():
            detail = getattr(exc, "broker_code", None) or type(exc).__name__.lower()
            code = f"parallel_review_{failure_stage}_{detail}"[:100]
            request_storage_operation("parallel", "result_submit", {
                "schema_version": 1, "run_id": run_id, "task_id": task_id, "lease_id": lease_id,
                "lease_token": token, "idempotency_key": task["idempotency_key"], "plan_ref": task["plan_ref"],
                "status": "failed", "started_at_unix_seconds": started, "finished_at_unix_seconds": int(time.time()),
                "error": {"code": code, "retryable": False},
            })
        raise
    finally:
        finished.set()
        if output is not None:
            output.unlink(missing_ok=True)
        if work is not None:
            work.cleanup()


def _repair_reviewed_clip(source, review, project, settings, model, host, threshold,
                          max_attempts, work, check_cancel, stage, adjustments, seam_frames=None):
    """Score each version once; every retake starts from the original clip."""
    from tara.video import video_retake_command, video_cast_context, _ltx_scene_description
    from tara.video_review import review_video_file, stitch_best_regions
    from tara.video_versions import select_scored_versions

    local = {**settings, "model_capabilities": {
        **(settings.get("model_capabilities") or {}), "video_generation": "ltx25_mlx_q8"}}
    cast = video_cast_context(project)
    original = review

    def generate(base, window, version):
        check_cancel()
        start = int(window["start_pixel_frame"])
        output = work / f"retake-{start}-{version}.mp4"
        evidence = "; ".join(str(e) for e in window.get("evidence", [])[:8])[:1800]
        directive = (
            "Never render subtitles, captions, dialogue or narration text into frames. "
            "Preserve the original cast, clothing, setting, props and camera continuity. "
            "Repair only this temporal window. Review evidence: " + evidence + "\n\n"
        )
        from tara.video_rules import rule_type_for_manifest
        from tara.scene_speech import visual_only_prompt
        scene = _ltx_scene_description(project, project.get("manifest") or {})
        command = video_retake_command(local, base, int(window["start_frame"]), int(window["end_frame"]),
                                       directive + visual_only_prompt(scene or project["prompt"],
                                           project.get("manifest") or {})[:20000 - len(directive)], output,
                                       rule_type_for_manifest(project.get("manifest") or {}))
        command.extend(["--seed", str(4100 + version)])
        stage("retake", version - 1, 65, {"frame_detail": {
            "kind": "retake", "unit": "frames", "completed": 0, "total": int(window["end_pixel_frame"]) - start,
            "start_frame": start, "end_frame": int(window["end_pixel_frame"]), "version": version,
            "target_start_frame": start, "target_end_frame": int(window["end_pixel_frame"])}})
        process = LoggedProcess(command, "video_retake")
        try:
            while process.poll() is None:
                check_cancel()
                time.sleep(0.25)
        finally:
            _stop_process(process)
        check_cancel()
        return output if process.returncode == 0 and output.is_file() and output.stat().st_size else None

    def score(path, window, baseline, version):
        from tara.video_versions import conform_retake
        conform_retake(path, baseline)
        check_cancel()
        start, end = int(window["start_pixel_frame"]), int(window["end_pixel_frame"])
        def progress(message):
            check_cancel()
            match = re.search(r"video frames\s+(\d+)/(\d+)", str(message), re.I)
            if match and int(match.group(2)):
                stage("recheck", 1, min(94, 65 + int(29 * int(match.group(1)) / int(match.group(2)))))
        def detail(data):
            percent = min(94, 65 + int(29 * data["completed"] / max(1, data["total"])))
            stage("recheck", version - 1, percent, {"frame_detail": {**data, "kind": "review",
                  "version": version, "target_start_frame": start, "target_end_frame": end}})
        stage("recheck", version - 1, 65, {"frame_detail": {"kind": "review", "unit": "pairs",
              "completed": 0, "total": 0, "start_frame": start, "end_frame": end, "version": version,
              "target_start_frame": start, "target_end_frame": end}})
        return review_video_file(path, project["prompt"], model, host, progress, threshold, cast,
                                 [(start, end)], baseline, seam_frames=seam_frames, original_video=source,
                                 visual_style=(project.get("manifest") or {}).get("visual_style"),
                                 story_plan=(project.get("manifest") or {}).get("story_plan"),
                                 video_type=rule_type_for_manifest(project.get("manifest") or {}),
                                 on_detail=detail)

    selected, regions, history, used = select_scored_versions(
        source, original, threshold, max_attempts, generate, score, check_cancel)
    selected["version_selection"] = history
    if not regions:
        return source, selected, used
    check_cancel()
    assembled = work / "selected-versions.mp4"
    resolution = original["resolution"]
    stitch_best_regions(source, regions, assembled, original.get("frame_count", original["frames_checked"]), original["frame_rate"],
                        resolution["width"], resolution["height"])
    check_cancel()
    adjustments.extend({"start": r["start_pixel_frame"], "end": r["end_pixel_frame"]} for r in regions)
    # The chosen scores describe the selected source versions; assembly does not score again.
    return assembled, selected, used


def _parallel_degraded(speech_review: dict, soundscape: dict) -> list[str]:
    """Subsystems that did not verify, named for the export record."""
    degraded = []
    if (soundscape or {}).get("status") in {"unverified", "unavailable"}:
        degraded.append(f"soundscape:{soundscape['status']}")
    if (speech_review or {}).get("status") in {
            "unavailable", "timing_mismatch", "duplicate", "extraneous"}:
        degraded.append(f"speech_review:{speech_review['status']}")
    return degraded


def _parallel_export_gate(candidate_review, text_check: dict,
                          output_path, degraded: list[str]) -> dict:
    """Run the real fail-closed export gate for a parallel export.

    The visual review comes from the dependency candidate; the
    pixel-text check ran on this finished output just now, so the
    combined record is bound to this output at this time. A missing or
    unavailable candidate review blocks — no fabricated "allowed"
    record is ever produced.
    """
    from tara.video_export_gate import bind_review_to_output, evaluate_export_gate
    candidate = candidate_review if isinstance(candidate_review, dict) else {}
    status = str(candidate.get("status") or "")
    if candidate.get("review_available") is False or status not in {
            "passed", "repaired", "attention"}:
        status = "unavailable"
    review = bind_review_to_output({
        "status": status,
        "score": candidate.get("score"),
        "review_available": candidate.get("review_available"),
        "pixel_text_check": text_check,
        "burned_subtitles_detected": False,
        "degraded": list(degraded),
    }, str(output_path))
    return evaluate_export_gate(review, output_path=str(output_path))


@trace_operation
def execute_export(payload: dict, cancelled: threading.Event) -> dict:
    """Export the best available playable clip and retain quality findings."""
    from tara.video import build_subtitle_track, subtitle_track_score
    from tara.video_tracks import ensure_selectable_tracks, score_video_audio

    task, lease = payload.get("task"), payload.get("lease")
    if not isinstance(task, dict) or not isinstance(lease, dict) or task.get("kind") != "finalize_export":
        raise ValueError("Invalid parallel export task.")
    run_id, task_id = task["run_id"], task["task_id"]
    lease_id, token = lease["lease_id"], lease["token"]
    scope = {"run_id": run_id, "task_id": task_id, "lease_id": lease_id, "token": token}
    started = int(time.time())
    report = _progress_reporter(scope)
    finished, lost = threading.Event(), threading.Event()
    heartbeat_at = [time.monotonic()]
    output = None

    def heartbeat():
        while not finished.is_set():
            response = parallel_lease_action("heartbeat", lease_id, token)
            if not response.get("ok") or response.get("status") != "active":
                lost.set()
                return
            heartbeat_at[0] = time.monotonic()
            finished.wait(8)

    def check_cancel():
        if cancelled.is_set() or lost.is_set() or time.monotonic() - heartbeat_at[0] > 20:
            raise InterruptedError

    threading.Thread(target=heartbeat, daemon=True, name="tara-export-heartbeat").start()
    try:
        project = None
        for ref in task.get("input_refs", []):
            check_cancel()
            asset = request_parallel_task_asset(run_id, task_id, ref["asset_id"], ref["content_hash"], lease_id, token)
            if not asset.get("ok"):
                raise RuntimeError("An export input could not be resolved.")
            content = asset.get("content")
            if isinstance(content, dict) and content.get("kind") == "project_snapshot":
                project = content.get("project")
        if not isinstance(project, dict):
            raise ValueError("The frozen export project is missing.")
        candidate = _broker("dependency_candidate", scope)
        # Fail closed when the broker surfaces the dependency review:
        # a down reviewer must not export. (When the broker does not
        # surface it, dependency ordering in Rust is the control; the
        # pixel-text check below still gates this export.)
        candidate_review = candidate.get("review") if isinstance(candidate, dict) else None
        if isinstance(candidate_review, dict) and (
                candidate_review.get("review_available") is False
                or candidate_review.get("status") == "unavailable"):
            raise ValueError(
                "Export blocked: visual review was unavailable for the "
                "reviewed candidate. Restore the local vision reviewer "
                "before exporting.")
        manifest = project.get("manifest") or {}
        from tara.service import _project_subtitles_enabled
        subtitles = _project_subtitles_enabled(project)
        track = build_subtitle_track(project) if subtitles else ""
        if "-->" not in track:
            track = ""
        from tara.video_rules import requested_video_audio
        audio_requested = requested_video_audio(manifest)
        output = Path(_broker("artifact_prepare", scope)["output_path"])
        check_cancel()
        report(10)
        shutil.copyfile(candidate["file_path"], output)
        check_cancel()
        from tara.video_speech_review import aligned_subtitles, repair_duplicate_speech, review_video_speech
        speech_review = review_video_speech(output, manifest, float(project["target_duration"]))
        speech_review = repair_duplicate_speech(output, manifest, float(project["target_duration"]), speech_review)
        from tara.stick_figure import is_stick_figure as _is_stick
        if speech_review["status"] == "mismatch" and not _is_stick(manifest):
            # Same rule as the direct path: spoken lines that do not
            # match the script block export; they are not an
            # "audio review unavailable" footnote on a saved clip.
            missing = speech_review.get("missing_lines") or []
            raise RuntimeError(
                "Export blocked: spoken lines do not match the script"
                + (": missing " + "; ".join(missing) if missing else "")
                + ". Regenerate the scene; the mismatched video was not saved.")
        if track and speech_review["status"] != "not_requested":
            track = aligned_subtitles(manifest, speech_review, float(project["target_duration"]))
        from tara.soundscape import mix_soundscape
        try:
            soundscape = mix_soundscape(output, manifest, float(project["target_duration"]), check_cancel=check_cancel)
        except InterruptedError:
            raise
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            log_exception("soundscape", "parallel_export_mix")
            soundscape = {"status": "unavailable", "reason": "Scene sound mixing failed."}
        report(40)
        # Subtitle-track failure fails the export directly. Dropping
        # requested subtitles and exporting anyway is a silent degraded
        # fallback; there is no user override recorded for it here.
        tracks = ensure_selectable_tracks(output, track or None, audio_requested)
        from tara.video_tracks import verify_video_export
        from tara.video_text_check import requested_apparel_text
        text_check = verify_video_export(output, subtitles, check_cancel,
                                         requested_apparel_text(manifest))
        if (text_check.get("status") != "clear"
                or text_check.get("stream_check", {}).get("status") != "clear"):
            from tara.video_text_check import VideoTextCheckError
            raise VideoTextCheckError(
                "The export could not be verified free of visible text and was not published.")
        check_cancel()
        report(75)
        audio_score, audio_review = score_video_audio(output, audio_requested or tracks["audio_source"] == "rendered")
        if soundscape["status"] in {"unverified", "unavailable"}:
            # Same format-aware verdict as the direct export path:
            # captions-only/music-only score at measured loudness in
            # range is a verified soundscape (Mac -14.46 LUFS defect:
            # this path never called the verdict at all).
            from tara.soundscape import export_soundscape_verdict
            _scenes = ((manifest.get("story_plan") or {})
                       .get("scenes") or [])
            _verdict = export_soundscape_verdict(
                manifest, _scenes, audio_review, speech_review)
            if _verdict["status"] == "verified":
                soundscape = {**soundscape, **_verdict}
                soundscape.pop("reason", None)
        if speech_review["status"] in {"unavailable", "mismatch", "timing_mismatch", "duplicate", "extraneous"}:
            audio_review["status"] = "unavailable"
        if soundscape["status"] in {"unverified", "unavailable"}:
            audio_review["status"] = "unavailable"
            audio_score = None
        check_cancel()
        degraded = _parallel_degraded(speech_review, soundscape)
        # Real gate, before committing the artifact: a missing/
        # unavailable candidate review or a non-clear text check
        # blocks here instead of being recorded as "allowed".
        export_gate = _parallel_export_gate(candidate_review, text_check,
                                            output, degraded)
        from tara.generation_record import build_generation_record
        committed = _broker("artifact_commit", scope)
        reference = committed["asset_ref"]
        result = {"schema_version": 1, "run_id": run_id, "task_id": task_id,
                  "lease_id": lease_id, "lease_token": token, "idempotency_key": task["idempotency_key"],
                  "plan_ref": task["plan_ref"], "status": "succeeded", "started_at_unix_seconds": started,
                  "finished_at_unix_seconds": int(time.time()), "output_refs": [reference],
                  "export": {"subtitle_track": track, "subtitle_source": tracks["subtitle_source"],
                             "pixel_text_check": text_check,
                             "export_gate": export_gate,
                             "degraded": degraded,
                             "generation_record": build_generation_record(prompt=project.get("prompt"), source="parallel_export", params={"target_duration": project.get("target_duration"), "frame_rate": project.get("frame_rate")}),
                             "audio_source": tracks["audio_source"], "audio_score": audio_score,
                             "soundscape": soundscape,
                             "audio_status": audio_review["status"],
                             "speech_status": speech_review["status"],
                             "subtitle_score": subtitle_track_score(project, track) if track and speech_review["status"] in {"verified", "timing_mismatch"} else None}}
        _broker("result_submit", result)
        # The project is already registered atomically. Index its exported
        # export for the media player without loading the whole video into RAM.
        try:
            from tara.media_library import register_generated_file
            path = Path(committed["file_path"])
            if not register_generated_file(path, path.name, "video"):
                raise RuntimeError("Media indexing unavailable.")
        except Exception as exc:
            log_exception("parallel_video", "execute_export:except:737")
            print(f"Tara parallel export indexing failed: {type(exc).__name__}", file=sys.stderr, flush=True)
        return {"status": "succeeded", "output_refs": [reference]}
    except InterruptedError:
        log_exception("parallel_video", "execute_export:except:740")
        parallel_lease_action("stop_ack", lease_id, token)
        return {"status": "cancelled"}
    except Exception:
        log_exception("parallel_video", "execute_export:except:743")
        if not cancelled.is_set() and not lost.is_set():
            request_storage_operation("parallel", "result_submit", {
                "schema_version": 1, "run_id": run_id, "task_id": task_id, "lease_id": lease_id,
                "lease_token": token, "idempotency_key": task["idempotency_key"], "plan_ref": task["plan_ref"],
                "status": "failed", "started_at_unix_seconds": started, "finished_at_unix_seconds": int(time.time()),
                "error": {"code": "parallel_export_failed", "retryable": False},
            })
        raise
    finally:
        finished.set()
        if output is not None:
            output.unlink(missing_ok=True)
