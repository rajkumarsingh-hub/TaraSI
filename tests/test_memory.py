import tempfile
import unittest
import os
from pathlib import Path
from unittest import mock

from tara.memory import Memory


class MemoryTests(unittest.TestCase):
    def test_secure_storage_error_retains_safe_diagnostic_code(self):
        with mock.patch("tara.broker_client.request_storage_operation", return_value={
            "ok": False,
            "code": "invalid_request",
            "message": "The local encrypted storage request could not be completed.",
        }):
            with self.assertRaisesRegex(ValueError, r"storage error: invalid_request"):
                Memory._rust("approval_enabled", {"approval_key": "web_access.public_get"})

    def test_packaged_memory_delegates_tool_skill_policy_to_rust(self):
        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.dict(os.environ, {"TARA_TAURI_WORKER": "1"}), \
             mock.patch("tara.broker_client.request_storage_operation", return_value={"ok": True, "required_skill": "internet_read"}) as request:
            memory = Memory(Path(tmp) / "memory.sqlite")
            self.assertEqual(memory.required_skill_for_tool("web_search"), "internet_read")
            request.assert_called_with("memory", "tool_required_skill", {"tool_name": "web_search"})
            memory.close()

    def test_remember_and_recall_a_similar_episode(self):
        with tempfile.TemporaryDirectory() as tmp:
            memory = Memory(Path(tmp) / "memory.sqlite")
            memory.remember("Call me Raj, and keep answers short.")
            memory.add_episode(
                "create a python project named notes",
                [{"tool": "create_project", "arguments": {"name": "notes"}, "result": "Created"}],
                "Created notes.",
            )
            self.assertIn("Call me Raj", memory.teachings()[0])
            found = memory.similar_episodes("please create a python project")
            self.assertEqual(found[0]["actions"][0]["tool"], "create_project")
            memory.close()

    def test_recent_turns_persist_and_include_created_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "memory.sqlite"
            memory = Memory(path)
            memory.add_episode(
                "Create a file called notes.txt",
                [{
                    "tool": "write_file",
                    "arguments": {"path": "/Volumes/Projects/notes.txt", "content": "private body"},
                    "result": "Wrote /Volumes/Projects/notes.txt.",
                }],
                "I created notes.txt.",
            )
            memory.close()

            reopened = Memory(path)
            recent = reopened.recent_episodes()
            self.assertEqual(recent[0]["user_text"], "Create a file called notes.txt")
            self.assertEqual(recent[0]["actions"][0]["result"], "Wrote /Volumes/Projects/notes.txt.")
            self.assertIn("notes.txt", reopened.similar_episodes("Which file did you create?")[0]["actions"][0]["result"])
            reopened.close()

    def test_recent_turns_are_limited_and_chronological(self):
        with tempfile.TemporaryDirectory() as tmp:
            memory = Memory(Path(tmp) / "memory.sqlite")
            for number in range(3):
                memory.add_episode(f"turn {number}", [], f"reply {number}")
            recent = memory.recent_episodes(limit=2)
            self.assertEqual([turn["user_text"] for turn in recent], ["turn 1", "turn 2"])
            memory.close()


if __name__ == "__main__":
    unittest.main()
