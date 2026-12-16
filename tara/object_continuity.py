"""Contextual prop provenance review. Scores are advisory until validated."""

import base64
import json
import re

from tara.model_providers import LlamaCppProvider, OllamaProvider


def _inventory_conflict(frames, indices):
    """Find a candidate for dense confirmation from the model's inventory."""
    if not isinstance(frames, list) or len(frames) != len(indices):
        return None
    previous = {}
    for position, frame in enumerate(frames):
        if not isinstance(frame, dict) or not isinstance(frame.get("objects"), list):
            return None
        objects = {}
        for item in frame["objects"]:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip().casefold()
            location = str(item.get("location") or "").strip().casefold()
            if name and location:
                objects.setdefault(name, []).append(location)
        hand = str(frame.get("hand_location") or "").casefold()
        if position:
            for name, locations in objects.items():
                old = previous.get(name, [])
                in_hand = any("hand" in loc for loc in locations)
                in_container = any(any(word in loc for word in ("basket", "box", "container", "cupboard"))
                                   for loc in old)
                prior_hand = previous.get("__hand__", [""])[0]
                away = any(word in prior_hand for word in ("away", "side", "lap", "other side"))
                prior_locations = previous.get("__objects__", {}).get(name, [])
                duplicate = (len(set(locations)) > 1 and len(set(prior_locations)) > 1
                             and len(set(locations + prior_locations)) > 1)
                separated = (any("table" in loc for loc in locations)
                             and any("hand" in loc for loc in locations)
                             and all("hand" not in loc for loc in locations if "table" in loc))
                if duplicate or separated or (in_hand and in_container and away):
                    return {"verdict": "violation", "object": name, "continuity_score": 0,
                            "first_visible_frame": indices[position], "source_frame": indices[position - 1],
                            "evidence": f"Inventory places {name} in the hand and at a separate source, or returns it from a container while the hand was away."}
        previous = {**objects, "__hand__": [hand], "__objects__": objects}
    return None


def assess_object_path(host, model, brief, indices, images):
    """Inspect ordered, spaced frames from one continuous shot."""
    if len(indices) < 2 or len(indices) != len(images):
        raise ValueError("Provide matching ordered frames.")
    provider = LlamaCppProvider(host, model) if model.startswith("llama.cpp:") else OllamaProvider(host)
    body = {
        "model": model, "stream": False, "think": False, "format": "json",
        "options": {"temperature": 0, "num_ctx": 16384, "num_predict": 1000},
        "messages": [{"role": "user", "content": (
            "These are chronological frames of a continuous story. "
            f"Frame indices in order: {indices}. Inspect each image independently first. "
            "For every frame inventory visible movable objects, including those in hands, on tables "
            "and inside containers. List each physical instance with its color and location. "
            "Record the hand location, especially whether it touches the container or is away "
            "from it. Never infer a pickup merely because an object changes location. "
            "Then compare inventories. Flag a unique prop that appears in a hand after resting "
            "elsewhere without a visible pickup, or returns to a hand after being put away. "
            "Flag duplication if the same unique prop is visible in two places at once. "
            "Allow a visible pickup, handoff, entry, or supported occlusion. "
            "A pickup is valid only when the object is visible before the hand contacts it, or its "
            "continuous path is visibly demonstrated. Bending or reaching alone is not a source. "
            "Allow a handoff or entry at the edge only when the object is seen crossing between "
            "the hands or the frame edge. Allow occlusion only when the path is visibly supported. "
            "Never assume an object was off screen or hidden. If a ball appears inside the frame "
            "near a foot or in a hand without a visible prior source, flag violation. "
            "Use uncertain only when blur or sampling prevents deciding whether a source is visible. "
            "Return JSON: {\"frames\":[{\"index\":0,\"hand_location\":\"place\",\"objects\":[{\"name\":\"object\",\"location\":\"place\"}]}],"
            "\"verdict\":\"coherent|violation|uncertain\",\"object\":\"name or none\","
            "\"continuity_score\":0,\"first_visible_frame\":0,\"source_frame\":0,\"evidence\":\"specific visible evidence\"}. "
            "Score continuity from 0 (clear unexplained appearance) to 100 (clearly continuous); "
            "use intermediate scores for uncertainty. "
            "Use only actual indices from the supplied list. For a violation, first_visible_frame "
            "is the first supplied frame showing the unexplained placement and source_frame is the preceding "
            "supplied frame without it. Do not use zero unless it is in the list.\nBrief: " + brief[:6000]
        ), "images": [base64.b64encode(path.read_bytes()).decode("ascii") for path in images]}],
    }
    try:
        data = json.loads(provider.chat(body, timeout=90)["message"]["content"])
        if data.get("verdict") == "coherent":
            conflict = _inventory_conflict(data.get("frames"), indices)
            if conflict:
                return conflict
            # A model sometimes explains a move by inventing an unseen pickup.
            # Such an explanation cannot establish a visible source.
            evidence = str(data.get("evidence") or "")
            if re.search(r"\b(unseen|unshown|off[ -]screen|not shown|not visible)\b", evidence, re.I):
                data["verdict"] = "uncertain"
                data["continuity_score"] = min(50, data.get("continuity_score") or 50)
        if (data.get("verdict") not in {"coherent", "violation", "uncertain"}
                or not isinstance(data.get("evidence"), str) or not data["evidence"].strip()):
            raise ValueError("Invalid object review")
        if data["verdict"] == "violation":
            first = data.get("first_visible_frame")
            if (not isinstance(data.get("object"), str) or data["object"].strip().lower() in {"", "none", "unknown"}
                    or first not in indices or indices.index(first) == 0):
                data["verdict"] = "uncertain"
            else:
                # The preceding sampled frame is the evidence boundary even if
                # the model returned a non-sampled source index.
                data["source_frame"] = indices[indices.index(first) - 1]
        score = data.get("continuity_score")
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 100:
            data["continuity_score"] = None
        return data
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError):
        return {"verdict": "uncertain", "evidence": "Object provenance review unavailable."}
