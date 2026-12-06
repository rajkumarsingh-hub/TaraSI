"""Private staging and download destinations for generated chat artifacts."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import shutil
import uuid
from pathlib import Path

from tara.config import DATA_DIR, Settings
from tara.policy import FolderPolicy

ARTIFACT_DIR = DATA_DIR / "temp" / "artifacts"
TOKEN_RE = re.compile(r"^[a-f0-9]{32}$")


def stage_artifact(source: Path, filename: str | None = None, kind: str | None = None, destination: str = "") -> str:
    """Copy a generated file into Tara's private temp area and return its token."""
    source = Path(source)
    if not source.is_file():
        raise ValueError("The generated file is missing.")
    safe_name = Path(filename or source.name).name or "generated-file"
    suffix = Path(safe_name).suffix.lower() or source.suffix.lower()
    if not suffix:
        suffix = ".bin"
    artifact_kind = kind or classify_artifact(safe_name)
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        ARTIFACT_DIR.chmod(0o700)
    except OSError:
        pass
    token = uuid.uuid4().hex
    target = ARTIFACT_DIR / f"{token}{suffix}"
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with source.open("rb") as incoming, os.fdopen(descriptor, "wb") as outgoing:
        shutil.copyfileobj(incoming, outgoing)
    metadata = {"filename": safe_name, "kind": artifact_kind, "destination": destination}
    metadata_path = ARTIFACT_DIR / f"{token}.meta.json"
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    try:
        metadata_path.chmod(0o600)
    except OSError:
        pass
    if artifact_kind in {"image", "video"}:
        try:
            from tara.media_library import register_generated_file
            register_generated_file(source, safe_name, artifact_kind)
        except Exception:
            # Library indexing must never turn a successful generation into a failed one.
            pass
    return token


def locate_artifact(token: str) -> tuple[Path, dict] | None:
    if not TOKEN_RE.fullmatch(token):
        return None
    metadata_path = ARTIFACT_DIR / f"{token}.meta.json"
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        candidates = [path for path in ARTIFACT_DIR.glob(f"{token}.*") if path != metadata_path]
        if len(candidates) != 1 or not candidates[0].is_file():
            return None
        return candidates[0], metadata
    except (OSError, json.JSONDecodeError):
        return None


def remove_artifact(token: str) -> None:
    located = locate_artifact(token)
    if located:
        located[0].unlink(missing_ok=True)
    if TOKEN_RE.fullmatch(token):
        (ARTIFACT_DIR / f"{token}.meta.json").unlink(missing_ok=True)


def discard_chat_artifacts(outcomes: list[str]) -> int:
    """Remove still-temporary media referenced by messages being deleted."""
    tokens = set()
    chart_tokens = set()
    for outcome in outcomes:
        tokens.update(re.findall(r"tara-artifact:([a-f0-9]{32})", outcome, re.I))
        chart_tokens.update(re.findall(r"tara-inline:([a-f0-9]{32})", outcome, re.I))
    removed = 0
    for token in tokens:
        located = locate_artifact(token)
        if located:
            remove_artifact(token)
            removed += 1
    chart_dir = DATA_DIR / "temp" / "charts"
    for token in chart_tokens:
        path = chart_dir / f"{token}.svg"
        if path.is_file():
            path.unlink(missing_ok=True)
            removed += 1
    return removed


def classify_artifact(filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".bmp", ".tif", ".tiff"}:
        return "image"
    if suffix in {".mp3", ".m4a", ".aiff", ".aif", ".wav", ".ogg", ".flac", ".caf"}:
        return "audio"
    if suffix in {".mp4", ".mov", ".webm", ".m4v", ".avi"}:
        return "video"
    return "file"


def mime_type(path: Path) -> str:
    return mimetypes.guess_type(path.name)[0] or "application/octet-stream"


def output_type(path: Path, kind: str) -> str:
    suffix = path.suffix.lower()
    if kind == "image" or suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".bmp", ".tif", ".tiff"}:
        return "images"
    if kind == "audio" or suffix in {".mp3", ".m4a", ".aiff", ".aif", ".wav", ".ogg", ".flac", ".caf"}:
        return "audio"
    if kind == "video" or suffix in {".mp4", ".mov", ".webm", ".m4v", ".avi"}:
        return "videos"
    if suffix in {".doc", ".docx", ".odt", ".rtf"}:
        return "word"
    if suffix in {".xls", ".xlsx", ".csv", ".tsv"}:
        return "excel"
    if suffix in {".txt", ".md", ".json", ".html", ".xml", ".yaml", ".yml"}:
        return "text"
    return "files"


def downloads_directory() -> Path:
    try:
        from PySide6.QtCore import QStandardPaths
        location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        if location:
            return Path(location)
    except Exception:
        pass
    return Path.home() / "Downloads"


def save_artifact(settings: Settings, policy: FolderPolicy, source: Path, metadata: dict) -> Path:
    requested_destination = str(metadata.get("destination") or "").strip()
    if requested_destination:
        destination = Path(requested_destination).expanduser()
        if destination.suffix:
            output_directory = destination.parent
            filename = destination.name
        else:
            output_directory = destination
            filename = Path(str(metadata.get("filename") or source.name)).name
        if not policy.can_write(output_directory):
            raise ValueError(f"No write access to {output_directory}. Grant Tara read-write access in Settings.")
    else:
        file_type = output_type(source, str(metadata.get("kind") or "file"))
        configured = settings.output_directories.get(file_type, "")
        if configured:
            output_directory = Path(configured).expanduser()
            if not policy.can_write(output_directory):
                raise ValueError(f"The configured {file_type} save location is unavailable. Update it in Settings.")
        else:
            output_directory = downloads_directory()
        filename = Path(str(metadata.get("filename") or source.name)).name
    output_directory.mkdir(parents=True, exist_ok=True)
    stem, suffix = Path(filename).stem, Path(filename).suffix or source.suffix
    destination = output_directory / f"{stem}{suffix}"
    index = 2
    while destination.exists():
        destination = output_directory / f"{stem}-{index}{suffix}"
        index += 1
    shutil.copy2(source, destination)
    return destination

