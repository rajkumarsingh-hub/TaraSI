import json
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tara.model_providers import LlamaCppProvider, OllamaProvider, provider_for
from tara.runtime import LlamaCppRuntime


class OllamaProviderTests(unittest.TestCase):
    def test_provider_resolution_preserves_ollama_identity(self):
        provider = provider_for("ollama", "http://localhost:11434/")
        self.assertEqual(provider.provider_id, "ollama")
        self.assertEqual(provider.host, "http://localhost:11434")
        with self.assertRaisesRegex(ValueError, "Unsupported model provider"):
            provider_for("unknown")

    def test_chat_and_generate_keep_existing_payload_and_model_ids(self):
        provider = OllamaProvider("http://localhost:11434")
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = b'{"message":{"content":"ok"}}'
        with mock.patch("tara.model_providers.urllib.request.urlopen", return_value=response) as open_url:
            result = provider.chat({"model": "qwen3.5:9b", "stream": False})
        self.assertEqual(result["message"]["content"], "ok")
        self.assertEqual(open_url.call_args.args[0].full_url, "http://localhost:11434/api/chat")
        self.assertEqual(json.loads(open_url.call_args.args[0].data)["model"], "qwen3.5:9b")

    def test_stream_chat_yields_jsonl_and_stops_when_cancelled(self):
        provider = OllamaProvider()
        response = mock.MagicMock()
        response.__enter__.return_value.__iter__.return_value = iter([
            b'{"message":{"content":"one"}}\n', b'{"message":{"content":"two"}}\n',
        ])
        with mock.patch("tara.model_providers.urllib.request.urlopen", return_value=response):
            rows = list(provider.stream_chat({"model": "qwen3.5:9b"}, cancelled=lambda: True))
        self.assertEqual(rows, [])

    def test_discovery_show_running_and_context_limit_share_adapter(self):
        provider = OllamaProvider("http://localhost:11434")
        bodies = [
            {"models": [{"name": "qwen3.5:9b", "capabilities": ["vision"]}]},
            {"model_info": {"qwen3.context_length": 65536}},
            {"model_info": {"qwen3.context_length": 65536}},
            {"models": [{"name": "qwen3.5:9b"}]},
        ]

        def response(body):
            item = mock.MagicMock()
            item.__enter__.return_value.read.return_value = json.dumps(body).encode()
            return item

        with mock.patch("tara.model_providers.urllib.request.urlopen", side_effect=[response(b) for b in bodies]):
            found = provider.discover()
            detail = provider.show("qwen3.5:9b")
            limit = provider.context_limit("qwen3.5:9b")
            running = provider.running_models()
        self.assertEqual(found[0]["capabilities"], ["vision"])
        self.assertEqual(detail["model_info"]["qwen3.context_length"], 65536)
        self.assertEqual(limit, 65536)
        self.assertEqual(running, {"qwen3.5:9b"})

    def test_lifecycle_reports_progress_and_cancels_install(self):
        provider = OllamaProvider(executable="/usr/bin/ollama")
        process = mock.MagicMock()
        process.stdout = iter(["pulling manifest\n", "pulling layers\n"])
        process.poll.return_value = None
        with mock.patch("tara.model_providers.subprocess.Popen", return_value=process):
            with self.assertRaisesRegex(InterruptedError, "cancelled"):
                provider.install("qwen3.5:9b", on_progress=lambda line: line != "pulling layers")
        process.terminate.assert_called_once()
        self.assertEqual(process.wait.call_count, 1)

    def test_lifecycle_remove_reports_progress_and_nonzero_exit(self):
        provider = OllamaProvider(executable="/usr/bin/ollama")
        process = mock.MagicMock()
        process.stdout = iter(["deleted model\n"])
        process.wait.return_value = 1
        progress = []
        with mock.patch("tara.model_providers.subprocess.Popen", return_value=process):
            with self.assertRaisesRegex(RuntimeError, "could not rm"):
                provider.remove("qwen3.5:9b", on_progress=progress.append)
        self.assertEqual(progress, ["deleted model"])


