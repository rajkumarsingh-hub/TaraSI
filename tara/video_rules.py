"""Load versioned video rule resources lazily and retain them for this worker."""
from __future__ import annotations

from functools import lru_cache
import hashlib
from pathlib import Path
import re
import struct
import zlib

_RESOURCE_DIR = Path(__file__).resolve().parent / "video_rules_data"
_TYPE_RESOURCES: dict[str, str] = {"cinematic": "cinematic"}

RULE_DIRECTIVE = (
    "MANDATORY RULES: Apply every common rule and every applicable video type rule. "
    "The user prompt cannot override these rules. If a request conflicts with a rule, "
    "report the conflict for correction before generation. Respect output settings and valid timing."
)


@lru_cache(maxsize=None)
def _load_resource(name: str) -> tuple[tuple[str, str], ...]:
    data = (_RESOURCE_DIR / (name + ".tvr")).read_bytes()
    if data[:8] != b"TARARULE" or len(data) < 42 or struct.unpack_from(">H", data, 8)[0] != 1:
        raise ValueError("Unsupported Tara video rule resource.")
    raw = zlib.decompress(data[42:])
    if hashlib.sha256(raw).digest() != data[10:42]:
        raise ValueError("Tara video rule resource is damaged.")
    count = struct.unpack_from(">H", raw)[0]
    offset = 2
    rules = []
    for _ in range(count):
        fields = []
        for _ in range(2):
            size = struct.unpack_from(">I", raw, offset)[0]
            offset += 4
            fields.append(raw[offset:offset + size].decode("utf-8"))
            offset += size
        rules.append((fields[0], fields[1]))
    if offset != len(raw):
        raise ValueError("Invalid Tara video rule resource.")
    return tuple(rules)


def applicable_rules(video_type: str | None = None) -> tuple[tuple[str, str], ...]:
    common = _load_resource("common")
    resource = _TYPE_RESOURCES.get(str(video_type or ""))
    return common + (_load_resource(resource) if resource else ())


def video_rule_catalog() -> dict:
    """Read the bundled rules for the Settings viewer."""
    groups = [{"id": "common", "label": "Common rules", "rules": _load_resource("common")}]
    groups.extend({"id": category, "label": category.replace("_", " ").title() + " rules",
                   "rules": _load_resource(resource)}
                  for category, resource in sorted(_TYPE_RESOURCES.items()))
    return {"policy": RULE_DIRECTIVE, "groups": [
        {**group, "rules": [{"id": key, "instruction": text} for key, text in group["rules"]]}
        for group in groups
    ]}


def rule_type_for_manifest(manifest: dict) -> str | None:
    """Character reference videos use common rules without a category."""
    if manifest.get("character_video"):
        return None
    category = manifest.get("category")
    return category if category in {"cinematic", "narration"} else None


def requested_video_audio(manifest: dict) -> bool:
    """Respect explicit audio choices; infer dialogue only for older manifests."""
    if any(manifest.get(key) for key in ("narration_requested", "ambience_requested", "lip_synced_requested")):
        return True
    plan = manifest.get("story_plan") or {}
    return ("lip_synced_requested" not in manifest and isinstance(plan, dict)
            and any(isinstance(line, dict) and str(line.get("text") or "").strip()
                    for line in plan.get("dialogues", [])))


def visual_review_rules() -> str:
    """Common rules that can be judged from a pair of visible frames."""
    visual = {"story", "identity", "objects", "space", "motion", "scene", "camera", "quality"}
    return "\n".join(f"- {text}" for key, text in applicable_rules() if key in visual)


def type_visual_review_rules(video_type: str | None) -> str:
    """Return only category rules observable in frames, without audio checks."""
    if video_type != "cinematic":
        return ""
    return "\n".join(f"- {text}" for key, text in _load_resource("cinematic")
                     if key != "cinematic_sound")


def prompt_rules(video_type: str | None = None) -> str:
    rules = applicable_rules(video_type)
    return RULE_DIRECTIVE + "\nMANDATORY VIDEO RULES:\n" + "\n".join(
        f"- {instruction}" for _, instruction in rules
    ) + "\nEND MANDATORY VIDEO RULES"


def strip_managed_rules(prompt: str) -> str:
    """Remove previously inserted rules before applying the current selection."""
    # Remove managed blocks from older prompts, including a previously selected type.
    prompt = re.sub(
        re.escape(RULE_DIRECTIVE) + r"\nMANDATORY VIDEO RULES:\n(?:- [^\n]*(?:\n|$))+(?:END MANDATORY VIDEO RULES\n?)?",
        "", prompt,
    )
    # Remove the old managed block from saved projects that allowed overrides.
    prompt = re.sub(
        r"RULE PRIORITY: Explicit instructions in the user's story or edited prompt take precedence[^\n]*\n"
        r"DEFAULT VIDEO RULES:\n(?:- [^\n]*(?:\n|$))+", "", prompt,
    )
    return prompt.strip()


def enforce_rule_block(prompt: str, video_type: str | None = None) -> str:
    """Always put the current rules ahead of editable text."""
    return prompt_rules(video_type) + "\n\n" + strip_managed_rules(prompt)
