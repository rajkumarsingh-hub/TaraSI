"""Narrow worker client for Rust-owned authorization requests."""

from __future__ import annotations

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
    if domain not in {"media", "video", "memory"}:
        return {"ok": False, "message": "The requested storage service is unsupported."}
    return _requester(f"storage.{domain}.{operation}", payload)
