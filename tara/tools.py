"""Actions Tara can take on this Mac, inside the folder policy."""

from __future__ import annotations

import subprocess
import html
import ipaddress
import socket
import base64
import array
import json
import math
import os
import re
import shutil
import shlex
import sys
import ssl
import certifi
import tempfile
import time
import uuid
import urllib.error
import urllib.request
from datetime import datetime
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, quote_plus, urlencode, urljoin, urlparse
from urllib.request import Request, build_opener, HTTPHandler, HTTPSHandler, HTTPRedirectHandler

from tara.config import DATA_DIR, Settings
from tara.artifacts import ARTIFACT_DIR, discard_chat_artifacts, stage_artifact
from tara.memory import ConversationTitleConflict, Memory
from tara.mcp import MCPClient
from tara.policy import FolderPolicy
from tara.voice import ffmpeg_executable, say_executable
from tara.video import DEFAULT_GEMMA_MODEL, DEFAULT_LTX_MODEL, DEFAULT_LTX25_MODEL, DEFAULT_LTX_CLI, selected_video_model

MAX_READ = 80_000
MAX_OUTPUT = 12_000
TAURI_UNBROKERED_PROCESS_TOOLS = {
    "run_command",
    "create_project",
    "list_apps",
    "focus_app",
    "type_into_app",
    "run_applescript",
}
TAURI_UNBROKERED_MUTATION_TOOLS = {"set_folder", "make_directory"}
TAURI_UNBROKERED_NETWORK_TOOLS: set[str] = set()
TAURI_CONFIRM_EACH_USE_TOOLS = {
    "create_file",
    "create_image",
    "create_audio_file",
    "create_lipsync_video",
}


def web_search_request(query: str, provider: str = "google") -> tuple[str, str, str]:
    """Return the sanitized query, configured provider, and credential-free endpoint."""
    query = " ".join(str(query).split())[:240]
    provider = str(provider or "google").strip().lower()
    if provider == "google":
        return query, "Google Custom Search", "https://www.googleapis.com/customsearch/v1"
    if provider == "brave":
        return query, "Brave Search API", "https://api.search.brave.com/res/v1/web/search"
    if provider == "disabled":
        return query, "Disabled", ""
    raise ValueError("Unsupported web search provider.")


