"""Optional character action and dialogue reference video.

Action, setting, camera and dialogue come from the character's saved
video guidance (UI text field); nothing story-specific is hardcoded.
"""
import math
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from tara.config import DATA_DIR

from tara.voice import say_executable, ffmpeg_executable

DEFAULT_DIALOGUE = ""
# No canned dialogue: guidance without a spoken line must fail in the
# caller (dialogue_from_guidance returns "" and video_service raises
# asking for a line), never speak an invented sentence.
DEFAULT_GUIDANCE = ("Stand naturally facing the camera and speak clearly, "
                    "keeping the same face, outfit and proportions throughout.")
# Mirrors tara.video.CLEAN_FRAME_NEGATIVE_PROMPT (kept local to avoid a
# circular import).  Weak steering on distilled LTX, so it complements
# -- never replaces -- the positive clean-frame prompt direction.
CLEAN_FRAME_NEGATIVE_PROMPT = (
    "subtitles, captions, on-screen text, lettering, signs, labels, logos, "
    "watermarks, title cards, lower thirds, text strips, pseudo-writing, "
    "text-like marks")

# Distilled a2v is the measured-best default on memory-limited hosts;
# dev remains behind A2V_PREFER_DEV.
A2V_PREFER_DEV = False
A2V_STAGE1_STEPS = 20
A2V_STAGE2_STEPS = 3
A2V_CFG_SCALE = 3.0
A2V_CACHE_VERSION = 10  # prompt makeup + clean-frame negative prompt  # guidance-authoritative prompt  # memory-safe render ladder; full-res OOM segments invalid  # measured-best config; v3-v5 experiment segments invalid
# LipDub (LTX IC-LoRA) is the purpose-built lip re-sync pass: it takes a
# reference clip and re-syncs lips to that clip's own audio track. It needs
# a LipDub IC-LoRA file (2.3 packs; experimental, pre-1.0 LoRA) which may
# not be in the installed pack, so it is preferred when present and the
# measured-best distilled a2v result is kept (with a visible progress
# message, never silently) when it is absent or fails.
LIPDUB_PREFER = True
LIPDUB_REFERENCE_STRENGTH = 1.0
LIPDUB_LORA_STRENGTH = 1.0

# The audio VAE can lose context at the end of its input window. Reading
# 0.5s extra before encoding is safe: encode_source_audio slices latents to
# exactly round(frames/fps*25) tokens, so the extra read cannot shift audio
# tokens against frames or extend the mux; it only gives the VAE end
# context (verified in the installed runtime source). The dev pipeline
# resolves encode_source_audio from a2vid_two_stage, the distilled fallback
# from a2vid_distilled, so patch both namespaces -- patching only the
# distilled module (the old code) would silently do nothing on the dev path.
_A2V_WITH_AUDIO_CONTEXT = """
from ltx_pipelines_mlx import a2vid_distilled, a2vid_two_stage
original = a2vid_two_stage.encode_source_audio
def encode_with_context(*args, **kwargs):
    if kwargs.get('max_duration') is not None:
        kwargs['max_duration'] += 0.5
    return original(*args, **kwargs)
a2vid_two_stage.encode_source_audio = encode_with_context
a2vid_distilled.encode_source_audio = encode_with_context
from ltx_pipelines_mlx.cli import main
main()
"""


def dev_a2v_available(model):
    """True when the model pack carries the dev transformer native a2v needs."""
    model_path = Path(str((model or {}).get("model_path") or ""))
    return (model_path / "transformer-dev.safetensors").is_file()


def build_a2v_command(runtime_python, model, seed, width, height, frames, fps,
                      output, prompt, audio, images, use_dev):
    """LTX a2v command for one character segment.

    ``images`` is a list of (path, frame_index, strength, binding). Dev mode
    drops --distilled so CFG (and the pipeline's audio CFG) actually run;
    --cfg-scale/--stage*-steps are rejected by --distilled, so the fallback
    must not pass them.
    """
    command = [str(runtime_python), "-c", _A2V_WITH_AUDIO_CONTEXT, "a2v",
               "--model", model["model_path"]]
    if use_dev:
        command.extend(["--stage1-steps", str(A2V_STAGE1_STEPS),
                        "--stage2-steps", str(A2V_STAGE2_STEPS),
                        "--cfg-scale", str(A2V_CFG_SCALE)])
    else:
        command.append("--distilled")
    command.extend(["--low-ram", "--seed", str(seed),
                    "--height", str(height), "--width", str(width),
                    "--frames", str(frames), "--frame-rate", str(fps),
                    "--output", str(output)])
    for path, frame_index, strength, binding in images:
        command.extend(["--image", str(path), str(frame_index),
                        str(strength), binding])
    command.extend(["--prompt", prompt])
    if use_dev:
        # Negative prompt only where CFG actually runs. The distilled
        # a2v CLI rejects CFG-family flags (see test_character_video_a2v)
        # and at CFG 1 the negative channel is inert anyway; distilled
        # text suppression is the positive clean-frame prompt + the
        # per-segment pixel text check.
        command.extend(["--negative-prompt", CLEAN_FRAME_NEGATIVE_PROMPT])
    command.extend(["--audio", str(audio)])
    return command


def is_gpu_memory_error(summary):
    text=str(summary or "").lower()
    return any(x in text for x in ("gpu timeout","command buffer execution failed","insufficient memory","outofmemory","out of memory","kioGPUCommandBufferCallbackErrorOutOfMemory".lower()))

def render_dimension_ladder(width,height,memory_bytes=0):
    """Render sizes to try, largest first, capped on <=24GB unified memory.
    Full 576x1024 a2v + Gemma encoding OOMs on 24GB (2026-12-27); start
    448x768 there and only shrink on GPU-memory failure. Final clip is
    upscaled to project size, so output dimensions are unchanged.

    Unknown memory (0/None, e.g. sysctl failed) fails safe: assume the
    <=24GB cap rather than starting at full size on exactly the machine
    the ladder protects.  Cap boxes are oriented to the frame aspect
    and rounding derives the short side from the long side, so
    landscape/square frames keep their aspect on the 64-pixel grid.
    """
    caps=[(width,height),(448,768),(384,640),(320,576)]
    if not memory_bytes or memory_bytes <= 24*1024**3:
        caps=caps[1:]
    out=[]
    for mw,mh in caps:
        if width > height:
            mw, mh = mh, mw
        scale=min(1.0,mw/max(1,width),mh/max(1,height))
        ideal_w, ideal_h = width*scale, height*scale
        if ideal_w >= ideal_h:
            long_side=max(64,round(ideal_w/64)*64)
            short_side=max(64,round(long_side*height/max(1,width)/64)*64)
            dims=(long_side,short_side)
        else:
            long_side=max(64,round(ideal_h/64)*64)
            short_side=max(64,round(long_side*width/max(1,height)/64)*64)
            dims=(short_side,long_side)
        if dims not in out: out.append(dims)
    return out

