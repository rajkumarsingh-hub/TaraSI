"""Run the isolated ACE-Step music runtime for one lyric sheet."""
import argparse
import json
from pathlib import Path

from acestep.handler import AceStepHandler
from acestep.inference import GenerationConfig, GenerationParams, generate_music


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("request")
    args = parser.parse_args()
    request = json.loads(Path(args.request).read_text())
    from acestep.model_downloader import check_main_model_exists
    checkpoints = Path(request["root"]) / "checkpoints"
    if not check_main_model_exists(checkpoints):
        raise RuntimeError("ACE-Step model download is incomplete. Finish scripts/install_singing_macos.sh before generating a song.")
    handler = AceStepHandler()
    status, ok = handler.initialize_service(
        project_root=request["root"], config_path="acestep-v15-turbo",
        device="mps", use_mlx_dit=True, use_flash_attention=False)
    if not ok:
        raise RuntimeError(status)
    params = GenerationParams(
        task_type="text2music", caption=request["caption"], lyrics=request["lyrics"],
        vocal_language=request["language"], duration=request["duration"],
        bpm=request["bpm"], timesignature=request.get("timesignature", "4"),
        inference_steps=request.get("inference_steps", 12),
        seed=request["seed"], thinking=False,
        reference_audio=request.get("reference_audio"))
    result = generate_music(handler, None, params,
                            GenerationConfig(batch_size=1, use_random_seed=False, audio_format="wav"),
                            save_dir=request["output_dir"])
    if not result.success or not result.audios:
        raise RuntimeError(str(result.error))
    Path(request["result"]).write_text(json.dumps({"path": result.audios[0]["path"]}))


if __name__ == "__main__":
    main()
