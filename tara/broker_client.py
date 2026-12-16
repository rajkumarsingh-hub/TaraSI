"""Narrow worker client for Rust-owned authorization requests."""

from __future__ import annotations

import hashlib
from typing import Callable

_requester: Callable[[str, dict], dict] | None = None


def configure_requester(requester: Callable[[str, dict], dict]) -> None:
    global _requester
    _requester = requester


def request_authorization(operation: str, payload: dict) -> dict:
    if _requester is None:
        return {"ok": False, "message": "The Rust authorization broker is unavailable. No action was taken."}
    return _requester(operation, payload)


def request_storage_operation(domain: str, operation: str, payload: dict) -> dict:
    if _requester is None:
        return {"ok": False, "message": "The Rust storage service is unavailable."}
    if domain not in {"media", "video", "memory", "parallel"}:
        return {"ok": False, "message": "The requested storage service is unsupported."}
    return _requester(f"storage.{domain}.{operation}", payload)


def request_parallel_task_asset(
    run_id: str, task_id: str, asset_id: str, content_hash: str, lease_id: str, token: str
) -> dict:
    """Resolve one declared, read-only task asset through Rust."""
    if not all(isinstance(value, str) and value.strip() for value in (
        run_id, task_id, asset_id, content_hash, lease_id, token
    )):
        return {"ok": False, "message": "The task asset reference is invalid."}
    return request_storage_operation(
        "parallel",
        "asset_get",
        {
            "run_id": run_id,
            "task_id": task_id,
            "asset_id": asset_id,
            "content_hash": content_hash,
            "lease_id": lease_id,
            "token": token,
        },
    )


def open_parallel_task_media(
    run_id: str, task_id: str, asset_id: str, content_hash: str, lease_id: str, token: str
):
    """Open a task-scoped media reference for reading and verify the opened file."""
    result = request_parallel_task_asset(run_id, task_id, asset_id, content_hash, lease_id, token)
    path = result.get("file_path") if result.get("ok") else None
    if not isinstance(path, str) or not path:
        raise ValueError("The task media reference is unavailable.")
    try:
        stream = open(path, "rb")
    except OSError as exc:
        raise ValueError("The task media reference is unavailable.") from exc
    try:
        digest = hashlib.sha256()
        for chunk in iter(lambda: stream.read(64 * 1024), b""):
            digest.update(chunk)
        stream.seek(0)
    except OSError as exc:
        stream.close()
        raise ValueError("The task media reference is unavailable.") from exc
    if "sha256:" + digest.hexdigest() != content_hash:
        stream.close()
        raise ValueError("The task media reference failed integrity verification.")
    return stream


def parallel_lease_action(operation: str, lease_id: str, token: str) -> dict:
    """Heartbeat or acknowledge a stopped worker through the Rust broker."""
    if operation not in {"heartbeat", "stop_ack"}:
        return {"ok": False, "message": "The lease action is unsupported."}
    return request_storage_operation("parallel", operation, {"lease_id": lease_id, "token": token})