def lipdub_lora_path(model):
    """Locate a LipDub IC-LoRA for the model pack, or None.

    Checks explicit model keys, TARA_LIPDUB_LORA, then the pack directory
    (and a loras/ subdir) for *lipdub*.safetensors.
    """
    model = model or {}
    for key in ("lipdub_lora_path", "lipdub_lora", "lora_path"):
        value = model.get(key)
        if value and Path(str(value)).is_file():
            return Path(str(value))
    env = os.environ.get("TARA_LIPDUB_LORA")
    if env and Path(env).is_file():
        return Path(env)
    model_path = Path(str(model.get("model_path") or ""))
    # Packaged app may run with a different TARA_DATA_DIR than the
    # ~/.tara/models location where packs are installed, so search both.
    model_roots = [DATA_DIR / "models", Path.home() / ".tara" / "models"]
    roots = [model_path]
    for models_root in model_roots:
        roots.append(models_root)
        if models_root.is_dir():
            roots.extend(sorted(p for p in models_root.iterdir()
                                if p.is_dir() and "ltx" in p.name.lower()))
    for root in roots:
        if root.is_dir():
            for pattern in ("*lipdub*.safetensors", "*LipDub*.safetensors",
                            "*lip-dub*.safetensors", "*dubit*.safetensors",
                            "*DubIt*.safetensors"):
                matches = sorted(root.rglob(pattern))
                if matches:
                    return matches[0]
    return None


def lipdub_model_pack(model):
    """LTX-2.3 pack + Gemma 3 for lipdub (2.5 packs have no Dub-It LoRA).

    Returns (pack_path, gemma_path) or (None, None). Explicit model keys
    win; otherwise Tara's standard local model locations are used. No
    downloads: missing files simply disable the lipdub pass.
    """
    model = model or {}
    pack = model.get("lipdub_model_path") or os.environ.get("TARA_LIPDUB_MODEL")
    gemma = model.get("lipdub_gemma_path") or os.environ.get("TARA_LIPDUB_GEMMA")
    model_roots = [DATA_DIR / "models", Path.home() / ".tara" / "models"]
    if not pack:
        for models_root in model_roots:
            for name in ("ltx-2.3-mlx-q4", "ltx-2.3-mlx-q8", "ltx-2.3-mlx-bf16"):
                if (models_root / name).is_dir():
                    pack = str(models_root / name)
                    break
            if pack:
                break
            if models_root.is_dir():
                for candidate in sorted(models_root.iterdir()):
                    if candidate.is_dir() and "2.3" in candidate.name:
                        pack = str(candidate)
                        break
            if pack:
                break
    if not gemma:
        for models_root in model_roots:
            if (models_root / "gemma-3-12b-it-4bit").is_dir():
                gemma = str(models_root / "gemma-3-12b-it-4bit")
                break
    if pack and Path(str(pack)).is_dir() and gemma and Path(str(gemma)).is_dir():
        return Path(str(pack)), Path(str(gemma))
    return None, None


def lipdub_dimensions(width, height, max_width=448, max_height=768):
    """Cap lipdub resolution to the 24 GB-safe box, multiples of 64.

    LipDub attends over the reference tokens as well as the target, so
    stage 2 at the full 576x1024 character size roughly doubles the
    token count of the a2v render that produced the clip; on this
    24 GB Mac that pass died inside the block-streaming loader after
    ~528 s (2026-12-27 the character test). 448x768 cuts pixels by ~42% and
    the result is scaled back up in the final remux. Aspect is
    preserved as closely as the 64-pixel grid allows.
    """
    scale = min(1.0, max_width / max(1, width), max_height / max(1, height))
    # Round to the nearest 64 (not down) so 576x1024 -> 448x768 keeps
    # its aspect instead of squeezing to 384x768.
    capped_w = min(max_width, max(64, round(width * scale / 64) * 64))
    capped_h = min(max_height, max(64, round(height * scale / 64) * 64))
    return capped_w, capped_h


