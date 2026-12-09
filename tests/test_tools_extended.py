import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tara.config import Settings
from tara.memory import Memory
from tara.policy import FolderPolicy
from tara.tools import (
    Toolbox, _ReadableText, _SearchResults, _clip, _decode_bing_link,
    _extract_readable_js_strings, _validate_public_url, _approval_id,
)


class ToolboxExtendedTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.folder=self.root/"workspace";self.folder.mkdir()
        self.memory=Memory(self.root/"memory.sqlite");self.addCleanup(self.memory.close)
        self.settings=Settings(self.root/"config.json",{"confirm_destructive":False,"folders":[{"path":str(self.folder),"access":"read-write"}]})
        self.box=Toolbox(self.settings,FolderPolicy(self.settings.folders),self.memory,lambda *_args:True)

    def test_dispatch_validates_skill_access_unknown_handlers_and_exceptions(self):
        with mock.patch.object(self.memory,"skill_enabled",return_value=False), mock.patch.object(self.box,"confirm",return_value=False):
            self.assertIn("disabled",self.box.dispatch("web_search",{"query":"fox"}))
            self.assertIn("disabled",self.box.dispatch("mcp_missing",{}))
        self.assertIn("Unknown action",self.box.dispatch("not_a_tool",{}))
        with mock.patch("tara.tools.HANDLERS",{"broken":lambda *_args:(_ for _ in ()).throw(RuntimeError("boom"))}):
            self.assertEqual(self.box.dispatch("broken",{}),"Action failed: boom")
        self.assertIn("read-write",self.box.list_access({}))
        self.assertIn("Missing path",self.box.list_directory({}))

    def test_enable_connected_tools_changes_skill_only_after_confirmation(self):
        self.memory.set_skill_enabled("mcp_tools", False)
        prompts = []
        self.box.confirm = lambda *args: prompts.append(args) or False
        cancelled = self.box.enable_connected_tools({})
        self.assertIn("Cancelled", cancelled)
        self.assertFalse(self.memory.skill_enabled("mcp_tools"))
        self.assertEqual(prompts[0][1:], ("skill.enable.mcp_tools", "Enable connected tools"))

        self.box.confirm = lambda *args: prompts.append(args) or True
        enabled = self.box.enable_connected_tools({})
        self.assertIn("enabled", enabled)
        self.assertTrue(self.memory.skill_enabled("mcp_tools"))
        prompt_count = len(prompts)
        self.assertIn("already enabled", self.box.enable_connected_tools({}))
        self.assertEqual(len(prompts), prompt_count)

    def test_dispatch_skill_enable_denial_has_no_handler_side_effect(self):
        self.memory.set_skill_enabled("internet_read", False)
        handler = mock.Mock(return_value="ran the read")
        with mock.patch.dict("tara.tools.HANDLERS", {"web_search": handler}):
            self.box.confirm = lambda *_args: False
            denied = self.box.dispatch("web_search", {"query": "local test"})
            self.assertIn("remains disabled", denied)
            self.assertFalse(self.memory.skill_enabled("internet_read"))
            handler.assert_not_called()

            prompts = []
            self.box.confirm = lambda *args: prompts.append(args) or True
            allowed = self.box.dispatch("web_search", {"query": "local test"})
            self.assertEqual(allowed, "ran the read")
            self.assertTrue(self.memory.skill_enabled("internet_read"))
            handler.assert_called_once_with(self.box, {"query": "local test"})
            self.assertEqual(prompts[0][1:], ("skill.enable.internet_read", "Enable internet read skill"))

    def test_tauri_confirmation_gates_file_creation_and_keeps_image_endpoint_local(self):
        file_handler = mock.Mock(return_value="staged artifact")
        arguments = {"filename": "notes.txt", "content": "private text"}
        with mock.patch.dict(os.environ, {"TARA_TAURI_WORKER": "1"}), \
             mock.patch("tara.broker_client.request_authorization", return_value={"ok": False, "message": "Cancelled by user."}) as authorize, \
             mock.patch.dict("tara.tools.HANDLERS", {"create_file": file_handler}):
            denied = self.box.dispatch("create_file", arguments)
            self.assertEqual(denied, "Cancelled by user.")
            file_handler.assert_not_called()
            authorize.assert_called_once_with("authorization.confirm_once", {
                "question": "Allow Tara to prepare notes.txt (12 bytes) for local download?",
                "scope": "tool.create_file",
                "label": "Allow create file",
            })

            authorize.reset_mock()
            authorize.return_value = {"ok": True}
            self.assertEqual(self.box.dispatch("create_file", arguments), "staged artifact")
            file_handler.assert_called_once_with(self.box, arguments)
            authorize.assert_called_once()

            authorize.reset_mock()
            self.settings.data["image_generation_url"] = "https://remote.example/generate"
            image_handler = mock.Mock(return_value="generated")
            with mock.patch.dict("tara.tools.HANDLERS", {"create_image": image_handler}):
                blocked = self.box.dispatch("create_image", {"prompt": "test"})
            self.assertIn("not a local loopback address", blocked)
            image_handler.assert_not_called()
            authorize.assert_not_called()

    def test_tauri_worker_blocks_unbrokered_network_dispatch_before_skill_prompt(self):
        self.memory.set_skill_enabled("internet_read", False)
        handler = mock.Mock(return_value="network result")
        with mock.patch.dict(os.environ, {"TARA_TAURI_WORKER": "1"}), \
             mock.patch.dict("tara.tools.HANDLERS", {"web_search": handler}):
            self.box.confirm = mock.Mock(return_value=True)
            result = self.box.dispatch("web_search", {"query": "should not run"})
        self.assertIn("unavailable until its Rust permission broker", result)
        self.box.confirm.assert_not_called()
        handler.assert_not_called()
        self.assertFalse(self.memory.skill_enabled("internet_read"))

    def test_list_read_write_search_and_directory_operations(self):
        source=self.folder/"notes.txt";source.write_text("First line\nFox family\n")
        hidden=self.folder/".git";hidden.mkdir();(hidden/"secret.txt").write_text("Fox")
        listing=self.box.list_directory({"path":str(self.folder)})
        self.assertIn("notes.txt",listing)
        self.assertNotIn(".git",listing)
        self.assertEqual(self.box.read_file({"path":str(source)}),"First line\nFox family\n")
        self.assertIn("not a directory",self.box.list_directory({"path":str(source)}))
        empty=self.folder/"empty";empty.mkdir()
        self.assertIn("empty",self.box.list_directory({"path":str(empty)}))
        self.assertIn("Missing content",self.box.write_file({"path":str(self.folder/"new.txt")}))
        self.assertIn("Wrote",self.box.write_file({"path":str(self.folder/"new.txt"),"content":"hello"}))
        self.assertEqual((self.folder/"new.txt").read_text(),"hello")
        self.assertIn("not a file",self.box.read_file({"path":str(self.folder)}))
        self.assertIn("Ready",self.box.make_directory({"path":str(self.folder/"new-dir")}))
        with mock.patch("tara.tools._rg_available",return_value=False):
            self.assertIn("Fox family",self.box.search({"path":str(self.folder),"query":"fox"}))
            self.assertEqual(self.box.search({"path":str(self.folder),"query":"absent"}),"No matches.")

    def test_replacement_requires_approval_and_safe_command_runs_in_granted_directory(self):
        self.settings.data["confirm_destructive"]=True
        target=self.folder/"keep.txt";target.write_text("original")
        self.box.confirm=lambda *_args:False
        self.assertEqual(self.box.write_file({"path":str(target),"content":"replace"}),"Left the existing file alone.")
        self.assertEqual(target.read_text(),"original")
        self.assertIn("working directory",self.box.run_command({"command":"echo hi"}))
        self.box.confirm=lambda *_args:True
        with mock.patch("tara.tools.subprocess.run",return_value=mock.Mock(stdout="ok",stderr="",returncode=0)) as run:
            self.assertIn("exit 0",self.box.run_command({"command":"echo hi","cwd":str(self.folder)}))
        self.assertEqual(run.call_args.kwargs["cwd"],self.folder)

    def test_project_creation_memory_recall_and_folder_updates(self):
        self.assertIn("plain project name",self.box.create_project({"parent":str(self.folder),"name":"../bad"}))
        with mock.patch("tara.tools.subprocess.run"):
            self.assertIn("Created",self.box.create_project({"parent":str(self.folder),"name":"demo","description":"A tiny project"}))
        self.assertIn("# demo",(self.folder/"demo"/"README.md").read_text())
        self.assertIn("already exists",self.box.create_project({"parent":str(self.folder),"name":"demo"}))
        self.assertIn("Remembered",self.box.remember({"fact":"fox scenes need space"}))
        self.assertIn("fox scenes",self.box.recall({"query":"fox"}))
        self.assertIn("Set",self.box.set_folder({"path":str(self.folder),"access":"read-only"}))
        self.assertIn("read-only",self.box.policy.describe())

    def test_public_url_policy_rejects_private_and_unsafe_ports(self):
        with mock.patch("tara.tools.socket.getaddrinfo",return_value=[(None,None,None,None,("127.0.0.1",80))]):
            with self.assertRaisesRegex(ValueError,"Private and local"):_validate_public_url("http://localhost")
        with self.assertRaisesRegex(ValueError,"standard HTTP"):_validate_public_url("http://example.com:81")
        with self.assertRaisesRegex(ValueError,"Only public"):_validate_public_url("file:///etc/passwd")
        with self.assertRaisesRegex(ValueError,"too long"):_validate_public_url("https://a/"+"x"*2048)
        with mock.patch("tara.tools.socket.getaddrinfo",return_value=[(None,None,None,None,("8.8.8.8",80))]):
            self.assertEqual(_validate_public_url("http://example.com").hostname,"example.com")

    def test_html_rss_and_javascript_parsers_strip_hidden_or_code_like_content(self):
        parser=_ReadableText();parser.feed('<p>Hello page</p><script src="/app.js">hidden</script><style>ignored</style>')
        self.assertEqual(parser.parts,["Hello page"]);self.assertEqual(parser.script_urls,["/app.js"])
        results=_SearchResults();results.feed('<rss><item><title>Fox</title><link>https://example.org</link><description>Red fox</description></item></rss>')
        self.assertEqual(results.results,[('Fox','https://example.org','Red fox')])
        strings=_extract_readable_js_strings('const a="Hello there, welcome home"; const b="return window.focus()";')
        self.assertEqual(strings,["Hello there, welcome home"])
        self.assertEqual(_clip("hello"),"hello")
        self.assertIn("truncated",_clip("x"*13_000))
        self.assertTrue(_approval_id("test","value").startswith("test:"))
        self.assertEqual(_decode_bing_link("https://www.bing.com/search?q=fox"),"https://www.bing.com/search?q=fox")

    def test_output_path_collision_is_disambiguated(self):
        self.settings.data["output_directories"]={"text":str(self.folder)}
        (self.folder/"result.txt").write_text("one")
        self.assertEqual(self.box.configured_output_path("text","../result.txt"),self.folder/"result-2.txt")

    def test_image_generation_uses_saved_character_visual_and_image_guidance(self):
        self.settings.data["image_generation_url"] = "http://127.0.0.1:7860"
        self.settings.data["video_characters"] = [{
            "id": "mina", "name": "Mina", "description": "Short black hair and a red coat.",
            "image_guidance": "Soft window light and close portrait.",
        }]
        image = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/lXcAAAAASUVORK5CYII=")
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_args): return None
            def read(self): return json.dumps({"images": [base64.b64encode(image).decode()]}).encode()
        with mock.patch("tara.tools.selected_video_model", return_value={"id": "local", "generation_enabled": False}), \
             mock.patch("tara.tools.urllib.request.urlopen", return_value=Response()) as request, \
             mock.patch("tara.tools.stage_artifact", return_value="a" * 32):
            result = self.box.create_image({"prompt": "A portrait of Mina by the sea."})
        self.assertEqual(result, f"TARA_ARTIFACT:{'a' * 32}")
        request_data = json.loads(request.call_args.args[0].data)
        self.assertIn("Short black hair and a red coat", request_data["prompt"])
        self.assertIn("Soft window light and close portrait", request_data["prompt"])


if __name__=="__main__":unittest.main()