def redact_trace_text(value: str, limit: int = 280) -> str:
    """Produce a short UI-safe excerpt without credentials or opaque payloads."""
    text = str(value or "")
    text = re.sub(r"(?i)\b(?:bearer\s+)[A-Za-z0-9._~+/=-]+", "[redacted]", text)
    text = re.sub(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b", "[redacted]", text)
    text = re.sub(r"(?is)-----BEGIN (?:PGP|RSA|EC|OPENSSH) [^-]+-----.*?-----END (?:PGP|RSA|EC|OPENSSH) [^-]+-----", "[encrypted block omitted]", text)
    text = re.sub(r"(?is)<(?:encrypted|ciphertext|encoded)[^>]*>.*?</(?:encrypted|ciphertext|encoded)>", "[encrypted value omitted]", text)
    text = re.sub(
        r"(?i)\b(api[_-]?key|access[_-]?token|refresh[_-]?token|token|secret|password|passwd|authorization|cookie|session|signature|client[_-]?secret|ciphertext|encrypted[_-]?data|payload)\b\s*[:=]\s*([^\s,;&]+)",
        r"\1=[redacted]", text,
    )
    text = re.sub(r"(?i)data:[^\s,;]+;base64,[A-Za-z0-9+/=]+", "[encoded data omitted]", text)
    text = re.sub(r"https?://[^\s)\]>]+", "[source link omitted]", text)
    text = re.sub(r"\b[A-Za-z0-9_-]{48,}={0,2}\b", "[encoded value omitted]", text)
    text = re.sub(r"\b[0-9a-fA-F]{40,}\b", "[encoded value omitted]", text)
    text = " ".join(text.split())
    return text[:limit].rstrip()


def display_public_url(value: str) -> str:
    """Show a public host/path while omitting query data and opaque path tokens."""
    try:
        parsed = urlparse(str(value or ""))
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return "public URL"
        segments = []
        for segment in parsed.path.split("/"):
            if not segment:
                continue
            opaque = len(segment) >= 28 and bool(re.fullmatch(r"[A-Za-z0-9_%=-]+", segment))
            segments.append("[redacted]" if opaque else redact_trace_text(segment, 80))
        suffix = "/" + "/".join(segments) if segments else ""
        return f"{parsed.hostname}{suffix}"
    except ValueError:
        return "public URL"


def web_trace_summary(tool: str, arguments: dict, result: str) -> str:
    """Return a concise, redacted description suitable for the progress bubble."""
    saved = arguments.get("trace_summary")
    if saved:
        return redact_trace_text(str(saved), 600)
    result = str(result or "")
    if tool == "web_search":
        if result.lower().startswith(("search failed:", "search cancelled.")):
            return redact_trace_text(result, 600)
        body = result.split("\n\n", 1)[1] if "\n\n" in result else result
        blocks = [block for block in body.split("\n\n") if block.strip()]
        titles = []
        for block in blocks:
            lines = block.splitlines()
            if lines:
                title = redact_trace_text(lines[0], 100)
                if title and title not in {"No results found.", "No safe public result URL; search snippet follows."}:
                    titles.append(title)
        count = len(titles)
        return f"Parsed {count} results. " + ("Titles: " + "; ".join(titles[:4]) if titles else "No readable result titles.")
    output = result.split("Output:", 1)[-1].strip()
    url = arguments.get("request_url") or arguments.get("url") or ""
    label = display_public_url(str(url))
    preview = redact_trace_text(output, 240)
    if not preview:
        return f"Read {label}; no readable page text was returned."
    return f"Read {label}; page text: {preview}"


def clean_web_output(value: str) -> str:
    """Sanitize saved web-backed replies for display in the chat transcript."""
    text = re.sub(r"\[([^\]]+)\]\(https?://[^\s)]+(?:\s+['\"][^)]*['\"])?\)", r"\1", str(value or ""))
    text = re.sub(r"https?://[^\s)\]>]+", "", text)
    text = re.sub(r"(?im)^\s*(?:sources?|references?|citations?)\s*:\s*.*(?:\n(?:\s*[-*].*)?)*", "", text)
    return redact_trace_text(text, 12_000).strip()


class Toolbox:
    def __init__(self, settings: Settings, policy: FolderPolicy, memory: Memory, confirm):
        self.settings = settings
        self.policy = policy
        self.memory = memory
        self.confirm = confirm
        self.mcp = MCPClient(settings.data.get("mcp_servers") or [], confirm)
        self.conversation_id = ""
        self.deleted_current_conversation = False
        self.merged_current_into: str | None = None

    def available_tool_schemas(self) -> list[dict]:
        if os.environ.get("TARA_TAURI_WORKER") == "1":
            from tara.broker_client import request_authorization
            result = request_authorization("tool.catalog", {})
            allowed = set(result.get("names") or []) if result.get("ok") else set()
            return [schema for schema in TOOL_SCHEMAS if schema.get("function", {}).get("name") in allowed]
        schemas = list(TOOL_SCHEMAS)
        if self.memory.skill_enabled("mcp_tools") and os.environ.get("TARA_TAURI_WORKER") != "1":
            schemas.extend(self.mcp.tool_schemas())
        return schemas

    def configured_output_path(self, file_type: str, filename: str) -> Path | None:
        safe_name = Path(filename).name.strip() or "output"
        path = self.settings.output_path(file_type, safe_name)
        if path is None or not self.policy.can_write(path):
            return None
        stem, suffix = path.stem, path.suffix
        number = 2
        while path.exists():
            path = path.with_name(f"{stem}-{number}{suffix}")
            number += 1
        return path

    def dispatch(self, name: str, arguments: dict) -> str:
        if os.environ.get("TARA_TAURI_WORKER") == "1":
            from tara.broker_client import request_authorization
            decision = request_authorization("tool.check", {"name": name})
            if decision.get("ok") is not True:
                return "This action is unavailable or its required skill is disabled in Settings."
            if name in TAURI_CONFIRM_EACH_USE_TOOLS or name == "remember":
                authorization = request_authorization("tool.confirm", {"name": name, "arguments": arguments or {}})
                if not authorization.get("ok"):
                    return str(authorization.get("message") or "Cancelled. No action was taken.")
        else:
            required_skill = self.memory.required_skill_for_tool(name)
            if required_skill and not self.memory.skill_enabled(required_skill):
                label = required_skill.replace("_", " ")
                if not self._confirm(
                    f"This action needs the {label} skill. Enable it so Tara can continue?",
                    f"skill.enable.{required_skill}", f"Enable {label} skill",
                ):
                    return f"Cancelled. The {label} skill remains disabled."
                try:
                    self.memory.set_skill_enabled(required_skill, True)
                except ValueError:
                    return f"The {label} skill is unavailable in Tara's library. Add it in Settings before using it."
        if name.startswith("mcp_"):
            if not self.memory.skill_enabled("mcp_tools"):
                return "Connected tools are disabled. Ask to enable connected tools, then try again."
            return self.mcp.call(name, arguments or {})
        handler = HANDLERS.get(name)
        if handler is None:
            return f"Unknown action: {name}"
        try:
            return handler(self, arguments or {})
        except Exception as exc:  # surface tool failures to the model, don't crash the loop
            if name == "web_search":
                return f"Search failed: {exc}"
            if name == "web_fetch":
                return f"Fetch failed: {exc}"
            return f"Action failed: {exc}"

    def list_access(self, _arguments: dict) -> str:
        return self.policy.describe()

    def enable_connected_tools(self, _arguments: dict) -> str:
        if self.memory.skill_enabled("mcp_tools"):
            return "Connected tools are already enabled. Ask again to use the requested connected tool."
        if not self._confirm(
            "This request needs connected tools. Enable them so Tara can discover and use the configured services?",
            "skill.enable.mcp_tools", "Enable connected tools",
        ):
            return "Cancelled. Connected tools remain disabled."
        try:
            self.memory.set_skill_enabled("mcp_tools", True)
        except ValueError:
            return "Connected tools are unavailable in Tara's skill library. Enable them in Settings first."
        return "Connected tools enabled. Ask again and Tara can now discover the configured services."

    def set_folder(self, arguments: dict) -> str:
        path = arguments.get("path") or ""
        access = arguments.get("access") or ""
        if not path:
            return "A folder path is required."
        try:
            saved = self.settings.set_folder(path, access)
        except ValueError as exc:
            return str(exc)
        self.policy = FolderPolicy(self.settings.folders)
        return f"Set {saved} to {access}."

    def list_directory(self, arguments: dict) -> str:
        path = self._existing(_need(arguments, "path"))
        if isinstance(path, str):
            return path
        if not self.policy.can_read(path):
            return self._denied(path)
        if not path.is_dir():
            return f"{path} is not a directory."
        if os.environ.get("TARA_TAURI_WORKER") == "1":
            from tara.broker_client import request_authorization
            result = request_authorization("filesystem.list_directory", {"path": str(path)})
            if result.get("ok") is not True:
                return "That folder cannot be read under Tara's configured folder grants."
            names = result.get("entries")
            return "\n".join(names) if isinstance(names, list) and names else f"{path} is empty."
        names = []
        for entry in sorted(path.iterdir(), key=lambda item: item.name.lower()):
            if entry.name in {".git", "node_modules"}:
                continue
            suffix = "/" if entry.is_dir() else ""
            names.append(entry.name + suffix)
        if not names:
            return f"{path} is empty."
        return "\n".join(names[:200])

    def read_file(self, arguments: dict) -> str:
        path = self._existing(_need(arguments, "path"))
        if isinstance(path, str):
            return path
        if not self.policy.can_read(path):
            return self._denied(path)
        if not path.is_file():
            return f"{path} is not a file."
        if os.environ.get("TARA_TAURI_WORKER") == "1":
            from tara.broker_client import request_authorization
            result = request_authorization("filesystem.read_file", {"path": str(path)})
            if result.get("ok") is not True:
                return "That file cannot be read under Tara's configured folder grants."
            text = result.get("text")
            return str(text) if isinstance(text, str) and text else f"{path} is empty."
        text = path.read_text(errors="replace")
        if len(text) > MAX_READ:
            return text[:MAX_READ] + "\n...[truncated]"
        return text or f"{path} is empty."

    def write_file(self, arguments: dict) -> str:
        raw = arguments.get("path")
        if not isinstance(raw, str) or not raw.strip():
            path = self.configured_output_path("text", f"text-{datetime.now():%Y%m%d-%H%M%S}.txt")
            if path is None:
                return "Set a Text save location inside an allowed read-write folder in Settings."
        else:
            path = Path(raw).expanduser()
        content = arguments.get("content")
        if content is None:
            return "Missing content."
        if not self.policy.can_write(path):
            return self._denied(path, write=True)
        if path.exists() and path.is_dir():
            return f"{path} is a directory."
        if os.environ.get("TARA_TAURI_WORKER") == "1":
            from tara.broker_client import request_authorization
            result = request_authorization("filesystem.write_text", {
                "path": str(path),
                "content": str(content),
            })
            return str(result.get("message") or "The file write was denied.")
        if path.exists() and self.settings.confirm_destructive:
            scope = _approval_id("file.replace", str(path.resolve()))
            if not self._confirm(f"{path} already exists. Replace it?", scope, f"Replace {path}"):
                return "Left the existing file alone."
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return f"Wrote {path}."

    def create_file(self, arguments: dict) -> str:
        """Create a new text/data artifact privately for inline preview and download."""
        filename = Path(str(arguments.get("filename") or "generated.txt")).name
        content = arguments.get("content")
        if not isinstance(content, str):
            return "Missing content."
        if len(content.encode("utf-8")) > 8_000_000:
            return "Generated text files are limited to 8 MB."
        suffix = Path(filename).suffix.lower()
        supported = {".txt", ".md", ".csv", ".tsv", ".json", ".html", ".htm", ".xml", ".yaml", ".yml"}
        if suffix not in supported:
            return "This local text-file generator supports TXT, Markdown, CSV, TSV, JSON, HTML, XML, and YAML files."
        destination = str(arguments.get("path") or "").strip()
        if destination:
            requested = Path(destination).expanduser()
            filename = requested.name if requested.suffix else filename
            destination = str(requested)
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        working = ARTIFACT_DIR / f"working-{uuid.uuid4().hex}{suffix}"
        try:
            working.write_text(content, encoding="utf-8")
            token = stage_artifact(working, filename, "file", destination)
            return f"TARA_ARTIFACT:{token}"
        finally:
            working.unlink(missing_ok=True)

    def make_directory(self, arguments: dict) -> str:
        raw = _need(arguments, "path")
        if raw.startswith("Missing "):
            return raw
        path = Path(raw).expanduser()
        if not self.policy.can_write(path):
            return self._denied(path, write=True)
        path.mkdir(parents=True, exist_ok=True)
        return f"Ready {path}."

    def search(self, arguments: dict) -> str:
        raw = _need(arguments, "path")
        query = _need(arguments, "query")
        if raw.startswith("Missing ") or query.startswith("Missing "):
            return raw if raw.startswith("Missing ") else query
        path = self._existing(raw)
        if isinstance(path, str):
            return path
        if not self.policy.can_read(path):
            return self._denied(path)
        if os.environ.get("TARA_TAURI_WORKER") == "1":
            from tara.broker_client import request_authorization
            result = request_authorization("filesystem.search", {"path": str(path), "query": query})
            return str(result.get("text") or "Search could not be completed under Tara's folder grants.")
        if not _rg_available():
            return _search_python(path, query)
        try:
            result = subprocess.run(
                ["rg", "--no-config", "-n", "--max-count", "40", "-g", "!.git", "-g", "!node_modules", "-e", query, "--", str(path)],
                capture_output=True,
                text=True,
                timeout=60,
            )
        except subprocess.TimeoutExpired:
            return "The search took longer than 60 seconds and was stopped. Try a narrower folder or a more specific query."
        if result.returncode == 1:
            return "No matches."
        if result.returncode not in {0, 1}:
            return result.stderr.strip() or "Search failed."
        return _clip(result.stdout.strip() or "No matches.")

    def run_command(self, arguments: dict) -> str:
        command = _need(arguments, "command")
        if command.startswith("Missing "):
            return command
        cwd_raw = arguments.get("cwd") or ""
        cwd = Path(cwd_raw).expanduser() if cwd_raw else None
        if cwd is None:
            return "A working directory inside an allowed folder is required."
        cwd = cwd.resolve()
        if not cwd.is_dir() or not self.policy.can_read(cwd):
            return "The working directory must be inside an allowed folder."
        try:
            argv = shlex.split(command)
        except ValueError as exc:
            return f"Invalid command: {exc}"
        if not argv or argv[0] not in {"pwd", "echo", "ls"}:
            return "Only pwd, echo and ls are available. Use Tara's file tools for other operations."
        name, *args = argv
        if name == "pwd" and args:
            return "pwd does not accept arguments."
        if name == "ls":
            paths = []
            options = []
            for arg in args:
                if arg.startswith("-"):
                    if not re.fullmatch(r"-[alh1]+", arg):
                        return "Unsupported ls option."
                    options.append(arg)
                else:
                    target = (cwd / Path(arg).expanduser()).resolve()
                    if not self.policy.can_read(target):
                        return self._denied(target)
                    paths.append(str(target))
            args = [*options, "--", *paths]
        if not self._confirm(f"Allow this local command in {cwd}?\n\n{command}",
                             _approval_id("command.run", uuid.uuid4().hex), f"Run {name}"):
            return "Cancelled."
        if name == "pwd":
            return f"exit 0\n{cwd}"
        if name == "echo":
            return f"exit 0\n{' '.join(args)}".strip()
        executable = next((str(p) for p in (Path("/bin/ls"), Path("/usr/bin/ls")) if p.is_file()), None)
        if not executable:
            return "The system ls executable is unavailable."
        result = subprocess.run(
            [executable, *args],
            shell=False,
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=90,
        )
        output = (result.stdout or "") + (result.stderr or "")
        output = _clip(output.strip())
        status = f"exit {result.returncode}"
        return f"{status}\n{output}".strip()

    def create_project(self, arguments: dict) -> str:
        parent_raw = _need(arguments, "parent")
        name = _need(arguments, "name")
        if parent_raw.startswith("Missing ") or name.startswith("Missing "):
            return parent_raw if parent_raw.startswith("Missing ") else name
        if "/" in name or name in {".", ".."} or name.startswith("."):
            return "Use a plain project name, without slashes."
        parent = Path(parent_raw).expanduser()
        if not parent.is_dir():
            return f"{parent} is not a directory."
        if not self.policy.can_write(parent):
            return self._denied(parent, write=True)
        dest = parent / name
        if dest.exists():
            return f"{dest} already exists."
        dest.mkdir()
        blurb = (arguments.get("description") or f"# {name}\n").strip() + "\n"
        if not blurb.startswith("#"):
            blurb = f"# {name}\n\n{blurb}"
        (dest / "README.md").write_text(blurb if blurb.endswith("\n") else blurb + "\n")
        try:
            subprocess.run(["git", "init"], cwd=dest, capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            pass
        return f"Created {dest}."

    def remember(self, arguments: dict) -> str:
        fact = _need(arguments, "fact")
        if fact.startswith("Missing "):
            return fact
        row_id = self.memory.remember(fact)
        return f"Remembered ({row_id})."

    def recall(self, arguments: dict) -> str:
        query = _need(arguments, "query")
        if query.startswith("Missing "):
            return query
        facts = self.memory.teachings()
        episodes = self.memory.similar_episodes(query)
        lines = []
        if facts:
            lines.append("Taught:")
            lines.extend(f"- {fact}" for fact in facts)
        if episodes:
            lines.append("Past moments:")
            for episode in episodes:
                lines.append(f"- They said: {episode['user_text']}")
                lines.append(f"  You did: {episode['actions']}")
                lines.append(f"  Result: {episode['outcome']}")
        return "\n".join(lines) if lines else "Nothing stored yet."

    def manage_conversation(self, arguments: dict) -> str:
        operation = str(arguments.get("operation", "")).strip().lower()
        if operation not in {"list", "rename", "delete", "merge"}:
            return "Choose whether to list, rename, delete, or merge conversations."
        conversations = self.memory.conversations(self.memory.user_id)
        if operation == "list":
            if not conversations:
                return "There are no saved conversations."
            return "Saved conversations:\n" + "\n".join(
                f"- {item['title']} (id {item['id'][-8:]})" for item in conversations
            )

        current_markers = {"", "current", "this", "this conversation", "current conversation", "this chat", "current chat"}
        def resolve(target_value: str, *, default_current: bool = True) -> list[dict]:
            target_value = " ".join(target_value.split()).strip()
            if (not target_value and default_current) or target_value.lower() in current_markers:
                return [item for item in conversations if item["id"] == self.conversation_id]
            normalized = re.sub(r"^(the|my)\s+", "", target_value, flags=re.IGNORECASE)
            normalized = re.sub(r"\s+(conversation|chat)$", "", normalized, flags=re.IGNORECASE).strip()
            return [
                item for item in conversations
                if item["title"].casefold() == normalized.casefold() or item["id"] == target_value
            ]
        target = " ".join(str(arguments.get("target", "current")).split()).strip()
        if operation == "merge":
            source_value = str(arguments.get("source", "current"))
            sources = resolve(source_value)
            targets = resolve(target, default_current=False)
            if len(sources) != 1 or len(targets) != 1:
                return "I couldn't identify both conversations to merge. Use the exact titles, or ask me to list saved conversations."
            source, destination = sources[0], targets[0]
            if os.environ.get("TARA_TAURI_WORKER") == "1":
                from tara.broker_client import request_authorization
                authorization = request_authorization("conversation.merge", {
                    "source_id": source["id"], "source_title": source["title"],
                    "destination_id": destination["id"], "destination_title": destination["title"],
                })
                if not authorization.get("ok"):
                    return str(authorization.get("message") or "Conversation merge was cancelled.")
            if not self.memory.merge_conversations(source["id"], destination["id"], self.memory.user_id):
                return "I couldn't merge those saved conversations."
            if source["id"] == self.conversation_id:
                self.merged_current_into = destination["id"]
            return f"Merged “{source['title']}” into “{destination['title']}”."
        matches = resolve(target)
        if not matches:
            if target.lower() in current_markers:
                return "The current chat has not been saved yet, so there is nothing to change."
            return f"I couldn't find a saved conversation named “{target}”. Use the exact title or ask me to list saved conversations."
        if len(matches) > 1:
            return "That title matches more than one saved conversation. Ask me to list conversations and choose the matching ID."
        selected = matches[0]
        if operation == "rename":
            title = str(arguments.get("title", ""))
            if os.environ.get("TARA_TAURI_WORKER") == "1":
                from tara.broker_client import request_authorization
                authorization = request_authorization("conversation.rename", {
                    "conversation_id": selected["id"], "old_title": selected["title"],
                    "new_title": title,
                })
                if not authorization.get("ok"):
                    return str(authorization.get("message") or "Conversation rename was cancelled.")
            try:
                if not self.memory.rename_conversation(selected["id"], title, self.memory.user_id):
                    return "I couldn't rename that saved conversation."
            except ConversationTitleConflict as conflict:
                return f"A conversation named “{conflict.title}” already exists. Ask whether to merge these conversations or choose a different title."
            return f"Renamed the conversation to “{' '.join(title.split())[:80]}”."
        outcomes = [episode["outcome"] for episode in self.memory.conversation_history(selected["id"])]
        if os.environ.get("TARA_TAURI_WORKER") == "1":
            from tara.broker_client import request_authorization
            authorization = request_authorization("conversation.delete", {
                "conversation_id": selected["id"], "title": selected["title"],
            })
            if not authorization.get("ok"):
                return str(authorization.get("message") or "Conversation deletion was cancelled.")
        if not self.memory.delete_conversation(selected["id"], self.memory.user_id):
            return "I couldn't delete that saved conversation."
        removed = discard_chat_artifacts(outcomes)
        if selected["id"] == self.conversation_id:
            self.deleted_current_conversation = True
        extra = f" Removed {removed} generated file{'s' if removed != 1 else ''} from temporary storage." if removed else ""
        return f"Deleted the conversation “{selected['title']}”.{extra}"

    def web_search(self, arguments: dict) -> str:
        provider_id = str(self.settings.data.get("web_search_provider", "google")).strip().lower()
        try:
            query, provider, endpoint = web_search_request(_need(arguments, "query"), provider_id)
            arguments.update({"query": query, "provider": provider, "request_url": endpoint})
            if not query or query.startswith("Missing "):
                return query or "Search failed: a public search query is required."
            if provider_id == "disabled":
                return "Search unavailable: web search is disabled in Settings."
            credential = self.memory.web_search_credentials(provider_id)
            api_key = str(credential.get("key") or "")
            if not api_key:
                return f"Search unavailable: configure a {provider} API key in Settings."
            country = str(self.settings.data.get("web_search_country", "IN")).upper()[:2]
            if provider_id == "google":
                cx = str(self.settings.data.get("web_search_google_cx", "")).strip()
                if not cx:
                    return "Search unavailable: add a Google Programmable Search Engine ID in Settings."
                url = endpoint + "?" + urlencode({"key": api_key, "cx": cx, "q": query, "num": 10, "gl": country.lower()})
                headers = {"Accept": "application/json"}
            else:
                url = endpoint + "?" + urlencode({"q": query, "country": country.lower(), "count": 10})
                headers = {"Accept": "application/json", "X-Subscription-Token": api_key}
            self._authorize_web_request(endpoint, "GET")
            body = _read_public_url(url, 1_000_000, authorize=self._authorize_web_request, headers=headers)
            data = json.loads(body.decode("utf-8", errors="replace"))
        except Exception as exc:
            return f"Search failed: {redact_trace_text(str(exc), 350)}"
        if provider_id == "google":
            items = data.get("items") or []
            results = [(str(item.get("link") or ""), str(item.get("title") or ""), str(item.get("snippet") or "")) for item in items]
        else:
            items = ((data.get("web") or {}).get("results") or [])
            results = [(str(item.get("url") or ""), str(item.get("title") or ""), str(item.get("description") or "")) for item in items]
        results = [(link, title, snippet) for link, title, snippet in results[:8] if urlparse(link).scheme == "https" and urlparse(link).hostname]
        if not results:
            return f"Provider: {provider}\nNo results found."
        arguments["sources"] = [{"title": title[:180], "url": link} for link, title, _ in results]
        arguments["trace_summary"] = f"{provider} returned {len(results)} results. Titles: " + "; ".join(redact_trace_text(title, 90) for _, title, _ in results[:4])
        content = "\n\n".join(f"{title}\n{link}\n{snippet}" for link, title, snippet in results)
        return f"Provider: {provider}\nResults:\n\n{content}"

    def web_fetch(self, arguments: dict) -> str:
        url = _need(arguments, "url").strip()
        if url.startswith("Missing "):
            return url
        if urlparse(url).scheme not in {"http", "https"}:
            return "Give me a public http:// or https:// URL and I can try it."
        arguments["provider"] = urlparse(url).hostname or "public website"
        arguments["request_url"] = url
        try:
            self._authorize_web_request(url, "GET")
            accessed_urls: list[str] = []
            body = _read_public_url(url, 1_000_000, accessed_urls=accessed_urls, authorize=self._authorize_web_request)
        except Exception as exc:
            return f"Fetch failed: {exc}"
        parser = _ReadableText()
        parser.feed(body.decode("utf-8", errors="replace"))
        content = " ".join(" ".join(parser.parts).split())
        # Many portfolio and dashboard sites are client-rendered: the initial
        # document has an empty root and the actual page copy lives in its JS bundle.
        if len(content) < 4_000 and parser.script_urls:
            page_origin = urlparse(url)
            script_text = []
            for script_ref in parser.script_urls[:3]:
                script_url = urljoin(url, script_ref)
                script = urlparse(script_url)
                if (script.scheme not in {"http", "https"}
                        or script.hostname != page_origin.hostname
                        or script.port != page_origin.port
                        or not script.path.lower().endswith((".js", ".mjs"))):
                    continue
                try:
                    self._authorize_web_request(script_url, "GET")
                    source = _read_public_url(script_url, 1_000_000, accessed_urls=accessed_urls, authorize=self._authorize_web_request).decode("utf-8", errors="replace")
                except Exception:
                    continue
                script_text.extend(_extract_readable_js_strings(source))
            if script_text:
                content = (content + "\n\nPage content from its same-site JavaScript bundle: "
                           + " ".join(script_text))
        arguments["accessed_urls"] = list(dict.fromkeys(accessed_urls))
        accessed_labels = list(dict.fromkeys(display_public_url(item) for item in arguments["accessed_urls"]))
        preview = redact_trace_text(content, 240)
        arguments["trace_summary"] = (
            f"Read {display_public_url(url)}; extracted {len(content)} characters of page text. "
            + (f"URLs accessed: {', '.join(accessed_labels[:3])}. " if accessed_labels else "")
            + (f"Preview: {preview}" if preview else "No readable page text was found.")
        )
        processing = (
            "Processing: Used read-only GET requests, extracted visible text, and fetched same-site JavaScript bundles only when needed for a client-rendered page.\n"
            f"URLs accessed: {', '.join(arguments['accessed_urls'])}"
        )
        return f"Source: {url}\n{processing}\nOutput: {content[:12_000]}" if content else f"Source: {url}\n{processing}\nOutput: No readable page text found."

    def web_request(self, arguments: dict) -> str:
        url = _need(arguments, "url").strip()
        method = str(arguments.get("method") or "GET").upper()
        if url.startswith("Missing "):
            return url
        headers = arguments.get("headers") or {}
        body = arguments.get("body")
        try:
            parsed, private_host = _validate_web_url(url)
            self._authorize_web_request(url, method, private_host=private_host)
            if not isinstance(headers, dict) or len(headers) > 40:
                raise ValueError("Headers must be an object with at most 40 entries.")
            safe_headers = {}
            blocked = {"host", "connection", "proxy-authorization", "proxy-connection", "transfer-encoding", "content-length", "cookie", "authorization"}
            for name, value in headers.items():
                if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9-]{1,64}", name) or name.lower() in blocked:
                    raise ValueError("A request header is invalid or managed by Tara.")
                if not isinstance(value, str) or len(value) > 8192 or "\r" in value or "\n" in value:
                    raise ValueError("A request header value is invalid or too long.")
                safe_headers[name] = value
            if body is not None and not isinstance(body, str):
                raise ValueError("The request body must be text.")
            data = body.encode("utf-8") if body is not None else None
            if len(data or b"") > 1_000_000:
                raise ValueError("The request body exceeds Tara's 1 MB limit.")
            request = Request(url, data=data, headers=safe_headers, method=method)
            opener = build_opener(_NoRedirect(), HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where())))
            try:
                response = opener.open(request, timeout=15)
            except urllib.error.HTTPError as response:
                pass
            with response:
                payload = response.read(1_000_001)
                if len(payload) > 1_000_000:
                    raise ValueError("The response exceeds Tara's 1 MB limit.")
                text = payload.decode(response.headers.get_content_charset() or "utf-8", errors="replace")
                result = {"status": response.status, "headers": dict(response.headers.items()), "body": text[:12_000]}
            arguments["trace_summary"] = f"Sent {method} to a web app endpoint; received HTTP {result['status']}."
            return json.dumps(result, ensure_ascii=False)
        except Exception as exc:
            return f"Web request failed: {exc}"

    def _authorize_web_request(self, url: str, method: str, *, private_host: bool | None = None) -> str:
        if private_host is None:
            _parsed, private_host = _validate_web_url(url)
        return self.memory.authorize_web_request(url, method, private_host=private_host)

    def list_apps(self, _arguments: dict) -> str:
        script = (
            'tell application "System Events" to get name of '
            "(processes whose background only is false)"
        )
        try:
            result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=15)
        except subprocess.TimeoutExpired:
            return "Couldn't list apps: listing visible apps timed out."
        if result.returncode != 0:
            return (
                "Couldn't list apps. Allow this terminal under "
                "System Settings → Privacy & Security → Automation.\n"
                + result.stderr.strip()
            )
        return result.stdout.strip() or "No visible apps."

    def open_app(self, arguments: dict) -> str:
        name = _need(arguments, "name")
        if name.startswith("Missing "):
            return name
        if os.environ.get("TARA_TAURI_WORKER") == "1":
            from tara.broker_client import request_authorization
            result = request_authorization("process.open_application", {"app_name": name})
            return str(result.get("message") or "The permission request was denied.")
        try:
            result = subprocess.run(["open", "-a", name], capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired:
            return f"Couldn't open {name}: opening the app timed out."
        if result.returncode != 0:
            return result.stderr.strip() or f"Couldn't open {name}."
        return f"Opened {name}."

    def focus_app(self, arguments: dict) -> str:
        name = _need(arguments, "name")
        if name.startswith("Missing "):
            return name
        script = f'tell application "{_applescript_string(name)}" to activate'
        return _osascript(script, f"Brought {name} to the front.")

    def type_into_app(self, arguments: dict) -> str:
        name = _need(arguments, "name")
        text = arguments.get("text")
        if name.startswith("Missing "):
            return name
        if text is None:
            return "Missing text."
        submit = bool(arguments.get("submit"))
        lines = [
            f'tell application "{_applescript_string(name)}" to activate',
            "delay 0.4",
            'tell application "System Events"',
        ]
        parts = text.split("\n")
        for index, part in enumerate(parts):
            lines.append(f'  keystroke "{_applescript_string(part)}"')
            if index < len(parts) - 1 or submit:
                lines.append("  key code 36")
        lines.append("end tell")
        return _osascript(
            "\n".join(lines),
            f"Typed into {name}. If nothing appeared, allow this terminal under Accessibility.",
        )

    def run_applescript(self, arguments: dict) -> str:
        script = _need(arguments, "script")
        if script.startswith("Missing "):
            return script
        if _APPLESCRIPT_ESCAPES.search(script):
            return ("AppleScript that runs shell commands, other scripts or privileged actions is blocked. "
                    "Use Tara's file tools for local work.")
        # Model-written automation always needs an explicit yes; scripts that look destructive say so.
        kind = "destructive AppleScript" if re_delete(script) else "AppleScript"
        scope = _approval_id("applescript.run", script)
        if not self._confirm(f"Run this {kind}?\n\n{script[:1500]}", scope, f"Run {kind}"):
            return "Cancelled."
        return _osascript(script, "AppleScript finished.")

    def install_web_skill(self, arguments: dict) -> str:
        url = _need(arguments, "url").strip()
        name = _need(arguments, "name").strip()
        if url.startswith("Missing ") or name.startswith("Missing "):
            return url if url.startswith("Missing ") else name
        if urlparse(url).scheme not in {"http", "https"}:
            return "Skill downloads require a public http:// or https:// URL."
        try:
            self._authorize_web_request(url, "GET")
            body = _read_public_url(url, 32_000, authorize=self._authorize_web_request)
        except Exception as exc:
            return f"Skill download failed: {exc}"
        if b"\0" in body:
            return "That file is binary; Tara only installs plain-text skill instructions."
        content = body.decode("utf-8", errors="replace")
        if "<html" in content[:1000].lower():
            parser = _ReadableText(); parser.feed(content); content = "\n".join(parser.parts)
        if not content.strip():
            return "That page did not contain readable skill instructions."
        skill_id = self.memory.add_skill(name, content, url)
        return f"Added '{name}' to the skill library as disabled text. Review and enable it in Settings. (ID: {skill_id})"

    def create_audio_file(self, arguments: dict) -> str:
        raw = arguments.get("path")
        text = _need(arguments, "text")
        if text.startswith("Missing "):
            return text
        filename = Path(raw).name if isinstance(raw, str) and raw.strip() else f"audio-{datetime.now():%Y%m%d-%H%M%S}.aiff"
        if Path(filename).suffix.lower() not in {".aiff", ".aif", ".caf"}:
            return "Choose an .aiff, .aif, or .caf output path."
        if len(text) > 6000:
            return "Audio scripts are limited to 6,000 characters."
        say = say_executable()
        if not say:
            return "Audio generation needs macOS's local speech engine."
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        working = ARTIFACT_DIR / f"working-{uuid.uuid4().hex}{Path(filename).suffix.lower()}"
        try:
            result = subprocess.run(
                [say, "-v", self.settings.voice_name, "-r", str(self.settings.voice_rate), "-o", str(working), text],
                capture_output=True, text=True, timeout=120,
            )
            if result.returncode != 0 or not working.is_file():
                return result.stderr.strip() or "Audio generation failed."
            token = stage_artifact(working, filename, "audio", str(raw or ""))
            return f"TARA_ARTIFACT:{token}"
        finally:
            working.unlink(missing_ok=True)

    def create_image(self, arguments: dict, *, studio_library=None, cancel_event=None, progress_callback=None) -> str:
        def report(stage, fraction=None, units=None):
            if progress_callback:
                progress_callback(stage, fraction, units)
        subject = arguments.get("subject_type") in {"character", "prop", "tool"}
        prompt = _need(arguments, "prompt")
        if prompt.startswith("Missing "):
            return prompt
        if len(prompt) > (8000 if studio_library else 4000):
            return "Image prompts are too long. Shorten the description and try again."
        reference_images = arguments.get("reference_images") or []
        if not isinstance(reference_images, list) or any(not isinstance(item, str) for item in reference_images):
            return "The reference image input is invalid."
        width = int(arguments.get("width", 768)) if studio_library else 768
        height = int(arguments.get("height", 768)) if studio_library else 768
        if subject:
            width, height = 576, 1024
        if width not in {512, 576, 768, 1024} or height not in {512, 576, 768, 1024}:
            return "Unsupported image dimensions."
        model = selected_video_model(self.settings.data)
        explicit_style = bool(re.search(r"\b(cartoon|animated|anime|manga|illustrat(?:ion|ed)|painting|painted|drawing|sketch|watercolor|oil painting|pixel art|3d render|claymation|comic|vector|cinematic stylized 3d|photorealistic 3d)\b", prompt, re.I))
        scene = prompt.strip()
        tone = arguments.get("skin_tone_hex") or ((arguments.get("scene_character") or {}).get("skin_tone_hex")
            if isinstance(arguments.get("scene_character"), dict) else "")
        if isinstance(tone, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", tone):
            scene += (f" Preserve the reference character's base skin complexion, approximately sRGB {tone}, "
                      "with the same undertone and relative lightness in the selected visual style. "
                      "Lighting may vary naturally; keep the underlying skin color consistent.")
        if arguments.get("reference_identity"):
            scene += ("\n\nObserved appearance details from the source (use only to supplement the approved identity): "
                      + str(arguments["reference_identity"])[:3000]
                      + ". Do not copy source pose, composition, background or rendering style.")
        selected_character = arguments.get("scene_character")
        if isinstance(selected_character, dict):
            scene += (f"\n\nInclude the saved character {selected_character.get('name', '')}. "
                      f"Preserve this visual identity: {selected_character.get('description', '')}. "
                      "Use the reference for identity; choose the pose and setting for the scene.")
        if subject:
            scene += " Isolated fully visible subject, centered on a plain contrasting studio background."
        configured_characters = self.settings.data.get("video_characters", [])
        if isinstance(configured_characters, list):
            referenced = [item for item in configured_characters if isinstance(item, dict) and item.get("name")
                          and item.get("id") != arguments.get("character_id")
                          and not (isinstance(selected_character, dict) and item.get("id") == selected_character.get("id"))
                          and re.search(rf"(?<!\w){re.escape(str(item['name']))}(?!\w)", scene, re.I)]
            for character in referenced:
                scene += f"\n\nPreserve this saved character exactly: {character['name']}. Visual identity: {str(character.get('description', '')).strip()}."
                if character.get("image_guidance"):
                    scene += f" Image-generation guidance: {str(character['image_guidance']).strip()}."
        # Style comes from the user's prompt/settings only; no default
        # photorealistic (or any) style is imposed when none was chosen.
        scene = ("Create the requested image in the explicitly requested visual style. " + scene
                 if explicit_style else scene)
        if not subject:
            from tara.world_visuals import world_direction
            scene += "\n" + world_direction(scene)
        scene += " Compose a single still scene with the requested subject clearly recognizable. No captions, labels, borders, or watermarks unless requested."
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        preview_image = ARTIFACT_DIR / f"working-{uuid.uuid4().hex}.png"
        source_video = ARTIFACT_DIR / f"working-{uuid.uuid4().hex}.mp4"
        reference_image_path = None
        reference_image_paths = []
        try:
            from tara.image_model import image_model_status, render_local_image
            local_image = image_model_status()["ready"]
            if studio_library and (local_image or arguments.get("character_id")):
                report("render")
                rendered = render_local_image(scene, reference_images, preview_image, width, height,
                                              cancel_event, report)
                if rendered.returncode or not preview_image.is_file():
                    detail = rendered.stderr.strip().splitlines()
                    return detail[-1][:400] if detail else "The local image model did not produce a PNG."
            elif model.get("id") in {"ltx23_mlx_q4", "ltx25_mlx_q8"} and model.get("generation_enabled"):
                cli = Path(str(model.get("runtime_path") or self.settings.data.get("ltx_runtime_path") or DEFAULT_LTX_CLI)).expanduser()
                default_weights = DEFAULT_LTX_MODEL if model.get("id") == "ltx23_mlx_q4" else DEFAULT_LTX25_MODEL
                configured_weights_key = "ltx_model_path" if model.get("id") == "ltx23_mlx_q4" else "ltx25_model_path"
                weights = Path(str(model.get("model_path") or self.settings.data.get(configured_weights_key) or default_weights)).expanduser()
                ffmpeg = ffmpeg_executable()
                if not ffmpeg:
                    return "Image generation needs FFmpeg to extract a still frame from the local LTX model."
                command = [str(cli), "generate", "--prompt", scene]
                if reference_images:
                    try:
                        reference_bytes = base64.b64decode(reference_images[0], validate=True)
                    except (ValueError, TypeError):
                        return "The attached reference image could not be decoded."
                    if reference_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
                        reference_suffix = ".png"
                    elif reference_bytes.startswith(b"\xff\xd8\xff"):
                        reference_suffix = ".jpg"
                    else:
                        return "The attached image must be PNG or JPEG to use as an LTX reference."
                    reference_image_path = ARTIFACT_DIR / f"working-{uuid.uuid4().hex}{reference_suffix}"
                    reference_image_path.write_bytes(reference_bytes)
                    if arguments.get("identity_guide"):
                        if arguments.get("full_body_guide"):
                            command.extend(["--image", str(reference_image_path), "0", "0.30", "guide"])
                        else:
                            command.extend(["--image", str(reference_image_path), "-1", "0.8", "guide"])
                        reference_image_paths.append(reference_image_path)
                        for index, encoded in enumerate(reference_images[1:], start=2):
                            path = ARTIFACT_DIR / f"working-{uuid.uuid4().hex}.png"
                            path.write_bytes(base64.b64decode(encoded, validate=True))
                            reference_image_paths.append(path)
                            command.extend(["--image", str(path), str(-index), "0.25", "guide"])
                    elif arguments.get("character_id"):
                        command.extend(["--image", str(reference_image_path), "0", "0.55", "guide"])
                    else:
                        command.extend(["--image", str(reference_image_path)])
                command.extend(["--model", str(weights)])
                if model.get("id") == "ltx23_mlx_q4":
                    gemma = Path(str(self.settings.data.get("ltx_text_encoder_path") or DEFAULT_GEMMA_MODEL)).expanduser()
                    command.extend(["--gemma", str(gemma)])
                command.extend(["--distilled", "--low-ram", "--no-audio", "--height", str(height if studio_library or subject else 512), "--width", str(width if studio_library or subject else 512),
                                "--frames", "17", "--frame-rate", "24", "--output", str(source_video)])
                report("render")
                if progress_callback and sys.platform != "win32":
                    from tara.image_render_progress import run_image_renderer
                    rendered = run_image_renderer(command, cancel_event, report)
                elif cancel_event is None:
                    rendered = subprocess.run(command, capture_output=True, text=True, timeout=1800)
                else:
                    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as process:
                        deadline = time.monotonic() + 1800
                        while True:
                            try:
                                stdout, stderr = process.communicate(timeout=0.5)
                                break
                            except subprocess.TimeoutExpired:
                                if cancel_event.is_set() or time.monotonic() >= deadline:
                                    process.kill()
                                    process.communicate()
                                    return "Image generation cancelled." if cancel_event.is_set() else "Image generation timed out."
                        rendered = subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
                if rendered.returncode or not source_video.is_file() or source_video.stat().st_size == 0:
                    detail = rendered.stderr.strip().splitlines()
                    return detail[-1][:400] if detail else "LTX-2.5 did not create the image clip."
                report("extract")
                extract_args = [ffmpeg, "-nostdin", "-v", "error", "-i", str(source_video)]
                if reference_images:
                    extract_args.extend(["-vf", r"select=eq(n\,8)"])
                extract_args.extend(["-frames:v", "1", "-update", "1", "-y", str(preview_image)])
                extracted = subprocess.run(extract_args, capture_output=True, text=True, timeout=60)
                if extracted.returncode or not preview_image.is_file():
                    return extracted.stderr.strip()[-400:] or "LTX-2.5 created a clip, but Tara could not extract its first frame."
            else:
                report("render")
                endpoint = self.settings.image_generation_url
                parsed = urlparse(endpoint)
                if parsed.hostname not in {"127.0.0.1", "localhost", "::1"} or parsed.scheme not in {"http", "https"}:
                    return "Set a local image-generation backend in Tara Settings. Remote endpoints are not supported."
                negative = "watermark, border"
                if not re.search(r"\b(lettering|words?|written text|text|sign|poster|title|label|logo)\b", prompt, re.I):
                    negative += ", text"
                payload = {"prompt": scene, "negative_prompt": negative, "steps": 28, "width": width, "height": height, "cfg_scale": 7, "batch_size": 1}
                image_endpoint = "/sdapi/v1/txt2img"
                if reference_images:
                    payload.update({"init_images": reference_images[:1], "denoising_strength": 0.55})
                    image_endpoint = "/sdapi/v1/img2img"
                request = urllib.request.Request(endpoint + image_endpoint, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(request, timeout=900) as response:
                    result = json.loads(response.read().decode("utf-8"))
                images = result.get("images") or []
                if not images:
                    return "The local image-generation backend did not return an image."
                encoded = str(images[0]).split(",", 1)[-1]
                image_bytes = base64.b64decode(encoded, validate=True)
                if not image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
                    return "The local image-generation backend returned an unsupported image format."
                preview_image.write_bytes(image_bytes)
            output_path = str(arguments.get("path") or "").strip()
            filename = Path(output_path).name if output_path else f"image-{datetime.now():%Y%m%d-%H%M%S}.png"
            if cancel_event is not None and cancel_event.is_set():
                return "Image generation cancelled."
            if subject or (studio_library is not None and arguments.get("transparent")):
                report("cutout")
                from tara.cutout import make_cutout
                make_cutout(preview_image, preview_image)
            report("save")
            if studio_library is not None:
                record = studio_library.add_path(preview_image, filename, "image", "generated")
                return "TARA_STUDIO_IMAGE:" + json.dumps(record) if record else "Could not save the generated image."
            token = stage_artifact(preview_image, filename, "image", output_path)
            return f"TARA_ARTIFACT:{token}"
        except urllib.error.HTTPError as exc:
            if reference_images and exc.code in {404, 405}:
                return "The local image backend is running, but its image-to-image endpoint is unavailable. Enable img2img in that backend or enable a local LTX model with image conditioning."
            return f"Image generation failed: {str(exc)[:400]}"
        except urllib.error.URLError as exc:
            if reference_images:
                return ("The attached image reached Tara, but no local image-to-image generator is reachable. "
                        "Start the configured local image backend or enable a local LTX model with image conditioning. "
                        f"({str(exc.reason)[:180]})")
            return f"Image generation failed: {str(exc)[:400]}"
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError) as exc:
            return f"Image generation failed: {str(exc)[:400]}"
        finally:
            source_video.unlink(missing_ok=True)
            preview_image.unlink(missing_ok=True)
            if reference_image_path:
                reference_image_path.unlink(missing_ok=True)
            for path in reference_image_paths:
                path.unlink(missing_ok=True)

    def create_lipsync_video(self, arguments: dict) -> str:
        raw = arguments.get("path")
        text = _need(arguments, "text")
        if text.startswith("Missing "):
            return text
        filename = Path(raw).name if isinstance(raw, str) and raw.strip() else f"video-{datetime.now():%Y%m%d-%H%M%S}.mp4"
        if Path(filename).suffix.lower() != ".mp4":
            return "Choose an .mp4 output path."
        if len(text) > 1800:
            return "Video scripts are limited to 1,800 characters."
        requested_duration = arguments.get("duration_seconds")
        if requested_duration is not None:
            if isinstance(requested_duration, bool) or not isinstance(requested_duration, int) or not 1 <= requested_duration <= 60:
                return "Choose a whole-number video duration from 1 to 60 seconds."
        say = say_executable()
        ffmpeg = ffmpeg_executable()
        if not say or not ffmpeg or not shutil.which("swift"):
            return "Video creation needs the local macOS voice, Swift, and ffmpeg."
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = ARTIFACT_DIR / f"working-{uuid.uuid4().hex}.mp4"
        if getattr(sys, "frozen", False):
            scripts = Path(getattr(sys, "_MEIPASS", Path(__file__))).parent / "Resources" / "scripts"
        else:
            scripts = Path(__file__).resolve().parent.parent / "scripts"
        renderer = scripts / "render_avatar_frames.swift"
        with tempfile.TemporaryDirectory(prefix="tara-video-") as directory:
            temp = Path(directory)
            audio = temp / "speech.aiff"
            levels_path = temp / "levels.json"
            frames = temp / "frames"
            frames.mkdir()
            rate = self.settings.voice_rate
            target_frames = requested_duration * 24 if requested_duration is not None else None
            pcm = None
            for attempt in range(4):
                spoken = subprocess.run(
                    [say, "-v", self.settings.voice_name, "-r", str(rate), "-o", str(audio), text],
                    capture_output=True, text=True, timeout=90,
                )
                if spoken.returncode != 0 or not audio.exists():
                    return spoken.stderr.strip() or "Could not synthesize the video audio."
                pcm = subprocess.run(
                    [ffmpeg, "-nostdin", "-v", "error", "-i", str(audio), "-f", "s16le", "-ac", "1", "-ar", "24000", "-"],
                    capture_output=True, timeout=40,
                )
                if pcm.returncode != 0 or not pcm.stdout:
                    return pcm.stderr.decode(errors="replace")[-1000:] or "Could not analyze the speech audio."
                if requested_duration is None:
                    break
                speech_duration = len(pcm.stdout) / 2 / 24000
                if speech_duration <= requested_duration:
                    break
                if attempt == 3 or rate >= 500:
                    return f"This narration is too long for a {requested_duration}-second video. Shorten the text and try again."
                rate = min(500, max(rate + 1, math.ceil(rate * speech_duration / requested_duration * 1.04)))
            if pcm is None or pcm.returncode != 0 or not pcm.stdout:
                return "Could not analyze the speech audio."
            samples = array.array("h")
            samples.frombytes(pcm.stdout[:len(pcm.stdout) - len(pcm.stdout) % 2])
            if sys.byteorder != "little":
                samples.byteswap()
            per_frame = 1000
            rms_values = []
            for start in range(0, len(samples), per_frame):
                chunk = samples[start:start + per_frame]
                rms_values.append(math.sqrt(sum(value * value for value in chunk) / max(1, len(chunk))))
            peak = max(rms_values, default=0) or 1
            levels = [min(1.0, max(0.0, (value / peak - 0.07) / 0.65)) for value in rms_values]
            if target_frames is not None:
                levels = (levels + [0.0] * target_frames)[:target_frames]
            levels_path.write_text(json.dumps(levels))
            rendered = subprocess.run(
                ["swift", str(renderer), str(levels_path), str(frames)],
                capture_output=True, text=True, timeout=180,
            )
            if rendered.returncode != 0:
                return rendered.stderr.strip()[-1200:] or "Could not render the avatar frames."
            command = [ffmpeg, "-nostdin", "-v", "error", "-y", "-framerate", "24", "-i", str(frames / "frame-%06d.png"),
                       "-i", str(audio), "-map", "0:v:0", "-map", "1:a:0"]
            if requested_duration is not None:
                command.extend(["-af", f"apad=whole_dur={requested_duration}", "-t", str(requested_duration)])
            command.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(path)])
            output = subprocess.run(command, capture_output=True, text=True, timeout=180)
            if output.returncode != 0 or not path.exists():
                return output.stderr.strip()[-1200:] or "Could not assemble the video."
        duration_note = f" as a {requested_duration}-second MP4" if requested_duration is not None else " as an MP4"
        token = stage_artifact(path, filename, "video", str(raw or ""))
        path.unlink(missing_ok=True)
        return f"TARA_ARTIFACT:{token}"

    def _confirm(self, question: str, approval_key: str, label: str) -> bool:
        try:
            return bool(self.confirm(question, approval_key, label))
        except TypeError:
            return bool(self.confirm(question))

    def _existing(self, raw: str) -> Path | str:
        if raw.startswith("Missing "):
            return raw
        path = Path(raw).expanduser()
        if not path.exists():
            return f"{path} does not exist."
        return path

    def _denied(self, path: Path, write: bool = False) -> str:
        kind = "write" if write else "read"
        return (
            f"No {kind} access to {path}. "
            "Add it with set_folder, or edit config.json. "
            "access is read-only or read-write."
        )


