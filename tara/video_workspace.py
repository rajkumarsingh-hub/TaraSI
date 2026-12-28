"""Keep completed scene renders available when a generation is interrupted."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import shutil
import uuid

from tara.atomic_io import atomic_write_json, atomic_write_text
from tara.config import DATA_DIR


def _registry(project_id):
    try:
        project_id = str(uuid.UUID(str(project_id)))
    except (ValueError, TypeError, AttributeError):
        raise ValueError("A saved project is required for render recovery.") from None
    return DATA_DIR / "render-workspaces" / project_id


def _register(root, project_id):
    registry = _registry(project_id)
    registry.mkdir(parents=True, exist_ok=True)
    marker = root / ".tara-workspace.json"
    atomic_write_json(marker, {"project_id": str(project_id), "path": str(root.resolve())})
    name = hashlib.sha256(str(root.resolve()).encode()).hexdigest() + ".json"
    atomic_write_text(registry / name, marker.read_text())


def discard_video_workspaces(project_id):
    """Delete only registered scratch directories belonging to this project."""
    registry = _registry(project_id)
    if not registry.exists():
        return
    for record in registry.glob("*.json"):
        data = json.loads(record.read_text())
        root = Path(data["path"])
        if (data.get("project_id") != str(project_id) or not root.is_absolute()
                or not re.fullmatch(r"\.tara-render-[0-9a-f]{24}", root.name)
                or root.is_symlink()):
            raise ValueError("A render workspace could not be verified.")
        if root.exists():
            marker = json.loads((root / ".tara-workspace.json").read_text())
            if marker != data:
                raise ValueError("A render workspace could not be verified.")
            shutil.rmtree(root)
        record.unlink()
    try:
        registry.rmdir()
    except OSError:
        pass


def prepared_speech_workspace(project, model):
    """Return a stable, content-keyed cache for authored speech audio."""
    project_id = str(uuid.UUID(str(project["id"])))
    manifest = dict(project.get("manifest") or {})
    manifest.pop("prepared_speech_files", None)
    identity = {"project_id": project_id, "prompt": project.get("prompt"),
                "manifest": manifest, "duration": project.get("target_duration"),
                "frame_rate": project.get("frame_rate"),
                "model": {key: model.get(key) for key in ("id", "model_path", "runtime_path")}}
    digest = hashlib.sha256(json.dumps(identity, sort_keys=True, default=str).encode()).hexdigest()[:24]
    root = DATA_DIR / "video-speech-workspaces" / project_id / digest
    root.mkdir(parents=True, exist_ok=True)
    return root


def discard_prepared_speech(project_id):
    """Remove cached generated speech after successful export or a fresh run."""
    project_id = str(uuid.UUID(str(project_id)))
    parent = DATA_DIR / "video-speech-workspaces"
    root = parent / project_id
    if root.is_symlink() or not root.resolve().is_relative_to(parent.resolve()):
        raise ValueError("A prepared speech cache could not be verified.")
    if root.exists():
        shutil.rmtree(root)


@contextmanager
def video_render_workspace(output_path, project, model):
    refs = []
    for value in (project.get("manifest") or {}).get("reference_image_paths") or []:
        path = Path(value).expanduser()
        try:
            stat = path.stat()
            refs.append((str(path), stat.st_size, stat.st_mtime_ns))
        except OSError:
            refs.append((str(path), None, None))
    identity = {key: project.get(key) for key in
                ("prompt", "manifest", "target_duration", "aspect_ratio", "frame_rate")}
    # Prepared speech files live in the registered workspace so a resumed
    # render can reuse completed audio alongside its completed video sections.
    # Their paths do not affect the fingerprint; the timed story plan and
    # voice settings remain part of the fingerprint.
    if isinstance(identity.get("manifest"), dict):
        identity["manifest"] = {key: value for key, value in identity["manifest"].items()
                                if key != "prepared_speech_files"}
    model_identity = {key: model.get(key) for key in ("id", "model_path", "runtime_path")}
    identity.update(model=model_identity, references=refs, revision=6, project_id=project["id"])
    key = hashlib.sha256(json.dumps(identity, sort_keys=True, default=str).encode()).hexdigest()[:24]
    root = Path(output_path).parent / (".tara-render-" + key)
    root.mkdir(parents=True, exist_ok=True)
    _register(root, project["id"])
    yield root
