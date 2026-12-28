"""Atomic replacement of small durable state files.

Writes go to a uniquely named temporary file in the destination directory,
are flushed and fsynced, then moved over the destination with os.replace, so
a crash or a concurrent reader never observes a partially written file. The
temporary name is dot-prefixed and ends in .tmp so directory globs for the
destination (for example "*.json") never match an in-flight write.
"""

from __future__ import annotations

import json
import os
import stat
import tempfile
from pathlib import Path


def atomic_write_text(path: Path | str, text: str, encoding: str = "utf-8") -> Path:
    """Replace ``path`` with ``text`` atomically; return the destination.

    The parent directory must already exist, matching Path.write_text.
    An existing file keeps its permission bits; a new file is created
    owner-only (0o600), as these are Tara's private state files. A symlinked
    destination is written through to its target, as write_text would do.
    """
    destination = Path(path)
    if destination.is_symlink():
        destination = destination.resolve()
    try:
        mode = stat.S_IMODE(destination.stat().st_mode)
    except OSError:
        mode = None
    descriptor, temporary = tempfile.mkstemp(
        dir=str(destination.parent), prefix=f".{destination.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(descriptor, "w", encoding=encoding) as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        if mode is not None:
            os.chmod(temporary, mode)
        os.replace(temporary, destination)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    # Best effort: make the rename itself durable. Some filesystems and
    # platforms do not support fsync on a directory handle.
    try:
        directory = os.open(destination.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except OSError:
        pass
    return destination


def atomic_write_json(path: Path | str, value, **dumps_kwargs) -> Path:
    """Serialize ``value`` with json.dumps and replace ``path`` atomically."""
    return atomic_write_text(path, json.dumps(value, **dumps_kwargs), encoding="utf-8")
