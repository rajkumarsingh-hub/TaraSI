import tempfile
import unittest
from pathlib import Path

from tara.policy import FolderPolicy


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.readonly = self.root / "notes"
        self.writable = self.root / "code"
        self.readonly.mkdir()
        self.writable.mkdir()
        self.policy = FolderPolicy(
            [
                {"path": str(self.root), "access": "read-only"},
                {"path": str(self.writable), "access": "read-write"},
            ]
        )

    def tearDown(self):
        self.tmp.cleanup()

    def test_closest_folder_wins(self):
        self.assertEqual(self.policy.access_for(self.readonly / "a.txt"), "read-only")
        self.assertEqual(self.policy.access_for(self.writable / "main.py"), "read-write")

    def test_outside_is_denied(self):
        self.assertIsNone(self.policy.access_for(Path("/tmp")))

    def test_ssh_stays_blocked_even_inside_a_writable_home(self):
        policy = FolderPolicy([{"path": str(Path.home()), "access": "read-write"}])
        self.assertFalse(policy.can_read(Path.home() / ".ssh" / "id_rsa"))

    def test_parent_path_is_refused(self):
        message = self.policy.check_command("cat ../secrets.txt", self.writable)
        self.assertIn("..", message)

    def test_write_command_needs_write_access(self):
        message = self.policy.check_command("mkdir stuff", self.readonly)
        self.assertIn("read-only", message)

    def test_read_command_in_readonly_folder_is_allowed(self):
        self.assertIsNone(self.policy.check_command("ls", self.readonly))

    def test_urls_are_allowed_and_outside_paths_are_not(self):
        clone = self.policy.check_command(
            "git clone https://github.com/example/demo.git",
            self.writable,
        )
        self.assertIsNone(clone)
        blocked = self.policy.check_command("cat /etc/passwd", self.writable)
        self.assertIsNotNone(blocked)

    def test_invalid_access_entries_are_ignored_and_empty_policy_describes_itself(self):
        policy=FolderPolicy([{"path":str(self.writable),"access":"admin"}])
        self.assertFalse(policy.can_read(self.writable))
        self.assertEqual(policy.describe(),"No folders are configured.")

    def test_sensitive_paths_and_blocked_commands_are_denied(self):
        home_policy=FolderPolicy([{"path":str(Path.home()),"access":"read-write"}])
        self.assertIsNone(home_policy.access_for(Path.home()/"Library"/"Keychains"/"secret"))
        self.assertIn("blocked",self.policy.check_command("osascript -e 'tell app'",self.writable))
        self.assertIn("blocked",self.policy.check_command("cat ~/.ssh/id_rsa",self.writable))
        self.assertIn("blocked",self.policy.check_command("cat ~/.tara/memory.sqlite",self.writable))

    def test_write_path_token_and_unreadable_working_directory_are_denied(self):
        self.assertIn("No write access",self.policy.check_command("touch /tmp/not-allowed",self.writable))
        self.assertIn("No access",self.policy.check_command("ls",Path("/tmp")))

    def test_destructive_detector_catches_high_impact_commands(self):
        from tara.policy import is_destructive
        for command in ("rm -rf ./x","sudo reboot","git reset --hard","chmod -R 777 ."):
            with self.subTest(command=command): self.assertTrue(is_destructive(command))
        self.assertFalse(is_destructive("ls -la"))


if __name__ == "__main__":
    unittest.main()
