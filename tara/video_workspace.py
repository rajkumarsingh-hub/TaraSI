"""Keep completed scene renders available when a generation is interrupted."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import shutil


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
    model_identity = {key: model.get(key) for key in ("id", "model_path", "runtime_path")}
    identity.update(model=model_identity, references=refs, revision=5)
    key = hashlib.sha256(json.dumps(identity, sort_keys=True, default=str).encode()).hexdigest()[:24]
    root = Path(output_path).parent / (".tara-render-" + key)
    root.mkdir(parents=True, exist_ok=True)
    try:
        yield root
    except BaseException:
        # A retry with the same inputs can reuse fully conformed scenes.
        raise
    else:
        shutil.rmtree(root, ignore_errors=True)
