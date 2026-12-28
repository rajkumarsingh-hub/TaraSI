import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from tara.runtime import vision_llama_provider
from tara.storyboard import SCENE_REVIEW_CHECKS, review_verdict


class VisionRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.settings = SimpleNamespace(data={"llama_cpp_models": [{"id": "vision", "path": "/models/v.gguf"}]})

    def test_review_requires_every_check_and_rejects_contradictions(self):
        with self.assertRaises(ValueError):
            review_verdict({"passed": True, "reason": "Looks good"}, SCENE_REVIEW_CHECKS)
        checks = {key: True for key in SCENE_REVIEW_CHECKS}
        checks["no_duplicates"] = False
        passed, reason = review_verdict({**checks, "passed": True, "reason": "Two watering cans are visible"}, SCENE_REVIEW_CHECKS)
        self.assertFalse(passed)
        self.assertIn("no_duplicates", reason)

    @patch("tara.runtime.urllib.request.urlopen")
    @patch("tara.runtime.LlamaCppRuntime")
    def test_reuses_matching_server(self, runtime, urlopen):
        runtime.return_value.provider_for.return_value.host = "http://127.0.0.1:11435"
        response = urlopen.return_value.__enter__.return_value
        response.read.return_value = b'{"data":[{"id":"vision"}]}'
        # json.load reads from the response.
        with vision_llama_provider(self.settings, "llama.cpp:vision") as provider:
            self.assertEqual(provider.host, "http://127.0.0.1:11435")
        runtime.return_value.stop.assert_not_called()

    @patch("tara.runtime.subprocess.Popen")
    @patch("tara.runtime.urllib.request.urlopen")
    @patch("tara.runtime.LlamaCppRuntime")
    def test_temporary_server_stops_after_review_error(self, runtime, urlopen, popen):
        instance = runtime.return_value
        instance.provider.host = "http://127.0.0.1:11435"
        instance.provider_for.return_value.host = "http://127.0.0.1:45678"
        instance.executable = "/bin/llama-server"
        instance._verified_model_path.return_value = "/models/v.gguf"
        ready = MagicMock()
        ready.__enter__.return_value.status = 200
        urlopen.side_effect = [OSError("offline"), ready]
        popen.return_value.poll.return_value = None
        with self.assertRaisesRegex(ValueError, "review failed"):
            with vision_llama_provider(self.settings, "llama.cpp:vision") as provider:
                self.assertEqual(provider.host, "http://127.0.0.1:45678")
                raise ValueError("review failed")
        # The router is shared across inference leases and stays up while idle.
        instance.stop.assert_not_called()
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
