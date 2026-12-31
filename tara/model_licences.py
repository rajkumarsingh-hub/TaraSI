"""Model licence registry: single source of truth for selling Tara safely.

Rules (Raj, 2026-12-29): default/bundled/recommended models must be
commercial-safe; bring-your-own-model is allowed with a clear licence
label and explicit user acceptance; restricted models are never
auto-installed; unknown licence is treated as restricted; existing
installed restricted models are never deleted, they need licence-notice
acceptance before further use.

Engineering record, not legal advice. See docs/model-licences.md.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path

CHECKED_DATE = "2026-12-29"
ALLOWED = "allowed"
CONDITIONAL = "conditional"
NOT_ALLOWED = "not_allowed"
UNKNOWN = "unknown"
BADGES = {ALLOWED: "Commercial OK", CONDITIONAL: "Conditional",
          NOT_ALLOWED: "Non-commercial", UNKNOWN: "Licence unknown"}

_HF = "https:" + "//huggingface" + ".co/"
_GH = "https:" + "//github" + ".com/"


def _entry(id, name, version, licence_name, licence_url, commercial_use,
           commercial_outputs, *, kind="model", conditions="", threshold="",
           redistribution="unknown", gated=False, attribution="",
           disclosure="", recommended=False, auto_install=False, notes=""):
    return {
        "id": id, "name": name, "version": version, "kind": kind,
        "licence_name": licence_name, "licence_url": licence_url,
        "commercial_use": commercial_use,
        "commercial_outputs": commercial_outputs,
        "conditions": conditions, "revenue_threshold": threshold,
        "redistribution": redistribution, "gated": gated,
        "attribution": attribution, "disclosure": disclosure,
        "recommended": recommended, "auto_install": auto_install,
        "checked_date": CHECKED_DATE, "notes": notes,
    }


def _apache(id, name, version, licence_url, **kw):
    kw.setdefault("redistribution", "allowed")
    kw.setdefault("attribution", "Keep licence and NOTICE when redistributing.")
    return _entry(id, name, version, "Apache License 2.0", licence_url,
                  ALLOWED, ALLOWED, **kw)


def _mit(id, name, version, licence_url, **kw):
    kw.setdefault("kind", "library")
    kw.setdefault("redistribution", "allowed")
    kw.setdefault("attribution", "Keep copyright and licence notice.")
    return _entry(id, name, version, "MIT License", licence_url,
                  ALLOWED, ALLOWED, **kw)


_LTX_CONDITIONS = (
    "Paid Commercial Use Agreement at/above US $10M entity revenue. "
    "No use in a product directly competing with Lightricks without a "
    "separate licence. Pass licence terms to recipients.")
_LTX_DISCLOSURE = ("Keep AI-disclosure/watermark features; disclose "
                   "machine-generated content.")
_GEMMA_CONDITIONS = (
    "Use and redistribution subject to Gemma Terms of Use and Prohibited "
    "Use Policy; pass terms to recipients and include required notices.")
_GEMMA_URL = "https:" + "//ai.google" + ".dev/gemma/terms"

REGISTRY = [
    _apache("flux2-klein-4b", "FLUX.2 Klein 4B", "4B (8-bit MLX)",
            _GH + "black-forest-labs/flux2",
            recommended=True, auto_install=True,
            notes="Tara's current scene/character image model (mflux)."),
    _apache("z-image-turbo", "Z-Image-Turbo", "6B",
            _HF + "Tongyi-MAI/Z-Image-Turbo", recommended=True,
            notes="Commercial-safe image option; runtime adapter not yet wired."),
    _apache("qwen-image-edit-2511", "Qwen-Image-Edit-2511", "20B",
            _HF + "Qwen/Qwen-Image-Edit-2511", recommended=True,
            notes="Commercial-safe editing option; heavy on 24 GB, adapter not yet wired."),
    _entry("flux2-klein-9b", "FLUX.2 Klein 9B", "9B",
           "FLUX Non-Commercial License",
           _HF + "black-forest-labs/FLUX.2-klein-9b",
           NOT_ALLOWED, NOT_ALLOWED, redistribution="not_allowed", gated=True,
           conditions="Non-commercial purpose excludes direct/indirect payment, "
                      "revenue-generating activity and end-user impact. Monetised "
                      "YouTube/Instagram use needs a paid Black Forest Labs licence.",
           notes="Bring-your-own only; never a Tara default or auto-install."),
    _entry("qwen-image-2.1", "Qwen-Image-2.1", "2.1",
           "Qwen Research License", _HF + "Qwen/Qwen-Image-2.1",
           NOT_ALLOWED, NOT_ALLOWED, redistribution="not_allowed", gated=True,
           conditions="Research/evaluation only; commercial use needs a separate Qwen licence.",
           notes="Bring-your-own only; never a Tara default or auto-install."),
    _entry("ltx23_mlx_q4", "LTX-2.3 MLX Q4", "2.3",
           "LTX-2 Community License",
           _GH + "Lightricks/LTX-2/blob/main/LICENSE-2",
           CONDITIONAL, CONDITIONAL, redistribution="conditional", gated=True,
           threshold="Free for entities under US $10M annual revenue",
           conditions=_LTX_CONDITIONS, disclosure=_LTX_DISCLOSURE,
           notes="Conditional: usable in sold Tara only under the community terms."),
    _entry("ltx25_mlx_q8", "LTX-2.5 MLX int8", "2.5",
           "LTX-2.x Community License",
           _GH + "Lightricks/LTX-2/blob/main/LICENSE-2_x",
           CONDITIONAL, CONDITIONAL, redistribution="conditional", gated=True,
           threshold="Free for entities under US $10M annual revenue",
           conditions=_LTX_CONDITIONS, disclosure=_LTX_DISCLOSURE,
           notes="Conditional: usable in sold Tara only under the community terms."),
    _entry("lipdub-ic-lora", "LTX LipDub IC-LoRA (DubIt)", "2.3 22B 0.9",
           "LTX-2 Community License",
           _HF + "Lightricks/LTX-2.3-22b-IC-LoRA-DubIt",
           CONDITIONAL, CONDITIONAL, redistribution="conditional", gated=True,
           threshold="Free for entities under US $10M annual revenue",
           conditions="Derivative of LTX-2; same community terms and competing-product clause.",
           disclosure=_LTX_DISCLOSURE,
           notes="Gated download; user accepts licence on Hugging Face."),
    _apache("wan21_mlx", "Wan 2.1 MLX", "2.1",
            _HF + "Wan-AI/Wan2.1-T2V-14B",
            notes="Placeholder only; no compatible pipeline installed yet."),
    _entry("gemma3_12b_it_4bit", "Gemma 3 12B IT 4-bit", "3 12B",
           "Gemma Terms of Use", _GEMMA_URL,
           CONDITIONAL, CONDITIONAL, redistribution="conditional", gated=True,
           conditions=_GEMMA_CONDITIONS,
           disclosure="Mark AI-generated content where the terms require it.",
           notes="LTX-2.3 text encoder."),
    _apache("ltx25_gemma4", "Gemma 4 bundled with LTX-2.5", "4",
            "https:" + "//ai.google" + ".dev/gemma/docs/gemma_4_license",
            notes="Gemma 4 is Apache-2.0; Gemma Terms do not cover Gemma 4."),
    _entry("t5gemma", "t5gemma text encoder", "2",
           "Gemma Terms of Use", _GEMMA_URL,
           CONDITIONAL, CONDITIONAL, redistribution="conditional", gated=True,
           conditions=_GEMMA_CONDITIONS,
           notes="Encoder inside Stable Audio 3; ship Gemma Notice alongside."),
    _apache("qwen3.5:4b", "qwen3.5:4b", "3.5 4B",
            "https:" + "//ollama" + ".com/library/qwen3.5",
            recommended=True, auto_install=True),
    _apache("qwen3.5:9b", "qwen3.5:9b", "3.5 9B",
            "https:" + "//ollama" + ".com/library/qwen3.5",
            recommended=True, auto_install=True),
    _apache("qwen4:35b-a3b", "qwen4:35b-a3b", "4 35B-A3B",
            _HF + "Qwen/Qwen4-35B-A3B"),
    _apache("qwen4-35b-a3b-ud-iq4-xs", "Qwen4 35B-A3B UD-IQ4_XS GGUF",
            "4 35B-A3B", _HF + "Qwen/Qwen4-35B-A3B",
            notes="Unsloth quant of an Apache-2.0 base; verify quant repo terms."),
    _apache("qwen4-35b-a3b-ud-iq3-xxs", "Qwen4 35B-A3B UD-IQ3_XXS GGUF",
            "4 35B-A3B", _HF + "Qwen/Qwen4-35B-A3B",
            notes="Unsloth quant of an Apache-2.0 base; verify quant repo terms."),
    _apache("qwen3-tts", "Qwen3-TTS", "3",
            _HF + "Qwen/Qwen3-TTS-12Hz-1.7B-Base", recommended=True,
            disclosure="Voice cloning: only clone voices with the speaker's "
                       "consent; disclose synthetic voice where required.",
            notes="Verify exact checkpoint licence; some Qwen releases differ."),
    _mit("ace-step", "ACE-Step 1.5 turbo", "1.5 turbo",
         _HF + "ACE-Music/Ace-Step1.5", kind="model", recommended=True,
         notes="MIT code and weights; bundled Qwen components Apache-2.0."),
    _mit("faster-whisper", "faster-whisper", "1.2.1",
         _GH + "SYSTRAN/faster-whisper",
         recommended=True, auto_install=True),
    _mit("whisper-small-en", "Whisper small.en weights", "small.en",
         _GH + "openai/whisper", kind="model",
         recommended=True, auto_install=True),
    _mit("whisper-small", "Whisper small multilingual weights", "small",
         _GH + "openai/whisper", kind="model", recommended=True,
         notes="Hindi narration verification/WER; small.en cannot verify Hindi."),
    _entry("stable_audio_3_small_sfx", "Stable Audio 3 Small SFX", "3 small",
           "Stability AI Community License",
           "https:" + "//stability" + ".ai/license",
           CONDITIONAL, CONDITIONAL, redistribution="conditional", gated=True,
           threshold="Free commercial use only under US $1M aggregate annual revenue; register with Stability AI",
           conditions="Register with Stability AI before commercial use; display "
                      "'Powered by Stability AI' prominently; ship agreement and "
                      "attribution; above US $1M revenue licence terminates, "
                      "Enterprise licence required. Includes a t5gemma encoder "
                      "under Gemma Terms.",
           notes="Conditional; never auto-install without acceptance."),
    _entry("macos_say", "macOS system voices", "system",
           "Apple macOS terms (system component)",
           "https:" + "//www.apple" + ".com/legal/sla/",
           CONDITIONAL, NOT_ALLOWED, kind="runtime",
           redistribution="not_allowed",
           conditions="macOS SLA: System Voices only while running macOS, for "
                      "personal non-commercial original content. Recording, "
                      "publishing or redistributing in profit, public-sharing or "
                      "commercial contexts is not permitted.",
           notes="Personal preview only; export voice must be Qwen3-TTS or "
                 "another commercial-cleared voice. Never bundle voices."),
    _mit("ollama", "Ollama runtime", "user-installed",
         _GH + "ollama/ollama", kind="runtime",
         notes="Runtime licence does not cover models pulled through it."),
    _mit("llama.cpp", "llama.cpp runtime", "user-installed",
         _GH + "ggml-org/llama.cpp", kind="runtime"),
    _mit("mflux", "mflux runtime", "installed",
         _GH + "filipstrand/mflux", kind="runtime",
         notes="Runtime licence does not cover FLUX weights."),
    _mit("mlx", "MLX framework", "installed", _GH + "ml-explore/mlx"),
    _entry("ffmpeg", "FFmpeg", "system/bundled build",
           "LGPL-2.1-or-later or GPL (depends on build)",
           "https:" + "//ffmpeg" + ".org/legal.html",
           CONDITIONAL, ALLOWED, kind="runtime", redistribution="conditional",
           conditions="Selling Tara with bundled FFmpeg: use an LGPL build without "
                      "GPL-only components (e.g. libx264/libx265) or comply with GPL "
                      "source-offer duties. Verify the exact shipped build.",
           attribution="Include FFmpeg licence texts and notices.",
           notes="Blocker check before sale: record buildconf of shipped build."),
    _entry("tauri", "Tauri", "2", "MIT OR Apache-2.0",
           _GH + "tauri-apps/tauri", ALLOWED, ALLOWED,
           kind="library", redistribution="allowed",
           attribution="Keep licence notices."),
    _mit("react", "React / React DOM", "19", _GH + "facebook/react"),
    _entry("pillow", "Pillow", ">=12.1", "MIT-CMU (HPND)",
           _GH + "python-pillow/Pillow", ALLOWED, ALLOWED,
           kind="library", redistribution="allowed",
           attribution="Keep copyright and licence notice."),
    _entry("certifi", "certifi", ">=2026.11.20", "MPL-2.0",
           _GH + "certifi/python-certifi",
           CONDITIONAL, ALLOWED, kind="library", redistribution="conditional",
           conditions="File-level copyleft: keep certifi source/licence available; "
                      "unmodified use in a sold app is permitted.",
           attribution="Include MPL-2.0 licence text."),
]

_BY_ID = {item["id"]: item for item in REGISTRY}
_ALIASES = {
    "flux2-klein-4b-8bit": "flux2-klein-4b",
    "stable-audio-3-small-sfx": "stable_audio_3_small_sfx",
    "gemma3": "gemma3_12b_it_4bit",
    "gemma4": "ltx25_gemma4",
    "whisper": "whisper-small-en",
    "macos-say": "macos_say",
}


def registry():
    return [dict(item) for item in REGISTRY]


def licence_for(model_id):
    """Registry entry for a model id, or an unknown/restricted entry."""
    key = str(model_id or "").strip()
    key = key.removeprefix("ollama:").removeprefix("llama.cpp:")
    entry = _BY_ID.get(key) or _BY_ID.get(_ALIASES.get(key.lower(), ""))
    if entry:
        return dict(entry)
    return _entry(key or "unknown-model", key or "Unknown model", "",
                  "Unknown", "", UNKNOWN, UNKNOWN,
                  conditions="Licence not verified. Treated as restricted: "
                             "never auto-installed; review the model card and "
                             "licence before any commercial use.",
                  notes="Unknown licence = restricted.")


def badge(entry):
    return BADGES.get(entry.get("commercial_use", UNKNOWN), BADGES[UNKNOWN])


def is_commercial_safe(entry):
    return (entry.get("commercial_use") == ALLOWED
            and entry.get("commercial_outputs") == ALLOWED)


def acceptance_required(entry):
    return not is_commercial_safe(entry) or bool(entry.get("gated"))


def notice_text(entry):
    parts = [f"{entry['name']}: {entry['licence_name']} - {badge(entry)}."]
    outputs = entry.get("commercial_outputs")
    if outputs == ALLOWED:
        parts.append("Commercial/monetised outputs allowed.")
    elif outputs == CONDITIONAL:
        parts.append("Commercial/monetised outputs allowed only under the licence conditions.")
    elif outputs == NOT_ALLOWED:
        parts.append("Commercial/monetised outputs NOT allowed under this licence.")
    else:
        parts.append("Commercial/monetised outputs not verified - treat as not allowed.")
    if entry.get("revenue_threshold"):
        parts.append(entry["revenue_threshold"] + ".")
    if entry.get("conditions"):
        parts.append(entry["conditions"])
    if entry.get("disclosure"):
        parts.append(entry["disclosure"])
    if entry.get("licence_url"):
        parts.append("Licence: " + entry["licence_url"])
    return " ".join(parts)


def licence_hash(entry):
    canonical = {k: entry.get(k, "") for k in (
        "id", "name", "version", "licence_name", "licence_url",
        "commercial_use", "commercial_outputs", "conditions",
        "revenue_threshold", "redistribution", "gated")}
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True).encode("utf-8")).hexdigest()


def _acceptances(settings_data):
    value = settings_data.get("model_licence_acceptances")
    return value if isinstance(value, dict) else {}


def acceptance_state(settings_data, entry):
    record = _acceptances(settings_data).get(entry["id"])
    accepted = bool(record and record.get("licence_hash") == licence_hash(entry))
    return {
        "required": acceptance_required(entry),
        "accepted": accepted,
        "accepted_at": record.get("accepted_at") if record else None,
        "licence_changed": bool(record and not accepted),
    }


def record_acceptance(settings_data, entry, *, now=None):
    record = {
        "model_id": entry["id"],
        "licence_name": entry["licence_name"],
        "licence_hash": licence_hash(entry),
        "accepted_at": now if now is not None else time.time(),
    }
    settings_data.setdefault("model_licence_acceptances", {})[entry["id"]] = record
    return record


def require_acceptance(settings_data, model_id):
    """Entry if usable; raise with the notice if acceptance is missing."""
    entry = licence_for(model_id)
    state = acceptance_state(settings_data, entry)
    if state["required"] and not state["accepted"]:
        reason = ("licence changed since acceptance; review and accept again"
                  if state["licence_changed"]
                  else "review and accept the licence first")
        raise ValueError(f"{entry['name']}: {reason}. {notice_text(entry)}")
    return entry


def commercial_safe_defaults():
    """Recommended/default models: commercial-safe only, by construction."""
    return [dict(item) for item in REGISTRY
            if item["recommended"] and is_commercial_safe(item)]


def classify_licence_name(name):
    text = str(name or "").strip().lower()
    if not text:
        return UNKNOWN
    if any(token in text for token in (
            "non-commercial", "noncommercial", "research", "cc-by-nc",
            "cc by-nc", "no-commercial")):
        return NOT_ALLOWED
    if any(token in text for token in (
            "apache", "mit", "bsd", "cc0", "unlicense", "zlib", "mpl")):
        return ALLOWED
    if any(token in text for token in (
            "community", "gemma", "stability", "ltx", "llama", "openrail",
            "creativeml", "gpl", "lgpl")):
        return CONDITIONAL
    return UNKNOWN


def detect_licence_from_path(path):
    """Detect a licence from a local model folder (LICENSE/README/config)."""
    root = Path(str(path)).expanduser()
    if not root.exists():
        return None
    candidates = []
    if root.is_dir():
        for pattern in ("LICENSE*", "LICENCE*", "COPYING*", "NOTICE*"):
            candidates.extend(sorted(root.glob(pattern)))
        candidates.extend([root / "README.md", root / "config.json",
                           root / "model_index.json"])
    else:
        candidates = [root]
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            text = candidate.read_text(encoding="utf-8", errors="ignore")[:20000]
        except OSError:
            continue
        match = re.search(r"(?im)^\s*license\s*:\s*([A-Za-z0-9 ._+\-/]+)\s*$", text)
        if match:
            name = match.group(1).strip()
            return {"licence_name": name, "source": str(candidate),
                    "commercial_use": classify_licence_name(name)}
        lowered = text.lower()
        for marker, name in (
                ("apache license", "Apache License 2.0"),
                ("mit license", "MIT License"),
                ("non-commercial", "Non-commercial licence (see file)"),
                ("gemma terms", "Gemma Terms of Use"),
                ("community license", "Community licence (see file)"),
                ("gnu general public license", "GPL (see file)"),
                ("mozilla public license", "MPL-2.0")):
            if marker in lowered:
                return {"licence_name": name, "source": str(candidate),
                        "commercial_use": classify_licence_name(name)}
    return None


def register_byom(settings_data, data):
    """Register a bring-your-own model with licence notice + acceptance.

    Source is a local path, URL, or Hugging Face id. Licence is detected
    from local files where present; otherwise the user must declare it.
    Nothing is downloaded here, and restricted models are never
    auto-installed: registration records the user's own model + acceptance.
    """
    if not isinstance(data, dict):
        raise ValueError("Provide the model source and licence details.")
    source = str(data.get("source") or "").strip()
    if not source:
        raise ValueError("Provide a local model path, URL, or Hugging Face model id.")
    name = str(data.get("name") or "").strip() or source.rstrip("/").rsplit("/", 1)[-1]
    model_id = "byom:" + re.sub(r"[^A-Za-z0-9_.-]+", "-", name.lower()).strip("-")
    detected = None
    if not re.match(r"https?://", source):
        detected = detect_licence_from_path(source)
    declared_name = str(data.get("licence_name") or "").strip()
    licence_name = declared_name or (detected or {}).get("licence_name", "")
    if not licence_name and data.get("confirm_unknown_licence") is not True:
        return {
            "registered": False, "needs_declaration": True, "model_id": model_id,
            "message": "Tara could not detect a licence for this model. Declare the "
                       "licence name and URL from its model card, or confirm that the "
                       "licence is unknown (treated as restricted, non-commercial).",
        }
    licence_name = licence_name or "Unknown"
    commercial = classify_licence_name(licence_name)
    declared_use = str(data.get("commercial_use") or "").strip().lower()
    if declared_use in {ALLOWED, CONDITIONAL, NOT_ALLOWED, UNKNOWN}:
        order = {ALLOWED: 0, CONDITIONAL: 1, UNKNOWN: 2, NOT_ALLOWED: 3}
        if order[declared_use] > order[commercial]:
            commercial = declared_use
    entry = _entry(
        model_id, name, str(data.get("version") or ""), licence_name,
        str(data.get("licence_url") or "").strip(), commercial, commercial,
        conditions=str(data.get("conditions") or "").strip()
        or ("User-brought model. Licence declared/detected at registration; "
            "verify against the model card before commercial use."),
        gated=bool(data.get("gated")),
        notes=f"BYOM source: {source}" + (
            f"; licence detected from {detected['source']}" if detected
            else "; licence user-declared"),
    )
    entry["source"] = source
    entry["byom"] = True
    if acceptance_required(entry) and data.get("accepted_terms") is not True:
        return {
            "registered": False, "needs_acceptance": True, "model_id": model_id,
            "licence": public_entry(settings_data, entry),
            "message": "Review the licence notice and accept before registering "
                       "this model. " + notice_text(entry),
        }
    models = settings_data.setdefault("byom_models", [])
    models[:] = [item for item in models if item.get("id") != model_id]
    models.append(entry)
    if acceptance_required(entry):
        record_acceptance(settings_data, entry)
    return {"registered": True, "model_id": model_id,
            "licence": public_entry(settings_data, entry),
            "message": f"{name} registered. {notice_text(entry)}"}


def byom_models(settings_data):
    value = settings_data.get("byom_models")
    if not isinstance(value, list):
        return []
    return [dict(item) for item in value if isinstance(item, dict)]


def public_entry(settings_data, entry):
    result = dict(entry)
    result["badge"] = badge(entry)
    result["commercial_safe"] = is_commercial_safe(entry)
    result["notice"] = notice_text(entry)
    result["acceptance"] = acceptance_state(settings_data, entry)
    return result


def licence_catalog(settings_data):
    entries = registry() + byom_models(settings_data)
    return {
        "checked_date": CHECKED_DATE,
        "disclaimer": "Licence summary for product decisions, not legal advice. "
                      "Verify each model card and licence before commercial use.",
        "models": [public_entry(settings_data, entry) for entry in entries],
        "commercial_safe_defaults": [item["id"] for item in commercial_safe_defaults()],
    }
