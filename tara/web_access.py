"""Protocol-level web access permissions shared by Tara's network tools."""

from __future__ import annotations

from urllib.parse import urlparse

PUBLIC_GET = "web_access.public_get"
PUBLIC_ALL_METHODS = "web_access.public_all_methods"
PRIVATE_ALL_METHODS = "web_access.private_all_methods"

PERMISSION_LABELS = {
    PUBLIC_GET: "Public HTTP and HTTPS websites · GET only",
    PUBLIC_ALL_METHODS: "Public HTTP and HTTPS websites · All standard methods",
    PRIVATE_ALL_METHODS: "Public and local/private apps · All standard methods",
}

STANDARD_METHODS = {"GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"}


def permission_for_request(url: str, method: str, *, private_host: bool = False) -> str | None:
    """Choose the narrowest protocol grant that can authorize this request."""
    parsed = urlparse(url)
    scheme = parsed.scheme.lower()
    method = str(method or "").upper()
    if scheme not in {"http", "https"} or method not in STANDARD_METHODS:
        return None
    if private_host:
        return PRIVATE_ALL_METHODS
    if method == "GET":
        return PUBLIC_GET
    return PUBLIC_ALL_METHODS


def permission_covers(permission: str, scheme: str, method: str, *, private_host: bool = False) -> bool:
    scheme = scheme.lower()
    method = method.upper()
    if permission == PRIVATE_ALL_METHODS:
        return scheme in {"http", "https"} and method in STANDARD_METHODS
    if private_host:
        return False
    if permission == PUBLIC_ALL_METHODS:
        return scheme in {"http", "https"} and method in STANDARD_METHODS
    return permission == PUBLIC_GET and scheme in {"http", "https"} and method == "GET"
