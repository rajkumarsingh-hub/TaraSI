"""Run one offline Gemma story-planning request in the isolated MLX runtime."""
import contextlib
import json
import sys


def main():
    request = json.load(sys.stdin)
    messages = request.get("messages") or []
    schema = request.get("format")
    # Gemma's chat template does not accept a system role. Preserve all
    # instructions in one user turn, including any validation corrections.
    prompt = "\n\n".join(str(message.get("content") or "") for message in messages)
    prompt += "\n\nReturn only one complete JSON object matching this schema:\n" + json.dumps(schema, separators=(",", ":"))
    with contextlib.redirect_stdout(sys.stderr):
        from mlx_lm import load
        from mlx_lm.generate import stream_generate
        from mlx_lm.sample_utils import make_sampler
        model, tokenizer = load(sys.argv[1])
        tokens = tokenizer.apply_chat_template([{"role": "user", "content": prompt}],
                                               add_generation_prompt=True, tokenize=True)
        options = request.get("options") or {}
        sampler = make_sampler(temp=float(options.get("temperature", 0.0)))
        chunks, last = [], None
        for response in stream_generate(model, tokenizer, tokens, max_tokens=int(options.get("num_predict", 8192)),
                                        sampler=sampler):
            chunks.append(response.text)
            last = response
    content = "".join(chunks).strip()
    if content.startswith("```"):
        content = content.split("\n", 1)[-1].removesuffix("```").strip()
    json.dump({"message": {"role": "assistant", "content": content}, "done": True,
               "done_reason": last.finish_reason if last else "stop",
               "eval_count": last.generation_tokens if last else 0}, sys.stdout)


if __name__ == "__main__":
    main()