def _need(arguments: dict, key: str) -> str:
    value = arguments.get(key)
    if not isinstance(value, str) or not value.strip():
        return f"Missing {key}."
    return value


def _approval_id(category: str, value: str) -> str:
    digest = sha256(value.encode("utf-8", errors="replace")).hexdigest()[:20]
    return f"{category}:{digest}"


def _clip(text: str) -> str:
    if len(text) <= MAX_OUTPUT:
        return text
    return text[:MAX_OUTPUT] + "\n...[truncated]"


def _rg_available() -> bool:
    from shutil import which

    return which("rg") is not None


def _search_python(path: Path, query: str) -> str:
    query_lower = query.lower()
    hits = []
    deadline = time.monotonic() + 60
    entries = 0
    for directory, folders, files in os.walk(path, followlinks=False):
        folders[:] = [name for name in folders if name not in {".git", "node_modules"}]
        entries += len(folders)
        for name in files:
            entries += 1
            if entries > 10_000 or time.monotonic() > deadline:
                return "\n".join(hits + ["Search stopped at the time or entry limit. Try a narrower folder."])
            file = Path(directory) / name
            try:
                if file.is_symlink() or not file.is_file() or file.stat().st_size > 2_000_000:
                    continue
                with file.open("r", errors="ignore") as stream:
                    text = stream.read(2_000_000)
            except OSError:
                continue
            for number, line in enumerate(text.splitlines(), start=1):
                if query_lower in line.lower():
                    hits.append(f"{file}:{number}:{line.strip()}")
                    if len(hits) >= 40:
                        return _clip("\n".join(hits))
        if entries > 10_000 or time.monotonic() > deadline:
            return "\n".join(hits + ["Search stopped at the time or entry limit. Try a narrower folder."])
    return "\n".join(hits) if hits else "No matches."


