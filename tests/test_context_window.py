import json
import unittest
from unittest import mock

from tara import context_window
from tara.context_window import context_window_options, ollama_model_context_limit


class ModelContextWindowTests(unittest.TestCase):
    def setUp(self):
        context_window._CONTEXT_CACHE.clear()

    def test_reads_declared_model_context_length_from_ollama_show(self):
        response=mock.MagicMock()
        response.__enter__.return_value.read.return_value=json.dumps({
            "model_info":{"qwen3.context_length":262144,"general.parameter_count":9000000000}
        }).encode()
        with mock.patch("tara.model_providers.urllib.request.urlopen",return_value=response) as open_url:
            limit=ollama_model_context_limit("http://localhost:11434/","qwen3.5:9b")
        self.assertEqual(limit,262144)
        request=open_url.call_args.args[0]
        self.assertEqual(request.full_url,"http://localhost:11434/api/show")
        self.assertEqual(json.loads(request.data),{"model":"qwen3.5:9b"})

    def test_uses_conservative_minimum_if_metadata_declares_multiple_context_limits(self):
        response=mock.MagicMock()
        response.__enter__.return_value.read.return_value=json.dumps({
            "model_info":{"architecture.context_length":131072,"alternate.context_length":65536}
        }).encode()
        with mock.patch("tara.model_providers.urllib.request.urlopen",return_value=response):
            self.assertEqual(ollama_model_context_limit("http://localhost:11434","mixed-model"),65536)

    def test_builds_context_choices_capped_by_model_and_includes_exact_nonstandard_limit(self):
        self.assertEqual(context_window_options(65536),[8192,16384,32768,65536])
        self.assertEqual(context_window_options(100000),[8192,16384,32768,65536,100000])
        self.assertEqual(context_window_options(None),[8192,16384,32768,65536,131072,262144])

    def test_unknown_model_or_unavailable_show_does_not_crash_settings(self):
        with mock.patch("tara.model_providers.urllib.request.urlopen",side_effect=OSError("offline")):
            self.assertIsNone(ollama_model_context_limit("http://localhost:11434","offline-model"))
        self.assertIsNone(ollama_model_context_limit("http://localhost:11434",""))


if __name__=="__main__":
    unittest.main()
