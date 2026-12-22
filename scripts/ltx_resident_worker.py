"""Local LTX worker. Run with the LTX environment's Python, not Tara's Python."""
import json
import os
import sys
import traceback
from pathlib import Path


class ResidentRenderer:
    def __init__(self):
        self.pipe = None
        self.key = None

    def render(self, argv):
        from ltx_pipelines_mlx import cli
        from ltx_pipelines_mlx.distilled import DistilledPipeline
        from ltx_core_mlx.utils.memory import aggressive_cleanup

        args = cli._build_parser().parse_args(argv)
        if args.command not in ("generate", "a2v") or not args.distilled or args.dfr:
            raise ValueError("Resident worker supports only distilled generate and a2v.")
        if (getattr(args, "lora", None) or args.negative_prompt
                or getattr(args, "num_generated_keyframes", 0) or args.enable_teacache):
            raise ValueError("Unsupported resident pipeline options.")
        key = (args.command, args.model, args.gemma)
        if key != self.key:
            self.pipe = None
            aggressive_cleanup()
            cls = DistilledPipeline
            if args.command == "a2v":
                from ltx_pipelines_mlx.a2vid_distilled import A2VidDistilledPipeline
                cls = A2VidDistilledPipeline
            self.pipe = cls(model_dir=args.model, gemma_model_id=args.gemma,
                            low_memory=True, low_ram_streaming=False)
            self.key = key
        pipe = self.pipe
        pipe.verbose = True
        pipe.stepwise = cli._build_stepwise(args)
        pipe.generate_audio = args.command != "a2v" and not getattr(args, "no_audio", False)
        if hasattr(args, "video_decoder"):
            pipe.video_decoder = args.video_decoder
        if hasattr(args, "diffvae_tile"):
            pipe.diffvae_tile = tuple(args.diffvae_tile) if args.diffvae_tile else None
        kwargs = dict(prompt=args.prompt, height=args.height, width=args.width,
                      num_frames=cli._resolve_num_frames_arg(args), frame_rate=args.frame_rate,
                      seed=args.seed, images=args.images)
        for name in ("stage1_steps", "stage2_steps"):
            value = getattr(args, name, None)
            if value is not None:
                kwargs[name] = value
        if getattr(args, "segments", None):
            if args.command == "a2v":
                raise ValueError("This runtime does not support relay with audio conditioning.")
            from ltx_core_mlx.conditioning.prompt_relay import PromptRelayInput
            lengths = [s.length for s in args.segments]
            kwargs["prompt_relay"] = PromptRelayInput(
                local_prompts=[s.text for s in args.segments],
                segment_lengths=lengths if any(n is not None for n in lengths) else None,
                epsilon=args.relay_epsilon, strength=args.relay_strength,
                audio_strength=args.relay_audio_strength, audio_epsilon=args.relay_audio_epsilon)
        try:
            if args.command == "a2v":
                from ltx_pipelines_mlx.a2vid_distilled import encode_source_audio
                from ltx_pipelines_mlx.a2vid_two_stage import decode_with_source_audio
                from ltx_pipelines_mlx.utils.blocks import snap_num_frames
                frames = snap_num_frames(kwargs["num_frames"])
                pipe._source_audio_tokens = encode_source_audio(
                    pipe, args.audio, num_frames=frames, frame_rate=args.frame_rate,
                    start_time=args.audio_start, max_duration=frames / args.frame_rate)
            video, audio = pipe.generate_two_stage(**kwargs)
            # The upstream low-memory save helper drops DiT before decoding.
            # Retain it only in this separately memory-qualified worker.
            pipe._load_decoders()
            pipe.low_memory = False
            if args.command == "a2v":
                decode_with_source_audio(pipe, video, args.output, audio_path=args.audio,
                                         start_time=args.audio_start, num_frames=frames,
                                         frame_rate=args.frame_rate)
            else:
                pipe._decode_and_save_video(video, audio, args.output,
                                            frame_rate=args.frame_rate, seed=args.seed)
        finally:
            pipe.low_memory = True
            if hasattr(pipe, "_source_audio_tokens"):
                pipe._source_audio_tokens = None
            pipe.vae_decoder = pipe.audio_decoder = pipe.vocoder = None
            pipe._loaded = False
            aggressive_cleanup()


def main():
    renderer = ResidentRenderer()
    for line in sys.stdin:
        request = json.loads(line)
        response = Path(request["response"])
        try:
            renderer.render(request["args"])
            result = {"ok": True}
        except BaseException as exc:
            traceback.print_exc()
            result = {"ok": False, "error": type(exc).__name__}
        tmp = response.with_suffix(".tmp")
        tmp.write_text(json.dumps(result))
        os.replace(tmp, response)
        if not result["ok"]:
            return


if __name__ == "__main__":
    main()
