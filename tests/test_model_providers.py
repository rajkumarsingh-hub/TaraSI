import json
import unittest
from unittest import mock

from tara.model_providers import OllamaProvider, provider_for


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


if __name__ == "__main__":
    unittest.main()
