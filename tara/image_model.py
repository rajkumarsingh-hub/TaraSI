"""Local, reference conditioned FLUX image rendering for Image Studio."""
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
