"""Durable local image and video library for Tara Studio."""

from __future__ import annotations

import base64
import mimetypes
import os
import re
import sqlite3
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path

from tara.config import DATA_DIR

MAX_MEDIA_BYTES = 512 * 1024 * 1024
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".webm", ".m4v", ".avi"}
IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif", "image/bmp", "image/tiff"}
VIDEO_MIMES = {"video/mp4", "video/quicktime", "video/webm", "video/x-m4v", "video/x-msvideo"}
_IMAGE_KIND = {suffix: "image" for suffix in IMAGE_SUFFIXES}
_VIDEO_KIND = {suffix: "video" for suffix in VIDEO_SUFFIXES}


def safe_filename(value: str) -> str:
    name = str(value or "").replace("\\", "/").split("/")[-1].strip()
    name = re.sub(r"[\x00-\x1f\x7f]", "", name)
    return name[:240] or "media"


def media_kind(filename: str, content_type: str = "") -> str | None:
    suffix = Path(safe_filename(filename)).suffix.lower()
    mime = str(content_type or "").split(";", 1)[0].strip().lower()
    if suffix in IMAGE_SUFFIXES and (not mime or mime in IMAGE_MIMES):
        return "image"
    if suffix in VIDEO_SUFFIXES and (not mime or mime in VIDEO_MIMES):
        return "video"
    return None


def _image_thumbnail(data: bytes, suffix: str = ".png") -> tuple[bytes, int, int]:
    """Decode, validate, and downsample an uploaded image to a small JPEG."""
    try:
        with tempfile.TemporaryDirectory(prefix="tara-image-thumb-") as raw_dir:
            source = Path(raw_dir) / f"source{suffix if suffix in IMAGE_SUFFIXES else '.png'}"
            thumbnail = Path(raw_dir) / "thumbnail.jpg"
            source.write_bytes(data)
            info = subprocess.run(["sips", "-g", "pixelWidth", "-g", "pixelHeight", str(source)], capture_output=True, text=True, timeout=15, check=False)
            if info.returncode != 0:
                raise ValueError("The uploaded image could not be decoded.")
            values = re.findall(r"pixel(?:Width|Height):\s*(\d+)", info.stdout)
            if len(values) != 2 or min(map(int, values)) <= 0:
                raise ValueError("The uploaded image could not be decoded.")
            width, height = map(int, values)
            result = subprocess.run(["sips", "-s", "format", "jpeg", "--resampleHeightWidthMax", "480", str(source), "--out", str(thumbnail)], capture_output=True, text=True, timeout=30, check=False)
            if result.returncode != 0 or not thumbnail.is_file():
                raise ValueError("Tara could not prepare an image thumbnail.")
            return thumbnail.read_bytes(), width, height
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Tara could not prepare an image thumbnail in time.") from exc
    except OSError as exc:
        raise ValueError("Tara's local image thumbnail tool is unavailable.") from exc


