"""Resolve generated character portraits separately from source references."""


def character_image_id(profile, media):
    explicit = profile.get("character_image_id")
    if explicit:
        item = media.get(str(explicit))
        if item and item.get("kind") == "image":
            return str(explicit)
    # Older profiles mixed generated portraits and uploaded sources in one list.
    for image_id in profile.get("reference_images") or []:
        item = media.get(str(image_id))
        if item and item.get("kind") == "image" and item.get("source") == "generated":
            return str(image_id)
    return ""


def character_image_references(profile, media):
    portrait = character_image_id(profile, media)
    return list(dict.fromkeys([*([portrait] if portrait else []), *(profile.get("reference_images") or [])]))