def lipdub_padded_frames(total):
    """Smallest 8k+1 frame count >= total (LTX latent grid).

    The IC-LoRA reference loader rounds the reference down to 8k+1,
    so a 95-frame clip silently lost its last 6 frames (the silent
    tail where the mouth must close). Padding the reference to 97
    and trimming the output back keeps the tail.
    """
    return ((max(1, int(total)) - 1 + 7) // 8) * 8 + 1


def error_summary(exc):
    """Last non-empty line of an exception, for progress messages.

    Progress/operation logs truncate long messages from the front,
    which used to keep only the caret line of a traceback and lose
    the actual exception. The summary keeps the exception line.
    """
    lines = [line.strip() for line in str(exc).splitlines() if line.strip()]
    return (lines[-1] if lines else exc.__class__.__name__)[:300]


def build_lipdub_command(runtime_python, model, seed, width, height,
                         output, prompt, reference_video, lora,
                         pack=None, gemma=None, low_ram=True):
    """LTX lipdub command: re-sync reference clip lips to its own audio.

    Frame count/rate come from the reference video (no --frames /
    --frame-rate); exactly one --lora is required. Output audio is a
    VAE reconstruction, so callers must remux the original audio.
    --low-ram on lipdub is routed through the ic-lora streaming path
    and is not validated end to end upstream, so callers may retry
    without it.
    """
    command = [str(runtime_python), "-c", _A2V_WITH_AUDIO_CONTEXT, "lipdub",
            "--model", str(pack or model["model_path"])]
    if low_ram:
        command.append("--low-ram")
    command.extend([
            "--seed", str(seed),
            "--height", str(height), "--width", str(width),
            "--output", str(output),
            "--reference-video", str(reference_video),
            "--reference-strength", str(LIPDUB_REFERENCE_STRENGTH),
            "--lora", str(lora), str(LIPDUB_LORA_STRENGTH),
            "--prompt", prompt])
    if gemma:
        command.extend(["--gemma", str(gemma)])
    return command


def _guidance_visual_text(guidance):
    """Guidance with any spoken line removed (dialogue is audio only)."""
    import re as _re
    return _re.sub(r"\b(?:dialogue|spoken line)\s*:.*", "",
                   str(guidance or ""), flags=_re.I | _re.S).strip()


def build_lipdub_prompt(character, guidance=""):
    """Speaking prompt for lipdub, derived from the saved guidance.

    No dialogue text (subtitle rule) and no assumed direction: profile,
    walking or singing guidance keeps that direction, guidance facing
    the camera speaks to camera, other guidance preserves the head
    direction/gaze and camera movement of the reference clip.  Only
    with no guidance at all is the plain to-camera default used.
    """
    import re as _re
    from tara.prompt_conditioning import subject_line
    character = character if isinstance(character, dict) else {}
    text = _guidance_visual_text(
        guidance or character.get("video_guidance")
        or character.get("image_guidance") or "")
    if _re.search(r"\b(profile|side view|side-on|three-quarter)\b", text, _re.I):
        direction = ("speaking naturally in profile, preserving the head "
                     "direction and gaze of the reference clip")
    elif _re.search(r"\b(walk|walking|stride|stroll)\b", text, _re.I):
        direction = ("speaking naturally while walking, preserving the "
                     "walking direction, gait and gaze of the reference clip")
    elif _re.search(r"\b(sing|singing|sings|song|rhyme)\b", text, _re.I):
        direction = ("singing naturally, mouth opening and closing on "
                     "the syllables with a breath pause between lines, "
                     "preserving the head direction of the reference clip")
    elif not text or _re.search(
            r"\b(facing the camera|to camera|toward the camera|"
            r"towards the camera|looks at the camera)\b", text, _re.I):
        direction = "speaking naturally to camera"
    else:
        direction = ("speaking naturally in the direction established by "
                     "the reference clip, preserving its head direction "
                     "and gaze")
    return ("The character " + direction + ", lips and jaw moving in "
            "clear sync with the voice, mouth closing in pauses and "
            "when speech ends, preserving the reference clip's camera "
            "movement and framing. " + subject_line(character)[:600])


def build_character_prompt(style, character, guidance=""):
    """Visual prompt for the character segment.

    Guidance (saved UI text) is authoritative for action, setting and
    camera.  Generic prompt makeup is added around it -- a motivated
    camera move, the standard design of any place the guidance names,
    bright readable face lighting, exactly-one props with gravity and
    contact, and a positive clean-frame directive -- because the
    distilled video model does not infer those from sparse guidance.
    Dialogue text never enters the visual prompt.
    """
    import re as _re
    from tara.prompt_conditioning import subject_line
    from tara.scene_design import detect_place, place_design_direction
    guidance_text = _guidance_visual_text(guidance)
    walking = bool(_re.search(r"\b(walk|walking|stride|stroll)\b",
                              guidance_text, _re.I))
    if guidance_text:
        action = guidance_text[:1200]
        if walking and not _re.search(
                r"\b(full body|head to toe|whole body)\b",
                guidance_text, _re.I):
            action += " Full body visible at a steady natural pace."
    else:
        action = "Stand naturally facing the camera and speak clearly."
    if _re.search(r"\b(static camera|locked[ -]off|locked camera|"
                  r"fixed camera|tripod)\b", guidance_text, _re.I):
        camera = ("Camera locked off as requested; the subject still "
                  "moves naturally and the face stays readable.")
    elif walking:
        camera = ("Camera tracks smoothly alongside the subject at a "
                  "steady distance, starting at a medium-wide framing "
                  "and ending at a medium framing, face readable "
                  "throughout.")
    elif _re.search(r"\b(push[ -]?in|pull[ -]?back|pan|pans|panning|"
                    r"track|tracking|dolly|zoom|arc)\b",
                    guidance_text, _re.I):
        camera = ("Follow the camera movement in the guidance in one "
                  "smooth move, ending at a visibly different framing "
                  "than it starts, face readable throughout.")
    else:
        camera = ("Camera makes one slow, smooth push-in, starting at "
                  "a medium framing and ending at a medium close "
                  "framing, face large, unobstructed and readable "
                  "throughout.")
    spec = detect_place(guidance_text)
    design = ""
    if spec is not None:
        design = place_design_direction(
            spec, compact=True,
            weather=bool(_re.search(
                r"\b(rain|raining|rainy|snow|snowing|storm|thunder|"
                r"drizzle|shower|hail|sleet|downpour)\b",
                guidance_text, _re.I))) + " "
    if _re.search(r"\b(night|midnight|dark|dim|dusk|evening|"
                  r"candle|moonlight)\b", guidance_text, _re.I):
        lighting = ("Lighting matches the stated time of day from the "
                    "practical sources in the setting, with the face "
                    "clearly readable and no crushed-black shadow.")
    else:
        lighting = ("Bright, even, readable exposure: the face and "
                    "clothing colours are clearly lit from the camera "
                    "side, never murky or underexposed.")
    makeup = (
        camera + " " + design + lighting + " "
        "Each named prop exists exactly once, held in a visible hand "
        "or resting on a supporting surface with a contact shadow; "
        "props obey gravity, never float or stick to walls or "
        "windows, and doors or windows change state only by a visible "
        "hand. Clean cinematic frame, edge to edge: only the scene, "
        "the character and their props on plain unmarked surfaces and "
        "clothing, speech heard in the audio only and never shown.")
    prompt = (style + " " + action + " " + makeup + " Maintain the "
              "same face, skin complexion, clothing and proportions "
              "throughout. " + subject_line(character)[:1800])
    if character.get("skin_tone_hex"):
        prompt += " Preserve the base skin complexion " + str(character["skin_tone_hex"]) + "."
    return prompt

def dialogue_from_guidance(guidance):
    """Dialogue only from saved guidance: 'Dialogue: ...' or a quoted line.

    No canned fallback: returns "" so callers can ask the user to add a
    line in the guidance field instead of speaking invented text.
    """
    import re
    text = str(guidance or "")
    match = re.search(r"\b(?:dialogue|spoken line)\s*:\s*(.+)", text, re.I | re.S)
    if not match:
        match = re.search(r"\b(?:say|says|speaks?|sing|sings)\s*[\"\u201c]([^\"\u201d]+)[\"\u201d]", text, re.I)
    return (match.group(1).strip().strip('\"\u201c\u201d') if match else "")[:2000]


def synthesize_dialogue(text, character, folder, run, progress=None):
    from tara.character_voice import voice_modulation, modulation_filter
    character = character if isinstance(character, dict) else {"voice_name": character}
    if character.get("voice_reference_video_id"):
        from tara.character_references import synthesize_reference_voice
        wav = Path(folder) / "line.wav"
        synthesize_reference_voice(text, character["voice_reference_video_id"], wav, run,
                                   character.get("name"), progress=progress,
                                   character_profile=character)
        import wave
        with wave.open(str(wav)) as audio:
            return wav, audio.getnframes() / audio.getframerate()
    voice = character.get("voice_name")
    _, rate = voice_modulation(character)
    say, ffmpeg = say_executable(), ffmpeg_executable()
    if not say or not ffmpeg or not voice:
        raise ValueError("Character video requires an installed macOS voice and FFmpeg.")
    folder = Path(folder)
    source, spoken, wav = folder / "line.txt", folder / "line.aiff", folder / "line.wav"
    source.write_text(text, encoding="utf-8")
    if progress:
        progress("Synthesizing speech with the saved character voice…", 0.2)
    run([say, "-v", voice, "-r", str(rate), "-f", str(source), "-o", str(spoken)])
    filters = modulation_filter(character)
    run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(spoken), "-af", filters,
         "-ar", "48000", "-ac", "1", str(wav)])
    import wave
    with wave.open(str(wav)) as audio:
        duration = audio.getnframes() / audio.getframerate()
    return wav, duration


