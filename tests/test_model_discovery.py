import json
import unittest
from unittest import mock
from urllib.error import URLError

from tara.model_discovery import (
    MODEL_TASKS,
    _candidate,
    _license,
    discover_open_model_candidates,
)


class Response:
    def __init__(self, body): self.body = body
    def __enter__(self): return self
    def __exit__(self, *_args): return False
    def read(self): return self.body


class ModelDiscoveryTests(unittest.TestCase):
    def test_license_reads_card_then_license_tag(self):
        self.assertEqual(_license({"cardData":{"license":"MIT"},"tags":["license:apache-2.0"]}),"mit")
        self.assertEqual(_license({"tags":["license:Apache-2.0"]}),"apache-2.0")
        self.assertEqual(_license({}),"")
        self.assertEqual(_license({"tags":[None,"pipeline:text-generation"]}),"")

    def test_default_hub_client_uses_verified_certifi_tls(self):
        from tara.model_discovery import _open_hub_request
        with mock.patch("tara.model_discovery.certifi.where",return_value="/trusted/roots.pem"), mock.patch("tara.model_discovery.urllib.request.urlopen",return_value="response") as open_url, mock.patch("tara.model_discovery.ssl.create_default_context",return_value="verified-context") as create_context:
            result=_open_hub_request("request",4)
        self.assertEqual(result,"response")
        create_context.assert_called_once_with(cafile="/trusted/roots.pem")
        open_url.assert_called_once_with("request",timeout=4,context="verified-context")

    def test_discovery_uses_default_verified_transport_when_no_opener_is_supplied(self):
        with mock.patch("tara.model_discovery._open_hub_request",return_value=Response(b"[]")) as opener:
            report=discover_open_model_candidates(timeout=1,per_task=1)
        self.assertEqual(len(report["source_urls"]),len(MODEL_TASKS)+1)
        self.assertEqual(opener.call_count,len(MODEL_TASKS)+1)

    def test_candidate_rejects_bad_ids_gated_models_and_unverified_licenses(self):
        self.assertIsNone(_candidate({"id":"../escape","cardData":{"license":"mit"}},"Task","text-generation"))
        self.assertIsNone(_candidate({"id":"org/model","gated":"manual","cardData":{"license":"mit"}},"Task","text-generation"))
        self.assertIsNone(_candidate({"id":"org/model","cardData":{"license":"custom"}},"Task","text-generation"))
        self.assertIsNone(_candidate({"id":"org/model","cardData":{"license":"openrail"}},"Task","text-generation"))

    def test_candidate_normalizes_fields_and_includes_model_card_link(self):
        item=_candidate({"modelId":"team/model","cardData":{"license":"Apache-2.0"},"downloads":"123","usedStorage":2048,"lastModified":"2026-11-01","evalResults":[{"task_type":"text-generation","dataset":"eval-set","metric_name":"score","metric_value":0.8},None,{"metric_value":object()}]},"Video","text-to-video")
        self.assertEqual(item["license"],"apache-2.0")
        self.assertEqual(item["downloads"],123)
        self.assertEqual(item["estimated_storage_bytes"],2048)
        self.assertEqual(item["evaluations"],[{"task_type":"text-generation","dataset":"eval-set","metric_name":"score","metric_value":0.8}])
        self.assertEqual(item["url"],"https://huggingface.co/team/model")
        self.assertIn("Needs local",item["compatibility"])

    def test_candidate_extracts_selectable_gguf_quantizations_and_sizes(self):
        item=_candidate({"id":"team/model-GGUF","cardData":{"license":"apache-2.0"},"siblings":[
            {"rfilename":"model.Q4_K_M.gguf","lfs":{"size":4_000_000_000}},
            {"rfilename":"model.Q8_0.gguf","size":8_000_000_000},
            {"rfilename":"config.json","size":100},
            {"rfilename":"model.IQ2_XXS.gguf","size":2_000_000_000},
        ]},"Text generation","text-generation")
        self.assertEqual([row["quant"] for row in item["gguf_variants"]],["Q4_K_M","IQ2_XXS","Q8_0"])
        self.assertEqual(item["gguf_variants"][0]["size_bytes"],4_000_000_000)

    def test_discovery_collects_recent_permissive_models_across_capabilities(self):
        calls=[]
        def opener(request,timeout):
            calls.append((request.full_url,timeout))
            task=next(tag for _,tag in MODEL_TASKS if f"pipeline_tag={tag}" in request.full_url)
            info={"id":f"org/{task}","cardData":{"license":"mit"},"downloads":100,"gated":False,"lastModified":"2026-11-01","usedStorage":1024}
            return Response(json.dumps([info, info, None] if task == MODEL_TASKS[0][1] else [info]).encode())
        report=discover_open_model_candidates(opener,timeout=2,per_task=5)
        self.assertEqual(len(calls),len(MODEL_TASKS)+1)
        self.assertTrue(all(timeout==2 for _,timeout in calls))
        self.assertEqual(len(report["source_urls"]),len(MODEL_TASKS)+1)
        self.assertEqual(len(report["candidates"]),len(MODEL_TASKS))
        self.assertFalse(report["errors"])
        self.assertIn("Hub public model API",report["source"])
        self.assertIn("not proof",report["notice"])

    def test_discovery_records_partial_source_errors_and_bad_payloads(self):
        count=0
        def opener(_request,**_kwargs):
            nonlocal count
            count+=1
            if count==1: raise URLError("offline")
            return Response(b"{}")
        report=discover_open_model_candidates(opener)
        self.assertEqual(len(report["errors"]),len(MODEL_TASKS)+1)
        self.assertIn("offline",report["errors"][0]["error"])
        self.assertIn("unexpected response",report["errors"][1]["error"])

    def test_discovery_handles_malformed_json_and_coerces_bad_counts(self):
        report=discover_open_model_candidates(lambda *_args,**_kwargs:Response(b"no json"))
        self.assertEqual(len(report["errors"]),len(MODEL_TASKS)+1)
        item=_candidate({"id":"org/model","tags":["license:mit"],"downloads":"invalid","usedStorage":-8},"Task","text-generation")
        self.assertEqual(item["downloads"],0)
        self.assertEqual(item["estimated_storage_bytes"],0)
        item=_candidate({"id":"org/model","tags":["license:mit"],"usedStorage":"invalid"},"Task","text-generation")
        self.assertEqual(item["estimated_storage_bytes"],0)


if __name__=="__main__": unittest.main()
