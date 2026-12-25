# Local model runtimes

Tara routes installed Ollama and registered GGUF models automatically. Selecting
a different model starts its engine in the background. In-flight requests keep
their server until they finish. The status indicator reports loading errors.

For another local engine, place an enabled JSON manifest in
`~/.tara/model-runtimes/` (or `$TARA_DATA_DIR/model-runtimes/`). Tara reads this
directory when listing or using models; changes do not require an app restart.
Install the engine, its dependencies and model weights first. Only enable
manifests whose executable you trust.

## OpenAI compatible text server

Example, using a locally installed llama-server:

```json
{
  "id": "my-text-model",
  "name": "My text model",
  "enabled": true,
  "kind": "openai-server",
  "executable": "/opt/homebrew/bin/llama-server",
  "model_path": "/absolute/path/model.gguf",
  "served_model": "my-text-model",
  "context_length": 32768,
  "arguments": ["--model", "{model_path}", "--alias", "{model_id}",
                "--host", "127.0.0.1", "--port", "{port}", "--ctx-size", "{context}"]
}
```

The server must expose `/v1/models` and `/v1/chat/completions` on the supplied
loopback port. Its model ID must match `served_model`. Select it under
Settings → AI models → Text, script, and prompt writing. Other OpenAI compatible
engines can use their own executable and arguments.

## Single clip video CLI

```json
{
  "id": "my-video-model",
  "name": "My video model",
  "enabled": true,
  "kind": "video-cli",
  "executable": "/absolute/path/to/video-engine",
  "model_path": "/absolute/path/to/weights",
  "arguments": ["generate", "--model", "{model_path}", "--prompt", "{prompt}",
                "--width", "{width}", "--height", "{height}", "--frames", "{frames}",
                "--fps", "{fps}", "--output", "{output}"],
  "image_arguments": ["--image", "{image}"]
}
```

The executable must write the requested MP4 to `{output}`. Argument names
depend on the engine; adapt the entries to its CLI. When references are present,
`image_arguments` is appended. `{image}` is the first reference and
`{references}` is a JSON array of paths. Select the model under video
generation. This interface supports single clips without native audio. Storyboard
assembly, retakes, section updates and speaking character videos still require
their dedicated adapters. A new incompatible protocol requires an adapter.