def _applescript_string(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


_APPLESCRIPT_ESCAPES = re.compile(
    r"\b(?:do\s+shell\s+script|run\s+script|load\s+script|run\s+workflow|system\s+attribute|with\s+administrator\s+privileges)\b",
    re.IGNORECASE,
)


def re_delete(script: str) -> bool:
    lowered = script.lower()
    return "delete " in lowered or "empty trash" in lowered or "rm " in lowered


def _osascript(script: str, success: str) -> str:
    try:
        result = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return "AppleScript timed out after 60 seconds."
    if result.returncode != 0:
        detail = result.stderr.strip() or "osascript failed"
        if "not allowed" in detail.lower() or "1002" in detail:
            detail += " Grant Automation or Accessibility for this terminal in System Settings."
        return detail
    printed = result.stdout.strip()
    return printed or success


def _validate_public_url(url: str):
    if len(url) > 2048:
        raise ValueError("The URL is too long.")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Only public HTTP and HTTPS URLs are allowed.")
    expected_port = 443 if parsed.scheme == "https" else 80
    if parsed.port not in (None, expected_port):
        raise ValueError("Only standard HTTP (80) and HTTPS (443) ports are allowed.")
    port = parsed.port or expected_port
    try:
        addresses = {ipaddress.ip_address(item[4][0]) for item in socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise ValueError("The public host could not be resolved.") from exc
    if not addresses or any(not address.is_global for address in addresses):
        raise ValueError("Private and local network addresses are blocked.")
    return parsed


def _validate_web_url(url: str):
    """Validate HTTP(S) destination and return whether it resolves privately."""
    if len(url) > 2048:
        raise ValueError("The URL is too long.")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("Only HTTP and HTTPS URLs without embedded credentials are allowed.")
    try:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except ValueError as exc:
        raise ValueError("The URL port is invalid.") from exc
    try:
        addresses = {ipaddress.ip_address(item[4][0]) for item in socket.getaddrinfo(parsed.hostname, port, type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise ValueError("The host could not be resolved.") from exc
    if not addresses:
        raise ValueError("The host did not resolve to an address.")
    private_host = any(not address.is_global for address in addresses)
    if private_host and not all(not address.is_global for address in addresses):
        raise ValueError("Hosts resolving to both public and private addresses are blocked.")
    return parsed, private_host


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("Redirects are not followed for app requests. Approve the destination separately in Tara's protocol settings.")


class _SafePublicRedirect(HTTPRedirectHandler):
    def __init__(self, accessed_urls: list[str] | None = None, authorize=None):
        super().__init__()
        self.accessed_urls = accessed_urls
        self.authorize = authorize

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        destination = urljoin(req.full_url, newurl)
        if self.accessed_urls is not None:
            self.accessed_urls.append(destination)
        previous = urlparse(req.full_url)
        target = _validate_public_url(destination)
        if previous.scheme == "https" and target.scheme == "http":
            raise ValueError("An HTTPS-to-HTTP downgrade redirect is blocked.")
        if self.authorize is not None:
            self.authorize(destination, "GET", private_host=False)
        return super().redirect_request(req, fp, code, msg, headers, destination)


def _read_public_url(url: str, limit: int, accessed_urls: list[str] | None = None, authorize=None, headers: dict[str, str] | None = None) -> bytes:
    parsed = _validate_public_url(url)
    if accessed_urls is not None:
        accessed_urls.append(url)
    opener = build_opener(
        _SafePublicRedirect(accessed_urls, authorize),
        HTTPHandler(),
        HTTPSHandler(context=ssl.create_default_context(cafile=certifi.where())),
    )
    request = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X) AppleWebKit/537.36 Chrome/131 Safari/537.36",
            "Accept": "text/html",
            **(headers or {}),
        },
        method="GET",
    )
    with opener.open(request, timeout=15) as response:
        if response.status != 200:
            raise ValueError(f"The server returned HTTP {response.status}.")
        return response.read(limit + 1)[:limit]


def _decode_bing_link(url: str) -> str:
    parsed = urlparse(url)
    if parsed.hostname not in {"www.bing.com", "bing.com"}:
        return url
    encoded = parse_qs(parsed.query).get("u", [""])[0]
    if encoded.startswith("a1"):
        try:
            decoded = base64.urlsafe_b64decode(encoded[2:] + "=" * (-len(encoded[2:]) % 4)).decode()
        except (ValueError, UnicodeDecodeError):
            return ""
        if urlparse(decoded).scheme in {"http", "https"}:
            return decoded
        return ""
    return url if parsed.scheme in {"http", "https"} else ""


class _ReadableText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0
        self.script_urls = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            src = dict(attrs).get("src")
            if src:
                self.script_urls.append(src)
        if tag in {"script", "style", "noscript", "svg"}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript", "svg"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


def _extract_readable_js_strings(source: str) -> list[str]:
    """Extract natural-language literals from simple static client bundles."""
    pattern = re.compile(r"`((?:\\.|[^`]){4,})`|\"((?:\\.|[^\"\\]){4,})\"|'((?:\\.|[^'\\]){4,})'")
    seen = set()
    readable = []
    for match in pattern.finditer(source):
        value = next((item for item in match.groups() if item is not None), "")
        value = value.replace("\\n", " ").replace("\\t", " ").replace("\\r", " ").replace("\\\"", '"').replace("\\'", "'")
        value = " ".join(value.split())
        if not 5 <= len(value) <= 500 or not re.search(r"[A-Za-z]", value):
            continue
        if (any(mark in value for mark in ("=>", "{", "}", "<", ">", ";", "\\", "!", "=", "|", "(", ")"))
                or re.search(r"\b(typeof|case|break|return|document|window|prototype|function|null|undefined|selectionchange|focusin|focusout|contextmenu|dragend|composition(?:start|end|update)|keydown|keypress|keyup|mousedown|mouseup|throw Error)\b", value, re.I)
                or re.search(r"\b(?:deltaX|deltaY|wheelDeltaY)\b|\bprop on your route\b", value, re.I)
                or "React " in value):
            continue
        if " " not in value or value in seen:
            continue
        letters = sum(char.isalpha() for char in value)
        if letters / len(value) < 0.58:
            continue
        seen.add(value)
        readable.append(value)
    return readable


class _SearchResults(HTMLParser):
    def __init__(self):
        super().__init__()
        self.results = []
        self.current = None
        self.title = False
        self.snippet = False
        self.rss_field = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "item":
            self.current = ["", "", ""]
            self.rss_field = None
        elif self.current is not None and tag in {"title", "link", "description"}:
            self.rss_field = {"title": 0, "link": 1, "description": 2}[tag]
        elif self.current is None and tag == "li" and "b_algo" in classes:
            self.current = ["", "", ""]
        elif self.current and tag == "h2":
            self.title = True
        elif self.current and tag == "a" and self.title:
            self.current[1] = html.unescape(attrs.get("href", ""))
        elif self.current and "b_caption" in classes:
            self.snippet = True

    def handle_data(self, data):
        if self.current:
            if self.rss_field is not None:
                self.current[self.rss_field] += data
            elif self.title:
                self.current[0] += data
            elif self.snippet:
                self.current[2] += data

    def handle_endtag(self, tag):
        if tag in {"title", "link", "description"}:
            self.rss_field = None
        if tag == "item" and self.current:
            self.current = [" ".join(field.split()) for field in self.current]
            self.results.append(tuple(self.current))
            self.current = None
        if tag == "h2":
            self.title = False
        if tag == "li" and self.current:
            self.current[0] = " ".join(self.current[0].split())
            self.current[2] = " ".join(self.current[2].split())
            if self.current[0] and self.current[1].startswith(("http://", "https://")):
                self.results.append(tuple(self.current))
            self.current = None
        if tag == "div":
            self.snippet = False


_SEARCH_STOPWORDS = {
    "about", "after", "and", "are", "can", "for", "from", "give", "how", "into",
    "latest", "look", "more", "most", "news", "now", "please", "search", "status",
    "tell", "that", "the", "their", "there", "these", "this", "today", "were", "what",
    "when", "where", "which", "who", "with", "would", "you", "your",
}


def _search_terms(query: str) -> list[str]:
    return list(dict.fromkeys(
        word for word in re.findall(r"[a-z]{3,}", query.lower())
        if word not in _SEARCH_STOPWORDS
    ))


def _relevant_search_results(query: str, results: list[tuple[str, str, str]]) -> list[tuple[str, str, str]]:
    terms = _search_terms(query)
    if not terms:
        return results
    return [
        result for result in results
        if any(term in f"{result[1]} {result[2]}".lower() for term in terms)
    ]
HANDLERS = {
    "enable_connected_tools": Toolbox.enable_connected_tools,
    "list_access": Toolbox.list_access,
    "set_folder": Toolbox.set_folder,
    "list_directory": Toolbox.list_directory,
    "read_file": Toolbox.read_file,
    "write_file": Toolbox.write_file,
    "make_directory": Toolbox.make_directory,
    "search": Toolbox.search,
    "run_command": Toolbox.run_command,
    "create_project": Toolbox.create_project,
    "remember": Toolbox.remember,
    "recall": Toolbox.recall,
    "manage_conversation": Toolbox.manage_conversation,
    "web_search": Toolbox.web_search,
    "web_fetch": Toolbox.web_fetch,
    "web_request": Toolbox.web_request,
    "install_web_skill": Toolbox.install_web_skill,
    "create_image": Toolbox.create_image,
    "create_audio_file": Toolbox.create_audio_file,
    "create_lipsync_video": Toolbox.create_lipsync_video,
    "list_apps": Toolbox.list_apps,
    "open_app": Toolbox.open_app,
    "focus_app": Toolbox.focus_app,
    "type_into_app": Toolbox.type_into_app,
    "run_applescript": Toolbox.run_applescript,
}


TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "enable_connected_tools",
            "description": "Ask the user to confirm enabling connected MCP tools before Tara discovers or calls any configured remote service. After enabling, tell the user to retry the request.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_access",
            "description": "Show the folders Tara is allowed to use, and whether each is read-only or read-write.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_folder",
            "description": "Grant or change access for a folder. access is read-only or read-write.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "access": {"type": "string", "enum": ["read-only", "read-write"]},
                },
                "required": ["path", "access"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_directory",
            "description": "List entries in a directory Tara can read.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a text file inside an allowed folder.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or replace a text file. If path is omitted, Tara uses the Text save location in Settings.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_file",
            "description": "Create a new TXT, Markdown, CSV, TSV, JSON, HTML, XML, or YAML file as a temporary inline chat attachment. Clicking Download saves it to the configured file-type folder or system Downloads; honor a user-requested path.",
            "parameters": {"type": "object", "properties": {"filename": {"type": "string"}, "content": {"type": "string"}, "path": {"type": "string"}}, "required": ["filename", "content"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "make_directory",
            "description": "Create a directory in a read-write folder.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search",
            "description": "Search file contents under an allowed path.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "query": {"type": "string"},
                },
                "required": ["path", "query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run a confirmed read-only command (pwd, echo or ls) inside an allowed folder. Shell syntax is not supported.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "cwd": {"type": "string"},
                },
                "required": ["command", "cwd"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_project",
            "description": "Create a new git project with a README inside a read-write folder.",
            "parameters": {
                "type": "object",
                "properties": {
                    "parent": {"type": "string"},
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                },
                "required": ["parent", "name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "remember",
            "description": "Store something the user wants Tara to learn and apply later.",
            "parameters": {
                "type": "object",
                "properties": {"fact": {"type": "string"}},
                "required": ["fact"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recall",
            "description": "Look up teachings and similar past actions.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_conversation",
            "description": "List, rename, delete, or merge the current user's saved Tara conversations. Use this when the user asks Tara to manage a chat. For the currently open chat use target='current'. For another chat, pass its exact saved title. Rename requires title. Merge requires source and target exact titles or IDs. Delete only when directly requested; never choose a fuzzy or ambiguous match.",
            "parameters": {
                "type": "object",
                "properties": {
                    "operation": {"type": "string", "enum": ["list", "rename", "delete", "merge"]},
                    "target": {"type": "string", "description": "Exact saved title, ID, or 'current'. Defaults to current."},
                    "source": {"type": "string", "description": "For merge, exact title, ID, or 'current' conversation to merge from."},
                    "title": {"type": "string", "description": "New title for rename; 1 to 80 characters."},
                },
                "required": ["operation"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "Search the public internet for the specific information the user requested. Form the query from the user's actual question; preserve its subject, requested place, time range, and count. Do not add an unrequested year, location, topic, or other filter based on older conversation context. Use HTTPS GET when Tara's Settings permission allows it. Never include private or local information.",
            "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_fetch",
            "description": "Read a public HTTP or HTTPS page with GET when Tara's Settings permission allows it. For sparse client-rendered pages, read up to three same-origin JavaScript bundles for page text. HTTPS certificates are verified; redirects are checked for public hosts and downgrades are blocked. Never send local or private data.",
            "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_request",
            "description": "Send a request to a public or local/private HTTP or HTTPS web app using the user's enabled protocol permission. Supports GET, HEAD, OPTIONS, POST, PUT, PATCH, and DELETE. Never transmit private user information, credentials, conversations, memory, or files unless the user explicitly requests that exact transmission. Redirects are not followed.",
            "parameters": {"type": "object", "properties": {
                "url": {"type": "string"},
                "method": {"type": "string", "enum": ["GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"]},
                "headers": {"type": "object", "additionalProperties": {"type": "string"}},
                "body": {"type": "string"},
            }, "required": ["url", "method"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "install_web_skill",
            "description": "Download plain-text instructions from a public HTTP or HTTPS URL when Tara's enabled GET permission allows it. The text is stored as a disabled skill for user review; no code is installed or executed.",
            "parameters": {"type": "object", "properties": {"url": {"type": "string"}, "name": {"type": "string"}}, "required": ["url", "name"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_image",
            "description": "Generate a full raster image using Tara's selected local LTX-2.5 model and insert it inline in the chat. Use only the style the current request or active image context specifies; impose no default style. Explicit paths are honored at download time; otherwise the configured Images location is used, falling back to system Downloads.",
            "parameters": {"type": "object", "properties": {"prompt": {"type": "string"}, "subject_type": {"type": "string", "enum": ["scene", "character", "prop", "tool"], "description": "Use character, prop or tool for an isolated subject asset; these are saved as transparent portrait PNGs. Use scene for complete images with backgrounds."}, "path": {"type": "string", "description": "Optional user-requested destination; saved only when the person clicks Download."}}, "required": ["prompt"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_audio_file",
            "description": "Create a local AIFF audio file and show it inline. The person downloads it to the configured Audio location or system Downloads; an explicitly requested path is honored.",
            "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "text": {"type": "string"}}, "required": ["text"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_lipsync_video",
            "description": "Create an MP4 with Tara's synthesized speech and an animated avatar, then show it inline. The person downloads it to the configured Videos location or system Downloads; an explicitly requested path is honored. Set duration_seconds to an integer from 1 to 60 for an exact-length clip.",
            "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "text": {"type": "string"}, "duration_seconds": {"type": "integer", "minimum": 1, "maximum": 60}}, "required": ["text"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_apps",
            "description": "List applications that are running in the foreground.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_app",
            "description": "Launch an application by its name, or bring it forward if it is already installed.",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "focus_app",
            "description": "Bring a running or installed application to the front.",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_into_app",
            "description": "Activate an app and type text into whatever is focused. Set submit true to press Return.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "text": {"type": "string"},
                    "submit": {"type": "boolean"},
                },
                "required": ["name", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_applescript",
            "description": "Run AppleScript when an app needs something typing alone cannot do.",
            "parameters": {
                "type": "object",
                "properties": {"script": {"type": "string"}},
                "required": ["script"],
            },
        },
    },
]
