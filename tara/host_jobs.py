"""Packaged job identity and lifecycle are owned by the desktop host."""
import os
import uuid


def _request(operation, payload):
    from tara.broker_client import request_authorization
    result = request_authorization("job." + operation, payload)
    if result.get("ok") is not True:
        raise RuntimeError("The host could not authorize this job operation.")
    return result


def create(kind, ticket=None):
    if os.environ.get("TARA_TAURI_WORKER") != "1":
        return uuid.uuid4().hex
    return _request("create", {"kind": kind, "ticket": ticket})["job_id"]


def transition(job_id, status, details=None):
    if os.environ.get("TARA_TAURI_WORKER") == "1":
        payload = {"job_id": job_id, "status": status}
        if details is not None:
            payload["details"] = details
        return _request("transition", payload)


def cancel(job_id):
    if os.environ.get("TARA_TAURI_WORKER") == "1":
        return _request("cancel", {"job_id": job_id})


def model_jobs():
    return _request("list_models", {})["jobs"]
