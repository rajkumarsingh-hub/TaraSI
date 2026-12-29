"""Local browser chat interface for Tara."""

from __future__ import annotations

import argparse
from email.parser import BytesParser
from email import policy as email_policy
import hashlib
import hmac
import json
import mimetypes
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie, CookieError
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlparse
from urllib.error import URLError
from urllib.request import urlopen
from datetime import datetime

from tara.agent import Agent
from tara.artifacts import ARTIFACT_DIR, downloads_directory, locate_artifact, mime_type as artifact_mime_type, remove_artifact, save_artifact
from tara.config import DATA_DIR, Settings, load
from tara.diagnostics import log_exception
from tara.memory import ConversationTitleConflict, Memory
from tara.policy import FolderPolicy
from tara.tools import _ReadableText, _read_public_url
from tara.voice import Voice, ffmpeg_executable, installed_macos_voices
from tara.speaker import embedding_from_wav, model_status
from tara.languages import LANGUAGES, detect_language_switch, language as get_language
from tara.media_library import MAX_MEDIA_BYTES, MediaLibrary, safe_filename
from tara.image_studio import ImageStudioJobs

if getattr(sys, "frozen", False):
    WEB_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__))).parent / "Resources" / "web"
    REACT_WEB_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__))).parent / "Resources" / "web-react"
else:
    WEB_DIR = Path(__file__).resolve().parent / "web"
    REACT_WEB_DIR = Path(__file__).resolve().parent.parent / "frontend" / "dist"
MAX_TEXT = 20_000
MAX_VIDEO_STORY_PLAN_BODY = 1_000_000
MAX_VIDEO_PROJECT_BODY = 1_000_000
MAX_AUDIO = 16 * 1024 * 1024
MAX_CHART_SVG = 1_000_000
MAX_MEDIA_REQUEST = MAX_MEDIA_BYTES + 2_000_000
CHART_TEMP_DIR = DATA_DIR / "temp" / "charts"

GENERIC_INTERNAL_ERROR = "Something went wrong. Please try again."


def _internal_error(exc: BaseException, operation: str = "request") -> dict:
    """Log the real exception locally; return a generic client payload.

    Raw exception text can contain filesystem paths, model/tool output, or
    other local detail, so it must never reach the HTTP client in a 500.
    """
    log_exception("webapp", operation, exc)
    return {"error": GENERIC_INTERNAL_ERROR}



def _within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.expanduser().resolve())
        return True
    except (OSError, ValueError):
        return False


