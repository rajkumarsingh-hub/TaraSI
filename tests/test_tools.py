import tempfile
import unittest
from pathlib import Path

from tara.config import Settings
from tara.memory import Memory
from tara.policy import FolderPolicy
from tara.tools import Toolbox, web_search_request


class ToolTests(unittest.TestCase):
    def test_search_request_preserves_topic_and_requested_period(self):
        query, provider, url = web_search_request("latest Bollywood songs from 2024")
        self.assertEqual(query, "latest Bollywood songs from 2024")
        self.assertEqual(provider, "Google Custom Search")
        self.assertEqual(url, "https://www.googleapis.com/customsearch/v1")

    def test_read_only_folder_cannot_be_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            notes = root / "notes"
            notes.mkdir()
            settings = Settings(
                root / "config.json",
                {
                    "confirm_destructive": True,
                    "folders": [{"path": str(notes), "access": "read-only"}],
                },
            )
            memory = Memory(root / "memory.sqlite")
            box = Toolbox(settings, FolderPolicy(settings.folders), memory, lambda _question: False)
            result = box.write_file({"path": str(notes / "a.txt"), "content": "hi"})
            self.assertIn("No write access", result)
            self.assertFalse((notes / "a.txt").exists())
            memory.close()

    def test_write_and_read_inside_a_granted_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            code = root / "code"
            code.mkdir()
            settings = Settings(
                root / "config.json",
                {
                    "confirm_destructive": True,
                    "folders": [{"path": str(code), "access": "read-write"}],
                },
            )
            memory = Memory(root / "memory.sqlite")
            box = Toolbox(settings, FolderPolicy(settings.folders), memory, lambda _question: False)
            written = box.write_file({"path": str(code / "main.py"), "content": "print(1)\n"})
            self.assertIn("Wrote", written)
            self.assertIn("print(1)", box.read_file({"path": str(code / "main.py")}))
            memory.close()


if __name__ == "__main__":
    unittest.main()