def character_video_duration(text, character):
    # This is only a planning estimate. Voice synthesis belongs to the tracked
    # generation job so the UI can report each real voice preparation stage.
    words = len(str(text or "").split())
    duration = max(4, math.ceil(words / 2.5 + 1.5))
    if duration > 30:
        raise ValueError("Shorten the video dialogue to fit a 30 second character reference video.")
    return duration


def character_voice_preview(character):
    """Return the same saved voice and dialogue used by the character video."""
    import base64
    from tara.voice import installed_macos_voices
    voice = str(character.get("voice_name") or "")
    if not character.get("voice_reference_video_id") and (not voice or not any(item["id"] == voice for item in installed_macos_voices())):
        raise ValueError("The saved character voice is unavailable. Choose an installed voice in Edit Configuration.")
    text = dialogue_from_guidance(character.get("video_guidance") or character.get("image_guidance"))
    if not text:
        raise ValueError("Add a spoken line to the character's video guidance, for example: Dialogue: Hello.")
    with tempfile.TemporaryDirectory(prefix="tara-character-preview-") as directory:
        def run(command):
            result = subprocess.run(command, capture_output=True, text=True, timeout=300)
            if result.returncode:
                raise ValueError(result.stderr.strip()[-400:] or "Could not synthesize the character voice.")
        wav, _ = synthesize_dialogue(text, character, directory, run)
        return {"audio_base64": base64.b64encode(wav.read_bytes()).decode("ascii"),
                "mime_type": "audio/wav", "dialogue": text}


def _file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _character_cache_root(character_id):
    """Validated approved-scene cache directory for one character.

    The id comes from manifest/profile/project data and this directory
    is later recursively deleted on identity change, so it must never
    be trusted as a path: only a UUID or strict slug is accepted, the
    resolved directory must sit directly under the cache parent, and
    a symlinked cache directory is rejected outright.
    """
    import re
    value = str(character_id or "")
    if not (re.fullmatch(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                         r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", value)
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value)):
        raise ValueError(
            "A saved character profile is required to reuse approved "
            "scenes.")
    parent = DATA_DIR / "approved-video-scenes"
    root = parent / value
    if root.is_symlink():
        raise ValueError(
            "The approved-scene cache path is a symbolic link; "
            "refusing to use or delete it.")
    if root.resolve().parent != parent.resolve():
        raise ValueError(
            "The approved-scene cache path escapes its cache "
            "directory; refusing to use or delete it.")
    return root


def _approved_segment_cache(character_id, index):
    """Return the durable clip and metadata paths for a checked scene segment."""
    root = _character_cache_root(character_id)
    return root / f"scene-{index + 1}.mp4", root / f"scene-{index + 1}.json"


