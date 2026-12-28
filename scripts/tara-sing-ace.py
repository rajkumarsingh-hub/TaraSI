"""Run the isolated ACE-Step music runtime for one lyric sheet.

One-shot mode takes a request JSON path. ``--serve`` loads the model once
and answers one JSON request per stdin line with one JSON result per
stdout line, so a song needing several batches does not reload the
singing model for every batch. The parent terminates the worker when
the song is done, freeing its memory for the video model.
"""
import argparse
import json
from pathlib import Path
import sys


def _handler(root):
    from acestep.handler import AceStepHandler
    from acestep.model_downloader import check_main_model_exists
    checkpoints = Path(root) / "checkpoints"
    if not check_main_model_exists(checkpoints):
        raise RuntimeError("ACE-Step model download is incomplete. Finish scripts/install_singing_macos.sh before generating a song.")
    handler = AceStepHandler()
    status, ok = handler.initialize_service(
        project_root=root, config_path="acestep-v15-turbo",
        device="mps", use_mlx_dit=True, use_flash_attention=False)
    if not ok:
        raise RuntimeError(status)
    return handler


def _generate(handler, request):
    from acestep.inference import GenerationConfig, GenerationParams, generate_music
    params = GenerationParams(
        task_type="text2music", caption=request["caption"], lyrics=request["lyrics"],
        vocal_language=request["language"], duration=request["duration"],
        bpm=request["bpm"], timesignature=request.get("timesignature", "4"),
        inference_steps=request.get("inference_steps", 12),
        seed=request["seed"], thinking=bool(request.get("thinking", False)),
        reference_audio=request.get("reference_audio"))
    result = generate_music(handler, None, params,
                            GenerationConfig(batch_size=int(request.get("batch_size", 1)),
                                             use_random_seed=False, audio_format="wav"),
                            save_dir=request["output_dir"])
    if not result.success or not result.audios:
        raise RuntimeError(str(result.error))
    paths = [audio["path"] for audio in result.audios]
    return {"path": paths[0], "paths": paths}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("request", nargs="?")
    parser.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    if args.serve:
        handler = None
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                request = json.loads(line)
                if handler is None:
                    handler = _handler(request["root"])
                print(json.dumps(_generate(handler, request)), flush=True)
            except Exception as exc:  # keep serving; parent decides
                print(json.dumps({"error": str(exc)}), flush=True)
        return
    request = json.loads(Path(args.request).read_text())
    data = _generate(_handler(request["root"]), request)
    Path(request["result"]).write_text(json.dumps(data))


if __name__ == "__main__":
    main()
