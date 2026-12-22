import base64
import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tara.media_library import MediaLibrary
from tara.webapp import make_handler
try:
    from http_client import session_cookie
except ModuleNotFoundError:  # run as `python -m unittest tests.<module>`
    from tests.http_client import session_cookie

PNG = (Path(__file__).resolve().parents[1] / "tara" / "web" / "tara-logo.png").read_bytes()


class MediaServiceStub:
    settings = SimpleNamespace(data={})
    def prepare_conversation_id(self, conversation_id): return conversation_id
    def start_turn(self, *_args): return "job-1"
    def current_user_id(self): return "user-1"


class MediaApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.library = MediaLibrary(Path(self.temporary.name) / "media")
        self.addCleanup(self.library.close)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(MediaServiceStub(), self.library))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=5)
        cookie = session_cookie("127.0.0.1", self.server.server_address[1])
        connection.request(method, path, body=body, headers={"Cookie": cookie, **(headers or {})})
        response = connection.getresponse(); result = response.status, dict(response.getheaders()), response.read()
        connection.close(); return result

    @staticmethod
    def multipart(filename, content_type, data):
        boundary = "TaraMediaBoundary"
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
                f"Content-Type: {content_type}\r\n\r\n").encode() + data + f"\r\n--{boundary}--\r\n".encode()
        return body, {"Content-Type": f"multipart/form-data; boundary={boundary}"}

    def test_upload_thumbnail_original_and_ordered_group_endpoint(self):
        body, headers = self.multipart("portrait.png", "image/png", PNG)
        status, _, response = self.request("POST", "/api/media/upload", body, headers)
        self.assertEqual(status, 201)
        item = json.loads(response)["media"]
        list_status, _, listed = self.request("GET", "/api/media?kind=image")
        self.assertEqual(list_status, 200)
        self.assertEqual(json.loads(listed)["uploaded"][0]["id"], item["id"])
        thumbnail_status, thumbnail_headers, thumbnail = self.request("GET", item["thumbnail_url"])
        self.assertEqual(thumbnail_status, 200)
        self.assertEqual(thumbnail_headers["Content-Type"], "image/jpeg")
        self.assertTrue(thumbnail.startswith(b"\xff\xd8"))
        original_status, original_headers, original = self.request("GET", item["url"])
        self.assertEqual(original_status, 200)
        self.assertEqual(original_headers["X-Content-Type-Options"], "nosniff")
        self.assertEqual(original, PNG)

    def test_upload_rejects_non_media_and_get_rejects_unknown_library_type(self):
        body, headers = self.multipart("notes.txt", "text/plain", b"not media")
        status, _, response = self.request("POST", "/api/media/upload", body, headers)
        self.assertEqual(status, 400)
        self.assertIn("supported image or video", json.loads(response)["error"])
        status, _, response = self.request("GET", "/api/media?kind=audio")
        self.assertEqual(status, 400)
        self.assertIn("Choose Images or Videos", json.loads(response)["error"])
        status, _, response = self.request("GET", f"/api/media/{'a' * 32}/content")
        self.assertEqual(status, 404)

    def test_video_upload_has_portrait_thumbnail_metadata(self):
        body, headers = self.multipart("clip.mp4", "video/mp4", b"sample-video")
        with mock.patch.object(MediaLibrary, "_video_metadata", return_value=("9:16", 720, 1280, b"poster")):
            status, _, response = self.request("POST", "/api/media/upload", body, headers)
        self.assertEqual(status, 201)
        item = json.loads(response)["media"]
        self.assertEqual(item["aspect_ratio"], "9:16")
        self.assertEqual(self.library.locate(item["id"], thumbnail=True)[0].read_bytes(), b"poster")
        self.assertEqual(self.library.list("video")["uploaded"][0]["filename"], "clip.mp4")

    def test_media_rename_download_temporary_bin_restore_and_permanent_delete(self):
        item = self.library.add_bytes(PNG, "portrait.png", "image/png")
        status, _, body = self.request("POST", f"/api/media/{item['id']}/rename", json.dumps({"filename":"new-name.png"}), {"Content-Type":"application/json"})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["media"]["filename"], "new-name.png")
        status, headers, data = self.request("GET", f"{item['url']}?download=1")
        self.assertEqual(status, 200)
        self.assertIn("attachment", headers["Content-Disposition"])
        self.assertEqual(data, PNG)
        self.assertEqual(self.request("POST", f"/api/media/{item['id']}/trash")[0], 200)
        self.assertEqual(self.library.list("image")["uploaded"], [])
        status, _, body = self.request("GET", "/api/media?kind=bin")
        self.assertEqual(json.loads(body)["items"][0]["filename"], "new-name.png")
        self.assertEqual(self.request("POST", f"/api/media/{item['id']}/restore")[0], 200)
        self.assertEqual(self.request("POST", f"/api/media/{item['id']}/trash")[0], 200)
        self.assertEqual(self.request("DELETE", f"/api/media/{item['id']}")[0], 200)
        self.assertEqual(self.library.list("bin")["items"], [])

    def test_chat_attachment_is_added_to_uploaded_media_group(self):
        payload = {"conversation_id": "c1", "text": "Look at this", "attachments": [
            {"name": "chat.png", "mime_type": "image/png", "data_base64": base64.b64encode(PNG).decode()},
        ]}
        status, _, response = self.request("POST", "/api/turn", json.dumps(payload), {"Content-Type": "application/json"})
        self.assertEqual(status, 202)
        self.assertEqual(json.loads(response)["job_id"], "job-1")
        self.assertEqual(self.library.list("image")["uploaded"][0]["filename"], "chat.png")

    def test_static_controller_is_served_from_loopback_api(self):
        status, headers, body = self.request("GET", "/studio-library.js")
        self.assertEqual(status, 200)
        self.assertIn("text/javascript", headers["Content-Type"])
        self.assertIn(b"/api/media/upload", body)


if __name__ == "__main__":
    unittest.main()
