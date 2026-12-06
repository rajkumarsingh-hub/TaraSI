import unittest
import tempfile
from pathlib import Path

from tara.agent import Agent, tool_from_text, unpack_call, visible_text
from tara.config import Settings
from tara.memory import Memory


class AgentParseTests(unittest.TestCase):
    def test_strips_thinking(self):
        self.assertEqual(visible_text("<think>secret</think>\nHey."), "Hey.")

    def test_reads_a_json_tool_call(self):
        call = tool_from_text('{"tool": "remember", "arguments": {"fact": "short answers"}}')
        name, arguments = unpack_call(call)
        self.assertEqual(name, "remember")
        self.assertEqual(arguments["fact"], "short answers")

    def test_normal_speech_is_not_a_tool(self):
        self.assertIsNone(tool_from_text("Hey. I can do that."))

    def test_unpacks_string_arguments(self):
        name, arguments = unpack_call(
            {"function": {"name": "list_directory", "arguments": '{"path": "/tmp"}'}}
        )
        self.assertEqual(name, "list_directory")
        self.assertEqual(arguments["path"], "/tmp")

    def test_prompt_includes_recent_file_actions_and_context_setting(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            memory = Memory(root / "memory.sqlite")
            memory.add_episode(
                "Create a README for my project",
                [{"tool": "write_file", "arguments": {}, "result": "Wrote /Volumes/Projects/demo/README.md."}],
                "I created the README.",
            )
            settings = Settings(root / "config.json", {"context_window": 16384, "folders": []})
            agent = Agent(settings, memory, lambda _question: False)
            prompt = agent._system_prompt("Which file did you create?")
            self.assertIn("Wrote /Volumes/Projects/demo/README.md", prompt)
            self.assertEqual(settings.context_window, 16384)
            memory.close()


if __name__ == "__main__":
    unittest.main()