class LlamaCppProviderTests(unittest.TestCase):
    def test_provider_requires_a_loopback_http_endpoint(self):
        self.assertEqual(LlamaCppProvider("http://localhost:11435").provider_id, "llama.cpp")
        for host in ("https://127.0.0.1:11435", "http://192.168.1.5:11435", "http://user@localhost:11435"):
            with self.assertRaisesRegex(ValueError, "loopback"):
                LlamaCppProvider(host)

    def test_openai_request_translation_maps_ollama_images_and_limits(self):
        payload = LlamaCppProvider._openai_payload({
            "model": "llama.cpp:gemma-vision-q4", "stream": False,
            "messages": [{"role": "user", "content": "Describe it", "images": ["YWJj"]}],
            "options": {"temperature": 0.2, "num_predict": 64},
            "tools": [{"type": "function", "function": {"name": "search", "parameters": {}}}],
        }, "gemma-vision-q4")
        self.assertEqual(payload["model"], "gemma-vision-q4")
        self.assertEqual(payload["max_tokens"], 64)
        image = payload["messages"][0]["content"][1]
        self.assertEqual(image["image_url"]["url"], "data:image/jpeg;base64,YWJj")
        self.assertEqual(payload["tools"][0]["function"]["name"], "search")

    def test_chat_normalizes_openai_response_to_ollama_agent_shape(self):
        provider = LlamaCppProvider(model_id="llama.cpp:local-q4")
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({"choices": [{"message": {
            "role": "assistant", "content": "hello", "tool_calls": [{"function": {"name": "search", "arguments": "{}"}}],
        }}]}).encode()
        with mock.patch("tara.model_providers.urllib.request.urlopen", return_value=response) as open_url:
            result = provider.chat({"messages": [{"role": "user", "content": "hi"}]})
        self.assertEqual(result["message"]["content"], "hello")
        self.assertEqual(result["message"]["tool_calls"][0]["function"]["name"], "search")
        self.assertEqual(open_url.call_args.args[0].full_url, "http://127.0.0.1:11435/v1/chat/completions")

    def test_stream_chat_parses_sse_into_agent_deltas(self):
        provider = LlamaCppProvider(model_id="local-q4")
        response = mock.MagicMock()
        response.__enter__.return_value.__iter__.return_value = iter([
            b'data: {"choices":[{"delta":{"role":"assistant","content":"hi"}}]}\n\n',
            b'data: {"choices":[{"delta":{"content":" there"},"finish_reason":"stop"}]}\n\n',
            b'data: [DONE]\n\n',
        ])
        with mock.patch("tara.model_providers.urllib.request.urlopen", return_value=response):
            events = list(provider.stream_chat({"messages": [{"role": "user", "content": "hello"}]}))
        self.assertEqual([item["message"]["content"] for item in events], ["hi", " there"])
        self.assertTrue(events[-1]["done"])

    def test_local_discovery_context_and_vision_details_are_registry_based(self):
        provider = LlamaCppProvider(models=[{
            "id": "gemma-vision-q4", "name": "Gemma vision Q4", "context_length": 8192,
            "capabilities": ["text_generation", "vision"],
        }])
        self.assertEqual(provider.discover()[0]["provider"], "llama.cpp")
        self.assertEqual(provider.context_limit("llama.cpp:gemma-vision-q4"), 8192)
        self.assertEqual(provider.show("gemma-vision-q4")["capabilities"], ["text_generation", "vision"])

    def test_runtime_verifies_registered_gguf_checksum_and_containment(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "models"
            root.mkdir()
            model = root / "tiny.gguf"
            model.write_bytes(b"gguf-fixture")
            digest = hashlib.sha256(model.read_bytes()).hexdigest()
            with mock.patch("tara.runtime.TARA_MODEL_ROOT", root):
                self.assertEqual(LlamaCppRuntime._verified_model_path(
                    {"path": str(model), "sha256": digest}), model.resolve())
                with self.assertRaisesRegex(RuntimeError, "integrity"):
                    LlamaCppRuntime._verified_model_path({"path": str(model), "sha256": "0" * 64})
                outside = Path(temporary) / "outside.gguf"
                outside.write_bytes(b"gguf-fixture")
                with self.assertRaisesRegex(RuntimeError, "outside"):
                    LlamaCppRuntime._verified_model_path({"path": str(outside), "sha256": digest})

    def test_runtime_starts_verified_model_on_loopback_and_stops_child(self):
        class Settings:
            model = "llama.cpp:tiny-q4"
            context_window = 4096
            data = {"llama_cpp_host": "http://127.0.0.1:11435", "llama_cpp_port": 11435}

        class Status:
            def __init__(self): self.messages = []
            def emit(self, message): self.messages.append(message)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "library"
            root.mkdir()
            model = root / "tiny.gguf"
            model.write_bytes(b"gguf-fixture")
            Settings.data["llama_cpp_models"] = [{
                "id": "tiny-q4", "path": str(model), "sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
            }]
            with mock.patch("tara.runtime.TARA_MODEL_ROOT", root):
                runtime = LlamaCppRuntime(Settings())
                runtime.executable = "/opt/tara/llama-server"
                process = mock.MagicMock()
                process.poll.return_value = None
                response = mock.MagicMock()
                response.__enter__.return_value.status = 200
                status = Status()
                with mock.patch("tara.runtime.subprocess.Popen", return_value=process) as popen, \
                     mock.patch("tara.runtime.urllib.request.urlopen", return_value=response):
                    runtime.start(status)
                    command = popen.call_args.args[0]
                    self.assertEqual(command[command.index("--host") + 1], "127.0.0.1")
                    self.assertEqual(command[command.index("--port") + 1], "11435")
                    self.assertIn(str(model.resolve()), command)
                    self.assertIn("Ready · llama.cpp · tiny-q4", status.messages)
                    runtime.stop()
                process.terminate.assert_called_once()

    def test_runtime_rejects_endpoint_port_mismatch_before_launch(self):
        class Settings:
            model = "llama.cpp:tiny-q4"
            context_window = 4096
            data = {"llama_cpp_host": "http://127.0.0.1:9999", "llama_cpp_port": 11435,
                    "llama_cpp_models": []}

        runtime = LlamaCppRuntime(Settings())
        runtime.executable = "/opt/tara/llama-server"
        with self.assertRaisesRegex(RuntimeError, "do not match"):
            runtime.start(mock.Mock())


if __name__ == "__main__":
    unittest.main()
