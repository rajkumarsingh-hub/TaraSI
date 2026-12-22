"""Sample the visible skin color of a character reference on this Mac."""
from pathlib import Path
import re
import subprocess
import sys


def reference_skin_tone(media, profile):
    from tara.character_assets import character_image_id
    uploaded = next((str(i) for i in profile.get("reference_images", [])
                     if (media.get(str(i)) or {}).get("source") == "uploaded"), "")
    if uploaded and (located := media.locate(uploaded)):
        tone = sample_skin_tone(located[0])
        if tone:
            return tone
    video_id = profile.get("reference_video")
    if video_id and profile.get("reference_inference", "both") != "audio":
        from tara.character_references import reference_path
        frame = reference_path(video_id, "frame.png")
        if frame.is_file():
            return sample_skin_tone(frame)
    image_id = uploaded or character_image_id(profile, media)
    if not image_id or (located := media.locate(image_id)) is None:
        return ""
    return sample_skin_tone(located[0])


def sample_skin_tone(path):
    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    binary = root / "tara_tools" / "tara-skin-tone"
    if not binary.is_file():
        binary = root / "src-tauri" / "binaries" / "tara-skin-tone"
    try:
        result = subprocess.run([str(binary), str(path)], capture_output=True, text=True,
                                timeout=30, check=True).stdout.strip()
        return result if re.fullmatch(r"#[0-9A-Fa-f]{6}", result) else ""
    except (OSError, subprocess.SubprocessError):
        return ""
