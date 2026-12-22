import http.client
try:
    from http_client import session_cookie
except ModuleNotFoundError:  # run as `python -m unittest tests.<module>`
    from tests.http_client import session_cookie
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from http.server import ThreadingHTTPServer
from unittest import mock

from tara.config import Settings
from tara.service import ChatService
from tara.webapp import make_handler


class VideoApiStub:
    def __init__(self):
        self.settings = SimpleNamespace(data={})
        self.created = []
        self.updated = []
        self.license_ack = None
        self.model_assignments = {}
        self.review_threshold = 95
        self.review_iterations = 3
        self.media_delete_requests = []
        self.discovery_data = {"enabled": True, "interval_days": 30, "status": "not_checked", "running": False}
        self.character_calls = []

    def video_project_list(self):
        return {"projects": [], "models": [{"id": "ltx23_mlx_q4", "status": "missing_runtime"}]}

    def video_character_bin(self): return {"characters": [{"id":"00000000-0000-0000-0000-000000000000","name":"Mina"}]}
    def move_video_character_to_bin(self, character_id): self.character_calls.append(("trash", character_id)); return {"moved":True}
    def restore_video_character(self, character_id): self.character_calls.append(("restore", character_id)); return {"restored":True}
    def permanently_delete_video_character(self, character_id): self.character_calls.append(("delete", character_id)); return {"deleted":True}

    def create_video_project(self, data):
        if not isinstance(data, dict) or not data.get("prompt"):
            raise ValueError("Enter a script or brief.")
        self.created.append(data)
        return {"id": "local-1", "title": data.get("title", "Untitled")}

    def update_video_project(self, project_id, data):
        self.updated.append((project_id, data))
        return {"id": project_id, "title": data.get("title", "Untitled")}

    def delete_video_project(self, project_id, delete_media_files=False):
        self.media_delete_requests.append(delete_media_files)
        self.updated.append((project_id, {"deleted": True}))
        return {"deleted": True, "id": project_id, "deleted_media_files": [], "kept_media_files": [], "failed_media_files": []}

    def generate_video_prompt(self, data):
        if not data.get("prompt"):
            raise ValueError("Enter a topic or brief.")
        return f"Generated: {data['prompt']}"

    def set_video_settings(self, data):
        if not isinstance(data, dict):
            raise ValueError("Provide local video settings.")
        return {"saved": True, **data}

    def set_model_capabilities(self, data):
        self.model_assignments = data.get("assignments", {})
        if "review_approval_percent" in data:
            self.review_threshold = data["review_approval_percent"]
        if "review_max_iterations" in data:
            self.review_iterations = data["review_max_iterations"]
        return self.model_assignments

    def model_discovery_snapshot(self): return dict(self.discovery_data)

    def set_model_discovery(self, data):
        self.discovery_data = {**self.discovery_data, "last_action": data.get("action")}
        return dict(self.discovery_data)

    def acknowledge_video_model_terms(self, data):
        self.license_ack = data
        return {"acknowledged": True}

    def start_video_generation(self, project_id, **_kwargs):
        return {"job_id": "job-1", "status": "queued", "project_id": project_id}

    def start_video_section_update(self, data):
        return {"job_id": "section-job", "status": "queued", "project_id": data["project_id"]}

    def video_job(self, job_id):
        return {"job_id": job_id, "status": "complete", "output_path": "/exports/test.mp4"}

    def cancel_video_job(self, job_id):
        return {"job_id":job_id,"status":"cancelling","progress":"Stopping local render."}


class VideoApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.service = VideoApiStub()
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.service))
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.host, cls.port = cls.server.server_address

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    def request(self, method, path, data=None):
        connection = http.client.HTTPConnection(self.host, self.port)
        body = json.dumps(data) if data is not None else None
        headers = {"Cookie": session_cookie(self.host, self.port)}
        if body:
            headers["Content-Type"] = "application/json"
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        result = response.status, response.getheader("Content-Type"), response.read()
        connection.close()
        return result

    def test_video_project_registry_endpoint(self):
        status, content_type, body = self.request("GET", "/api/video/projects")
        self.assertEqual(status, 200)
        self.assertIn("application/json", content_type)
        payload = json.loads(body)
        self.assertEqual(payload["projects"], [])
        self.assertEqual(payload["models"][0]["id"], "ltx23_mlx_q4")

    def test_create_project_endpoint(self):
        status, _, body = self.request("POST", "/api/video/projects", {"prompt": "Sunrise", "title": "Morning"})
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(body)["project"]["id"], "local-1")
        self.assertEqual(self.service.created[-1]["prompt"], "Sunrise")

    def test_invalid_project_returns_actionable_client_error(self):
        status, _, body = self.request("POST", "/api/video/projects", {"prompt": ""})
        self.assertEqual(status, 400)
        self.assertIn("Enter a script or brief", json.loads(body)["error"])

    def test_update_project_endpoint(self):
        status, _, body = self.request("POST", "/api/video/projects/update", {
            "project_id": "local-1", "prompt": "Updated brief", "title": "Revised",
        })
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["project"]["id"], "local-1")
        self.assertEqual(self.service.updated[-1][0], "local-1")
        self.assertEqual(self.service.updated[-1][1]["prompt"], "Updated brief")

    def test_delete_project_endpoint(self):
        status, _, body = self.request("DELETE", "/api/video/projects/local-1", {"delete_media_files": True})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"deleted": True, "id": "local-1", "deleted_media_files": [], "kept_media_files": [], "failed_media_files": []})
        self.assertEqual(self.service.updated[-1], ("local-1", {"deleted": True}))
        self.assertEqual(self.service.media_delete_requests[-1], True)

    def test_temporary_bin_character_routes(self):
        character_id="00000000-0000-0000-0000-000000000000"
        status, _, body=self.request("GET","/api/video/characters/bin")
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body)["characters"][0]["id"],character_id)
        for path, action in (("/api/video/characters/trash","trash"),("/api/video/characters/restore","restore")):
            status,_,_=self.request("POST",path,{"id":character_id})
            self.assertEqual(status,200)
            self.assertEqual(self.service.character_calls[-1],(action,character_id))
        status,_,_=self.request("DELETE",f"/api/video/characters/bin/{character_id}")
        self.assertEqual(status,200)
        self.assertEqual(self.service.character_calls[-1],("delete",character_id))

    def test_delete_project_endpoint_defaults_to_keep_media_and_validates_checkbox(self):
        status, _, body = self.request("DELETE", "/api/video/projects/local-2", {"delete_media_files": False})
        self.assertEqual(status, 200)
        self.assertFalse(self.service.media_delete_requests[-1])
        status, _, body = self.request("DELETE", "/api/video/projects/local-3", {"delete_media_files": "yes"})
        self.assertEqual(status, 400)
        self.assertIn("Choose whether", json.loads(body)["error"])

    def test_generate_prompt_endpoint(self):
        status, _, body = self.request("POST", "/api/video/prompt", {
            "prompt": "Aurora above a cabin", "aspect_ratio": "9:16", "target_duration": 20,
        })
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["prompt"], "Generated: Aurora above a cabin")

    def test_generate_prompt_requires_a_topic(self):
        status, _, body = self.request("POST", "/api/video/prompt", {"prompt": ""})
        self.assertEqual(status, 400)
        self.assertIn("topic or brief", json.loads(body)["error"])

    def test_video_settings_endpoint(self):
        status, _, body = self.request("POST", "/api/video/settings", {"working_directory": "/tmp/tara-work"})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["saved"])

    def test_model_capability_settings_endpoint(self):
        status, _, body=self.request("POST","/api/settings/model-capabilities",{"assignments":{"text_generation":"ollama:qwen3:8b"},"review_approval_percent":92,"review_max_iterations":4})
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body)["model_capabilities"],{"text_generation":"ollama:qwen3:8b"})
        self.assertEqual(json.loads(body)["review_approval_percent"],92)
        self.assertEqual(json.loads(body)["review_max_iterations"],4)

    def test_monthly_model_discovery_get_and_actions(self):
        status, _, body=self.request("GET","/api/settings/model-discovery")
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body)["interval_days"],30)
        status, _, body=self.request("POST","/api/settings/model-discovery",{"action":"pause"})
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body)["last_action"],"pause")

    def test_model_license_acknowledgement_endpoint(self):
        status, _, body = self.request("POST", "/api/video/license", {"ltx": True, "gemma": True})
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["acknowledged"])
        self.assertEqual(self.service.license_ack, {"ltx": True, "gemma": True})

    def test_video_generation_and_job_status_endpoints(self):
        status, _, body = self.request("POST", "/api/video/generate", {"project_id": "p1"})
        self.assertEqual(status, 202)
        self.assertEqual(json.loads(body)["job_id"], "job-1")
        status, _, body = self.request("GET", "/api/video/jobs/job-1")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["output_path"], "/exports/test.mp4")

    def test_video_job_cancellation_endpoint_is_asynchronous(self):
        status, _, body=self.request("POST","/api/video/jobs/job-1/cancel",{})
        self.assertEqual(status,202)
        self.assertEqual(json.loads(body)["status"],"cancelling")

    def test_video_section_update_endpoint(self):
        status, _, body = self.request("POST", "/api/video/segments/update", {"project_id": "p1", "export_index": 0, "start": 1, "end": 3, "prompt": "A red fox"})
        self.assertEqual(status, 202)
        self.assertEqual(json.loads(body)["job_id"], "section-job")

    def test_frontend_module_is_served_by_local_api(self):
        status, content_type, body = self.request("GET", "/video-projects.js")
        self.assertEqual(status, 200)
        self.assertIn("text/javascript", content_type)
        self.assertIn(b"/api/video/projects/update", body)
        # Section updates are owned by the migrated React form component.
        component = (Path(__file__).resolve().parents[1] / "frontend/src/VideoProjectSectionUpdate.tsx").read_bytes()
        self.assertIn(b"/api/video/segments/update", component)

    def test_project_list_failure_is_reported_as_server_error(self):
        with mock.patch.object(self.service, "video_project_list", side_effect=RuntimeError("database unavailable")):
            status, _, body = self.request("GET", "/api/video/projects")
        self.assertEqual(status, 500)
        self.assertIn("database unavailable", json.loads(body)["error"])

    def test_delete_requires_a_project_id(self):
        status, _, body = self.request("DELETE", "/api/video/projects/")
        self.assertEqual(status, 400)
        self.assertIn("Choose a saved project", json.loads(body)["error"])

    def test_unmatched_video_api_routes_return_not_found(self):
        status, _, body = self.request("GET", "/api/video/unknown")
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body)["error"], "Not found.")
        status, _, body = self.request("POST", "/api/video/unknown", {})
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body)["error"], "Not found.")
        status, _, body = self.request("DELETE", "/api/unknown")
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(body)["error"], "Not found.")


class ThreadedProjectApiRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.data_dir = Path(cls.temporary.name) / "tara-data"
        cls.data_patch = mock.patch("tara.service.DATA_DIR", cls.data_dir)
        cls.data_patch.start()
        settings = Settings(Path(cls.temporary.name) / "config.json", {"folders": [], "output_directories": {}})
        cls.service = ChatService(settings)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.service))
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.host, cls.port = cls.server.server_address

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)
        cls.service.video_projects.close()
        cls.data_patch.stop()
        cls.temporary.cleanup()

    def request(self, method, path, data=None):
        connection = http.client.HTTPConnection(self.host, self.port)
        body = json.dumps(data) if data is not None else None
        headers = {"Cookie": session_cookie(self.host, self.port)}
        if body:
            headers["Content-Type"] = "application/json"
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        result = response.status, response.read()
        connection.close()
        return result

    def test_get_post_get_work_across_http_worker_threads(self):
        status, body = self.request("GET", "/api/video/projects")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["projects"], [])

        status, body = self.request("POST", "/api/video/projects", {"mode": "script", "prompt": "Threaded API check"})
        self.assertEqual(status, 201)
        project_id = json.loads(body)["project"]["id"]

        status, body = self.request("GET", "/api/video/projects")
        self.assertEqual(status, 200)
        projects = json.loads(body)["projects"]
        self.assertEqual(len(projects), 1)
        self.assertEqual(projects[0]["id"], project_id)


if __name__ == "__main__":
    unittest.main()
