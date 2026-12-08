"""Cross-process lock shared by the legacy SQLite owners and Rust migration."""

from __future__ import annotations

import os
from pathlib import Path


def acquire_legacy_database_lock(database_path: Path):
    """Hold the matching Step 7 migration lock until the DB owner closes."""
    tara_root = Path.home() / ".tara"
    try:
        relative = Path(database_path).expanduser().resolve().relative_to(tara_root.resolve())
    except (OSError, ValueError):
        return None

    lock_path = (tara_root / "secure" / relative).with_suffix(".step7-migration.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        lock_path.parent.chmod(0o700)
    except OSError:
        pass
    handle = lock_path.open("a+b")
    try:
        os.chmod(lock_path, 0o600)
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class OVERLAPPED(ctypes.Structure):
                _fields_ = [
                    ("Internal", ctypes.c_void_p),
                    ("InternalHigh", ctypes.c_void_p),
                    ("Offset", wintypes.DWORD),
                    ("OffsetHigh", wintypes.DWORD),
                    ("hEvent", wintypes.HANDLE),
                ]

            overlapped = OVERLAPPED()
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            lock_file_ex = kernel32.LockFileEx
            lock_file_ex.argtypes = [
                wintypes.HANDLE,
                wintypes.DWORD,
                wintypes.DWORD,
                wintypes.DWORD,
                wintypes.DWORD,
                ctypes.POINTER(OVERLAPPED),
            ]
            lock_file_ex.restype = wintypes.BOOL
            raw_handle = wintypes.HANDLE(msvcrt_get_osfhandle(handle.fileno()))
            if not lock_file_ex(raw_handle, 0x00000002, 0, 0xFFFFFFFF, 0xFFFFFFFF, ctypes.byref(overlapped)):
                raise OSError(ctypes.get_last_error(), "Could not acquire the Tara storage lock")
            handle._tara_lock_state = (kernel32, raw_handle, overlapped)  # type: ignore[attr-defined]
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
    except BaseException:
        handle.close()
        raise
    return handle


def release_legacy_database_lock(handle) -> None:
    if handle is None:
        return
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            kernel32, raw_handle, overlapped = handle._tara_lock_state  # type: ignore[attr-defined]
            unlock_file_ex = kernel32.UnlockFileEx
            unlock_file_ex.argtypes = [
                wintypes.HANDLE,
                wintypes.DWORD,
                wintypes.DWORD,
                wintypes.DWORD,
                ctypes.c_void_p,
            ]
            unlock_file_ex.restype = wintypes.BOOL
            if not unlock_file_ex(raw_handle, 0, 0xFFFFFFFF, 0xFFFFFFFF, ctypes.byref(overlapped)):
                raise OSError(ctypes.get_last_error(), "Could not release the Tara storage lock")
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    finally:
        handle.close()


def msvcrt_get_osfhandle(fd: int) -> int:
    import msvcrt

    return msvcrt.get_osfhandle(fd)
