"""Discover user configured local engines on each lookup, without restarting Tara."""

import json
import os
import re
import shutil
from pathlib import Path


def local_runtimes():
    root = Path(os.environ.get("TARA_DATA_DIR", Path.home() / ".tara")).expanduser() / "model-runtimes"
    result = {}
    for path in sorted(root.glob("*.json")):
        try:
            spec = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(spec, dict) or spec.get("enabled") is not True:
                continue
            name = str(spec.get("id") or "")
            kind = spec.get("kind")
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", name) or kind not in {"openai-server", "video-cli"}:
                continue
            executable = str(spec.get("executable") or "")
            executable = (str((path.parent / executable).resolve()) if "/" in executable and not Path(executable).is_absolute()
                          else shutil.which(executable) or executable)
            weights = Path(str(spec.get("model_path") or "")).expanduser()
            if not weights.is_absolute():
                weights = path.parent / weights
            args = spec.get("arguments")
            if not isinstance(args, list) or not args or not all(isinstance(a, str) for a in args):
                continue
            ready = bool(executable and Path(executable).is_file() and os.access(executable, os.X_OK)
                         and spec.get("model_path") and weights.exists())
            result["runtime:" + name] = {**spec, "id": name, "ref": "runtime:" + name,
                "executable": executable, "model_path": str(weights.resolve()),
                "ready": ready, "name": str(spec.get("name") or name)}
        except (OSError, ValueError, TypeError):
            continue
    return result


def expand_arguments(arguments, values):
    """Expand individual argv entries; never invoke a shell."""
    formatter = __import__("string").Formatter()
    result = []
    for arg in arguments:
        for _, field, format_spec, conversion in formatter.parse(arg):
            if field is not None and (field not in values or format_spec or conversion):
                raise ValueError(f"Unsupported runtime argument placeholder: {field}")
        result.append(arg.format_map(values))
    return result
