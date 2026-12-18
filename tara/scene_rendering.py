"""Render qualified scenes and join them with one verified continuous audio source."""

from __future__ import annotations

from tara.diagnostics import LoggedProcess, log_exception

import math
import subprocess
import tempfile
import time
from pathlib import Path

from tara.scene_assembly import assemble_scene_clips
from tara.scene_audio import scene_audio_plan, verify_continuous_audio
from tara.video import video_frame_count, video_output_frame_count, video_generation_command
from tara.video_review import _review_memory_snapshot


def render_qualified_scenes(project, settings, policy, output, check_cancel, stop_process, progress,
                            profile=None, telemetry=None, gpu_report=None):
    from tara.mlx_telemetry import gpu_has_headroom
    """Bound concurrency by live memory; a failed parallel render gets one serial retry."""
    manifest = project.get("manifest") or {}
    story = manifest.get("story_plan") or {}
    schedule = policy.get("scene_schedule") or []
    peak = policy.get("observed_render_delta_bytes")
    references = manifest.get("reference_image_paths") or []
    audio_plan = scene_audio_plan(project)
    if (policy.get("version") != 1 or policy.get("mode") != "qualified_scenes"
        or not isinstance(peak, int) or peak <= 0 or len(schedule) < 2 or not references
        or audio_plan != policy.get("audio_plan")
        or audio_plan["mode"] not in ("none", "continuous_narration", "continuous_ambience")):
        raise ValueError("The frozen scene execution policy is invalid.")
    fps = int(project["frame_rate"])
    frames = video_output_frame_count(float(project["target_duration"]), fps)
    scenes = story.get("scenes") or []
    shots = {str(shot.get("id")): shot for shot in story.get("shots", []) if isinstance(shot, dict)}
    if len(scenes) != len(schedule):
        raise ValueError("The frozen scene schedule does not match the story.")
    cursor = 0
    for index, row in enumerate(schedule):
        start, end = row["start_frame"], row["end_frame_exclusive"]
        if (row["scene_id"] != f"scene-{index + 1}" or start != cursor or not start < end <= frames
            or not scenes[index].get("shot_ids") or any(str(i) not in shots for i in scenes[index]["shot_ids"])):
            raise ValueError("The frozen scene ranges or shots are invalid.")
        cursor = end
    if cursor != frames:
        raise ValueError("The frozen scenes do not cover the video.")

    with tempfile.TemporaryDirectory(prefix="tara-scenes-") as directory:
        root = Path(directory)
        commands, paths = [], []
        width = height = None
        for index, row in enumerate(schedule):
            needed = row["end_frame_exclusive"] - row["start_frame"]
            duration = max(1.0, math.ceil(max(0, needed - 1) / 8) * 8 / fps)
            if video_frame_count(duration, fps) < needed:
                duration += 8 / fps
            if duration > 30 or video_frame_count(duration, fps) < needed:
                raise ValueError("A scene exceeds the local renderer's supported duration.")
            scene = scenes[index]
            selected = [dict(shots[str(i)]) for i in scene["shot_ids"]]
            scene_start = float(scene["start_seconds"])
            for shot in selected:
                shot["start_seconds"] = float(shot["start_seconds"]) - scene_start
                shot["end_seconds"] = float(shot["end_seconds"]) - scene_start
            description = "\n".join(" · ".join(str(shot.get(key) or "") for key in
                ("action", "staging", "camera", "lighting")) for shot in selected)
            if not description.strip(" ·\n"):
                raise ValueError("A scene has no visual instructions.")
            local_scene = {**scene, "start_seconds": 0, "end_seconds": duration}
            local_manifest = {**manifest, "source_brief": "", "reference_image_paths": references,
                "story_plan": {**story, "scenes": [local_scene], "shots": selected}}
            prompt = ("Preserve character identity and clothing from the references. Use the setting, mood, "
                      "lighting, framing and actions specified for this scene. References do not define the opening pose. "
                      "Continue the story consistently. Depict only this scene's actions. No on-screen text.\n"
                      f"Scene: {scene.get('title') or index + 1}\n{description}")
            clip = {**project, "target_duration": duration, "prompt": prompt, "manifest": local_manifest}
            path = root / f"scene-{index}.mp4"
            command = video_generation_command(settings, clip, path)
            width = int(command[command.index("--width") + 1])
            height = int(command[command.index("--height") + 1])
            if "--no-audio" not in command:
                command.append("--no-audio")
            command.extend(["--seed", str(4100 + index)])
            commands.append(command)
            paths.append(path)

        active, pending, completed = {}, list(range(len(schedule))), set()
        gpu_paths, launched = {}, {}
        gpu_peak = int(policy.get("observed_gpu_peak_bytes") or 0)
        parallel_attempts, serial_retries = set(), set()
        last_sample = float("-inf")
        memory = None
        last_mode = None

        def notify(mode):
            nonlocal last_mode
            if (mode, len(completed)) != last_mode:
                progress(mode, int(100 * len(completed) / len(schedule)))
                last_mode = (mode, len(completed))

        def launch(index):
            check_cancel()
            paths[index].unlink(missing_ok=True)
            command, gpu_paths[index] = telemetry.wrap(commands[index]) if telemetry else (commands[index], None)
            active[index] = LoggedProcess(command, f"scene_render_{index + 1}", on_phase=profile)
            launched[index] = time.monotonic()

        try:
            while pending or active:
                check_cancel()
                now = time.monotonic()
                if now - last_sample >= 2:
                    memory = _review_memory_snapshot()
                    last_sample = now
                gpu = telemetry.sample([gpu_paths.get(i) for i in active]) if telemetry and active else None
                if gpu_report:
                    gpu_report(gpu)
                gpu_pressure = (gpu is not None and not gpu_has_headroom(gpu)) or (
                    gpu is None and len(active) == 2 and now - max(launched[i] for i in active) > 8)
                if len(active) == 2 and (gpu_pressure or
                    (memory and memory[1] < max(2 * 1024**3, memory[0] // 10))):
                    newest = next(reversed(active))
                    stop_process(active.pop(newest))
                    serial_retries.add(newest)
                    pending.insert(0, newest)
                for index, process in list(active.items()):
                    code = process.poll()
                    if code is None:
                        continue
                    del active[index]
                    if code == 0 and paths[index].is_file() and paths[index].stat().st_size:
                        completed.add(index)
                        observed = telemetry.sample([gpu_paths.get(index)], fresh=False) if telemetry else None
                        if observed:
                            gpu_peak = max(gpu_peak, observed["peak_bytes"] + observed["cache_bytes"])
                    elif index in parallel_attempts and index not in serial_retries:
                        serial_retries.add(index)
                        pending.insert(0, index)
                    else:
                        raise RuntimeError(f"Scene {index + 1} could not be rendered.")
                if pending and not active:
                    launch(pending.pop(0))
                if (pending and len(active) == 1 and pending[0] not in serial_retries and memory
                    and memory[1] >= peak * 1.35 + max(4 * 1024**3, memory[0] // 5)
                    and gpu_peak > 0 and gpu_has_headroom(gpu, gpu_peak)):
                    index = pending.pop(0)
                    parallel_attempts.update(active)
                    parallel_attempts.add(index)
                    launch(index)
                    # Require a fresh sample before considering another admission.
                    memory = None
                if active:
                    notify("render_parallel" if len(active) > 1 else "render_serial")
                time.sleep(0.25)

            def run_command(command):
                process = LoggedProcess(command, "scene_audio_or_assembly", on_phase=profile)
                try:
                    while process.poll() is None:
                        check_cancel()
                        time.sleep(0.25)
                    if process.returncode:
                        raise RuntimeError("A scene rendering or assembly operation failed.")
                finally:
                    stop_process(process)
            audio_source = None
            if audio_plan["mode"] != "none":
                notify("render_audio")
                audio_source = root / "continuous-audio.mp4"
                cues = story.get("narration") or []
                import json
                audio_prompt = ("Generate one continuous audio performance for the full story. "
                    "The video track will be discarded. Preserve the requested audio style. ")
                if audio_plan["mode"] == "continuous_narration":
                    audio_prompt += ("Speak exactly these off-screen narrator lines once, in order, at the specified times: "
                                     + json.dumps(cues, ensure_ascii=False) + ". ")
                else:
                    audio_prompt += "Produce only the requested ambience, with no speech or music. "
                audio_prompt += "Story and voice direction: " + str(project.get("prompt") or "")[:12000]
                audio_project = {**project, "prompt": audio_prompt}
                try:
                    run_command(video_generation_command(settings, audio_project, audio_source))
                    verification = verify_continuous_audio(audio_source, audio_plan, cues, check_cancel)
                    if not verification["technical_pass"]:
                        audio_source = None
                except InterruptedError:
                    log_exception("scene_rendering", "render_qualified_scenes:except:165")
                    raise
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
                    log_exception("scene_rendering", "render_qualified_scenes:except:167")
                    check_cancel()
                    audio_source = None
            notify("render_assemble")
            ranges = [{"path": path, "start_frame": row["start_frame"],
                       "end_frame_exclusive": row["end_frame_exclusive"]} for path, row in zip(paths, schedule)]
            try:
                assemble_scene_clips(ranges, output, frames, fps, width, height,
                    audio_required=False, audio_source=audio_source, run_command=run_command)
            except ValueError:
                log_exception("scene_rendering", "render_qualified_scenes:except:176")
                if audio_source is None:
                    raise
                check_cancel()
                assemble_scene_clips(ranges, output, frames, fps, width, height,
                    audio_required=False, audio_source=None, run_command=run_command)
            progress("render", 100)
        finally:
            for process in active.values():
                stop_process(process)
