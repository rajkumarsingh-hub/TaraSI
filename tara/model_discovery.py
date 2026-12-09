"""Monthly discovery of recent, permissively licensed model candidates.

The Hub metadata is discovery evidence only. It does not establish local
runtime compatibility or model quality, so candidates are never installed or
selected automatically.
"""

from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import certifi


HUGGING_FACE_API = "https://huggingface.co/api/models"
HUGGING_FACE_MODEL_PAGE = "https://huggingface.co/"
PERMISSIVE_LICENSES = {
    "apache-2.0", "mit", "bsd-2-clause", "bsd-3-clause", "isc", "mpl-2.0",
    "cc0-1.0", "unlicense", "zlib",
}
MODEL_TASKS = (
    ("Text generation", "text-generation"),
    ("Text to video", "text-to-video"),
    ("Text to image", "text-to-image"),
    ("Image to image / upscaling", "image-to-image"),
    ("Text to speech", "text-to-speech"),
    ("Speech recognition", "automatic-speech-recognition"),
    ("Image-text-to-text", "image-text-to-text"),
)
MODEL_EXPANDS = ("pipeline_tag", "downloads", "lastModified", "cardData", "tags", "gated", "evalResults", "siblings")
GGUF_QUANT = re.compile(r"(?:^|[-_.])(Q[2-8](?:_K(?:_[SML])?|_[0-9])|IQ[1-4]_[A-Z]{1,3})(?:[-_.]|$)", re.IGNORECASE)


def _open_hub_request(request, timeout: float):
    """Use certifi's CA bundle for a consistent verified TLS context on macOS."""
    context = ssl.create_default_context(cafile=certifi.where())
    return urllib.request.urlopen(request, timeout=timeout, context=context)


def _license(info: dict) -> str:
    card = info.get("cardData") or {}
    license_name = str(card.get("license") or "").strip().lower()
    if license_name:
        return license_name
    for tag in info.get("tags") or []:
        if isinstance(tag, str) and tag.startswith("license:"):
            return tag.partition(":")[2].strip().lower()
    return ""


def _candidate(info: dict, task_name: str, task_tag: str) -> dict | None:
    model_id = str(info.get("modelId") or info.get("id") or "").strip()
    if not model_id or any(part in model_id for part in ("..", "\\", "\x00")):
        return None
    license_name = _license(info)
    gated = info.get("gated") not in (None, False, "false")
    if gated or license_name not in PERMISSIVE_LICENSES:
        return None
    try:
        downloads = max(0, int(info.get("downloads") or 0))
    except (TypeError, ValueError):
        downloads = 0
    try:
        storage_bytes = max(0, int(info.get("usedStorage") or 0))
    except (TypeError, ValueError):
        storage_bytes = 0
    evaluations = []
    for result in info.get("evalResults") or []:
        if not isinstance(result, dict):
            continue
        evaluation = {key: result[key] for key in ("task_type", "dataset", "dataset_type", "metric_type", "metric_name", "metric_value") if isinstance(result.get(key), (str, int, float))}
        if evaluation:
            evaluations.append(evaluation)
    variant_files: dict[str, list[dict]] = {}
    for sibling in info.get("siblings") or []:
        if isinstance(sibling, str):
            filename, size = sibling, 0
        elif isinstance(sibling, dict):
            filename = str(sibling.get("rfilename") or sibling.get("path") or "")
            lfs = sibling.get("lfs") if isinstance(sibling.get("lfs"), dict) else {}
            try:
                size = max(0, int(sibling.get("size") or lfs.get("size") or 0))
            except (TypeError, ValueError):
                size = 0
        else:
            continue
        if not filename.lower().endswith(".gguf"):
            continue
        quant_match = GGUF_QUANT.search(filename.rsplit("/", 1)[-1])
        quant = quant_match.group(1).upper().replace("-", "_") if quant_match else ""
        if quant:
            variant_files.setdefault(quant, []).append({"filename": filename, "size_bytes": size})
    gguf_variants = [
        {"quant": quant, "filename": files[0]["filename"], "files": [item["filename"] for item in files],
         "size_bytes": sum(item["size_bytes"] for item in files)}
        for quant, files in variant_files.items()
    ]
    gguf_variants.sort(key=lambda item: (item["quant"] not in {"Q4_K_M", "Q4_K_S", "Q4_0"}, item["quant"]))
    return {
        "id": model_id,
        "task": task_name,
        "pipeline_tag": task_tag,
        "license": license_name,
        "downloads": downloads,
        "last_modified": str(info.get("lastModified") or ""),
        "estimated_storage_bytes": storage_bytes,
        "gguf_variants": gguf_variants,
        "evaluations": evaluations,
        "url": HUGGING_FACE_MODEL_PAGE + urllib.parse.quote(model_id, safe="/"),
        "compatibility": "Needs local runtime, hardware, and quality validation.",
    }


def discover_open_model_candidates(opener=None, timeout: float = 8.0, per_task: int = 12) -> dict:
    """Query the public Hub API for recent non-gated models with permissive licenses."""
    candidates = []
    opener = opener or _open_hub_request
    source_errors = []
    source_urls = []
    for task_name, task_tag in MODEL_TASKS:
        parameters = [
            ("pipeline_tag", task_tag), ("sort", "downloads"),
            ("direction", "-1"), ("limit", str(per_task)),
            *(("expand[]", item) for item in MODEL_EXPANDS),
        ]
        query = urllib.parse.urlencode(parameters)
        url = f"{HUGGING_FACE_API}?{query}"
        source_urls.append(url)
        request = urllib.request.Request(url, headers={"User-Agent": "Tara-Model-Discovery/1.0"})
        try:
            with opener(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            if not isinstance(payload, list):
                raise ValueError("The model catalog returned an unexpected response.")
            candidates.extend(item for info in payload if isinstance(info, dict)
                              if (item := _candidate(info, task_name, task_tag)))
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
            source_errors.append({"task": task_tag, "error": str(exc)[:300]})
    # A second popularity search makes quantized community repositories discoverable
    # even when the original base checkpoint dominates the task's top results.
    gguf_parameters = [
        ("pipeline_tag", "text-generation"), ("search", "GGUF"), ("sort", "downloads"),
        ("direction", "-1"), ("limit", str(per_task)),
        *(('expand[]', item) for item in MODEL_EXPANDS),
    ]
    gguf_url = f"{HUGGING_FACE_API}?{urllib.parse.urlencode(gguf_parameters)}"
    source_urls.append(gguf_url)
    try:
        request = urllib.request.Request(gguf_url, headers={"User-Agent": "Tara-Model-Discovery/1.0"})
        with opener(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
        if not isinstance(payload, list):
            raise ValueError("The model catalog returned an unexpected response.")
        candidates.extend(item for info in payload if isinstance(info, dict)
                          if (item := _candidate(info, "Text generation", "text-generation")))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
        source_errors.append({"task": "text-generation GGUF", "error": str(exc)[:300]})
    unique = {}
    for item in candidates:
        unique.setdefault((item["id"], item["pipeline_tag"]), item)
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "Hugging Face Hub public model API",
        "source_urls": source_urls,
        "candidates": sorted(unique.values(), key=lambda row: (row["task"], -row["downloads"], row["id"])),
        "errors": source_errors,
        "notice": "License tags, popularity, and recency are catalog metadata, not proof of quality or Tara compatibility. Verify each model card and license before use.",
    }
