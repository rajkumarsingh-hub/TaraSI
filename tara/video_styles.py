"""Visual direction shared by planning, saved projects and local rendering."""

VIDEO_STYLES = {
    "cinematic_cartoon_3d": (
        "Cartoon 3D",
        "Create high quality polished Cartoon 3D imagery and animation. Use appealing sculpted geometry, "
        "deliberately exaggerated silhouettes, expressive faces, playful proportions, rounded shapes, "
        "readable poses and controlled squash and stretch. Design every plant, animal, building, vehicle, "
        "prop, cloud and celestial object in the same coherent cartoon design language. Use refined "
        "materials, rich coordinated colors, dimensional lighting, soft contact shadows and fluid motion. "
        "Avoid photographic realism and flat 2D artwork."
    ),
    "cinematic_stylized_3d": (
        "Cinematic Stylized 3D",
        "Create high quality polished Cinematic Stylized 3D imagery and animation. Use expressive designed "
        "characters, art directed sculpted shapes, refined textures and believable dimensional movement. "
        "Give every plant, animal, building, vehicle, prop, sky, cloud and celestial object a cohesive "
        "stylized design. Use motivated cinematic lighting, realistic light falloff, soft shadows, "
        "atmospheric depth, coordinated colors and deliberate framing. Keep the whole world visibly "
        "stylized 3D animation rather than live action."
    ),
    "photorealistic_3d": (
        "Photorealistic 3D",
        "Create high quality polished Photorealistic 3D renders and animation with the appearance of "
        "high quality live action camera footage. Use natural proportions, physically plausible skin, "
        "hair, fabric, foliage, architecture, animals, vehicles and props, realistic scale and motion, "
        "natural skies and atmospheric perspective. Match real light sources, contact shadows, "
        "reflections, exposure, depth of field and restrained camera motion. "
        "Avoid cartoon exaggeration, toy surfaces and illustrated scenery."
    ),
}
VIDEO_STYLES.update({
    "claymation": ("Claymation", "Hand sculpted clay figures and sets, tactile fingerprints, stop motion poses, matte clay surfaces and miniature lighting."),
    "comic_book": ("Comic book", "Bold ink contours, graphic shadows, halftone shading, vivid limited colors and expressive comic illustration. One single full-frame illustration only: absolutely no panels, panel borders, speech bubbles, thought bubbles, captions, lettering, signage or labels. Characters are not speaking to camera; natural closed or gently expressive mouths."),
    "stick_figure": ("Stick figure animation", "Polished stick-figure story animation in a proportionate illustrated world: detailed houses, trees and scenery, expressive characters, meaningful walk and gesture animation, narration only."),
    "line_art": ("Line art animation", "Clean hand drawn outlines, restrained monochrome line work, minimal shading and coherent illustrated forms. Animate contours and poses consistently."),
    "animated_explainer": ("Animated explainer", "Clear designed illustrations, simple geometric shapes, coordinated colors, visual metaphors and smoothly animated diagrams. Keep the composition readable without generated lettering."),
    "culinary_stylized_3d": (
        "Culinary · Stylized 3D",
        "Create a polished high quality Cinematic Stylized 3D cooking animation with an expressive consistent chef, appealing "
        "food shapes, detailed ingredients, believable utensils and fluid hand movements. Use a coherent "
        "designed kitchen, warm cinematic lighting, close views of preparation and appetizing finished food."
    ),
    "culinary_photorealistic_3d": (
        "Culinary · Photorealistic 3D",
        "Create polished high quality Photorealistic 3D cooking animation with a consistent lifelike chef, "
        "physically plausible hands, ingredients, utensils and food textures. Use a realistic kitchen, "
        "motivated cinematic lighting, close views of preparation, natural motion and appetizing finished food."
    ),
})
DEFAULT_VIDEO_STYLE = "cinematic_stylized_3d"

# Keep saved values and UI controls stable while sending the full category to models.
STYLE_CATEGORIES = {"cartoon": "cinematic_cartoon_3d", "cinematic": "cinematic_stylized_3d",
                    "realistic": "photorealistic_3d", "comic": "comic_book"}


def video_style(value=None):
    value = STYLE_CATEGORIES.get(value, value) if isinstance(value, str) else value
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
