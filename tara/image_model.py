"""Local image rendering: FLUX.2 Klein 4B multi-reference editing and
Z-Image-Turbo (mflux MLX) master-reference generation.

Both models are Apache-2.0 (see tara/model_licences.py). Klein natively
conditions on several reference images (character + location + prop);
Z-Image-Turbo in mflux is text-to-image plus single-image img2img, so
it cannot anchor identity/location/prop at once. Hybrid mode therefore
uses Z-Image for ONE master location/style reference and Klein for the
scenes. Models load sequentially per render call (one process each),
which keeps a 24 GB Mac within memory; nothing stays resident.
"""
import base64
import os
from pathlib import Path
import secrets
import tempfile

from tara.config import DATA_DIR
from tara.image_render_progress import run_image_renderer


def image_model_status():
    runtime = DATA_DIR / "runtime" / "character-image" / "bin"
    weights = DATA_DIR / "models" / "flux2-klein-4b-8bit"
    required = ("transformer/model.safetensors.index.json", "transformer/0.safetensors",
                "transformer/1.safetensors", "text_encoder/model.safetensors.index.json",
                "text_encoder/0.safetensors", "text_encoder/1.safetensors",
                "vae/0.safetensors", "vae/model.safetensors.index.json", "tokenizer/tokenizer.json",
                "tokenizer/tokenizer_config.json")
    ready = (all((weights / name).is_file() for name in required)
             and all((runtime / name).is_file() for name in ("mflux-generate-flux2", "mflux-generate-flux2-edit")))
    files = [p for p in weights.rglob("*.safetensors") if p.is_file()]
    parts = weights / ".range-parts"
    if parts.is_dir():
        # Range .tmp files hold previously received bytes; .tail files
        # contain the remaining range currently being transferred.
        files += [p for p in parts.rglob("*") if p.is_file()]
    else:
        files += list((weights / ".cache" / "huggingface" / "download").rglob("*.incomplete"))
    downloaded = 0
    for path in files:
        try:
            downloaded += path.stat().st_size
        except FileNotFoundError:
            pass
    total = 8569552566
    return {"ready": ready, "runtime": runtime, "weights": weights,
            "downloaded_bytes": min(downloaded, total), "total_bytes": total}


def render_local_image(prompt, references, output, width, height, cancel, progress):
    model = image_model_status()
    if not model["ready"]:
        raise ValueError("Install the local FLUX image runtime and weights using scripts/install_character_image_macos.sh.")
    with tempfile.TemporaryDirectory(prefix="tara-image-references-") as directory:
        paths = []
        for index, encoded in enumerate(references[:4]):
            raw = base64.b64decode(encoded, validate=True)
            suffix = ".png" if raw.startswith(b"\x89PNG\r\n\x1a\n") else ".jpg" if raw.startswith(b"\xff\xd8\xff") else ""
            if not suffix:
                raise ValueError("Reference images must be PNG or JPEG.")
            path = Path(directory) / f"reference-{index}{suffix}"
            path.write_bytes(raw)
            paths.append(str(path))
        executable = model["runtime"] / ("mflux-generate-flux2-edit" if paths else "mflux-generate-flux2")
        command = [str(executable), "--model", str(model["weights"]), "--base-model", "flux2-klein-4b",
                   "--prompt", prompt, "--width", str(width), "--height", str(height), "--steps", "4",
                   "--seed", str(secrets.randbelow(2**31)), "--output", str(output)]
        if paths:
            command.extend(["--image-paths", *paths])
        return run_image_renderer(command, cancel, progress, env={**os.environ, "HF_HUB_OFFLINE": "1"})


IMAGE_MODES = ("klein", "z", "hybrid")


def normalize_image_mode(value):
    """klein (default until hybrid is verified) | z | hybrid."""
    mode = str(value or "").strip().casefold()
    return mode if mode in IMAGE_MODES else "klein"


def z_image_status():
    runtime = DATA_DIR / "runtime" / "character-image" / "bin"
    weights = Path(os.environ.get("TARA_Z_IMAGE_MODEL") or
                   DATA_DIR / "models" / "z-image-turbo-mflux-4bit")
    executable = runtime / "mflux-generate-z-image-turbo"
    ready = executable.is_file() and weights.is_dir() and any(
        weights.rglob("*.safetensors"))
    downloaded = sum(p.stat().st_size for p in weights.rglob("*")
                     if p.is_file()) if weights.is_dir() else 0
    return {"ready": ready, "runtime": runtime, "weights": weights,
            "executable": executable, "downloaded_bytes": downloaded,
            "name": "Z-Image-Turbo (Apache-2.0)",
            "licence": "Apache-2.0", "multi_reference": False}


def render_z_image(prompt, output, width, height, cancel, progress,
                   reference=None, strength=0.55, seed=None):
    """Z-Image-Turbo via mflux: text-to-image, or single-image img2img.

    `reference` is one image path (img2img); there is no multi-reference
    conditioning, so identity/location/prop anchoring stays with Klein.
    """
    model = z_image_status()
    if not model["ready"]:
        raise ValueError(
            "Z-Image-Turbo is not installed. Install the mflux runtime "
            "with mflux-generate-z-image-turbo and the "
            "z-image-turbo-mflux-4bit weights under ~/.tara/models "
            "(Apache-2.0), or choose Klein only.")
    command = [str(model["executable"]), "--model", str(model["weights"]),
               "--prompt", prompt, "--width", str(width),
               "--height", str(height), "--steps", "8",
               "--seed", str(seed if seed is not None
                             else secrets.randbelow(2**31)),
               "--output", str(output)]
    if reference:
        command.extend(["--image-path", str(reference),
                        "--image-strength", str(strength)])
    return run_image_renderer(command, cancel, progress,
                              env={**os.environ, "HF_HUB_OFFLINE": "1"})


def render_master_reference(prompt, output, width, height, cancel,
                            progress, mode="hybrid"):
    """One master location/style reference. Hybrid/Z use Z-Image when
    installed and fail directly (no silent Klein substitute) so the
    chosen mode is what actually ran; Klein mode uses Klein."""
    mode = normalize_image_mode(mode)
    if mode in ("z", "hybrid"):
        return "z-image-turbo", render_z_image(
            prompt, output, width, height, cancel, progress)
    return "flux2-klein-4b", render_local_image(
        prompt, [], output, width, height, cancel, progress)


SCENE_NOT_REFERENCE = (
    "NEW SCENE, NOT A REFERENCE COPY: invent a new pose, action, "
    "setting, framing and background for this shot. Any reference "
    "supplies identity and clothing design only; never copy a "
    "reference pose, composition, plain or black background, or "
    "reference-sheet layout. The named location, action and props "
    "must be visibly present in a complete environment. ")


def render_scene_image(mode, prompt, references, output, width, height,
                       cancel, progress):
    """Scene render by mode. Hybrid scenes are Klein multi-reference
    edits (master + character + prop). Z-only scenes are Z
    text-to-image: img2img from the character sheet copied its
    standing pose and black background into scenes (verified on
    Mac, scene 2), so references are identity guidance in the
    prompt text only, never an img2img base. Returns
    (model_name, result).
    """
    mode = normalize_image_mode(mode)
    if mode == "z":
        return "z-image-turbo", render_z_image(
            SCENE_NOT_REFERENCE + prompt, output, width, height,
            cancel, progress, reference=None)
    return "flux2-klein-4b", render_local_image(
        SCENE_NOT_REFERENCE + prompt, references, output, width,
        height, cancel, progress)
