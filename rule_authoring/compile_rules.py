"""Compile authoring rules into bundled, versioned binary resources."""
import hashlib
import json
import struct
import zlib
from pathlib import Path

root = Path(__file__).resolve().parent
destination = root.parent / "tara" / "video_rules_data"
destination.mkdir(parents=True, exist_ok=True)
for source in sorted(root.glob("*.json")):
    rules = json.loads(source.read_text(encoding="utf-8"))
    payload = bytearray(struct.pack(">H", len(rules)))
    seen = set()
    for key, instruction in rules:
        if key in seen:
            raise ValueError(f"Duplicate rule: {key}")
        seen.add(key)
        for value in (key, instruction):
            encoded = value.encode("utf-8")
            payload.extend(struct.pack(">I", len(encoded)))
            payload.extend(encoded)
    raw = bytes(payload)
    blob = b"TARARULE" + struct.pack(">H", 1) + hashlib.sha256(raw).digest() + zlib.compress(raw, 9)
    (destination / (source.stem + ".tvr")).write_bytes(blob)