class MediaLibrary:
    """SQLite ordered index plus private, durable source and thumbnail files."""

    def __init__(self, root: Path | str):
        self.root = Path(root).expanduser()
        self.files = self.root / "files"
        self.thumbnails = self.root / "thumbnails"
        self.files.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.thumbnails.mkdir(parents=True, exist_ok=True, mode=0o700)
        for directory in (self.root, self.files, self.thumbnails):
            try:
                directory.chmod(0o700)
            except OSError:
                pass
        self.db = sqlite3.connect(self.root / "library.sqlite3", check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.db.execute("""CREATE TABLE IF NOT EXISTS media (
            id TEXT PRIMARY KEY, kind TEXT NOT NULL, source TEXT NOT NULL,
            filename TEXT NOT NULL, mime_type TEXT NOT NULL, file_name TEXT NOT NULL,
            thumbnail_name TEXT NOT NULL DEFAULT '', width INTEGER, height INTEGER,
            aspect_ratio TEXT NOT NULL DEFAULT '16:9', created_at REAL NOT NULL,
            deleted_at REAL
        )""")
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(media)")}
        if "deleted_at" not in columns:
            self.db.execute("ALTER TABLE media ADD COLUMN deleted_at REAL")
        self.db.commit()

    def add_bytes(self, data: bytes, filename: str, content_type: str = "", source: str = "uploaded") -> dict | None:
        if source not in {"uploaded", "generated"}:
            raise ValueError("Media source must be uploaded or generated.")
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise ValueError("Choose a non-empty image or video.")
        if len(data) > MAX_MEDIA_BYTES:
            raise ValueError("Media files must be 512 MB or smaller.")
        name = safe_filename(filename)
        kind = media_kind(name, content_type)
        if kind is None:
            return None
        mime = str(content_type or mimetypes.guess_type(name)[0] or "").split(";", 1)[0].lower()
        if not mime:
            mime = "image/jpeg" if Path(name).suffix.lower() in {".jpg", ".jpeg"} else "image/png" if kind == "image" else "video/mp4"
        width = height = None
        thumbnail_name = ""
        if kind == "image":
            thumb, width, height = _image_thumbnail(bytes(data), Path(name).suffix.lower())
            thumbnail_name = f"{uuid.uuid4().hex}.jpg"
        else:
            thumb = b""
            thumbnail_name = f"{uuid.uuid4().hex}.jpg"
        return self._store(bytes(data), name, kind, source, mime, thumbnail_name, width, height, thumb)

    def add_path(self, path: Path | str, filename: str | None = None, kind: str | None = None, source: str = "generated") -> dict | None:
        source_path = Path(path)
        if not source_path.is_file():
            return None
        name = safe_filename(filename or source_path.name)
        guessed = media_kind(name, mimetypes.guess_type(name)[0] or "")
        actual_kind = kind if kind in {"image", "video"} else guessed
        if actual_kind not in {"image", "video"}:
            return None
        if source_path.stat().st_size > MAX_MEDIA_BYTES:
            return None
        data = source_path.read_bytes()
        return self.add_bytes(data, name, mimetypes.guess_type(name)[0] or "", source)

    def add_chat_attachments(self, attachments: list) -> list[dict]:
        added = []
        for item in attachments:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "")
            mime = str(item.get("mime_type") or "")
            if media_kind(name, mime) not in {"image", "video"}:
                continue
            try:
                encoded = str(item.get("data_base64") or "")
                data = base64.b64decode(encoded, validate=True)
            except (ValueError, TypeError):
                continue
            try:
                record = self.add_bytes(data, name, mime, "uploaded")
            except ValueError:
                continue
            if record:
                added.append(record)
        return added

    def _store(self, data: bytes, name: str, kind: str, source: str, mime: str, thumbnail_name: str, width, height, thumb: bytes) -> dict:
        item_id = uuid.uuid4().hex
        suffix = Path(name).suffix.lower()
        file_name = f"{item_id}{suffix}"
        target = self.files / file_name
        created_at = time.time_ns() / 1_000_000_000
        ratio = f"{width}:{height}" if width and height else "1:1"
        try:
            with target.open("xb") as output:
                output.write(data)
            if kind == "video":
                ratio, width, height, thumb = self._video_metadata(target, self.thumbnails / thumbnail_name)
            if thumbnail_name:
                if thumb:
                    (self.thumbnails / thumbnail_name).write_bytes(thumb)
            with self.lock:
                self.db.execute("INSERT INTO media VALUES (?,?,?,?,?,?,?,?,?,?,?,NULL)", (
                    item_id, kind, source, name, mime, file_name, thumbnail_name,
                    width, height, ratio, created_at,
                ))
                self.db.commit()
        except Exception:
            target.unlink(missing_ok=True)
            if thumbnail_name:
                (self.thumbnails / thumbnail_name).unlink(missing_ok=True)
            raise
        return self._public({"id": item_id, "kind": kind, "source": source, "filename": name, "mime_type": mime, "thumbnail_name": thumbnail_name, "width": width, "height": height, "aspect_ratio": ratio, "created_at": created_at})

    @staticmethod
    def _video_metadata(path: Path, thumbnail_path: Path) -> tuple[str, int | None, int | None, bytes]:
        import subprocess
        width = height = None
        ratio = "16:9"
        thumbnail = b""
        try:
            result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=s=x:p=0", str(path)], capture_output=True, text=True, timeout=5, check=False)
            width, height = (int(value) for value in result.stdout.strip().split("x", 1))
            if width > 0 and height > 0:
                ratio = "9:16" if height > width else "16:9"
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", "0.2", "-i", str(path), "-frames:v", "1", "-vf", "scale=480:480:force_original_aspect_ratio=decrease", "-q:v", "4", "-y", str(thumbnail_path)], capture_output=True, timeout=12, check=False)
                if thumbnail_path.is_file():
                    thumbnail = thumbnail_path.read_bytes()
        except (OSError, ValueError, subprocess.TimeoutExpired):
            thumbnail_path.unlink(missing_ok=True)
        return ratio, width, height, thumbnail

    @staticmethod
    def _public(row: dict) -> dict:
        return {
            "id": row["id"], "kind": row["kind"], "source": row["source"],
            "filename": row["filename"], "mime_type": row["mime_type"],
            "width": row["width"], "height": row["height"], "aspect_ratio": row["aspect_ratio"],
            "created_at": row["created_at"], "url": f"/api/media/{row['id']}/content",
            "thumbnail_url": f"/api/media/{row['id']}/content?thumbnail=1" if row["thumbnail_name"] else "",
        }

    def list(self, kind: str) -> dict:
        if kind == "bin":
            with self.lock:
                rows = [self._public(dict(row)) | {"deleted_at": row["deleted_at"]} for row in self.db.execute(
                    "SELECT * FROM media WHERE deleted_at IS NOT NULL ORDER BY deleted_at DESC", ()).fetchall()]
            return {"items": rows}
        if kind not in {"image", "video"}:
            raise ValueError("Choose Images or Videos.")
        with self.lock:
            rows = [self._public(dict(row)) for row in self.db.execute(
                "SELECT * FROM media WHERE kind=? AND deleted_at IS NULL ORDER BY rowid ASC", (kind,)).fetchall()]
        return {"uploaded": [row for row in rows if row["source"] == "uploaded"], "generated": [row for row in rows if row["source"] == "generated"]}

    def rename(self, item_id: str, filename: str) -> dict:
        name = safe_filename(filename)
        with self.lock:
            row = self.db.execute("SELECT * FROM media WHERE id=? AND deleted_at IS NULL", (item_id,)).fetchone()
            if not row:
                raise ValueError("That media item is not in the library.")
            if media_kind(name, row["mime_type"]) != row["kind"]:
                raise ValueError("Keep the file extension compatible with this media type.")
            self.db.execute("UPDATE media SET filename=? WHERE id=?", (name, item_id))
            self.db.commit()
            updated = dict(row); updated["filename"] = name
        return self._public(updated)

    def move_to_bin(self, item_id: str) -> dict:
        with self.lock:
            cursor = self.db.execute("UPDATE media SET deleted_at=? WHERE id=? AND deleted_at IS NULL", (time.time(), item_id))
            self.db.commit()
            if cursor.rowcount != 1:
                raise ValueError("That media item is not in the library.")
        return {"moved": True, "id": item_id}

    def restore(self, item_id: str) -> dict:
        with self.lock:
            cursor = self.db.execute("UPDATE media SET deleted_at=NULL WHERE id=? AND deleted_at IS NOT NULL", (item_id,))
            self.db.commit()
            if cursor.rowcount != 1:
                raise ValueError("That media item is not in the Temporary Bin.")
            row = dict(self.db.execute("SELECT * FROM media WHERE id=?", (item_id,)).fetchone())
        return self._public(row)

    def delete_permanently(self, item_id: str) -> dict:
        with self.lock:
            row = self.db.execute("SELECT * FROM media WHERE id=? AND deleted_at IS NOT NULL", (item_id,)).fetchone()
            if not row:
                raise ValueError("Move the media item to the Temporary Bin before deleting it permanently.")
            self.db.execute("DELETE FROM media WHERE id=?", (item_id,))
            self.db.commit()
        (self.files / row["file_name"]).unlink(missing_ok=True)
        if row["thumbnail_name"]:
            (self.thumbnails / row["thumbnail_name"]).unlink(missing_ok=True)
        return {"deleted": True, "id": item_id}

    def locate(self, item_id: str, thumbnail: bool = False) -> tuple[Path, str] | None:
        if not re.fullmatch(r"[a-f0-9]{32}", str(item_id)):
            return None
        with self.lock:
            row = self.db.execute("SELECT * FROM media WHERE id=?", (item_id,)).fetchone()
        if not row:
            return None
        if thumbnail:
            if not row["thumbnail_name"]:
                return None
            path = self.thumbnails / row["thumbnail_name"]
            mime = "image/jpeg"
        else:
            path = self.files / row["file_name"]
            mime = row["mime_type"]
        return (path, mime) if path.is_file() else None

    def get(self, item_id: str) -> dict | None:
        if not re.fullmatch(r"[a-f0-9]{32}", str(item_id)):
            return None
        with self.lock:
            row = self.db.execute("SELECT * FROM media WHERE id=?", (item_id,)).fetchone()
        return self._public(dict(row)) if row else None

    def close(self) -> None:
        with self.lock:
            self.db.close()


def register_generated_file(path: Path | str, filename: str | None = None, kind: str | None = None) -> dict | None:
    """Add a generated image/video without making library indexing a render dependency."""
    library = MediaLibrary(DATA_DIR / "media-library")
    try:
        return library.add_path(path, filename, kind, "generated")
    finally:
        library.close()
