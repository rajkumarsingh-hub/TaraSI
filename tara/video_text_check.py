"""Inspect rendered pixels independently of subtitle streams."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from tara.atomic_io import atomic_write_json
from tara.config import DATA_DIR


def requested_apparel_text(manifest: dict | None) -> tuple[str, ...]:
    """Extract exact, explicitly requested print from character clothing descriptions."""
    # Accept a project dict as well as a manifest.
    if isinstance(manifest, dict) and isinstance(manifest.get("manifest"), dict):
        manifest = manifest["manifest"]
    values = []
    for profile in (manifest or {}).get("character_profiles") or []:
        if not isinstance(profile, dict):
            continue
        fields = profile.get("identity_fields") if isinstance(profile.get("identity_fields"), dict) else {}
        clothing = " ".join(str(fields.get(k) or "") for k in
                            ("clothing", "outfit", "appearance"))
        clothing += " " + str(profile.get("visual_identity") or "")
        clothing += " " + str(profile.get("clothing") or "")
        found = [m.group(1) for m in re.finditer(
            r"[\"'“”‘’]([^\"'“”‘’\n]{1,40})[\"'“”‘’]", clothing)]
        # Unquoted print: "ENJOY shirt", "shirt with ENJOY printed",
        # "the word ENJOY on his chest".
        found += [m.group(1) for m in re.finditer(
            r"\b(?:word|text|print(?:ed)?|lettering)\s+([A-Z][A-Z0-9 ]{1,20}?)"
            r"(?:\s+on|\s+across|[,.;]|$)", clothing)]
        found += [m.group(1) for m in re.finditer(
            r"\b([A-Z]{3,12})\s+(?:shirt|t-shirt|tee|top|jacket|"
            r"sweater|hoodie|dress|cap|hat)\b", clothing)]
        for raw in found:
            value = re.sub(r"\s+", " ", raw).strip(" .,")
            if value and value not in values and len(value) <= 40:
                values.append(value)
    return tuple(values)


def _allowed_apparel_detection(result: dict, allowed_text: tuple[str, ...] | list[str]) -> str | None:
    text = re.sub(r"[^A-Z0-9]", "", str(result.get("text") or "").upper())
    allowed = {re.sub(r"[^A-Z0-9]", "", value.upper()) for value in allowed_text}
    if not text or text not in allowed:
        return None
    box = result.get("box")
    if not isinstance(box, dict):
        # No geometry to place the text on the torso. Allow it only when
        # the detector actually read the exact requested apparel text
        # (OCR): the words themselves are the evidence. A caption-layout
        # detection carries no read text and describes a wide, thin,
        # frame-fixed band, so it is never apparel, whatever text a
        # caller attached to the record.
        reason = str(result.get("reason") or result.get("detector") or "")
        if "ocr" in reason.casefold() and "caption_layout" not in reason.casefold():
            return str(result.get("text") or "")
        return None
    try:
        x, y = float(box["x"]), float(box["y"])
        width, height = float(box["width"]), float(box["height"])
    except (KeyError, TypeError, ValueError):
        return None
    # Explicit clothing print belongs around the character's body. This keeps
    # a matching word in the usual lower subtitle band from using the exception.
    # A caption layout is a wide, thin band spanning most of the frame
    # width; clothing print is compact and sits on the torso.
    if width > 0.55 and height < 0.09:
        return None
    if x < 0.12 or x + width > 0.88 or y < 0.32 or y + height > 0.78:
        return None
    return str(result.get("text") or "")


def text_check_policy(manifest: dict | None) -> dict | None:
    """Detector policy for a project manifest, or None for model video.

    Deterministic stick frames are drawn by Tara: no model can burn
    garbled text into them, and the only text ever drawn is the
    intentional caption pill when captions are on. The layout-only
    detector false-positives on drawn geometry (window rows, ground
    seams, foreground occluders), so for stick it must not block on
    layout alone; OCR-read text still blocks, except inside the
    intentional caption band when captions are enabled.
    """
    if isinstance(manifest, dict) and isinstance(manifest.get("manifest"), dict):
        manifest = manifest["manifest"]
    from tara.stick_figure import is_stick_figure
    if not is_stick_figure(manifest or {}):
        return None
    plan = (manifest or {}).get("story_plan") or {}
    caption_texts = [str(cue.get("text") or "")
                     for cue in plan.get("narration") or []
                     if isinstance(cue, dict)]
    # Figure name labels (above each head) and HUD counters draw the
    # cast names intentionally; they are not burned-in model text.
    hud_texts = [str(c.get("name") or "")
                 for c in plan.get("characters") or []
                 if isinstance(c, dict) and c.get("name")]
    from tara.stick_figure import render_mode
    from tara.stick_growth import caption_format, format_has_captions
    growth = render_mode((manifest or {}).get("stick_render_mode")) == "2_5d"
    fmt = caption_format((manifest or {}).get("stick_caption_format"),
                         captions=bool((manifest or {}).get("stick_captions")))
    return {"deterministic_stick": True,
            "intentional_captions": bool(
                (manifest or {}).get("stick_captions"))
            or (growth and format_has_captions(fmt)),
            # Stick HUD (counters/labels/gap pill, START/FINISH) is
            # intentional deterministic text in both 2D and 2.5D,
            # like the caption pill. Gating it only for 2.5D made
            # Tara's own 2D HUD fail its OCR export gate.
            "intentional_hud": bool(
                (manifest or {}).get("stick_hud") is not False),
            "hud_band_top": [0.0, 0.18],
            "caption_format": fmt,
            # Caption pill centre is at ~92.5% frame height (from top),
            # below the feet so legs stay visible.
            "caption_band_top": [0.86, 0.99],
            "caption_texts": caption_texts,
            "hud_texts": hud_texts}


def _adjudicate(result: dict, policy: dict | None) -> dict:
    """Apply the deterministic-stick policy to a detector result.

    Also covers an older checker binary that does not understand the
    policy argument: a layout-only hit (no OCR text) on deterministic
    stick frames is drawn geometry, not burned text. OCR hits outside
    the intentional caption band still fail.
    """
    if not policy or result.get("status") != "text_detected":
        return result
    reason = str(result.get("reason") or "")
    if "caption_layout" in reason and not result.get("text"):
        return {**result, "status": "clear",
                "reason": "deterministic_stick_layout_only",
                "detector_reason": reason,
                "policy": policy}
    if policy.get("intentional_captions"):
        box = result.get("box") if isinstance(result.get("box"), dict) else {}
        # OCR text that is a chunk of the intentional narration caption
        # is Tara's own pill, wherever the detector placed the box.
        ocr_words = set(re.findall(r"[a-z0-9]+", str(result.get("text") or "").casefold()))
        caption_words = set(re.findall(
            r"[a-z0-9]+", " ".join(policy.get("caption_texts") or []).casefold()))
        if ocr_words and caption_words and ocr_words <= caption_words:
            return {**result, "status": "clear",
                    "reason": "intentional_stick_captions",
                    "detector_reason": reason, "policy": policy}
        try:
            # Vision boxes use a bottom-left origin: the caption pill
            # (~92.5% from the top) is y ~0.075 from the bottom.
            centre = float(box["y"]) + float(box["height"]) / 2
        except (KeyError, TypeError, ValueError):
            centre = None
        if centre is not None and 0.0 <= centre <= 0.16:
            return {**result, "status": "clear",
                    "reason": "intentional_stick_captions",
                    "detector_reason": reason, "policy": policy}
    if policy.get("intentional_hud"):
        # HUD counters/labels: numbers, cast names, DISTANCE/STEP/LEVEL.
        ocr_words = set(re.findall(r"[a-z0-9]+",
                                   str(result.get("text") or "").casefold()))
        hud_words = {"distance", "progress", "step", "steps", "level", "m",
                         "start", "finish", "to", "go", "hero", "rival"} | set(
            re.findall(r"[a-z0-9]+",
                       " ".join((policy.get("caption_texts") or [])
                                + (policy.get("hud_texts") or [])).casefold()))
        if ocr_words and all(w.isdigit() or w in hud_words
                             for w in ocr_words):
            return {**result, "status": "clear",
                    "reason": "intentional_stick_hud",
                    "detector_reason": reason, "policy": policy}
        box = result.get("box") if isinstance(result.get("box"), dict) else {}
        try:
            centre = float(box["y"]) + float(box["height"]) / 2
        except (KeyError, TypeError, ValueError):
            centre = None
        # Vision boxes: bottom-left origin; HUD top band is y >= 0.82.
        if centre is not None and centre >= 0.82:
            return {**result, "status": "clear",
                    "reason": "intentional_stick_hud",
                    "detector_reason": reason, "policy": policy}
    return result


def inspect_video_text(path: Path, check_cancel=lambda: None,
                       allowed_apparel_text: tuple[str, ...] | list[str] = (),
                       policy: dict | None = None) -> dict:
    """Report text and caption layout evidence from decoded video frames."""
    result = _inspect_video_text(path, check_cancel, allowed_apparel_text,
                                 policy)
    if policy and result.get("status") == "unavailable":
        # An older checker binary rejects the policy argument. Re-run
        # without it and adjudicate here instead of failing export.
        retry = _inspect_video_text(path, check_cancel,
                                    allowed_apparel_text, None)
        if retry.get("status") != "unavailable":
            result = retry
    return _adjudicate(result, policy)


def _inspect_video_text(path: Path, check_cancel=lambda: None,
                        allowed_apparel_text: tuple[str, ...] | list[str] = (),
                        policy: dict | None = None) -> dict:
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    binary = root / "tara_tools" / "tara-text-check"
    if not binary.is_file():
        binary = root / "src-tauri" / "binaries" / "tara-text-check"
    if not binary.is_file():
        return {"status": "unavailable", "reason": "Text checker is unavailable."}
    try:
        command = [str(binary), str(path)]
        if allowed_apparel_text or policy:
            command.append(json.dumps(list(allowed_apparel_text),
                                      ensure_ascii=False))
        if policy:
            command.append(json.dumps(policy, ensure_ascii=False))
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        return {"status": "unavailable", "reason": str(exc)[:300]}
    deadline = time.monotonic() + 900
    try:
        # Drain both pipes while waiting: polling without reading can
        # deadlock against a checker that fills its stdout/stderr pipe
        # buffer. communicate(timeout=...) keeps the cancel/deadline
        # checks responsive between drains.
        while True:
            check_cancel()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return {"status": "unavailable", "reason": "Text inspection timed out."}
            try:
                stdout, stderr = process.communicate(timeout=min(0.25, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        if process.returncode:
            detail = stderr.decode(errors="replace").strip()[-300:]
            return {"status": "unavailable",
                    "reason": "Text inspection failed." + (f" {detail}" if detail else "")}
        try:
            result = json.loads(stdout)
        except (ValueError, TypeError):
            return {"status": "unavailable", "reason": "Text inspection returned an invalid result."}
        if not isinstance(result, dict) or result.get("status") not in {"clear", "text_detected"}:
            return {"status": "unavailable", "reason": "Text inspection was incomplete."}
        if result.get("status") == "text_detected":
            allowed = _allowed_apparel_detection(result, allowed_apparel_text)
            if allowed:
                return {**result, "status": "clear", "reason": "explicit_apparel_text",
                        "allowed_apparel_text": allowed}
        return result
    finally:
        if process.poll() is None:
            process.kill()
            try:
                process.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                process.wait()


def save_video_text_evidence(path: Path, result: dict, project_id: str, job_id: str) -> Path | None:
    """Keep the flagged frame and detector response outside the video library for diagnosis."""
    if (not re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", str(project_id))
            or not re.fullmatch(r"(?:[0-9a-fA-F]{32}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})", str(job_id))):
        return None
    folder = DATA_DIR / "video-check-evidence" / project_id / job_id
    try:
        folder.mkdir(parents=True, exist_ok=True)
        atomic_write_json(folder / "detector-result.json", result,
                          ensure_ascii=False, indent=2)
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return folder
        seconds = max(0.0, float(result.get("seconds") or 0))
        frame = folder / "detected-frame.png"
        try:
            subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-y", "-ss", f"{seconds:.3f}",
                            "-i", str(Path(path)), "-frames:v", "1", str(frame)],
                           capture_output=True, timeout=60, check=True)
        except (OSError, subprocess.SubprocessError):
            return folder
        return folder
    except (OSError, TypeError, ValueError, subprocess.SubprocessError):
        return None


def discard_video_text_evidence(project_id: str) -> None:
    """Remove private text-check evidence after a fresh run or successful export."""
    if not re.fullmatch(r"[0-9a-fA-F-]{36}", str(project_id)):
        raise ValueError("A saved project is required to clear video check evidence.")
    parent = DATA_DIR / "video-check-evidence"
    root = parent / str(project_id)
    if root.is_symlink() or not root.resolve().is_relative_to(parent.resolve()):
        raise ValueError("Video check evidence could not be verified for cleanup.")
    if root.exists():
        shutil.rmtree(root)


class VideoTextCheckError(RuntimeError):
    """A video cannot be exported safely with respect to visible text."""


def early_text_action(result: dict, retries_left: int) -> str:
    """Decide what an early (per-scene / per-clip) text check means.

    ``proceed`` only on an explicit clear; ``retry`` only the flagged
    unit while a retry remains; anything else (detected with no retry
    left, or checker unavailable) is ``fail`` — an unverified clip must
    never drift downstream to speech/soundscape/review/approval and
    fail, or worse pass, at export time.
    """
    status = (result or {}).get("status")
    if status == "clear":
        return "proceed"
    if status == "text_detected" and retries_left > 0:
        return "retry"
    return "fail"


def require_text_free_video(path: Path, check_cancel=lambda: None,
                            allowed_apparel_text: tuple[str, ...] | list[str] = (),
                            policy: dict | None = None) -> dict:
    result = inspect_video_text(path, check_cancel, allowed_apparel_text,
                                policy=policy)
    if result["status"] == "text_detected":
        try:
            seconds = float(result.get("seconds") or 0)
        except (TypeError, ValueError):
            seconds = 0.0
        raise VideoTextCheckError(
            f"Visible text detected near {seconds:.1f}s. The video was not saved. "
            "Generate again to obtain a clean frame.")
    if result["status"] != "clear":
        raise VideoTextCheckError(
            "Tara could not verify that the video is free of visible text. "
            "The video was not saved. Restore the local text checker and try again.")
    return result
