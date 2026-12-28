"""Reproducible generation records stored in the project manifest.

Each recorded video export appends one record to
``manifest["generation_records"]`` (and carries a copy on the export
itself) with the model name/version, seed(s), key render parameters, the
SHA-256 of the final prompt (never a raw secret; the prompt itself is
already in the generation snapshot), and timestamps.

Backward compatibility: manifests written before this module existed have
no ``generation_records`` key. ``generation_records()`` reads them as an
empty list, and appending creates the key without touching anything else.
Malformed legacy values are treated as empty rather than crashing loads.
"""
from __future__ import annotations

import hashlib
import time
from pathlib import PurePath

RECORD_VERSION = 1
# Keep the manifest bounded; exports themselves remain the full history.
MAX_GENERATION_RECORDS = 200

_SECRET_KEY_PARTS = ("token", "secret", "password", "passwd", "api_key",
                     "apikey", "credential", "auth")


def prompt_sha256(prompt) -> str:
    """SHA-256 hex digest of the final prompt text."""
    return hashlib.sha256(str(prompt or "").encode("utf-8")).hexdigest()


def _sanitize_params(params) -> dict:
    """Keep scalar render parameters; drop anything secret-looking."""
    clean = {}
    if not isinstance(params, dict):
        return clean
    for key, value in params.items():
        name = str(key)
        if any(part in name.lower() for part in _SECRET_KEY_PARTS):
            continue
        if isinstance(value, bool) or value is None:
            clean[name] = value
        elif isinstance(value, (int, float)):
            clean[name] = value
        elif isinstance(value, str):
            # Paths are reduced to their final component: the model/runtime
            # identity matters for reproducibility, the user's folder
            # layout does not.
            clean[name] = PurePath(value).name if "/" in value else value[:200]
        elif isinstance(value, (list, tuple)):
            clean[name] = [v for v in value
                           if isinstance(v, (int, float, str, bool))][:64]
    return clean


def build_generation_record(*, model=None, seed=None, seeds=None,
                            prompt="", params=None, source="video_export",
                            started_at=None, finished_at=None) -> dict:
    """Build one JSON-serialisable generation record.

    ``model`` may be a model dict (id/name/version/model_path) or a plain
    name string. ``seed`` is the primary seed; ``seeds`` lists every seed
    used (per-scene renders). ``seed`` is ``None`` only when the renderer
    genuinely did not accept/report one, recorded honestly as such.
    """
    model_info = {}
    if isinstance(model, dict):
        for key in ("id", "name", "version"):
            if model.get(key):
                model_info[key] = str(model[key])[:200]
        if model.get("model_path"):
            model_info["model_path_name"] = PurePath(
                str(model["model_path"])).name
    elif model:
        model_info["name"] = str(model)[:200]
    seed_list = []
    if seeds:
        seed_list = [int(s) for s in seeds
                     if isinstance(s, (int, float)) and not isinstance(s, bool)]
    primary = seed
    if primary is None and seed_list:
        primary = seed_list[0]
    if isinstance(primary, float) and primary.is_integer():
        primary = int(primary)
    finished = time.time() if finished_at is None else float(finished_at)
    record = {
        "record_version": RECORD_VERSION,
        "source": str(source)[:80],
        "model": model_info,
        "seed": primary if isinstance(primary, int) else None,
        "seeds": seed_list,
        "prompt_sha256": prompt_sha256(prompt),
        "params": _sanitize_params(params),
        "finished_at": finished,
    }
    if started_at is not None:
        record["started_at"] = float(started_at)
    return record


def generation_records(manifest) -> list:
    """Records from a manifest of any age; old/malformed manifests -> []."""
    if not isinstance(manifest, dict):
        return []
    records = manifest.get("generation_records")
    if not isinstance(records, list):
        return []
    return [r for r in records if isinstance(r, dict)]


def append_generation_record(manifest: dict, record: dict) -> dict:
    """Append ``record`` to ``manifest`` in place and return the manifest."""
    records = generation_records(manifest)
    records.append(record)
    manifest["generation_records"] = records[-MAX_GENERATION_RECORDS:]
    return manifest
