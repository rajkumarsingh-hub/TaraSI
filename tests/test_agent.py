import unittest
import tempfile
from pathlib import Path

from tara.agent import Agent, _ground_internet_reply, _required_web_search_query, _search_query_for_request, tool_from_text, unpack_call, visible_text
from tara.config import Settings
from tara.memory import Memory


class AgentParseTests(unittest.TestCase):
    def test_search_query_discards_year_added_from_old_context(self):
        request = "find the latest 5 songs from Bollywood movies"
        self.assertEqual(
            _search_query_for_request("latest Bollywood movie songs 2024 India", request, []),
            request,
        )

    def test_search_query_keeps_a_year_the_user_requested(self):
        request = "find the latest 5 Bollywood songs released in 2024"
        query = "latest Bollywood songs released in 2024 India"
        self.assertEqual(_search_query_for_request(query, request, []), request)

    def test_current_lookup_uses_full_request_and_does_not_add_location(self):
        request = "Compare today's weather in Oslo and Delhi"
        self.assertEqual(
            _search_query_for_request("weather today Oslo Delhi India", request, []),
            request,
        )

    def test_retry_search_uses_original_question_not_stale_tool_query(self):
        previous = {
            "user_text": "find the latest 5 songs from Bollywood movies",
            "actions": [{"tool": "web_search", "arguments": {"query": "Bollywood songs 2024"}}],
        }
        self.assertEqual(_required_web_search_query("try again", [previous]), previous["user_text"])
        self.assertEqual(
            _search_query_for_request("Bollywood songs 2024", "try again", [previous]),
            previous["user_text"],
        )

    def test_failed_encrypted_permission_check_is_not_treated_as_search_evidence(self):
        answer = _ground_internet_reply(
            "Some ungrounded draft from the model.",
            [{"tool": "web_search", "arguments": {"query": "latest news"}, "result": "Search failed: The local encrypted storage request could not be completed. (storage error: invalid_request)"}],
            ["find the latest news"],
        )
        self.assertIn("couldn't complete the web lookup", answer)
        self.assertIn("invalid_request", answer)
        self.assertNotIn("ungrounded draft", answer)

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
