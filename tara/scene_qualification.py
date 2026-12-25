"""Isolated, user initiated LTX scene concurrency probe. Never publishes clips."""

from __future__ import annotations

from tara.diagnostics import log_exception

import subprocess
import tempfile
import time
import os
import re
import threading
from pathlib import Path

from tara.parallel_video import _stop_process
from tara.video import video_cast_context, video_generation_command
from tara.video_review import _review_memory_snapshot, review_video_file, transition_passes_approval
from tara.video_rules import rule_type_for_manifest
from tara.scene_assembly import assemble_scene_clips
from tara.mlx_telemetry import MlxTelemetry, gpu_has_headroom


def qualify_scene_generation(project, settings, cancelled, on_progress=None, benchmark=None):
    from tara.video import available_ollama_model_info, capability_model_catalog

    def check():
        if cancelled.is_set():
            raise InterruptedError("Scene qualification cancelled.")

    started = time.monotonic()
    phase = [0, "Preparing scene qualification", started]
    durations = {}
    last_update = [float("-inf")]
    review_prior = [None]
    layout = [3, 5]  # first review index, total phases
    phase_ids = [0, 1, 2, 3, 4]
    cached_serial = benchmark.get("serial_seconds") if isinstance(benchmark, dict) else None
    cached_peak = benchmark.get("observed_render_delta_bytes") if isinstance(benchmark, dict) else None
    cached_gpu_peak = benchmark.get("observed_gpu_peak_bytes") if isinstance(benchmark, dict) else None
    cached_gpu_limit = benchmark.get("gpu_recommended_bytes") if isinstance(benchmark, dict) else None
    reuse = (isinstance(cached_serial, (float, int)) and cached_serial > 0
             and isinstance(cached_peak, int) and cached_peak > 0
             and isinstance(cached_gpu_peak, int) and cached_gpu_peak > 0
             and isinstance(cached_gpu_limit, int) and cached_gpu_limit > 0)
    last_gpu = [None]

    def update(fraction=0.0, force=False):
        if not on_progress:
            return
        now = time.monotonic()
        if not force and now - last_update[0] < 1:
            return
        last_update[0] = now
        index, label, since = phase
        fraction = max(0.0, min(1.0, fraction))
        elapsed = max(0.0, now - since)
        renders = [durations[i] for i in (0, 1) if i in durations]
        render_estimate = sum(renders) / len(renders) if renders else cached_serial / 2 if reuse else None
        if render_estimate is None and index < 3 and fraction >= 0.02 and elapsed > 0:
            render_estimate = elapsed / fraction / (1.2 if index == 2 else 1)
        review_estimate = durations.get(layout[0], review_prior[0])
        estimates = [render_estimate, render_estimate, render_estimate * 1.2 if render_estimate else None]
        if layout[0] == 4:
            estimates.append(render_estimate * 2 if render_estimate else None)
        estimates.extend([review_estimate, review_estimate])
        current = elapsed / fraction if fraction >= 0.02 and elapsed > 0 else estimates[index]
        future = [estimates[i] for i in phase_ids if i > index]
        remaining = None
        if current is not None and all(value is not None for value in future):
            if fraction < 1 and elapsed >= current:
                current = elapsed * 1.5
            remaining = round(max(0.0, current - elapsed) + sum(future))
            if fraction < 1:
                remaining = max(1, remaining)
        position = phase_ids.index(index)
        on_progress({"percent": min(100, int((position + fraction) * 100 / len(phase_ids))), "message": label,
                     "remaining_seconds": remaining, "elapsed_seconds": round(now - started)})

    def begin(index, label):
        phase[:] = [index, label, time.monotonic()]
        update(force=True)

    def finish():
        durations[phase[0]] = time.monotonic() - phase[2]
        update(1.0, force=True)

    def run(commands, track_render=False):
        telemetry = MlxTelemetry()
        gpu_paths = []
        last_gpu[0] = None
        processes = []
        fractions = []
        start = time.monotonic()
        before = _review_memory_snapshot()
        minimum = before[1] if before else None
        next_sample = start
        try:
            for command in commands:
                check()
                if track_render:
                    command, path = telemetry.wrap(command)
                    gpu_paths.append(path)
                process = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE if track_render else subprocess.DEVNULL,
                    stderr=subprocess.STDOUT if track_render else subprocess.DEVNULL, start_new_session=True)
                processes.append(process)
                slot = [0.0]
                fractions.append(slot)
                if track_render:
                    def drain(proc=process, value=slot):
                        pending = b""
                        with proc.stdout:
                            for chunk in iter(lambda: os.read(proc.stdout.fileno(), 4096), b""):
                                parts = re.split(rb"[\r\n]", pending + chunk)
                                pending = parts.pop()[-4096:]
                                for part in parts:
                                    match = re.search(rb"(\d{1,3}(?:\.\d+)?)%\|", part)
                                    if match:
                                        value[0] = max(value[0], min(0.95, float(match.group(1)) / 100))
                    threading.Thread(target=drain, daemon=True, name="tara-qualification-output").start()
            while any(process.poll() is None for process in processes):
                check()
                now = time.monotonic()
                update(sum(slot[0] for slot in fractions) / len(fractions) if track_render else 0.0)
                if now - start > 3600:
                    raise TimeoutError("Scene qualification exceeded its time limit.")
                if now >= next_sample:
                    if track_render and len(commands) > 1 and now - start > 8:
                        if not gpu_has_headroom(telemetry.sample(gpu_paths)):
                            return now - start, 0, False
                    sample = _review_memory_snapshot()
                    if sample:
                        minimum = min(minimum, sample[1]) if minimum is not None else sample[1]
                        if len(commands) > 1 and sample[1] < max(2 * 1024**3, sample[0] // 10):
                            return time.monotonic() - start, 0, False
                    next_sample = now + 2
                time.sleep(0.25)
            ok = all(process.returncode == 0 for process in processes)
            if track_render:
                last_gpu[0] = telemetry.sample(gpu_paths, fresh=False)
            delta = max(0, before[1] - minimum) if before and minimum is not None else 0
            return time.monotonic() - start, delta, ok
        finally:
            for process in processes:
                _stop_process(process)
            telemetry.close()

    check()
    update(force=True)
    manifest = dict(project.get("manifest") or {})
    story = manifest.get("story_plan") or {}
    scenes = story.get("scenes") or []
    shots = story.get("shots") or []
    if len(scenes) < 2:
        raise ValueError("Save a story with at least two scenes before qualifying.")
    catalog = capability_model_catalog(settings, available_ollama_model_info(settings))
    reviewer = next((c.get("selected") for c in catalog["capabilities"] if c["id"] == "video_quality_review"), "")
    if not isinstance(reviewer, str) or not reviewer.startswith(("ollama:", "llama.cpp:")):
        raise ValueError("Select a local vision reviewer before qualifying.")
    if reviewer.startswith("ollama:"):
        model, host = reviewer.split(":", 1)[1], settings.ollama_host
    else:
        model, host = reviewer, str(settings.data.get("llama_cpp_host") or "http://127.0.0.1:11435")
    threshold = int(catalog["review_approval_percent"])
    audio_requested = any(manifest.get(key) for key in ("narration_requested", "lip_synced_requested")) or any(
        isinstance(line, dict) and str(line.get("text") or "").strip() for line in story.get("dialogues", []))
    if audio_requested:
        layout[:] = [4, 6]
        phase_ids[:] = [0, 1, 2, 3, 4, 5]
    if reuse:
        phase_ids[:] = [i for i in phase_ids if i not in (0, 1, layout[0])]
    local = {**settings.data, "model_capabilities": {
        **(settings.data.get("model_capabilities") or {}), "video_generation": "ltx25_mlx_q8"}}
    fps = int(project["frame_rate"])
    # Short probes use the project's dimensions and the same shared cast/reference.
    duration = 2
    # A provisional review rate is replaced by the first measured review.
    from tara.video import video_frame_count
    total_frames = video_frame_count(duration * 2, fps)
    split = (total_frames + 1) // 2
    ranges = [(0, split), (split, total_frames)]
    review_prior[0] = max(1, (total_frames + 1) // 3) * 15.0
    selected = scenes[:2]
    descriptions, probe_shots, probe_scenes = [], [], []
    for index, scene in enumerate(selected):
        ids = {str(value) for value in scene.get("shot_ids", [])}
        relevant = [shot for shot in shots if str(shot.get("id")) in ids]
        if not relevant:
            raise ValueError("The first two scenes need saved shots.")
        description = "\n".join(
            " · ".join(str(shot.get(key) or "") for key in ("action", "staging", "camera", "lighting"))
            for shot in relevant
        )[:3000]
        descriptions.append(description)
        names = list(dict.fromkeys(name for shot in relevant for name in shot.get("characters", [])))
        shot_id = f"probe-shot-{index}"
        probe_shots.append({"id": shot_id, "characters": names, "start_seconds": 0, "end_seconds": duration})
        probe_scenes.append({"id": f"probe-scene-{index}", "title": str(scene.get("title") or f"Scene {index + 1}"),
                             "start_seconds": index * duration, "end_seconds": (index + 1) * duration,
                             "shot_ids": [shot_id]})
    shared_story = {**story, "shots": probe_shots, "scenes": probe_scenes}
    probe_manifest = {**manifest, "story_plan": shared_story, "source_brief": "",
                      "narration_requested": False, "lip_synced_requested": False,
                      "ambience_requested": False, "subtitles_requested": False}
    references = manifest.get("reference_image_paths") or []
    if isinstance(references, str):
        references = [references]
    # One common reference anchors both clips when available.
    probe_manifest["reference_image_paths"] = references[:1]
    cast = video_cast_context({**project, "manifest": probe_manifest})
    report = {"schema_version": 3, "status": "insufficient_headroom", "model": "ltx25_mlx_q8",
              "reviewer_model": reviewer, "approval_percent": threshold,
              "benchmark_reused": reuse,
              "scene_count": 2, "seconds_per_scene": duration, "audio_requested": audio_requested,
              "shared_reference": bool(references), "parallel_seconds": None, "serial_seconds": None,
              "serial_review_score": None, "parallel_review_score": None, "visual_pass": False,
              "audio_metrics_pass": None, "audio_semantics_verified": False, "lip_sync_verified": False,
              "production_enabled": False}
    from tara.scene_audio import scene_audio_plan, verify_continuous_audio
    audio_plan = scene_audio_plan(project)
    report["audio_strategy"] = audio_plan["mode"]
    report["narration_verified"] = False
    if audio_plan["mode"] == "unsupported_lip_sync" and manifest.get("lip_synced_requested"):
        # A single speaker probe provides evidence for diagnosis only. Mouth motion
        # correlation cannot establish phoneme alignment or authorize scene rendering.
        from tara.lip_sync import diagnose_lip_sync
        line = next((item for item in story.get("dialogues", []) if isinstance(item, dict)
                     and item.get("speaker") and 0 < len(str(item.get("text") or "").split()) <= 8), None)
        shot = next((item for item in shots if isinstance(item, dict) and line
                     and item.get("id") == line.get("shot_id")), None)
        memory = _review_memory_snapshot()
        if not line or not shot or not memory or memory[1] < max(4 * 1024**3, memory[0] // 5):
            report["status"] = "lip_sync_probe_unavailable"
            return report
        with tempfile.TemporaryDirectory(prefix="tara-lip-probe-") as tmp:
            output = Path(tmp) / "lip-probe.mp4"
            cue = {"time_seconds": 0.5, "speaker": line["speaker"], "text": line["text"]}
            sample_shot = {**shot, "start_seconds": 0, "end_seconds": 4, "dialogue": [cue]}
            sample_scene = {"id": "lip-probe", "title": "Speaker probe", "start_seconds": 0,
                            "end_seconds": 4, "shot_ids": [shot["id"]]}
            sample_story = {**story, "shots": [sample_shot], "scenes": [sample_scene],
                            "dialogues": [cue], "narration": []}
            sample_manifest = {**manifest, "story_plan": sample_story, "source_brief": "",
                               "narration_requested": False, "ambience_requested": False,
                               "reference_image_paths": (manifest.get("reference_image_paths") or [])[:1]}
            local = {**settings.data, "model_capabilities": {
                **(settings.data.get("model_capabilities") or {}), "video_generation": "ltx25_mlx_q8"}}
            sample_project = {**project, "status": "draft", "target_duration": 4, "manifest": sample_manifest,
                "prompt": f"Show {line['speaker']} speaking clearly on camera. "
                          "Keep the face visible and mouth motion synchronized with the audio guide."}
            from tara.scene_speech import scene_speech
            from tara.character_video import _A2V_WITH_AUDIO_CONTEXT
            def run_speech(command):
                _, _, ok = run([command])
                if not ok:
                    raise RuntimeError("Speech preparation failed.")
            guide, _ = scene_speech(sample_manifest, 4, Path(tmp) / "speech", run_speech, settings)
            if guide is None:
                report["status"] = "lip_sync_probe_unavailable"
                return report
            command = video_generation_command(local, sample_project, output)
            command = [arg for arg in command if arg != "--no-audio"]
            command[1] = "a2v"
            command = [str(Path(command[0]).with_name("python")), "-c", _A2V_WITH_AUDIO_CONTEXT,
                       *command[1:], "--audio", str(guide)]
            begin(0, "Rendering lip sync diagnostic")
            _, _, ok = run([command], track_render=True)
            if not ok or not output.is_file():
                report["status"] = "lip_sync_probe_unavailable"
                return report
            finish()
            begin(1, "Measuring mouth and audio timing")
            report["lip_sync_diagnostic"] = diagnose_lip_sync(output, check)
            finish()
            report["status"] = "lip_sync_diagnostic"
            return report
    if audio_plan["mode"].startswith("unsupported"):
        report["status"] = audio_plan["mode"]
        return report
    sample_cues = []
    if audio_plan["mode"] == "continuous_narration":
        sample = next((cue for cue in story.get("narration", [])
                       if len(cue["text"].split()) <= 9 and len(cue["text"]) <= 70), None)
        if not sample:
            report["status"] = "unsupported_narration"
            return report
        sample_cues = [{"time_seconds": 0.3, "text": sample["text"]}]
    initial_memory = _review_memory_snapshot()
    if not initial_memory or initial_memory[1] < max(4 * 1024**3, initial_memory[0] // 5):
        return report
    with tempfile.TemporaryDirectory(prefix="tara-scene-qualification-") as directory:
        root = Path(directory)
        def command(index, output):
            scene_manifest = {**probe_manifest, "story_plan": {**shared_story,
                "scenes": [{**probe_scenes[index], "start_seconds": 0, "end_seconds": duration}],
                "shots": [probe_shots[index]]}}
            prompt = ("Preserve the same cast identity, clothing, environment, palette and visual style. "
                      "Show only this scene's action. No on-screen text.\n" + descriptions[index])
            needed = ranges[index][1] - ranges[index][0]
            render_duration = max(duration, ((needed - 1 + 7) // 8 * 8) / fps)
            clip = {**project, "status": "draft", "target_duration": render_duration,
                    "prompt": prompt, "manifest": scene_manifest}
            args = video_generation_command(local, clip, output)
            args.extend(["--no-audio", "--seed", str(4100 + index)])
            return args

        serial_paths = [root / f"serial-{i}.mp4" for i in range(2)]
        parallel_paths = [root / f"parallel-{i}.mp4" for i in range(2)]
        serial_seconds, peak = (cached_serial, cached_peak) if reuse else (0.0, 0)
        gpu_peak, gpu_limit = (cached_gpu_peak, cached_gpu_limit) if reuse else (0, 0)
        gpu_complete = True
        if not reuse:
            for index, path in enumerate(serial_paths):
                begin(index, f"Rendering serial scene {index + 1} of 2")
                seconds, delta, ok = run([command(index, path)], track_render=True)
                if not ok or not path.is_file():
                    raise RuntimeError("A serial scene probe failed.")
                finish()
                serial_seconds += seconds
                peak = max(peak, delta)
                if last_gpu[0]:
                    gpu_peak = max(gpu_peak, last_gpu[0]["peak_bytes"] + last_gpu[0]["cache_bytes"])
                    limit = last_gpu[0]["recommended_bytes"]
                    gpu_limit = min(gpu_limit, limit) if gpu_limit else limit
                else:
                    gpu_complete = False
        if not gpu_complete:
            gpu_peak = 0
        report.update(serial_seconds=round(serial_seconds, 3), observed_render_delta_bytes=peak,
                      observed_gpu_peak_bytes=gpu_peak, gpu_recommended_bytes=gpu_limit)
        if not gpu_peak or not gpu_limit:
            report["status"] = "gpu_telemetry_unavailable"
            return report
        if gpu_peak * 2 > gpu_limit * 0.85:
            return report
        memory = _review_memory_snapshot()
        if not memory or not peak or memory[1] < peak * 2.7 + max(4 * 1024**3, memory[0] // 5):
            return report
        begin(2, "Rendering both scenes in parallel")
        seconds, _, ok = run([command(i, path) for i, path in enumerate(parallel_paths)], track_render=True)
        report["parallel_seconds"] = round(seconds, 3)
        if not ok or not all(path.is_file() for path in parallel_paths):
            report["status"] = "parallel_render_failed_or_memory_limited"
            return report
        finish()

        audio_source = None
        if audio_requested:
            from tara.video_tracks import score_video_audio
            begin(3, "Rendering continuous audio reference")
            audio_source = root / "continuous-audio.mp4"
            audio_manifest = {**probe_manifest, **{
                key: manifest.get(key, False) for key in ("narration_requested", "lip_synced_requested", "ambience_requested")
            }, "story_plan": {**shared_story, "narration": sample_cues, "dialogues": []}}
            if sample_cues:
                from tara.scene_speech import scene_speech
                def run_speech(command):
                    _, _, ok = run([command])
                    if not ok:
                        raise RuntimeError("Speech preparation failed.")
                _, audio_source = scene_speech(audio_manifest, duration * 2, root / "speech",
                                                run_speech, settings)
                ok = audio_source is not None
            else:
                audio_project = {**project, "status": "draft", "target_duration": duration * 2,
                    "manifest": audio_manifest, "prompt": "Natural environmental ambience. No speech."}
                audio_command = video_generation_command(local, audio_project, audio_source)
                audio_command.extend(["--seed", "4200"])
                _, _, ok = run([audio_command], track_render=True)
            if not ok or not audio_source.is_file():
                report.update(status="audio_probe_failed", audio_metrics_pass=False)
                return report
            score, details = score_video_audio(audio_source, True)
            report.update(audio_score=score, audio_metrics_pass=score is not None and score >= 95,
                          audio_status=details.get("status"))
            verification = verify_continuous_audio(audio_source, audio_plan, sample_cues, check)
            report["narration_verified"] = verification["narration_verified"]
            finish()
            if not report["audio_metrics_pass"]:
                report["status"] = "audio_probe_failed"
                return report
            if sample_cues and not report["narration_verified"]:
                report["status"] = "audio_semantics_unverified"
                return report

        def review(paths, label, index):
            begin(index, f"Reviewing {label} scene join")
            output = root / f"{label}-joined.mp4"
            sample_command = command(0, root / "unused.mp4")
            width = int(sample_command[sample_command.index("--width") + 1])
            height = int(sample_command[sample_command.index("--height") + 1])
            scene_ranges = [{"path": path, "start_frame": start, "end_frame_exclusive": end}
                            for path, (start, end) in zip(paths, ranges)]
            def assemble_command(args):
                _, _, ok = run([args])
                if not ok:
                    raise RuntimeError("Could not assemble the scene probe.")
            assembly = assemble_scene_clips(scene_ranges, output, total_frames, fps, width, height,
                audio_required=audio_requested, audio_source=audio_source, run_command=assemble_command)
            report["assembled_frame_count"] = assembly["frame_count"]
            if audio_requested:
                report["assembled_audio_score"] = assembly["audio_score"]
            check()
            brief = "Two consecutive scenes; preserve identities, clothing, setting and palette at the join.\n" + "\n".join(descriptions)
            fraction = [0.0]
            stop = threading.Event()
            def heartbeat():
                while not stop.wait(1):
                    update(fraction[0])
            timer = threading.Thread(target=heartbeat, daemon=True, name="tara-qualification-progress")
            timer.start()
            def review_progress(message):
                check()
                match = re.search(r"video frames\s+(\d+)/(\d+)", str(message), re.I)
                if match and int(match.group(2)):
                    fraction[0] = int(match.group(1)) / int(match.group(2))
                    update(fraction[0])
            try:
                result = review_video_file(output, brief, model, host, review_progress, threshold, cast,
                                           visual_style=manifest.get("visual_style"),
                                           video_type=rule_type_for_manifest(manifest))
            finally:
                stop.set()
                timer.join()
            finish()
            return result

        try:
            serial_review = None if reuse else review(serial_paths, "serial", layout[0])
            parallel_review = review(parallel_paths, "parallel", layout[0] + 1)
        except ValueError:
            log_exception("scene_qualification", "qualify_scene_generation:except:375")
            check()
            report["status"] = "assembly_failed"
            if audio_requested:
                report["audio_metrics_pass"] = False
            return report
        check()
        def passes(result):
            return result["status"] == "passed" and all(
                transition_passes_approval(row, threshold) for row in result["transitions"])
        visual_pass = (serial_review is None or passes(serial_review)) and passes(parallel_review)
        faster = seconds <= serial_seconds * 0.9
        report.update(serial_review_score=serial_review["score"] if serial_review else None, parallel_review_score=parallel_review["score"],
                      serial_prompt_score=serial_review["prompt_match_score"] if serial_review else None,
                      parallel_prompt_score=parallel_review["prompt_match_score"],
                      visual_pass=visual_pass, speed_gain_percent=round(100 * (1 - seconds / serial_seconds), 1),
                      status="assembly_probe_passed" if visual_pass and faster else "assembly_probe_not_passed")
        return report