def _parse_media_upload(content_type: str, body: bytes) -> tuple[str, str, bytes]:
    """Extract exactly one file field from a multipart media upload."""
    if not content_type.lower().startswith("multipart/form-data"):
        raise ValueError("Upload an image or video file.")
    envelope = (f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n").encode("utf-8") + body
    message = BytesParser(policy=email_policy.default).parsebytes(envelope)
    if not message.is_multipart():
        raise ValueError("The media upload could not be read.")
    files = []
    for part in message.iter_parts():
        if part.get_content_disposition() != "form-data":
            continue
        if part.get_param("name", header="content-disposition") != "file" or not part.get_filename():
            continue
        files.append((safe_filename(part.get_filename()), part.get_content_type(), part.get_payload(decode=True) or b""))
    if len(files) != 1:
        raise ValueError("Choose exactly one image or video to upload.")
    return files[0]


from tara.service import ChatService as ConversationService, UnknownSpeakerError


class NoRecognizedSpeech(RuntimeError):
    """The recording contained no words that local speech recognition could return."""


class ChatService(ConversationService):
    """HTTP transport adapter for the shared conversation service."""

    def __init__(self, settings: Settings):
        super().__init__(settings)
        self.server: ThreadingHTTPServer | None = None
        self._chart_download_lock = threading.Lock()
        self._chart_downloads: dict[str, Path] = {}
        CHART_TEMP_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            CHART_TEMP_DIR.chmod(0o700)
        except OSError:
            pass
        # Remove chart files left behind by a previous unclean shutdown.
        cutoff = time.time() - 24 * 60 * 60
        for path in CHART_TEMP_DIR.glob("*.svg"):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError:
                pass
        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        cutoff = time.time() - 24 * 60 * 60
        for path in ARTIFACT_DIR.iterdir():
            try:
                if path.is_file() and path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError:
                pass

    def stage_chart_download(self, svg_text: str = "", token: str = "") -> str:
        """Keep a validated chart or illustration in Tara's private temporary area until downloaded."""
        from xml.etree import ElementTree

        configured_directory = self.settings.output_directories.get("images", "")
        if configured_directory and not FolderPolicy(self.settings.folders).can_write(Path(configured_directory).expanduser()):
            raise ValueError("The configured Images save location is unavailable. Update it in Tara Settings.")
        if token:
            if not re.fullmatch(r"[a-f0-9]{32}", token):
                raise ValueError("That temporary image has expired.")
            path = CHART_TEMP_DIR / f"{token}.svg"
            if not path.is_file():
                raise ValueError("That temporary image has expired.")
        else:
            if not isinstance(svg_text, str) or not svg_text.strip():
                raise ValueError("The chart is empty.")
            payload = svg_text.encode("utf-8")
            if len(payload) > MAX_CHART_SVG:
                raise ValueError("That chart is too large to download.")
            try:
                root = ElementTree.fromstring(payload)
            except ElementTree.ParseError as exc:
                raise ValueError("The chart could not be prepared for download.") from exc
            if root.tag.rsplit("}", 1)[-1].lower() != "svg":
                raise ValueError("Only an SVG image can be downloaded here.")
            allowed = {"svg", "g", "defs", "rect", "line", "text", "title", "desc", "path", "circle", "ellipse", "polyline", "polygon", "tspan", "lineargradient", "radialgradient", "stop", "clippath"}
            for element in root.iter():
                if element.tag.rsplit("}", 1)[-1].lower() not in allowed:
                    raise ValueError("The image contains unsupported SVG content.")
                for name, value in element.attrib.items():
                    local_name = name.rsplit("}", 1)[-1].lower()
                    unsafe_url = re.search(r"url\((?!\s*#[\w.-]+\s*\))", value, re.I)
                    if local_name.startswith("on") or local_name in {"href", "src", "style"} or unsafe_url or re.search(r"(?:javascript:|data:)", value, re.I):
                        raise ValueError("The image contains unsafe SVG attributes.")

            token = uuid.uuid4().hex
            path = CHART_TEMP_DIR / f"{token}.svg"
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(payload)
        with self._chart_download_lock:
            self._chart_downloads[token] = path
        return token

    def take_chart_download(self, token: str) -> Path | None:
        if not re.fullmatch(r"[a-f0-9]{32}", token):
            return None
        with self._chart_download_lock:
            path = self._chart_downloads.pop(token, None)
        if path is None:
            path = CHART_TEMP_DIR / f"{token}.svg"
        if path.parent != CHART_TEMP_DIR or not path.is_file():
            return None
        return path

    def restore_chart_download(self, token: str, path: Path) -> None:
        if re.fullmatch(r"[a-f0-9]{32}", token) and path.parent == CHART_TEMP_DIR and path.is_file():
            with self._chart_download_lock:
                self._chart_downloads[token] = path

    def save_chart_download(self, temporary_path: Path, kind: str = "chart") -> Path:
        """Copy a chart or image to its configured folder, or system Downloads."""
        configured_directory = self.settings.output_directories.get("images", "")
        policy = FolderPolicy(self.settings.folders)
        if configured_directory:
            output_directory = Path(configured_directory).expanduser()
            if not policy.can_write(output_directory):
                raise ValueError("The configured Images folder is not available for writing. Update it in Tara Settings.")
        else:
            output_directory = downloads_directory()
        output_directory.mkdir(parents=True, exist_ok=True)
        prefix = "image" if kind == "image" else "chart"
        filename = f"{prefix}-{datetime.now():%Y%m%d-%H%M%S}-{temporary_path.stem[:8]}.svg"
        destination = output_directory / filename
        stem, suffix = destination.stem, destination.suffix
        index = 2
        while destination.exists():
            destination = output_directory / f"{stem}-{index}{suffix}"
            index += 1
        if configured_directory and not policy.can_write(destination):
            raise ValueError("The configured Images folder is not available for writing. Update it in Tara Settings.")
        with temporary_path.open("rb") as source, destination.open("xb") as target:
            target.write(source.read())
        return destination

def _write_upload_wav(body: bytes, content_type: str, directory: Path) -> Path:
    if not body:
        raise ValueError("No audio was recorded.")
    if len(body) > MAX_AUDIO:
        raise ValueError("That recording is too large. Try a shorter voice message.")
    normalized_type = content_type.lower()
    if "mp4" in normalized_type or body[4:8] == b"ftyp":
        suffix = ".m4a"
    elif "webm" in normalized_type or body[:4] == b"\x1aE\xdf\xa3":
        suffix = ".webm"
    else:
        suffix = ".audio"
    source = directory / f"recording{suffix}"
    wav = directory / "recording.wav"
    ffmpeg = ffmpeg_executable()
    if not ffmpeg:
        raise RuntimeError("Tara couldn't find FFmpeg. Install FFmpeg or add it to PATH, then restart Tara.")
    source.write_bytes(body)
    converted = subprocess.run(
        [ffmpeg, "-nostdin", "-y", "-i", str(source), "-ac", "1", "-ar", "16000", "-sample_fmt", "s16", str(wav)],
        capture_output=True, text=True, timeout=30,
    )
    if converted.returncode != 0 or not wav.exists():
        detail = converted.stderr.strip().splitlines()
        raise RuntimeError(detail[-1] if detail else "Could not prepare the voice recording.")
    return wav


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _transcribe_upload(body: bytes, content_type: str, settings: Settings, service: ChatService) -> str:
    with tempfile.TemporaryDirectory(prefix="tara-voice-") as raw_directory:
        wav = _write_upload_wav(body, content_type, Path(raw_directory))
        if service.voice_input_mode == "profiles":
            match = service.verify_voice(wav)
            profile = match["profile"]
            candidates = [match["language"], *[code for code in profile["languages"] if code != match["language"]]]
            # Speaker enrollment gates who is speaking, not Tara's reply
            # language. A recognized switch request may target any supported
            # language, even if that language has no embedding for this user.
            allowed_languages = list(LANGUAGES)
        else:
            profile = None
            selected_language = service.active_language if service.active_language in LANGUAGES else "en"
            # Open mode must not depend on speaker enrollment, and the saved
            # reply language may have come from a profile whose recognizer is
            # unavailable on this Mac. Try it first, then common local English
            # recognizers so an English utterance can still be understood.
            candidates = [selected_language]
            if selected_language != "en":
                candidates.append("en")
            allowed_languages = list(LANGUAGES)
        transcript = ""
        voice = Voice(settings.voice_name, settings.voice_rate)
        locale_candidates: list[str] = []
        for code in candidates:
            locale = get_language(code)["locale"]
            if locale not in locale_candidates:
                locale_candidates.append(locale)
            if code == "en":
                for fallback in ("en-US", "en-GB", "en-AU"):
                    if fallback not in locale_candidates:
                        locale_candidates.append(fallback)
        last_error = ""
        for locale in locale_candidates:
            transcript = voice.transcribe(wav, locale)
            last_error = voice.last_error or last_error
            if transcript:
                if detect_language_switch(transcript, allowed_languages) or not profile:
                    break
                # A matched English speaker may have been recognized with a
                # different English region model; keep the recognized words.
                break
        if not transcript:
            if last_error:
                raise NoRecognizedSpeech(f"Mac speech recognition could not transcribe that recording: {last_error}")
            raise NoRecognizedSpeech("I didn't catch any clear speech. Try again and speak a little closer to the microphone.")
        return transcript


def _enroll_upload(body: bytes, content_type: str, service: ChatService, profile_id: str, language: str, token: str) -> dict:
    with tempfile.TemporaryDirectory(prefix="tara-enroll-") as raw_directory:
        wav = _write_upload_wav(body, content_type, Path(raw_directory))
        return service.enroll_voice_sample(wav, profile_id, language, token)


def _validated_content_length(raw: str | None, limit: int) -> int:
    """Parse a Content-Length header, failing as a client error.

    Missing/invalid/negative values raise ValueError, which the POST
    and DELETE handlers already map to HTTP 400 (never a 500, and a
    negative length must never reach ``rfile.read(-1)`` = read to EOF).
    """
    if raw is None or not str(raw).strip():
        raise ValueError("A Content-Length header is required.")
    try:
        length = int(str(raw).strip(), 10)
    except ValueError:
        raise ValueError("The Content-Length header is invalid.") from None
    if length < 0:
        raise ValueError("The Content-Length header is invalid.")
    if length > limit:
        raise ValueError("Request body is too large.")
    return length


def make_handler(service: ChatService, media_library: MediaLibrary | None = None, *, private_transport: bool = False):
    media_library = media_library or MediaLibrary(DATA_DIR / "media-library")
    service.media_library = media_library
    image_jobs = ImageStudioJobs(service.settings, media_library, service)
    from tara.operation_log import OperationLog
    operation_log = OperationLog(DATA_DIR / "operation-log.jsonl")
    service.operation_log = operation_log
    image_jobs.operation_log = operation_log
    from tara.storyboard import StoryboardService
    storyboards = StoryboardService(service, media_library)
    from tara.video_production import VideoProduction
    production = VideoProduction(service, storyboards, media_library)
    service.video_production = production
    session_token = secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        server_version = "TaraLocal/1.0"
        # Socket inactivity timeout (seconds) for reading the request/body
        # and writing the response; it does not cap handler execution time,
        # so synchronous work before the first write is unaffected. Long
        # generation runs in background jobs (202 + short polls), and large
        # uploads/downloads reset the timer on each chunk, so 60s only
        # reaps connections that have genuinely stalled.
        timeout = 60

        def log_message(self, _format: str, *_args) -> None:
            return

        def _authorized(self) -> bool:
            if private_transport:
                return True
            port = self.server.server_port
            host = self.headers.get("Host", "")
            if host not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
                self._json(403, {"error": "Invalid local host."})
                return False
            origin = self.headers.get("Origin")
            if origin is not None and origin != f"http://{host}":
                self._json(403, {"error": "Invalid origin."})
                return False
            if self.headers.get("Sec-Fetch-Site", "none") not in {"none", "same-origin"}:
                self._json(403, {"error": "Cross-site requests are not allowed."})
                return False
            bootstrap = self.command == "GET" and urlparse(self.path).path == "/"
            if not bootstrap:
                cookie = SimpleCookie()
                try:
                    cookie.load(self.headers.get("Cookie", ""))
                    token = cookie["tara_session"].value if "tara_session" in cookie else ""
                except CookieError:
                    token = ""
                if not hmac.compare_digest(token, session_token):
                    self._json(403, {"error": "Local session required."})
                    return False
            return True

        def _json(self, status: int, data: dict) -> None:
            payload = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def _body(self, limit: int) -> bytes:
            length = _validated_content_length(
                self.headers.get("Content-Length"), limit)
            return self.rfile.read(length)

        def _static_file(self, path: Path, cache_control: str = "no-store") -> None:
            try:
                payload = path.read_bytes()
            except OSError:
                self._json(404, {"error": "The requested UI asset was not found."})
                return
            content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", cache_control)
            self.send_header("X-Content-Type-Options", "nosniff")
            if self.command == "GET" and urlparse(self.path).path == "/":
                self.send_header("Set-Cookie", f"tara_session={session_token}; HttpOnly; SameSite=Strict; Path=/")
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self) -> None:
            try:
                self._do_GET()
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                try:
                    self._json(500, _internal_error(exc, "get"))
                except OSError:
                    pass

        def _do_GET(self) -> None:
            if not self._authorized():
                return
            parsed = urlparse(self.path)
            if parsed.path == "/":
                react_index = REACT_WEB_DIR / "index.html"
                # Keep source checkouts usable before the frontend toolchain is installed.
                self._static_file(react_index if react_index.is_file() else WEB_DIR / "index.html")
                return
            if parsed.path in {"/legacy", "/legacy/", "/legacy/index.html"}:
                self._static_file(WEB_DIR / "index.html")
                return
            if parsed.path == "/legacy-api-bridge.js":
                self._static_file(REACT_WEB_DIR / "legacy-api-bridge.js")
                return
            if parsed.path.startswith("/assets/"):
                assets_root = (REACT_WEB_DIR / "assets").resolve()
                asset_path = (assets_root / unquote(parsed.path.removeprefix("/assets/"))).resolve()
                try:
                    asset_path.relative_to(assets_root)
                except ValueError:
                    self._json(404, {"error": "The requested UI asset was not found."})
                    return
                self._static_file(asset_path, "public, max-age=31536000, immutable")
                return
            if parsed.path == "/video-projects.js":
                try:
                    script = (WEB_DIR / "video-projects.js").read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/javascript; charset=utf-8")
                    self.send_header("Content-Length", str(len(script)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(script)
                except OSError:
                    self._json(404, {"error": "Video project UI script not found."})
                return
            if parsed.path == "/studio-library.js":
                try:
                    script = (WEB_DIR / "studio-library.js").read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/javascript; charset=utf-8")
                    self.send_header("Content-Length", str(len(script)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(script)
                except OSError:
                    self._json(404, {"error": "Studio library UI script not found."})
                return
            if parsed.path == "/tara-logo.svg":
                try:
                    logo = (WEB_DIR / "tara-logo.svg").read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "image/svg+xml")
                    self.send_header("Content-Length", str(len(logo)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(logo)
                except OSError:
                    self._json(404, {"error": "Tara logo not found."})
                return
            if parsed.path == "/tara-logo.png":
                try:
                    logo = (WEB_DIR / "tara-logo.png").read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(logo)))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(logo)
                except OSError:
                    self._json(404, {"error": "Tara logo not found."})
                return
            if parsed.path == "/api/health":
                self._json(200, service.health())
                return
            storyboard_image = re.fullmatch(r"/api/storyboard/assets/([a-f0-9]{64})/content", parsed.path)
            if storyboard_image:
                try:
                    data, content_type = storyboards.asset_image(
                        storyboard_image.group(1), parse_qs(parsed.query).get("thumbnail", [""])[0] == "1")
                except (ValueError, OSError) as exc:
                    self._json(404, {"error": str(exc)})
                    return
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(len(data)))
                    self.send_header("Cache-Control", "private, max-age=3600")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    self.wfile.write(data)
                except (OSError, BrokenPipeError):
                    pass
                return
            if parsed.path == "/api/media":
                kind = str(parse_qs(parsed.query).get("kind", [""])[0])
                try:
                    result = media_library.list(kind)
                    if kind == "video":
                        character_profiles = service.video_character_list().get("characters", [])
                        character_bin = service.video_character_bin().get("characters", [])
                        character_media_ids = {
                            str(item.get("generated_media_id"))
                            for item in [*character_profiles, *character_bin]
                            if isinstance(item, dict) and item.get("generated_media_id")
                        }
                        result["generated"] = [item for item in result.get("generated", []) if item.get("id") not in character_media_ids]
                    self._json(200, result)
                except ValueError as exc:
                    self._json(400, {"error": str(exc)})
                return
            if parsed.path == "/api/image-studio/model":
                from tara.image_model import image_model_status
                model = image_model_status()
                self._json(200, {"ready": model["ready"], "name": "FLUX.2 Klein 4B · 8 bit",
                                 "downloaded_bytes": model["downloaded_bytes"], "total_bytes": model["total_bytes"]})
                return
            if parsed.path == "/api/operation-log":
                result = operation_log.list()
                query = parse_qs(parsed.query)
                item_id = (query.get("item_id") or [""])[0]
                activity = (query.get("activity") or [""])[0]
                event_id = (query.get("event_id") or [""])[0]
                result["events"] = [row for row in result["events"]
                    if (not item_id or row.get("item_id") == item_id)
                    and (not activity or row.get("activity") == activity)
                    and (not event_id or row.get("id") == event_id)]
                self._json(200, result)
                return
            if re.fullmatch(r"/api/image-studio/jobs/[a-f0-9]{32}", parsed.path):
                try:
                    self._json(200, image_jobs.get(parsed.path.rsplit("/", 1)[-1]))
                except ValueError as exc:
                    self._json(404, {"error": str(exc)})
                return
            if parsed.path == "/api/video/characters/bin":
                self._json(200, service.video_character_bin())
                return
            media_match = re.fullmatch(r"/api/media/([a-f0-9]{32})/content", parsed.path)
            if media_match:
                thumbnail = parse_qs(parsed.query).get("thumbnail", [""])[0] == "1"
                located_media = media_library.locate(media_match.group(1), thumbnail=thumbnail)
                if not located_media:
                    self._json(404, {"error": "That media item is no longer available."})
                    return
                media_path, content_type = located_media
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(media_path.stat().st_size))
                    if parse_qs(parsed.query).get("download", [""])[0] == "1" and not thumbnail:
                        row = media_library.get(media_match.group(1))
                        download_name = safe_filename(row["filename"] if row else media_path.name)
                        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(download_name)}")
                    else:
                        self.send_header("Content-Disposition", "inline")
                    self.send_header("Cache-Control", "private, max-age=3600")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    with media_path.open("rb") as stream:
                        shutil.copyfileobj(stream, self.wfile, length=1024 * 1024)
                except (OSError, BrokenPipeError):
                    pass
                return
            artifact_match = re.fullmatch(r"/api/artifacts/([a-f0-9]{32})", parsed.path)
            if artifact_match:
                located = locate_artifact(artifact_match.group(1))
                if not located:
                    self._json(404, {"error": "That temporary file has expired."})
                    return
                path, metadata = located
                content_type = artifact_mime_type(path)
                if content_type in {"text/html", "application/xhtml+xml", "image/svg+xml"}:
                    content_type = "text/plain; charset=utf-8" if content_type != "image/svg+xml" else content_type
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(path.stat().st_size))
                    filename = Path(str(metadata.get("filename") or path.name)).name
                    self.send_header("Content-Disposition", f"inline; filename*=UTF-8''{quote(filename)}")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options", "nosniff")
                    self.end_headers()
                    with path.open("rb") as stream:
                        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                            self.wfile.write(chunk)
                except (OSError, BrokenPipeError):
                    pass
                return
            chart_match = re.fullmatch(r"/api/charts/download/([a-f0-9]{32})", parsed.path)
            if chart_match:
                token = chart_match.group(1)
                path = service.take_chart_download(token)
                if path is None:
                    self._json(404, {"error": "That temporary chart has expired or was already downloaded."})
                    return
                keep_temporary = False
                try:
                    kind = parse_qs(parsed.query).get("kind", ["chart"])[0]
                    destination = service.save_chart_download(path, kind)
                    self._json(200, {"saved_to": str(destination)})
                except ValueError as exc:
                    service.restore_chart_download(token, path)
                    keep_temporary = True
                    self._json(400, {"error": str(exc)})
                finally:
                    if not keep_temporary:
                        path.unlink(missing_ok=True)
                return
            if parsed.path == "/api/preferences":
                self._json(200, {"response_mode": service.response_mode, "speech_recognition_language": service.active_language, "speech_output_mode": service.settings.data.get("speech_output_mode", "always"), "theme": service.settings.data.get("theme", "system"), "user_id": service.current_user_id()})
                return
            if parsed.path == "/api/settings":
                try:
                    self._json(200, service.settings_snapshot())
                except Exception as exc:
                    self._json(500, _internal_error(exc))
                return
            if parsed.path == "/api/settings/model-discovery":
                try:
                    self._json(200, service.model_discovery_snapshot())
                except Exception as exc:
                    self._json(500, _internal_error(exc))
                return
            if parsed.path == "/api/models/licences":
                self._json(200, service.model_licence_catalog())
                return
            if parsed.path == "/api/models/setup":
                check_usage = parse_qs(parsed.query).get("check_usage", ["0"])[0] == "1"
                self._json(200, service.model_setup_snapshot(check_usage=check_usage))
                return
            if parsed.path.startswith("/api/models/install/"):
                job_id = parsed.path.rsplit("/", 1)[-1]
                self._json(200, service.model_install_job(job_id))
                return
            if parsed.path == "/api/history":
                try:
                    conversation_id = parse_qs(parsed.query).get("conversation_id", ["default"])[0]
                    self._json(200, {"messages": service.history(conversation_id)})
                except Exception as exc:
                    self._json(500, _internal_error(exc))
                return
            if parsed.path == "/api/conversations":
                try:
                    self._json(200, {"conversations": service.conversations()})
                except Exception as exc:
                    self._json(500, _internal_error(exc))
                return
            if parsed.path == "/api/memory":
                try:
                    self._json(200, service.memories())
                except Exception as exc:
                    self._json(500, _internal_error(exc))
                return
            if parsed.path == "/api/video/rules":
                from tara.video_rules import applicable_rules, video_rule_catalog
                query = parse_qs(parsed.query)
                video_type = query.get("type", [""])[0]
                try:
                    if query.get("details", [""])[0] == "1":
                        self._json(200, video_rule_catalog())
                        return
                    rules = applicable_rules(video_type)
                    self._json(200, {"loaded": True, "rule_count": len(rules)})
                except (OSError, ValueError) as exc:
                    self._json(500, _internal_error(exc))
                return
            if parsed.path == "/api/video/projects":
                try:
                    self._json(200, service.video_project_list())
                except Exception as exc:
                    self._json(500, _internal_error(exc))
                return
            if parsed.path == "/api/video/characters":
                from tara.character_assets import character_image_id
                result = service.video_character_list()
                self._json(200, {"characters": [
                    {**profile, "character_image_id": character_image_id(profile, media_library)}
                    for profile in result.get("characters", [])
                ]})
                return
            if parsed.path == "/api/video/languages":
                self._json(200, service.video_language_settings())
                return
            if parsed.path == "/api/pipelines/queue":
                from tara.pipeline_scheduler import queue_for
                self._json(200, queue_for(service).snapshot())
                return
            if parsed.path.startswith("/api/video/jobs/"):
                job_id = parsed.path.rsplit("/", 1)[-1]
                job = service.video_job(job_id)
                self._json(200 if job else 404, job or {"error": "That video job has expired."})
                return
            if parsed.path.startswith("/api/jobs/"):
                job_id = parsed.path.rsplit("/", 1)[-1]
                query = parse_qs(parsed.query)
                cursor = max(0, int(query.get("cursor", ["0"])[0]))
                update = service.job_update(job_id, cursor)
                if update is None:
                    self._json(404, {"error": "That chat turn has expired."})
                else:
                    self._json(200, update)
                return
            self._json(404, {"error": "Not found."})

        def do_POST(self) -> None:
            if not self._authorized():
                return
            parsed = urlparse(self.path)
            try:
                if parsed.path == "/api/storyboard":
                    self._json(200, storyboards.handle(json.loads(self._body(110000))))
                    return
                if parsed.path == "/api/image-studio/generate":
                    data = json.loads(self._body(10_000))
                    self._json(202, image_jobs.start(data))
                    return
                if parsed.path == "/api/operation-log/export":
                    data = json.loads(self._body(10_000))
                    result = operation_log.list()
                    rows = result["events"]
                    if data.get("item_id"): rows = [row for row in rows if row.get("item_id") == data["item_id"]]
                    if data.get("activity"): rows = [row for row in rows if row.get("activity") == data["activity"]]
                    if data.get("event_id"): rows = [row for row in rows if row.get("id") == data["event_id"]]
                    self._json(200, {"events": rows})
                    return
                if re.fullmatch(r"/api/image-studio/jobs/[a-f0-9]{32}/cancel", parsed.path):
                    self._json(200, image_jobs.cancel(parsed.path.split("/")[-2]))
                    return
                if parsed.path == "/api/turn":
                    data = json.loads(self._body(20 * 1024 * 1024))
                    conversation_id = service.prepare_conversation_id(str(data.get("conversation_id", "default")))
                    edit_episode_id = data.get("edit_episode_id")
                    try:
                        media_library.add_chat_attachments(data.get("attachments") or [])
                    except (OSError, ValueError):
                        pass
                    job_id = service.start_turn(str(data.get("text", "")), conversation_id, bool(data.get("speak_reply", False)), data.get("attachments") or [], int(edit_episode_id) if edit_episode_id is not None else None)
                    self._json(202, {"job_id": job_id, "conversation_id": conversation_id, "user_id": service.current_user_id()})
                    return
                if parsed.path == "/api/media/upload":
                    upload_name, upload_type, upload_bytes = _parse_media_upload(self.headers.get("Content-Type", ""), self._body(MAX_MEDIA_REQUEST))
                    record = media_library.add_bytes(upload_bytes, upload_name, upload_type, "uploaded")
                    if record is None:
                        raise ValueError("Choose a supported image or video file.")
                    self._json(201, {"media": record})
                    return
                media_action = re.fullmatch(r"/api/media/([a-f0-9]{32})/(rename|trash|restore)", parsed.path)
                if media_action:
                    item_id, action = media_action.groups()
                    if action == "rename":
                        data = json.loads(self._body(10_000))
                        self._json(200, {"media": media_library.rename(item_id, str(data.get("filename", "")))})
                    elif action == "trash":
                        self._json(200, media_library.move_to_bin(item_id))
                    else:
                        self._json(200, {"media": media_library.restore(item_id)})
                    return
                if parsed.path == "/api/charts/stage":
                    data = json.loads(self._body(MAX_CHART_SVG + 10_000))
                    token = service.stage_chart_download(str(data.get("svg", "")), str(data.get("token", "")))
                    kind = "image" if str(data.get("kind", "")) == "image" else "chart"
                    self._json(201, {"download_url": f"/api/charts/download/{token}?kind={kind}"})
                    return
                artifact_download = re.fullmatch(r"/api/artifacts/download/([a-f0-9]{32})", parsed.path)
                if artifact_download:
                    token = artifact_download.group(1)
                    located = locate_artifact(token)
                    if not located:
                        self._json(404, {"error": "That temporary file has expired."})
                        return
                    path, metadata = located
                    destination = save_artifact(service.settings, FolderPolicy(service.settings.folders), path, metadata)
                    kind = str(metadata.get("kind") or "file").capitalize()
                    replacement = f"TARA_DOWNLOADED:{kind}:{quote(str(destination), safe='')}"
                    memory = Memory(DATA_DIR / "memory.sqlite")
                    try:
                        memory.update_artifact_reference(token, replacement, service.current_user_id())
                    finally:
                        memory.close()
                    remove_artifact(token)
                    self._json(200, {"saved_to": str(destination), "kind": kind})
                    return
                if parsed.path == "/api/open-location":
                    data = json.loads(self._body(10_000))
                    target = Path(str(data.get("path", ""))).expanduser().resolve()
                    if not target.is_file():
                        raise ValueError("That downloaded file is no longer available at this path.")
                    policy = FolderPolicy(service.settings.folders)
                    allowed_roots = [downloads_directory(), *(Path(value).expanduser() for value in service.settings.output_directories.values() if value)]
                    if not policy.can_read(target) and not any(_within(target, root) for root in allowed_roots):
                        raise ValueError("Tara can only open locations for files saved in Downloads or an approved folder.")
                    if sys.platform == "darwin":
                        subprocess.Popen(["open", "-R", str(target)])
                    elif os.name == "nt":
                        subprocess.Popen(["explorer", f"/select,{target}"])
                    else:
                        subprocess.Popen(["xdg-open", str(target.parent)])
                    self._json(200, {"opened": True})
                    return
                if parsed.path == "/api/conversations":
                    data = json.loads(self._body(10_000))
                    self._json(201, {"conversation": service.create_conversation(str(data.get("kind", "chat")), str(data.get("title", "New Chat")), str(data.get("conversation_id", "")), data.get("binned_ids"))})
                    return
                if parsed.path == "/api/conversations/rename":
                    data = json.loads(self._body(10_000))
                    conversation = service.rename_conversation(str(data.get("id", "")), str(data.get("title", "")), data.get("binned_ids"))
                    self._json(200, {"conversation": conversation})
                    return
                if parsed.path == "/api/conversations/merge":
                    data = json.loads(self._body(10_000))
                    conversation = service.merge_conversations(str(data.get("source_id", "")), str(data.get("target_id", "")))
                    self._json(200, {"conversation": conversation})
                    return
                if parsed.path == "/api/video/projects":
                    data = json.loads(self._body(MAX_VIDEO_PROJECT_BODY))
                    project = service.create_video_project(data)
                    self._json(201, {"project": project})
                    return
                if parsed.path == "/api/video/projects/update":
                    data = json.loads(self._body(MAX_VIDEO_PROJECT_BODY))
                    project_id = str(data.pop("project_id", ""))
                    project = service.update_video_project(project_id, data)
                    self._json(200, {"project": project})
                    return
                if parsed.path == "/api/video/projects/reset-generation":
                    data = json.loads(self._body(10_000))
                    self._json(200, service.reset_video_generation(
                        str(data.get("project_id") or ""), clear_prompt=data.get("clear_prompt") is True))
                    return
                if parsed.path == "/api/video/projects/activity":
                    data = json.loads(self._body(10_000))
                    self._json(200, service.video_project_activity(str(data.get("project_id") or "")))
                    return
                if parsed.path == "/api/video/prompt":
                    data = json.loads(self._body(80_000))
                    self._json(200, {"prompt": service.generate_video_prompt(data)})
                    return
                if parsed.path == "/api/video/story-plan":
                    data = json.loads(self._body(MAX_VIDEO_STORY_PLAN_BODY))
                    try:
                        result = service.generate_video_story_plan(data)
                    except RuntimeError as exc:
                        # Story-planner failures are expected local-model
                        # conditions (startup, context, or generation timeout).
                        # Give the user the actionable reason instead of the
                        # generic 500 response used for unrelated operations.
                        self._json(502, {"error": str(exc)[:1200]})
                        return
                    self._json(200, result)
                    return
                if parsed.path == "/api/video/languages":
                    data = json.loads(self._body(10_000))
                    self._json(200, service.set_video_supported_language(data))
                    return
                if parsed.path == "/api/video/segments/prompt":
                    data = json.loads(self._body(20_000))
                    self._json(200, service.generate_video_section_prompt(data))
                    return
                if parsed.path == "/api/video/characters":
                    data = json.loads(self._body(20_000))
                    portrait = str(data.get("character_image_id") or "")
                    if portrait and ((item := media_library.get(portrait)) is None or
                                     item.get("kind") != "image" or item.get("source") != "generated"):
                        raise ValueError("Choose a valid generated character portrait.")
                    reference_images = data.get("reference_images", [])
                    if not isinstance(reference_images, list) or any((media_item := media_library.get(str(item))) is None or media_item.get("kind") != "image" for item in reference_images):
                        raise ValueError("Choose valid uploaded character images.")
                    reference_video = str(data.get("reference_video") or "")
                    if reference_video and ((item := media_library.get(reference_video)) is None or item.get("kind") != "video"):
                        raise ValueError("Choose a valid uploaded character video.")
                    from tara.video import CharacterNameConflict
                    try:
                        saved = service.save_video_character(data)
                    except CharacterNameConflict as exc:
                        self._json(409, {"error": str(exc), "existing_character_id": exc.profile["id"]})
                        return
                    self._json(201, {"character": saved})
                    return
                if parsed.path == "/api/video/characters/generate":
                    data = json.loads(self._body(10_000))
                    self._json(202, service.start_character_video_generation(str(data.get("id") or "")))
                    return
                if parsed.path == "/api/video/characters/voice-preview":
                    from tara.character_video import character_voice_preview
                    data = json.loads(self._body(10_000))
                    character = next((item for item in service.video_character_list()["characters"]
                                      if item["id"] == str(data.get("id") or "")), None)
                    if not character:
                        raise ValueError("That saved character was not found.")
                    self._json(200, character_voice_preview(character))
                    return
                if parsed.path == "/api/video/characters/delete":
                    data = json.loads(self._body(10_000))
                    self._json(200, service.move_video_character_to_bin(str(data.get("id", ""))))
                    return
                if parsed.path in {"/api/video/characters/trash", "/api/video/characters/restore"}:
                    data = json.loads(self._body(10_000))
                    character_id = str(data.get("id", ""))
                    result = service.move_video_character_to_bin(character_id) if parsed.path.endswith("/trash") else service.restore_video_character(character_id)
                    self._json(200, result)
                    return
                if parsed.path == "/api/video/settings":
                    data = json.loads(self._body(10_000))
                    self._json(200, service.set_video_settings(data))
                    return
                if parsed.path == "/api/video/license":
                    data = json.loads(self._body(10_000))
                    self._json(200, service.acknowledge_video_model_terms(data))
                    return
                if parsed.path == "/api/video/production":
                    data = json.loads(self._body(500_000))
                    self._json(200, production.action(data))
                    return
                if parsed.path == "/api/video/generate":
                    data = json.loads(self._body(10_000))
                    result = service.start_video_generation(str(data.get("project_id", "")), comparison=data.get("comparison") is True,
                                                            execution_mode=data.get("execution_mode", "current"),
                                                            generation_policy=data.get("generation_policy", "resume"),
                                                            scene_production=data.get("scene_production") is True)
                    self._json(202, result)
                    return
                if parsed.path == "/api/video/subtitles":
                    data = json.loads(self._body(30_000))
                    project_id = str(data.get("project_id", ""))
                    try:
                        export_index = int(data.get("export_index", -1))
                    except (TypeError, ValueError):
                        raise ValueError("Choose a generated video version.") from None
                    result = service.save_video_subtitles(project_id, export_index, data.get("content", ""))
                    self._json(200, result)
                    return
                if parsed.path == "/api/video/segments/update":
                    data = json.loads(self._body(20_000))
                    self._json(202, service.start_video_section_update(data))
                    return
                if parsed.path.startswith("/api/video/jobs/") and parsed.path.endswith("/cancel"):
                    job_id = parsed.path[len("/api/video/jobs/"):-len("/cancel")].strip("/")
                    if not job_id or "/" in job_id:
                        raise ValueError("Choose a video job to cancel.")
                    self._json(202, service.cancel_video_job(job_id))
                    return
                if parsed.path == "/api/preferences":
                    data = json.loads(self._body(10_000))
                    result = {}
                    if "response_mode" in data:
                        result["response_mode"] = service.set_response_mode(str(data.get("response_mode", "")))
                    if "speech_output_mode" in data:
                        result["speech_output_mode"] = service.set_speech_output_mode(str(data.get("speech_output_mode", "")))
                    if "speech_recognition_language" in data:
                        result["speech_recognition_language"] = service.set_speech_recognition_language(str(data.get("speech_recognition_language", "")))
                    if "theme" in data:
                        result["theme"] = service.set_theme(str(data.get("theme", "")))
                    if not result:
                        raise ValueError("Choose a reply style, speech output, reply language, or theme.")
                    self._json(200, result)
                    return
                if parsed.path == "/api/settings/output-directories":
                    data = json.loads(self._body(10_000))
                    directories = service.set_output_directories(data.get("directories", {}))
                    image_generation_url = service.set_image_generation_url(str(data.get("image_generation_url", service.settings.image_generation_url)))
                    self._json(200, {"output_directories": directories, "image_generation_url": image_generation_url})
                    return
                if parsed.path == "/api/settings/context":
                    data = json.loads(self._body(10_000))
                    self._json(200, service.set_context_settings(data))
                    return
                if parsed.path == "/api/settings/model-capabilities":
                    data = json.loads(self._body(20_000))
                    assignments = service.set_model_capabilities(data)
                    self._json(200, {"model_capabilities": assignments, "review_approval_percent": data.get("review_approval_percent"), "review_max_iterations": data.get("review_max_iterations")})
                    return
                if parsed.path == "/api/models/licences/accept":
                    data = json.loads(self._body(10_000))
                    self._json(200, service.accept_model_licence(data))
                    return
                if parsed.path == "/api/models/byom":
                    data = json.loads(self._body(20_000))
                    self._json(200, service.register_byom_model(data))
                    return
                if parsed.path == "/api/models/install":
                    data = json.loads(self._body(10_000))
                    self._json(202, service.start_model_install(data))
                    return
                if parsed.path == "/api/models/uninstall":
                    data = json.loads(self._body(10_000))
                    self._json(202, service.start_model_uninstall(data))
                    return
                if parsed.path.startswith("/api/models/install/") and parsed.path.endswith("/resume"):
                    job_id = parsed.path[len("/api/models/install/"):-len("/resume")].strip("/")
                    if not job_id or "/" in job_id:
                        raise ValueError("Choose a saved model download to resume.")
                    data = json.loads(self._body(10_000) or b"{}")
                    self._json(202, service.resume_model_install(job_id, data.get("_host_ticket")))
                    return
                if parsed.path.startswith("/api/models/install/") and parsed.path.endswith("/cancel"):
                    job_id = parsed.path[len("/api/models/install/"):-len("/cancel")].strip("/")
                    if not job_id or "/" in job_id:
                        raise ValueError("Choose an active model download to cancel.")
                    self._json(202, service.cancel_model_install(job_id))
                    return
                if parsed.path == "/api/models/license/ltx25":
                    data = json.loads(self._body(10_000))
                    self._json(200, service.acknowledge_video25_model_terms(data.get("accepted") is True))
                    return
                if parsed.path == "/api/settings/model-discovery":
                    data = json.loads(self._body(10_000))
                    self._json(200, service.set_model_discovery(data))
                    return
                if parsed.path == "/api/settings/voice-mode":
                    data = json.loads(self._body(10_000))
                    mode = service.set_voice_input_mode(str(data.get("mode", "")), str(data.get("password", "")))
                    self._json(200, {"voice_input_mode": mode})
                    return
                if parsed.path == "/api/settings/approval":
                    data = json.loads(self._body(10_000))
                    service.set_approval(str(data.get("key", "")), bool(data.get("enabled")))
                    self._json(200, {"saved": True})
                    return
                if parsed.path == "/api/settings/web-permission":
                    data = json.loads(self._body(10_000))
                    service.set_web_permission(str(data.get("permission", "")), data.get("enabled") is True)
                    self._json(200, {"saved": True})
                    return
                if parsed.path == "/api/settings/web-search":
                    data = json.loads(self._body(10_000))
                    service.set_web_search_settings(data)
                    self._json(200, {"saved": True})
                    return
                if parsed.path == "/api/settings/skill":
                    data = json.loads(self._body(10_000))
                    service.set_skill(str(data.get("id", "")), bool(data.get("enabled")))
                    self._json(200, {"saved": True})
                    return
                if parsed.path == "/api/settings/mcp":
                    data = json.loads(self._body(10_000))
                    result = service.add_mcp_server(str(data.get("name", "")), str(data.get("url", "")))
                    self._json(201, result)
                    return
                if parsed.path == "/api/settings/mcp/remove":
                    data = json.loads(self._body(10_000))
                    service.remove_mcp_server(str(data.get("id", "")))
                    self._json(200, {"saved": True})
                    return
                if parsed.path == "/api/clipboard":
                    data = json.loads(self._body(40_000))
                    text = str(data.get("text", ""))
                    if len(text) > 30_000:
                        self._json(413, {"error": "Clipboard text is too long."})
                        return
                    if sys.platform == "darwin":
                        command = ["pbcopy"]
                    elif sys.platform == "win32":
                        command = ["clip"]
                    else:
                        command = ["xclip", "-selection", "clipboard"]
                    subprocess.run(command, input=text, text=True, check=True, timeout=3)
                    self._json(200, {"copied": True})
                    return
                if parsed.path == "/api/voice/model":
                    data = json.loads(self._body(10_000))
                    status = service.set_speaker_model(str(data.get("model_path", "")).strip())
                    self._json(200, status)
                    return
                if parsed.path == "/api/voice/select":
                    data = json.loads(self._body(10_000))
                    service.set_tts_voice(str(data.get("voice", "")))
                    self._json(200, {"selected_voice": service.settings.voice_name})
                    return
                if parsed.path == "/api/voice/preview":
                    data = json.loads(self._body(10_000))
                    service.preview_voice(str(data.get("voice", "")))
                    self._json(202, {"playing": True})
                    return
                if parsed.path == "/api/voice/enrollment/start":
                    data = json.loads(self._body(10_000))
                    result = service.begin_voice_enrollment(
                        name=str(data.get("name", "")), language=str(data.get("language", "en")),
                        password=str(data.get("password", "")), profile_id=str(data.get("profile_id", "")),
                        initial_password=str(data.get("initial_password", "")),
                        confirm_password=str(data.get("confirm_password", "")),
                        defer_authorization=bool(data.get("defer_authorization", False)),
                    )
                    self._json(200, {**result, "required_samples": 3})
                    return
                if parsed.path == "/api/voice/enrollment/sample":
                    query = parse_qs(parsed.query)
                    profile_id = str(query.get("profile_id", [""])[0])
                    language = str(query.get("language", [""])[0])
                    token = str(query.get("token", [""])[0])
                    result = _enroll_upload(self._body(MAX_AUDIO), self.headers.get("Content-Type", ""), service, profile_id, language, token)
                    self._json(200, result)
                    return
                if parsed.path == "/api/voice/enrollment/cancel":
                    data = json.loads(self._body(10_000))
                    service.cancel_voice_enrollment(
                        str(data.get("profile_id", "")), str(data.get("language", "")), str(data.get("token", ""))
                    )
                    self._json(200, {"cancelled": True})
                    return
                if parsed.path == "/api/voice/profiles/name":
                    data = json.loads(self._body(10_000))
                    profile = service.name_enrolled_profile(
                        str(data.get("profile_id", "")), str(data.get("name", "")), str(data.get("token", "")),
                        password=str(data.get("password", "")),
                        initial_password=str(data.get("initial_password", "")),
                        confirm_password=str(data.get("confirm_password", "")),
                    )
                    self._json(200, {"profile": profile})
                    return
                if parsed.path == "/api/voice/profiles/rename":
                    data = json.loads(self._body(10_000))
                    profile = service.rename_speaker_profile(
                        str(data.get("profile_id", "")), str(data.get("name", "")), str(data.get("password", ""))
                    )
                    self._json(200, {"profile": profile})
                    return
                if parsed.path == "/api/voice/profiles/preview":
                    profile_id = str(parse_qs(parsed.query).get("profile_id", [""])[0])
                    language = str(parse_qs(parsed.query).get("language", [""])[0])
                    with tempfile.TemporaryDirectory(prefix="tara-profile-preview-") as raw_directory:
                        wav = _write_upload_wav(
                            self._body(MAX_AUDIO), self.headers.get("Content-Type", ""), Path(raw_directory)
                        )
                        result = service.preview_speaker_enrollment(wav, profile_id, language)
                    self._json(200, result)
                    return
                if parsed.path == "/api/voice/enrollments/export":
                    data = json.loads(self._body(10_000))
                    result = service.export_speaker_enrollment(
                        str(data.get("profile_id", "")), str(data.get("language", "")),
                        str(data.get("password", "")),
                    )
                    self._json(200, result)
                    return
                if parsed.path == "/api/voice/enrollments/delete":
                    data = json.loads(self._body(10_000))
                    profile = service.delete_speaker_enrollment(
                        str(data.get("profile_id", "")), str(data.get("language", "")),
                        str(data.get("password", "")),
                    )
                    self._json(200, {"deleted": True, "profile": profile})
                    return
                if parsed.path == "/api/voice/profiles/export":
                    data = json.loads(self._body(10_000))
                    result = service.export_speaker_profile(str(data.get("profile_id", "")), str(data.get("password", "")))
                    self._json(200, result)
                    return
                if parsed.path == "/api/voice/profiles/delete":
                    data = json.loads(self._body(10_000))
                    service.delete_speaker_profile(str(data.get("profile_id", "")), str(data.get("password", "")))
                    self._json(200, {"deleted": True})
                    return
                if parsed.path == "/api/voice/admin/primary":
                    data = json.loads(self._body(10_000))
                    profile = service.set_primary_profile(str(data.get("profile_id", "")), str(data.get("password", "")))
                    self._json(200, {"profile": profile})
                    return
                if parsed.path == "/api/voice/admin/transfer":
                    data = json.loads(self._body(10_000))
                    profile = service.transfer_admin(str(data.get("profile_id", "")), str(data.get("password", "")))
                    self._json(200, {"profile": profile})
                    return
                if parsed.path == "/api/voice/admin/password":
                    data = json.loads(self._body(10_000))
                    if str(data.get("new_password", "")) != str(data.get("confirm_password", "")):
                        raise ValueError("The new passwords do not match.")
                    service.change_admin_password(str(data.get("current_password", "")), str(data.get("new_password", "")))
                    self._json(200, {"changed": True})
                    return
                if parsed.path == "/api/voice/language":
                    data = json.loads(self._body(10_000))
                    language = service.set_speech_recognition_language(str(data.get("language", "")))
                    self._json(200, {"speech_recognition_language": language})
                    return
                if parsed.path == "/api/skills/download":
                    data = json.loads(self._body(10_000))
                    skill_id = service.download_skill(str(data.get("url", "")).strip(), str(data.get("name", "")).strip())
                    self._json(201, {"id": skill_id})
                    return
                if parsed.path == "/api/memory":
                    data = json.loads(self._body(10_000))
                    fact = str(data.get("fact", "")).strip()
                    if not fact:
                        raise ValueError("Write a fact for Tara to remember.")
                    service.remember(fact)
                    self._json(201, {"saved": True})
                    return
                if parsed.path == "/api/memory/edit":
                    data = json.loads(self._body(10_000))
                    service.update_memory_fact(int(data.get("id", 0)), str(data.get("fact", "")))
                    self._json(200, {"updated": True})
                    return
                if parsed.path == "/api/voice":
                    hands_free = self.headers.get("X-Tara-Hands-Free", "").lower() == "true"
                    try:
                        transcript = _transcribe_upload(
                            self._body(MAX_AUDIO), self.headers.get("Content-Type", ""), service.settings, service
                        )
                    except NoRecognizedSpeech as exc:
                        if hands_free:
                            self._json(200, {"ignored": True, "message": str(exc)})
                            return
                        raise
                    except UnknownSpeakerError:
                        if hands_free:
                            self._json(200, {"ignored": True, "message": "I couldn’t match that voice to an enrolled profile. Try again or review Speaker Profiles in Settings."})
                            return
                        raise
                    conversation_id = service.prepare_conversation_id(str(parse_qs(parsed.query).get("conversation_id", ["default"])[0]))
                    job_id = service.start_turn(transcript, conversation_id, True)
                    self._json(202, {"job_id": job_id, "transcript": transcript, "conversation_id": conversation_id, "user_id": service.current_user_id()})
                    return
                if parsed.path == "/api/transcribe":
                    transcript = _transcribe_upload(
                        self._body(MAX_AUDIO), self.headers.get("Content-Type", ""), service.settings, service
                    )
                    self._json(200, {"transcript": transcript, "user_id": service.current_user_id()})
                    return
                if parsed.path == "/api/interrupt":
                    data = json.loads(self._body(80_000))
                    result = service.interrupt_or_start_turn(
                        str(data.get("job_id", "")), str(data.get("text", "")),
                        str(data.get("conversation_id", "default")), bool(data.get("speak_reply")),
                    )
                    self._json(202, result)
                    return
                if parsed.path == "/api/turn/cancel":
                    data = json.loads(self._body(80_000))
                    self._json(200, service.cancel_turn(str(data.get("job_id", ""))))
                    return
                if parsed.path == "/api/interrupt-voice":
                    query = parse_qs(parsed.query)
                    job_id = str(query.get("job_id", [""])[0])
                    conversation_id = str(query.get("conversation_id", ["default"])[0])
                    hands_free = self.headers.get("X-Tara-Hands-Free", "").lower() == "true"
                    if not hands_free:
                        raise ValueError("Manual voice recordings are drafts. Press Send when you are ready.")
                    try:
                        transcript = _transcribe_upload(
                            self._body(MAX_AUDIO), self.headers.get("Content-Type", ""), service.settings, service
                        )
                    except NoRecognizedSpeech as exc:
                        if hands_free:
                            self._json(200, {"ignored": True, "message": str(exc)})
                            return
                        raise
                    except UnknownSpeakerError:
                        if hands_free:
                            self._json(200, {"ignored": True, "message": "I couldn’t match that voice to an enrolled profile. Try again or review Speaker Profiles in Settings."})
                            return
                        raise
                    result = service.interrupt_or_start_turn(job_id, transcript, conversation_id, speak_reply=True)
                    self._json(202, {**result, "transcript": transcript, "user_id": service.current_user_id()})
                    return
                if parsed.path == "/api/confirm":
                    data = json.loads(self._body(10_000))
                    answered = service.answer_confirmation(
                        str(data.get("confirmation_id", "")),
                        str(data.get("decision", "once" if data.get("approved") else "cancel")),
                    )
                    self._json(200 if answered else 404, {"answered": answered})
                    return
                if parsed.path == "/api/stop":
                    self._json(200, {"stopping": True})
                    service.stop()
                    return
                self._json(404, {"error": "Not found."})
            except ConversationTitleConflict as exc:
                self._json(409, {"error": str(exc), "duplicate_title": True, "existing_conversation_id": exc.existing_id, "existing_title": exc.title, "existing_kind": exc.existing_kind})
            except NoRecognizedSpeech as exc:
                self._json(422, {"error": str(exc)})
            except UnknownSpeakerError as exc:
                self._json(403, {"error": str(exc)})
            except (ValueError, json.JSONDecodeError) as exc:
                self._json(400, {"error": str(exc)})
            except Exception as exc:
                self._json(500, _internal_error(exc, "post"))

        def do_DELETE(self) -> None:
            if not self._authorized():
                return
            parsed = urlparse(self.path)
            try:
                if parsed.path == "/api/operation-log":
                    query = parse_qs(parsed.query)
                    self._json(200, operation_log.delete(event_id=(query.get("event_id") or [None])[0],
                        item_id=(query.get("item_id") or [None])[0], activity=(query.get("activity") or [None])[0],
                        all_events=(query.get("all") or [""])[0] == "true"))
                    return
                parts = parsed.path.strip("/").split("/")
                if len(parts) == 5 and parts[:2] == ["api", "conversations"] and parts[3] == "messages":
                    conversation_id = parts[2]
                    try:
                        episode_id = int(parts[4])
                    except ValueError as exc:
                        raise ValueError("Choose a saved message pair to delete.") from exc
                    self._json(200, service.delete_message_pair(conversation_id, episode_id))
                    return
                if parsed.path.startswith("/api/conversations/"):
                    conversation_id = parsed.path.rsplit("/", 1)[-1]
                    if not conversation_id:
                        raise ValueError("Choose a saved conversation to delete.")
                    self._json(200, service.delete_conversation(conversation_id))
                    return
                media_permanent = re.fullmatch(r"/api/media/([a-f0-9]{32})", parsed.path)
                if media_permanent:
                    self._json(200, media_library.delete_permanently(media_permanent.group(1)))
                    return
                character_bin_delete = re.fullmatch(r"/api/video/characters/bin/([0-9a-f-]{36})", parsed.path)
                if character_bin_delete:
                    self._json(200, service.permanently_delete_video_character(character_bin_delete.group(1)))
                    return
                if parsed.path.startswith("/api/video/projects/"):
                    project_id = parsed.path.rsplit("/", 1)[-1]
                    if not project_id:
                        raise ValueError("Choose a saved project to delete.")
                    raw = self._body(10_000)
                    data = json.loads(raw) if raw else {}
                    delete_media_files = data.get("delete_media_files", False) if isinstance(data, dict) else False
                    if not isinstance(delete_media_files, bool):
                        raise ValueError("Choose whether to delete the project's media files.")
                    result = service.delete_video_project(project_id, delete_media_files=delete_media_files)
                    self._json(200, result)
                    return
                if parsed.path.startswith("/api/memory/"):
                    if parsed.path.startswith("/api/memory/actions/"):
                        try:
                            action_id = int(parsed.path.rsplit("/", 1)[-1])
                        except ValueError as exc:
                            raise ValueError("Choose a recent action to delete.") from exc
                        service.delete_recent_action(action_id)
                        self._json(200, {"deleted": True})
                        return
                    try:
                        fact_id = int(parsed.path.rsplit("/", 1)[-1])
                    except ValueError as exc:
                        raise ValueError("Choose a saved fact to delete.") from exc
                    service.delete_memory_fact(fact_id)
                    self._json(200, {"deleted": True})
                    return
                self._json(404, {"error": "Not found."})
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
            except Exception as exc:
                self._json(500, _internal_error(exc))

    return Handler


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="tara", description="Open Tara's local chat interface.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    service = ChatService(load())
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(service))
    server.daemon_threads = True
    server.service = service
    service.server = server
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Tara is ready at {url}. Use the Stop Tara button in the chat window to quit.", flush=True)
    if not args.no_browser:
        webbrowser.open_new_tab(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        service.stop()
        server.server_close()


if __name__ == "__main__":
    main()
