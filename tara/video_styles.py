"""Visual direction shared by planning, saved projects and local rendering."""

VIDEO_STYLES = {
    "cinematic_cartoon_3d": (
        "Cinematic Cartoon 3D Animation",
        "Create a cinematic 3D cartoon world. Use deliberately exaggerated silhouettes, expressive faces, "
        "playful proportions, rounded shapes, readable poses and appealing squash and stretch. "
        "Design every plant, animal, building, vehicle, prop, cloud and celestial object in the same "
        "coherent cartoon language. Use polished materials, dimensional lighting, soft contact shadows "
        "and composed camera movement. Avoid photographic realism and flat 2D artwork."
    ),
    "cinematic_stylized_3d": (
        "Cinematic Stylized 3D Animation",
        "Create a polished cinematic stylized 3D world. Use expressive designed characters, art directed "
        "shapes, refined textures and believable dimensional movement. Give every plant, animal, building, "
        "vehicle, prop, sky, cloud and celestial object a cohesive stylized design. Use motivated cinematic "
        "lighting, realistic light falloff, soft shadows, atmospheric depth and deliberate framing. "
        "Keep the world visibly animated rather than live action."
    ),
    "photorealistic_3d": (
        "Photorealistic 3D Animation",
        "Make the rendered scene look like high quality live action camera footage. Use natural proportions, "
        "physically plausible skin, hair, fabric, foliage, architecture, animals, vehicles and props, "
        "realistic scale and motion, natural skies and atmospheric perspective. Match real light sources, "
        "contact shadows, reflections, exposure, depth of field and restrained camera motion. "
        "Avoid cartoon exaggeration, toy surfaces and illustrated scenery."
    ),
}
DEFAULT_VIDEO_STYLE = "cinematic_stylized_3d"


def video_style(value=None):
    if value is None or value == "":
        return DEFAULT_VIDEO_STYLE
    if not isinstance(value, str) or value not in VIDEO_STYLES:
        raise ValueError("Choose a supported video visual style.")
    return value


def style_direction(value=None):
    name, direction = VIDEO_STYLES[video_style(value)]
    return (f"Visual style: {name}. {direction} Apply this consistently to every visible element in every shot. "
            "The selected style controls the rendering of reference identities, clothing, environments and props; "
            "preserve their recognizable design while adapting their materials and depiction to this style.")
