"""Cross-process GPU slot shared with the native parallel coordinator."""

import os

from tara.config import DATA_DIR


def try_acquire_video_slot():
    DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = (DATA_DIR / "video-gpu.lock").open("a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except (BlockingIOError, PermissionError):
        handle.close()
        return None
    except OSError:
        handle.close()
        raise
    return handle