def render_character_video(project, model, output, run, progress, duration_ready=None,
                           cancel_check=None, job_id=None):
    """Drive short consecutive LTX clips with one continuous recording of the saved voice."""
    from tara.video import video_dimensions, video_frame_count
    from tara.video_styles import style_direction
    from tara.voice import ffmpeg_executable
    manifest = project["manifest"]
    profiles = manifest.get("character_profiles") or []
    refs = manifest.get("reference_image_paths") or []
    if not profiles or not refs:
        raise ValueError("Generate a character portrait before generating its video.")
    character = profiles[0]
    character_ids = manifest.get("character_ids") or []
    character_id = character_ids[0] if character_ids else character.get("id")
    if not character_id:
        character_id = project["id"]
    cache_root = _character_cache_root(character_id)
    # Voice-only edits must not wipe the approved-scene cache: segment cache
    # keys already include the synthesized audio hash.
    identity_profile = {k: v for k, v in character.items()
                        if k not in {"voice_name", "voice_description", "voice_profile",
                                     "voice_reference_video_id", "voice_language"}}
    identity_data = {"profile": identity_profile, "reference_sha256": _file_sha256(refs[0])}
    identity_fingerprint = hashlib.sha256(
        json.dumps(identity_data, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()
    identity_file = cache_root / "character-identity.json"
    try:
        saved_identity = json.loads(identity_file.read_text(encoding="utf-8")) if identity_file.is_file() else {}
    except (OSError, ValueError):
        saved_identity = {}
    if cache_root.exists() and saved_identity.get("fingerprint") != identity_fingerprint:
        shutil.rmtree(cache_root)
    cache_root.mkdir(parents=True, exist_ok=True)
    staged_identity = identity_file.with_suffix(".json.tmp")
    staged_identity.write_text(json.dumps({"fingerprint": identity_fingerprint}, indent=2), encoding="utf-8")
    os.replace(staged_identity, identity_file)
    ffmpeg = ffmpeg_executable()
    if not ffmpeg:
        raise ValueError("Character video requires FFmpeg.")
    fps = int(project["frame_rate"])
    duration = float(project["target_duration"])
    width, height = video_dimensions(project)
    with tempfile.TemporaryDirectory(prefix="tara-character-video-", dir=Path(output).parent) as directory:
        root = Path(directory)
        progress("Prepare character image for animation…", 0.005)
        # Stage the saved portrait before speech synthesis so character setup is
        # visible as its own pipeline step and ready when animation begins.
        canvas = root / "studio-anchor.png"
        run([ffmpeg, "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
             f"color=c=0xB9A99D:s={width}x{height}", "-i", str(refs[0]), "-filter_complex",
             # 78% canvas is the measured-best framing on the the character test
             # (-125ms/0.561); filling the frame (96%) plus a close-talking
             # prompt measured worse (-375..-500ms, corr ~0.3, mouth barely
             # opening), so do not enlarge without re-measuring.
             f"[1:v]scale={int(width * .78)}:{int(height * .78)}:force_original_aspect_ratio=decrease[fg];"
             "[0:v][fg]overlay=(W-w)/2:(H-h)/2", "-frames:v", "1", str(canvas)])
        progress("Prepare character's voice…", 0.02)
        speech, seconds = synthesize_dialogue(
            manifest["character_video_dialogue"], character, root, run,
            lambda message, fraction: progress(message, min(0.12, max(0.01, fraction * 0.12)))
        )
        # Measure where speech actually starts/ends inside the synthesized
        # file. Raw file length includes leading/trailing silence; using it
        # (or the longer planned duration) left a silent tail of up to
        # seconds in which the mouth kept moving after the voice ended.
        from tara.lip_sync_timing import (LEAD_IN_SECONDS,
                                          SPEECH_PRE_ROLL_SECONDS,
                                          aligned_duration, speech_bounds,
                                          window_energies)
        speech_energies, speech_window = window_energies(speech)
        bounds = speech_bounds(speech_energies, speech_window)
        if bounds is None:
            # Fail before the expensive render instead of silently using
            # the raw file length, which reintroduces the silent tail.
            raise ValueError(
                "Tara could not measure audible speech in the synthesized "
                "character voice, so the video length cannot be aligned "
                "to the dialogue. Choose another voice and try again.")
        trim_start = max(0.0, bounds[0] - SPEECH_PRE_ROLL_SECONDS)
        speech_seconds = bounds[1] - trim_start
        speech_start = LEAD_IN_SECONDS + (bounds[0] - trim_start)
        speech_end = LEAD_IN_SECONDS + speech_seconds
        duration = aligned_duration(duration, speech_seconds, fps)
        if duration > 30:
            raise ValueError("Shorten the video dialogue to fit a 30 second character reference video.")
        project["target_duration"] = duration
        if duration_ready:
            duration_ready(duration)
        progress(f"Character voice ready ({seconds:.1f}s). Preparing animation audio…", 0.14)
        audio = root / "full.wav"
        # Speech starts after a short lead-in: the first frames are anchored
        # to the static portrait (mouth closed), so speech at t=0 always
        # looks late. The same padded timeline feeds every segment slice
        # and the final mux, so mouth and voice share one clock.
        from tara.lip_sync_timing import speech_pad_filter
        run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(speech),
             "-af", speech_pad_filter(duration, trim_start),
             "-ar", "48000", "-ac", "1", str(audio)])
        total = round(duration * fps)
        # Shorter segments keep the video decoder within the Metal memory
        # budget on Macs with 24 GB or less of unified memory.
        try:
            memory = int(subprocess.check_output(["/usr/sbin/sysctl", "-n", "hw.memsize"],
                                                 text=True, timeout=5).strip())
        except (OSError, ValueError, subprocess.SubprocessError):
            memory = 0
        # Fewer, longer segments = fewer LTX process/model loads (the
        # dominant cost) and better gait continuity. A clip up to 4s is
        # one segment on every RAM tier (culinary scenes already render
        # 4s at 576p on <=32 GB Macs); longer clips split by RAM tier.
        from tara.lip_sync_timing import character_segment_count
        segment_count = min(total, character_segment_count(duration, memory))
        boundaries = [(index * total // segment_count, (index + 1) * total // segment_count)
                      for index in range(segment_count)]
        # Snap cuts to speech pauses: a segment whose audio slice starts
        # mid-word resets mouth state and breaks sync at the boundary.
        from tara.lip_sync_timing import snap_boundaries_to_pauses, window_energies
        energies, window_seconds = window_energies(audio)
        boundaries = snap_boundaries_to_pauses(boundaries, fps, energies, window_seconds)
        clips = []
        generation_records = []
        import re
        guidance = re.split(r"\b(?:dialogue|spoken line)\s*:", str(character.get("video_guidance") or ""),
                            maxsplit=1, flags=re.I)[0].strip()
        prompt = build_character_prompt(
            style_direction(manifest.get("visual_style")), character, guidance)
        use_dev_a2v = A2V_PREFER_DEV and dev_a2v_available(model)
        if A2V_PREFER_DEV and not use_dev_a2v:
            progress("Dev LTX transformer not in model pack; falling back to "
                     "distilled a2v.", 0.14)
        from tara.scene_speech import visual_only_prompt
        from tara.video import with_clean_frame_directive
        # Keep the uncleaned base: each segment appends its own mouth
        # direction (silent lead-in / speaking / speech ends / silent tail)
        # and is cleaned as a whole, so no segment is directed to speak
        # through silence and no dialogue text enters any visual prompt.
        base_prompt = prompt
        previous_clip = None
        previous_count = 0
        progress("Load video model…", 0.14)
        for index, (start, end) in enumerate(boundaries):
            count = end - start
            # Carry a short overlap and two poses from the previous clip. A single
            # standing anchor at every boundary restarts the gait on each segment.
            overlap = min(5, previous_count) if previous_clip else 0
            length = (count + overlap) / fps
            frames = video_frame_count(length, fps)
            progress(f"Animate scenes · Animation stage {index + 1} of {segment_count}",
                     0.14 + 0.82 * start / total)
            part_audio, raw, clip = root / f"audio-{index}.wav", root / f"raw-{index}.mp4", root / f"clip-{index}.mp4"
            from tara.lip_sync_timing import segment_speech_direction
            prompt = with_clean_frame_directive(visual_only_prompt(
                base_prompt + " " + segment_speech_direction(
                    start / fps, end / fps, speech_start, speech_end), manifest))
            from tara.lip_sync_timing import segment_audio_filter
            run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(audio),
                 "-af", segment_audio_filter(start, overlap, frames, fps),
                 "-t", str(frames / fps + 0.5), "-ar", "48000", "-ac", "1", str(part_audio)])
            cache_clip, cache_metadata = _approved_segment_cache(character_id, index)
            cache_key_data = {
                "version": A2V_CACHE_VERSION,
                "a2v_mode": "dev" if use_dev_a2v else "distilled",
                "a2v_stage1_steps": A2V_STAGE1_STEPS if use_dev_a2v else 8,
                "a2v_stage2_steps": A2V_STAGE2_STEPS,
                "a2v_cfg_scale": A2V_CFG_SCALE if use_dev_a2v else None,
                "model_id": model.get("id"),
                "model_path": model.get("model_path"),
                "prompt": prompt,
                "start_frame": start,
                "end_frame": end,
                "fps": fps,
                "width": width,
                "height": height,
                "render_ladder": render_dimension_ladder(width, height, memory),
                "frames": frames,
                "audio_sha256": _file_sha256(part_audio),
                "anchor_sha256": _file_sha256(canvas),
                "previous_clip_sha256": _file_sha256(previous_clip) if previous_clip else "",
            }
            cache_key = hashlib.sha256(json.dumps(cache_key_data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
            try:
                saved = json.loads(cache_metadata.read_text(encoding="utf-8")) if cache_metadata.is_file() else {}
            except (OSError, ValueError):
                saved = {}
            reused = cache_clip.is_file() and saved.get("fingerprint") == cache_key and saved.get("text_check") == "clear"
            if not reused:
                # Earlier app versions kept approved clips under the project id. Search
                # their metadata by full input fingerprint so only an exact visual/audio
                # match can be promoted into this character's reusable cache.
                cache_parent = DATA_DIR / "approved-video-scenes"
                for candidate_meta in cache_parent.glob(f"*/scene-{index + 1}.json"):
                    candidate_clip = candidate_meta.with_suffix(".mp4")
                    if (candidate_clip == cache_clip
                            or candidate_meta.is_symlink()
                            or candidate_clip.is_symlink()
                            or not candidate_clip.is_file()):
                        continue
                    try:
                        candidate = json.loads(candidate_meta.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        continue
                    if candidate.get("fingerprint") == cache_key and candidate.get("text_check") == "clear":
                        shutil.copy2(candidate_clip, cache_clip)
                        promoted = cache_metadata.with_suffix(".json.tmp")
                        promoted.write_text(json.dumps({"fingerprint": cache_key, "text_check": "clear",
                                                        "identity_fingerprint": identity_fingerprint}, indent=2),
                                            encoding="utf-8")
                        os.replace(promoted, cache_metadata)
                        saved = candidate
                        reused = True
                        break
            if reused:
                shutil.copy2(cache_clip, clip)
                progress(f"Reuse approved animation scene {index + 1} of {segment_count}",
                         0.14 + 0.82 * end / total)
            else:
                for attempt in range(3):
                    runtime_python = Path(model["runtime_path"]).with_name("python")
                    if previous_clip:
                        first, last = root / f"carry-start-{index}.png", root / f"carry-end-{index}.png"
                        for frame, destination in ((previous_count - overlap, first), (previous_count - 1, last)):
                            run([ffmpeg, "-nostdin", "-v", "error", "-y",
                                 "-ss", str(frame / fps), "-i", str(previous_clip),
                                 "-frames:v", "1", str(destination)])
                        images = [(first, 0, "1.0", "replace")]
                        if overlap > 1:
                            images.append((last, overlap - 1, "0.85", "guide"))
                    else:
                        # Pre-shot guide (-1 = look still just before the
                        # clip): guides identity without pinning the
                        # portrait's mouth pose. A frame-0 guide at 0.85 was
                        # tried and measured worse on the the character test (mouth
                        # stayed in the portrait smile, offset hit the
                        # -500ms diagnostic bound, correlation ~0.3 vs
                        # -125ms/0.561 before), so the softer pre-shot
                        # anchor stays.
                        images = [(canvas, -1, "0.65", "guide")]
                    ladder = render_dimension_ladder(width, height, memory)
                    command = None  # built per ladder size below
                    # A Metal GPU timeout during Gemma encoding killed a
                    # whole generation 23 s in (2026-12-27 the character test)
                    # even though the same render succeeds on retry;
                    # it is a transient watchdog/memory-pressure fault,
                    # not a bad prompt or model. Retry twice with a
                    # pause so unified memory can drain.
                    # Never retry same size on Metal OOM: shrink render
                    # resolution each attempt (upscaled later), pause for
                    # unified memory to drain, fail fast after ladder ends.
                    for gpu_attempt, (render_w, render_h) in enumerate(ladder):
                        command = build_a2v_command(
                            runtime_python, model,
                            seed=4100 + index * 137 + attempt * 7919,
                            width=render_w, height=render_h, frames=frames, fps=fps,
                            output=raw, prompt=prompt, audio=part_audio,
                            images=images, use_dev=use_dev_a2v)
                        try:
                            run(command)
                            break
                        except Exception as exc:
                            summary = error_summary(exc)
                            if gpu_attempt == len(ladder) - 1 or not is_gpu_memory_error(summary):
                                raise
                            next_w, next_h = ladder[gpu_attempt + 1]
                            progress(
                                f"Video model GPU memory limit at {render_w}x{render_h}; "
                                f"retrying animation stage {index + 1} at {next_w}x{next_h}…",
                                0.14 + 0.82 * start / total)
                            import time
                            time.sleep(20)
                    vf = (f"trim=start_frame={overlap},setpts=PTS-STARTPTS," if overlap else "") + f"scale={width}:{height}:flags=lanczos"
                    filters = ["-vf", vf]
                    run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(raw), *filters, "-frames:v", str(count),
                         "-r", str(fps), "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                         "-pix_fmt", "yuv420p", str(clip)])
                    from tara.video_text_check import (VideoTextCheckError, inspect_video_text,
                                                       requested_apparel_text, save_video_text_evidence)
                    text_check = inspect_video_text(clip, cancel_check or (lambda: None),
                                                    requested_apparel_text(manifest))
                    if text_check.get("status") == "unavailable":
                        raise VideoTextCheckError(
                            f"Tara could not inspect character animation segment {index + 1} for visible text. "
                            "Generation stopped before rendering later segments.")
                    if text_check.get("status") == "text_detected" and attempt < 2:
                        progress(f"Visible text in animation stage {index + 1}; rendering a clean version…",
                                 0.14 + 0.82 * start / total)
                        continue
                    if text_check.get("status") == "text_detected":
                        evidence = save_video_text_evidence(clip, text_check, project["id"], job_id or "")
                        detail = f" Detector: {text_check.get('reason', 'unknown')}"
                        if text_check.get("text"):
                            detail += f"; recognized {text_check['text']!r} at confidence {text_check.get('confidence', 'unknown')}."
                        seconds = start / fps + float(text_check.get("seconds") or 0)
                        raise VideoTextCheckError(
                            f"Visible text detected near {seconds:.1f}s in character animation segment {index + 1}. "
                            f"Generation stopped before later segments.{detail} "
                            + (f"Frame and detector evidence: {evidence}." if evidence else ""))
                    from tara.generation_record import build_generation_record
                    segment_record = build_generation_record(
                        model=model,
                        seed=4100 + index * 137 + attempt * 7919,
                        prompt=prompt, source="character_video_segment",
                        params={"segment_index": index, "width": width,
                                "height": height, "fps": fps,
                                "frames": frames, "attempt": attempt,
                                "a2v_mode": "dev" if use_dev_a2v else "distilled",
                                "a2v_stage1_steps": A2V_STAGE1_STEPS if use_dev_a2v else 8,
                                "a2v_stage2_steps": A2V_STAGE2_STEPS,
                                "a2v_cfg_scale": A2V_CFG_SCALE if use_dev_a2v else None,
                                "a2v_cache_version": A2V_CACHE_VERSION})
                    generation_records.append(segment_record)
                    cache_clip.parent.mkdir(parents=True, exist_ok=True)
                    staged_clip = cache_clip.with_suffix(".mp4.tmp")
                    shutil.copy2(clip, staged_clip)
                    os.replace(staged_clip, cache_clip)
                    staged_metadata = cache_metadata.with_suffix(".json.tmp")
                    staged_metadata.write_text(json.dumps({"fingerprint": cache_key, "text_check": "clear",
                                                           "identity_fingerprint": identity_fingerprint,
                                                           "generation_record": segment_record}, indent=2),
                                               encoding="utf-8")
                    os.replace(staged_metadata, cache_metadata)
                    break
            if reused:
                saved_record = saved.get("generation_record")
                if isinstance(saved_record, dict):
                    generation_records.append(saved_record)
            clips.append(clip)
            previous_clip, previous_count = clip, count
        progress("Assemble video…", 0.96)
        listing = root / "clips.txt"
        listing.write_text("".join(f"file '{clip.name}'\n" for clip in clips))
        assembled = root / "assembled.mp4"
        run([ffmpeg, "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "1", "-i", str(listing),
             "-map", "0:v:0", "-an", "-c:v", "copy", "-movflags", "+faststart", str(assembled)])
        progress("Synchronize voice…", 0.98)
        # Hard-trim the mux to the frame-quantized duration (speech end +
        # <=0.5s tail): no container/AAC padding may extend the video past
        # the point where the voice has finished.
        reference = root / "reference.mp4"
        run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(assembled), "-i", str(audio),
             "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac",
             "-frames:v", str(total), "-t", f"{duration:.6f}",
             "-movflags", "+faststart", str(reference)])
        # Preferred finish: LTX LipDub re-sync pass over the assembled
        # clip (its audio track is the target voice), then remux the
        # original voice because lipdub output audio is a degraded VAE
        # reconstruction. Absent LoRA or a failed pass keeps the a2v
        # result and says so in progress -- never a silent fallback.
        # Recorded in the returned generation records whatever happens,
        # so a kept-a2v export never looks like lip-sync refinement
        # succeeded.  Return shape (a list of records) is unchanged.
        lipdub_status = {"status": "absent", "attempts": 0,
                         "reason": "LipDub LoRA / LTX-2.3 pack not installed"}
        lora = lipdub_lora_path(model) if LIPDUB_PREFER else None
        lipdub_pack, lipdub_gemma = lipdub_model_pack(model) if lora else (None, None)
        if lora is not None and lipdub_pack is None:
            progress("LipDub LoRA found but no LTX-2.3 pack + Gemma 3 "
                     "installed for it; keeping the audio-driven "
                     "animation.", 0.99)
            lipdub_status["reason"] = ("LipDub LoRA found but no LTX-2.3 "
                                       "pack + Gemma 3 installed")
            lora = None
        lipdubbed = None
        if lora is not None:
            progress("Lip-sync refinement (LTX LipDub)…", 0.985)
            candidate = root / "lipdubbed.mp4"
            runtime_python = Path(model["runtime_path"]).with_name("python")
            # Reference for lipdub: capped resolution (see
            # lipdub_dimensions) and padded to the 8k+1 latent grid
            # by cloning the last frame / padding silence, so the
            # silent tail is not rounded away by the reference loader.
            padded = lipdub_padded_frames(total)
            # 448x768 and 384x640 both died with Metal OOM on the
            # 24 GB Mac (2026-12-27 lipdub4 log), wasting ~9 min per
            # attempt. Start at 320x576, retry 256x448; result is
            # scaled back up in the final remux.
            attempts = [lipdub_dimensions(width, height, 320, 576) + (True,),
                        lipdub_dimensions(width, height, 256, 448) + (True,)]
            if attempts[1][:2] == attempts[0][:2]:
                attempts = attempts[:1]
            last_error = None
            for attempt_index, (try_w, try_h, low_ram) in enumerate(attempts):
                lipdub_status["attempts"] = attempt_index + 1
                lipdub_ref = root / f"lipdub-reference-{attempt_index}.mp4"
                try:
                    run([ffmpeg, "-nostdin", "-v", "error", "-y",
                         "-i", str(reference),
                         "-vf", (f"scale={try_w}:{try_h}:flags=lanczos,"
                                 f"tpad=stop_mode=clone:stop_duration="
                                 f"{(padded - total) / fps:.6f}"),
                         "-af", "apad", "-frames:v", str(padded),
                         "-t", f"{padded / fps:.6f}", "-r", str(fps),
                         "-c:v", "libx264", "-preset", "veryfast",
                         "-crf", "18", "-pix_fmt", "yuv420p",
                         "-c:a", "aac", str(lipdub_ref)])
                    if candidate.exists():
                        candidate.unlink()
                    run(build_lipdub_command(
                        runtime_python, model, seed=4100, width=try_w,
                        height=try_h, output=candidate,
                        prompt=build_lipdub_prompt(character, guidance),
                        reference_video=lipdub_ref, lora=lora,
                        pack=lipdub_pack, gemma=lipdub_gemma,
                        low_ram=low_ram))
                except Exception as exc:
                    last_error = exc
                    # Retry smaller only on GPU-memory errors; any
                    # other failure (missing file, bad prompt, CLI
                    # error) fails fast instead of wasting minutes
                    # repeating it at a smaller size.
                    retry = (attempt_index + 1 < len(attempts)
                             and is_gpu_memory_error(error_summary(exc)))
                    progress(
                        f"LipDub attempt {attempt_index + 1} at "
                        f"{try_w}x{try_h} failed ({error_summary(exc)})."
                        + (" Retrying smaller…" if retry
                           else " Keeping the audio-driven animation."),
                        0.99)
                    if retry:
                        continue
                    break
                if candidate.is_file() and candidate.stat().st_size > 0:
                    lipdubbed = candidate
                    from tara.generation_record import build_generation_record
                    generation_records.append(build_generation_record(
                        model=model, seed=4100,
                        prompt=build_lipdub_prompt(character, guidance),
                        source="character_video_lipdub",
                        params={"lora": str(lora),
                                "reference_strength": LIPDUB_REFERENCE_STRENGTH,
                                "width": try_w, "height": try_h,
                                "low_ram": low_ram,
                                "fps": fps, "frames": padded}))
                    lipdub_status.update(
                        status="complete", reason="", width=try_w,
                        height=try_h)
                    progress(
                        f"LipDub refinement complete at {try_w}x{try_h}.",
                        0.99)
                    break
                last_error = RuntimeError("LipDub produced no output")
                progress("LipDub produced no output; "
                         "keeping the audio-driven animation.", 0.99)
                break
            if lipdubbed is None and last_error is not None:
                lipdub_status.update(
                    status="failed", reason=error_summary(last_error))
                progress(f"LipDub refinement failed "
                         f"({error_summary(last_error)}); keeping the "
                         "audio-driven animation.", 0.99)
        else:
            progress("LipDub LoRA / LTX-2.3 pack not installed; keeping the "
                     "audio-driven animation. Add a LipDub IC-LoRA to "
                     "the model pack to enable lip re-sync.", 0.99)
        final_video = lipdubbed or reference
        if lipdubbed is not None:
            # Text-check the refined video too: lipdub must not
            # reintroduce burned-in text past the export protections.
            from tara.video_text_check import inspect_video_text, requested_apparel_text
            check = inspect_video_text(lipdubbed, cancel_check or (lambda: None),
                                       requested_apparel_text(manifest))
            if check.get("status") != "clear":
                lipdub_status.update(
                    status="text_rejected",
                    reason=str(check.get("status") or "text check"))
                progress("LipDub output failed the visible-text check; "
                         "keeping the audio-driven animation.", 0.99)
                final_video = reference
        if final_video is lipdubbed and lipdubbed is not None:
            # LipDub ran at capped resolution with padded frames:
            # scale back to the character size and trim to the exact
            # aligned duration with the original voice.
            run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(final_video),
                 "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0",
                 "-vf", f"scale={width}:{height}:flags=lanczos",
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
                 "-pix_fmt", "yuv420p", "-c:a", "aac",
                 "-frames:v", str(total), "-r", str(fps),
                 "-t", f"{duration:.6f}", "-movflags", "+faststart",
                 str(output)])
        else:
            run([ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(final_video),
                 "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0",
                 "-c:v", "copy", "-c:a", "aac", "-frames:v", str(total),
                 "-t", f"{duration:.6f}", "-movflags", "+faststart",
                 str(output)])
        from tara.generation_record import build_generation_record
        generation_records.append(build_generation_record(
            model=model, seed=4100,
            prompt=build_lipdub_prompt(character, guidance),
            source="character_video_lipdub_status",
            params={"lipdub_status": lipdub_status["status"],
                    "lipdub_reason": lipdub_status["reason"],
                    "lipdub_attempts": lipdub_status["attempts"],
                    "width": lipdub_status.get("width", width),
                    "height": lipdub_status.get("height", height)}))
        # Advisory only: measure mouth-vs-voice offset so a bad render is
        # visible in the log; never block the finished video on it.
        try:
            from tara.lip_sync import diagnose_lip_sync
            sync = diagnose_lip_sync(output, cancel_check or (lambda: None))
            if sync.get("status") == "diagnostic_only":
                # offset_ms > 0 means the mouth is late; < 0 means it
                # moves before the voice (e.g. ignoring the lead-in).
                progress(f"Lip-sync check: mouth offset {sync.get('offset_ms')}ms "
                         f"(positive = mouth late), correlation "
                         f"{sync.get('correlation')} (advisory).", 0.99)
        except Exception as exc:  # advisory only, but never silent
            progress(f"Lip-sync check unavailable: {error_summary(exc)}", 0.99)
        progress("Character video ready for review…", 1)
        return generation_records
