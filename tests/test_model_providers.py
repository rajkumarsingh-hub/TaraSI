import io
import json
import urllib.error
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tara.model_providers import LlamaCppProvider, ManagedModelProvider, OllamaProvider, provider_for
from tara.runtime import LlamaCppRuntime, RuntimeManager, _models_max, _open_server_log
import subprocess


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

    @staticmethod
    def _http_error(code, message):
        body = json.dumps({"error": {"message": message}}).encode()
        return urllib.error.HTTPError("http://127.0.0.1:11435/v1/chat/completions",
                                      code, message, {}, io.BytesIO(body))

    @staticmethod
    def _ok_response(content="hello"):
        response = mock.MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(
            {"choices": [{"message": {"role": "assistant", "content": content}}]}).encode()
        return response

    def test_chat_compute_error_retries_once_with_reduced_context_and_output(self):
        provider = LlamaCppProvider(model_id="llama.cpp:big-q4")
        messages = [{"role": "system", "content": "sys"}] + [
            {"role": "user", "content": "x" * 20000} for _ in range(4)] + [
            {"role": "user", "content": "latest question"}]
        payload = {"messages": messages,
                   "options": {"num_ctx": 32768, "num_predict": 2048}}
        with mock.patch("tara.model_providers.urllib.request.urlopen",
                        side_effect=[self._http_error(500, "Compute error"),
                                     self._ok_response()]) as open_url:
            result = provider.chat(payload)
        self.assertEqual(result["message"]["content"], "hello")
        self.assertEqual(open_url.call_count, 2)
        retry = json.loads(open_url.call_args_list[1].args[0].data)
        self.assertEqual(retry["model"], "big-q4")  # same model, no fallback
        self.assertEqual(retry["max_tokens"], 1024)
        contents = [item["content"] for item in retry["messages"]]
        self.assertEqual(contents[0], "sys")
        self.assertEqual(contents[-1], "latest question")
        self.assertLess(sum(len(item) for item in contents), 32768 // 2 * 3)
        self.assertEqual(len(payload["messages"]), 6)  # caller payload untouched
        self.assertEqual(payload["options"]["num_predict"], 2048)

    def test_chat_compute_error_twice_raises_clear_model_error(self):
        provider = LlamaCppProvider(model_id="llama.cpp:big-q4")
        with mock.patch("tara.model_providers.urllib.request.urlopen",
                        side_effect=[self._http_error(500, "Compute error"),
                                     self._http_error(500, "Compute error")]) as open_url:
            with self.assertRaisesRegex(
                    RuntimeError,
                    r"Model unavailable: llama\.cpp model 'big-q4'.*HTTP 500.*Compute error"
                    r".*retried once with reduced context/output.*smaller text model"):
                provider.chat({"messages": [{"role": "user", "content": "hi"}]})
        self.assertEqual(open_url.call_count, 2)

    def test_chat_non_compute_http_error_is_not_retried(self):
        provider = LlamaCppProvider(model_id="llama.cpp:big-q4")
        with mock.patch("tara.model_providers.urllib.request.urlopen",
                        side_effect=self._http_error(400, "invalid request")) as open_url:
            with self.assertRaisesRegex(RuntimeError, r"big-q4.*HTTP 400.*invalid request"):
                provider.chat({"messages": [{"role": "user", "content": "hi"}]})
        self.assertEqual(open_url.call_count, 1)

    def test_stream_compute_error_retries_once_and_caps_unbounded_output(self):
        provider = LlamaCppProvider(model_id="local-q4")
        response = mock.MagicMock()
        response.__enter__.return_value.__iter__.return_value = iter([
            b'data: {"choices":[{"delta":{"content":"hi"},"finish_reason":"stop"}]}\n\n',
            b'data: [DONE]\n\n',
        ])
        with mock.patch("tara.model_providers.urllib.request.urlopen",
                        side_effect=[self._http_error(500, "Compute error"),
                                     response]) as open_url:
            events = list(provider.stream_chat(
                {"messages": [{"role": "user", "content": "hello"}],
                 "options": {"num_ctx": 32768}}))  # chat: no num_predict
        self.assertEqual([item["message"]["content"] for item in events], ["hi"])
        self.assertEqual(open_url.call_count, 2)
        retry = json.loads(open_url.call_args_list[1].args[0].data)
        self.assertEqual(retry["max_tokens"], 1024)

    def test_stream_compute_error_after_partial_output_is_not_retried(self):
        provider = LlamaCppProvider(model_id="local-q4")
        response = mock.MagicMock()
        response.__enter__.return_value.__iter__.return_value = iter([
            b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n',
            b'data: {"error":{"message":"Compute error"}}\n\n',
        ])
        with mock.patch("tara.model_providers.urllib.request.urlopen",
                        return_value=response) as open_url:
            with self.assertRaisesRegex(RuntimeError, r"local-q4.*Compute error"):
                list(provider.stream_chat({"messages": [{"role": "user", "content": "hi"}]}))
        self.assertEqual(open_url.call_count, 1)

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
            with mock.patch("tara.runtime.TARA_MODEL_ROOT", root), \
                 mock.patch("tara.runtime.SERVER_LOG_DIR", root / "logs"), \
                 mock.patch("tara.runtime._total_memory_bytes", return_value=24 * 1024 ** 3):
                runtime = LlamaCppRuntime(Settings())
                runtime.executable = "/opt/tara/llama-server"
                process = mock.MagicMock()
                process.poll.return_value = None
                response = mock.MagicMock()
                response.__enter__.return_value.status = 200
                response.__enter__.return_value.read.return_value = (
                    b'{"data":[{"id":"tiny-q4","status":{"value":"unloaded"}}]}')
                status = Status()
                with mock.patch("tara.runtime.subprocess.Popen", return_value=process) as popen, \
                     mock.patch.object(LlamaCppProvider, "generate", return_value={"response": "", "done": True}), \
                     mock.patch("tara.runtime.urllib.request.urlopen", return_value=response):
                    runtime.start(status)
                    command = popen.call_args.args[0]
                    self.assertEqual(command[command.index("--host") + 1], "127.0.0.1")
                    self.assertEqual(command[command.index("--port") + 1], "11435")
                    # <=24GB: one resident model; stderr captured to log, not DEVNULL.
                    self.assertEqual(command[command.index("--models-max") + 1], "1")
                    self.assertEqual(popen.call_args.kwargs["stderr"], subprocess.STDOUT)
                    self.assertIsNot(popen.call_args.kwargs["stdout"], subprocess.DEVNULL)
                    self.assertEqual(runtime.log_path, root / "logs" / "llama-server.log")
                    self.assertTrue(runtime.log_path.is_file())
                    self.assertIn("--models-preset", command)
                    preset = Path(command[command.index("--models-preset") + 1])
                    self.assertIn(str(model.resolve()), preset.read_text())
                    self.assertNotIn("--model", command)
                    self.assertIn("Ready · llama.cpp · tiny-q4", status.messages)
                    runtime.stop()
                process.terminate.assert_called_once()

    def test_router_preset_registers_multiple_models_and_routes_by_id(self):
        class Settings:
            model = "llama.cpp:first"
            context_window = 4096
            data = {"llama_cpp_host": "http://127.0.0.1:11435", "llama_cpp_port": 11435}

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "library"
            root.mkdir()
            records = []
            for model_id in ("first", "second"):
                model = root / f"{model_id}.gguf"
                model.write_bytes(model_id.encode())
                records.append({"id": model_id, "path": str(model),
                                "sha256": hashlib.sha256(model.read_bytes()).hexdigest()})
            Settings.data["llama_cpp_models"] = records
            with mock.patch("tara.runtime.TARA_MODEL_ROOT", root):
                runtime = LlamaCppRuntime(Settings())
                first = runtime.provider_for("llama.cpp:first")
                second = runtime.provider_for("llama.cpp:second")
                self.assertEqual(first.host, second.host)
                self.assertEqual(first.model_id, "first")
                self.assertEqual(second.model_id, "second")
                preset = runtime._write_router_preset("first")
                content = preset.read_text()
                self.assertIn("[first]", content)
                self.assertIn("[second]", content)
                self.assertIn("load-on-startup = true", content)
                self.assertIn("load-on-startup = false", content)
                runtime.stop()

    def test_runtime_manager_reuses_one_router_for_different_models(self):
        class Settings:
            model = "llama.cpp:first"
            context_window = 4096
            ollama_host = "http://127.0.0.1:11434"
            data = {"llama_cpp_models": [{"id": "first"}, {"id": "second"}]}

        runtime = mock.MagicMock()
        runtime.process.poll.return_value = None
        runtime.provider_for.side_effect = lambda ref: SimpleNamespace(model_id=ref.removeprefix("llama.cpp:"))
        manager = RuntimeManager(Settings())
        with mock.patch("tara.runtime.LlamaCppRuntime", return_value=runtime):
            with manager.lease("llama.cpp:first") as first:
                with manager.lease("llama.cpp:second") as second:
                    self.assertEqual(first.model_id, "first")
                    self.assertEqual(second.model_id, "second")
                    self.assertIs(manager.servers["llama.cpp:first"][0], manager.servers["llama.cpp:second"][0])
        runtime.start.assert_called_once()
        manager.stop()
        runtime.stop.assert_called_once()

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


class RuntimeSafeguardTests(unittest.TestCase):
    def test_models_max_capped_at_one_on_24gb(self):
        settings = SimpleNamespace(data={"llama_cpp_models_max": 4})
        self.assertEqual(_models_max(settings, 24 * 1024 ** 3), 1)
        self.assertEqual(_models_max(settings, 16 * 1024 ** 3), 1)
        self.assertEqual(_models_max(settings, 32 * 1024 ** 3), 4)
        self.assertEqual(_models_max(SimpleNamespace(data={}), 64 * 1024 ** 3), 2)
        self.assertEqual(_models_max(SimpleNamespace(data={"llama_cpp_models_max": "x"}), 64 * 1024 ** 3), 2)

    def test_server_log_captures_and_rotates(self):
        with tempfile.TemporaryDirectory() as temporary:
            log_dir = Path(temporary) / "logs"
            with mock.patch("tara.runtime.SERVER_LOG_DIR", log_dir):
                handle, path = _open_server_log("llama-server")
                handle.write(b"compute error detail\n")
                handle.close()
                self.assertIn(b"compute error", path.read_bytes())
                with mock.patch("tara.runtime._MAX_SERVER_LOG_BYTES", 1):
                    handle, path = _open_server_log("llama-server")
                    handle.close()
                self.assertTrue((log_dir / "llama-server.log.1").is_file())

    def test_planner_error_names_operation_and_assigned_model(self):
        from tara.story_planner import _PlannerProvider
        provider = mock.Mock()
        provider.chat.side_effect = RuntimeError("HTTP 500 Compute error")
        planner = _PlannerProvider(provider, "llama.cpp:big-q4")
        with self.assertRaisesRegex(
                RuntimeError,
                r"Story/prompt planning failed.*Text generation model 'llama\.cpp:big-q4'"
                r".*HTTP 500 Compute error.*smaller text model"):
            planner.chat({"messages": []})
        provider.chat.side_effect = None
        provider.chat.return_value = {"message": {"content": "ok"}}
        self.assertEqual(planner.chat({"messages": []})["message"]["content"], "ok")


class ModelFailoverTests(unittest.TestCase):
    """Opt-in failover: off by default, connection errors only."""

    def _settings(self, fallback=None):
        class Settings:
            model = "ollama:primary"
            ollama_host = "http://127.0.0.1:11434"
            data = {"model_fallback": fallback} if fallback else {}
        return Settings()

    def _provider(self, fallback=None, primary_error=None, stream_chunks=()):
        settings = self._settings(fallback)

        def fake_call(provider, operation, payload, timeout, cancelled=None):
            if provider.model == "ollama:primary":
                yield from stream_chunks
                if primary_error:
                    raise primary_error
                yield {"message": {"content": "primary"}}
            else:
                yield {"message": {"content": f"fallback:{provider.model}"}}

        patcher = mock.patch.object(ManagedModelProvider, "_call", fake_call)
        patcher.start()
        self.addCleanup(patcher.stop)
        return ManagedModelProvider(settings, "ollama:primary")

    def test_no_fallback_configured_propagates_connection_error(self):
        provider = self._provider(primary_error=ConnectionError("down"))
        with self.assertRaises(ConnectionError):
            provider.chat({"messages": []})

    def test_configured_fallback_answers_when_primary_unreachable(self):
        provider = self._provider(fallback="ollama:backup",
                                  primary_error=ConnectionError("down"))
        result = provider.chat({"messages": []})
        self.assertEqual(result["message"]["content"], "fallback:ollama:backup")

    def test_http_error_does_not_fail_over(self):
        import urllib.error
        error = urllib.error.HTTPError("http://127.0.0.1", 404, "no model", {}, None)
        provider = self._provider(fallback="ollama:backup", primary_error=error)
        with self.assertRaises(urllib.error.HTTPError):
            provider.chat({"messages": []})

    def test_stream_does_not_fail_over_after_first_chunk(self):
        provider = self._provider(
            fallback="ollama:backup", primary_error=ConnectionError("dropped"),
            stream_chunks=({"message": {"content": "partial"}},))
        with self.assertRaises(ConnectionError):
            list(provider.stream_chat({"messages": []}))

    def test_both_down_reports_both_models(self):
        settings = self._settings("ollama:backup")

        def always_down(provider, operation, payload, timeout, cancelled=None):
            raise ConnectionError("down")
            yield  # pragma: no cover

        with mock.patch.object(ManagedModelProvider, "_call", always_down):
            provider = ManagedModelProvider(settings, "ollama:primary")
            with self.assertRaisesRegex(RuntimeError, "fallback ollama:backup also failed"):
                provider.chat({"messages": []})


if __name__ == "__main__":
    unittest.main()
