"""Folder access and command checks.

A path is allowed only when it sits inside a configured folder. The closest
matching folder wins, so a read-only parent can contain a read-write project.
"""

from __future__ import annotations

import re
from pathlib import Path

READ = "read-only"
WRITE = "read-write"

# Always refused, even if a parent folder is read-write.
SENSITIVE = (
    Path.home() / ".ssh",
    Path.home() / "Library" / "Keychains",
    Path.home() / "Library" / "Cookies",
)

WRITE_HINT = re.compile(
    r"(?:>>?|\b(?:rm|mv|mkdir|rmdir|touch|tee|cp|install|chmod|chown|unlink|"
    r"git\s+(?:commit|add|init|checkout|switch|reset|rebase|merge)|"
    r"npm\s+(?:install|init)|pip3?\s+install)\b)",
    re.IGNORECASE,
)
DESTRUCTIVE = re.compile(
    r"\b(?:rm\s+-|rmdir|sudo|shutdown|reboot|diskutil|mkfs|dd\s+|killall|"
    r"git\s+reset\s+--hard|chmod\s+-R|chown\s+-R)\b",
    re.IGNORECASE,
)
BLOCKED_COMMAND = re.compile(
    r"(?:osascript|security\s+find-|/\.ssh/|Keychains|\.tara[/\\]memory\.sqlite|"
    r"/api/(?:settings/approval|settings/skill|skills/download))",
    re.IGNORECASE,
)
# Local paths only. The lookbehind skips the slashes inside https://...
PATH_TOKEN = re.compile(r"(?<![:\w/])(?:~/[^\s\"';|&<>]*|/[^\s\"';|&<>]+)")


class FolderPolicy:
    def __init__(self, folders: list[dict]):
        self.entries: list[tuple[Path, str]] = []
        for folder in folders:
            access = folder.get("access")
            if access not in {READ, WRITE}:
                continue
            root = Path(folder["path"]).expanduser().resolve()
            self.entries.append((root, access))

    def access_for(self, path: Path) -> str | None:
        try:
            resolved = path.expanduser().resolve()
        except OSError:
            return None
        if _is_sensitive(resolved):
            return None
        best: str | None = None
        best_len = -1
        for root, access in self.entries:
            try:
                resolved.relative_to(root)
            except ValueError:
                continue
            if len(root.parts) > best_len:
                best = access
                best_len = len(root.parts)
        return best

    def can_read(self, path: Path) -> bool:
        return self.access_for(path) in {READ, WRITE}

    def can_write(self, path: Path) -> bool:
        return self.access_for(path) == WRITE

    def describe(self) -> str:
        if not self.entries:
            return "No folders are configured."
        lines = [f"{root}  {access}" for root, access in self.entries]
        return "\n".join(lines)

    def check_command(self, command: str, cwd: Path) -> str | None:
        """Return an error string when the command must not run."""
        if re.search(r"(^|[\s/])\.\.([\s/]|$)", command):
            return "Refusing '..' so a command cannot step outside an allowed folder."
        if BLOCKED_COMMAND.search(command):
            return "That command is blocked. Use the app tools, and keep secrets out of this."
        if not self.can_read(cwd):
            return f"No access to the working directory {cwd}."
        writing = bool(WRITE_HINT.search(command))
        if writing and not self.can_write(cwd):
            return f"{cwd} is read-only. Grant read-write before changing anything there."
        for token in PATH_TOKEN.findall(command):
            candidate = Path(token).expanduser()
            if writing and not self.can_write(candidate):
                return f"No write access to {candidate}."
            if not writing and not self.can_read(candidate):
                return f"No access to {candidate}."
        return None


def _is_sensitive(path: Path) -> bool:
    for root in SENSITIVE:
        try:
            path.resolve().relative_to(root.resolve())
            return True
        except ValueError:
            continue
    return False


def is_destructive(command: str) -> bool:
    return bool(DESTRUCTIVE.search(command))
