"""Generic visual-quality rules across unrelated briefs/scenes."""
import sys
import unittest
from pathlib import Path

try:
    from tara.visual_quality import (  # noqa: E402
        camera_filter, review_contradictions, camera_plan, export_dimensions, exposure_filter,
        fit_schedule, named_props, physics_direction, schedule_lines,
        validate_intervals,
    )
except ImportError:  # standalone checkout used while developing the fix
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from visual_quality import (  # noqa: E402,F401
        camera_filter, review_contradictions, camera_plan, export_dimensions, exposure_filter,
        fit_schedule, named_props, physics_direction, schedule_lines,
        validate_intervals,
    )
if False:
    from visual_quality import (  # noqa: E402
    camera_filter, camera_plan, export_dimensions, exposure_filter,
    named_props, physics_direction, schedule_lines, validate_intervals,
)

BEDROOM_SONG = {
    "location": "bedroom", "camera": "Medium shot",
    "action": "A child sings by the window holding a ball while rain "
              "falls outside; then sunshine arrives.",
    "props": ["ball"],
}
KITCHEN = {
    "location": "kitchen", "camera": "Wide establishing shot",
    "action": "A cook pours water from a jug into a pot on the counter "
              "and opens the cupboard door.",
    "props": ["jug", "pot"],
}
GARDEN = {
    "location": "garden", "camera": "Tracking shot",
    "action": "A dog runs across wet grass in the rain chasing a stick.",
    "props": ["stick"],
}
WORKSHOP = {
    "location": "workshop", "camera": "Close-up",
    "action": "Hands tighten a bolt with a wrench beside a closed door.",
    "props": ["wrench", "bolt"],
}
NIGHT_STREET = {
    "location": "street at night", "camera": "Pan right",
    "action": "A cyclist rides under street lamps in light snow.",
    "props": ["bicycle"],
}



class VisualQualityTests(unittest.TestCase):
    def test_single_instance_props_everywhere(self):
        for shot in (BEDROOM_SONG, KITCHEN, GARDEN, WORKSHOP):
            text = physics_direction(shot, speaking=True)
            for prop in named_props(shot):
                assert f"exactly one {prop}" in text
            assert "no second copy" in text


    def test_weather_boundary_only_when_interior_and_dry(self):
        bedroom = physics_direction(BEDROOM_SONG)
        assert "Weather stays outside" in bedroom
        assert "interior stays dry" in bedroom
        # Kitchen brief itself puts liquid indoors: no dry-room rule.
        assert "interior stays dry" not in physics_direction(KITCHEN)
        # Outdoor rain is allowed outdoors.
        garden = physics_direction(GARDEN)
        assert "interior stays dry" not in garden
        assert "outdoor surfaces" in garden
        # Clearing weather: no new water during sunshine.
        assert "no new water appears" in bedroom


    def test_openable_state_machine(self):
        # Nobody opens the bedroom window/door: stays closed, no swinging.
        bedroom = physics_direction(BEDROOM_SONG)
        assert "stays closed and still" in bedroom
        # Kitchen action opens the cupboard: once, one direction, by hand.
        kitchen = physics_direction(KITCHEN)
        assert "opened once, in one direction only" in kitchen
        assert "never opens the opposite way" in kitchen
        # Workshop door never opened in action.
        assert "stays closed" in physics_direction(WORKSHOP)


    def test_hand_anatomy_and_prop_contact(self):
        from tara.visual_quality import VISUAL_CHECKS, review_instruction
        assert "hand_anatomy" in VISUAL_CHECKS
        assert "prop_contact" in VISUAL_CHECKS
        assert "location_continuity" in VISUAL_CHECKS
        for shot in (BEDROOM_SONG, KITCHEN, GARDEN, WORKSHOP):
            text = physics_direction(shot)
            assert "exactly two arms" in text
            assert "five separate fingers" in text
            assert "visibly wraps" in text
            review = review_instruction(shot)
            assert "extra or missing arms or hands" in review
            assert "missing, merged or extra fingers" in review
            assert "no hand visibly grips" in review
            assert "houses differing from the location reference" in review
            assert "changed building count" in review

    def test_gravity_and_contact(self):
        for shot in (BEDROOM_SONG, KITCHEN, GARDEN, WORKSHOP, NIGHT_STREET):
            text = physics_direction(shot)
            assert "gravity and contact" in text
            assert "stick to walls" in text


    def test_room_detail_and_exposure(self):
        assert "fully dressed" in physics_direction(BEDROOM_SONG)
        assert "Bright, even, readable exposure" in physics_direction(KITCHEN)
        night = physics_direction(NIGHT_STREET)
        assert "Bright, even" not in night  # night brief keeps night mood


    def test_camera_plan_and_face_framing(self):
        assert camera_plan(BEDROOM_SONG, speaking=True)["movement"] == "push_in"
        assert camera_plan(BEDROOM_SONG, speaking=True)["subject_fraction"] >= 0.62
        assert camera_plan(GARDEN)["movement"] == "track"
        assert camera_plan(NIGHT_STREET)["movement"] == "pan_right"
        assert camera_plan(WORKSHOP)["subject_fraction"] == 0.85
        # Speaking overrides a wide frame so the face stays readable.
        wide_speaking = camera_plan(KITCHEN, speaking=True)
        assert wide_speaking["subject_fraction"] >= 0.62


    def test_camera_filter_executes_movement(self):
        for movement in ("push_in", "pull_back", "pan_left", "pan_right", "track"):
            filt = camera_filter({"movement": movement}, 576, 1024, 4.0)
            assert "crop=576:1024" in filt
            assert "t/4.000" in filt  # time-varying: real movement, not prose
        static = camera_filter({"movement": "static"}, 576, 1024, 4.0)
        assert "crop" not in static


    def test_exposure_correction(self):
        assert exposure_filter(96) != ""       # dark room lifted
        assert exposure_filter(122) == ""      # already readable
        assert exposure_filter(200) != ""      # blown out pulled down
        assert exposure_filter(70, night=True) == ""   # night mood kept
        assert exposure_filter(25, night=True) != ""   # crushed black lifted
        assert exposure_filter(None) == ""


    def test_export_upscale_within_reason(self):
        assert export_dimensions(576, 1024) == (720, 1280)
        assert export_dimensions(1024, 576) == (1280, 720)
        assert export_dimensions(448, 768)[0] == 560


    def test_song_lines_never_overlap(self):
        cues = [{"time_seconds": t} for t in (1.5, 4.5, 7.5, 11.0)]
        clips = [{"begin": 0.25, "end": 2.9}] * 4
        placed = schedule_lines(cues, clips, 16.0, beat_seconds=60 / 110)
        intervals = [(b, e) for _p, b, e in placed]
        assert validate_intervals(intervals, min_gap=0.35) == []
        assert intervals[-1][1] <= 16.0


    def test_song_lines_fail_clearly_instead_of_overlapping(self):
        cues = [{"time_seconds": 0}, {"time_seconds": 1.0}]
        clips = [{"begin": 0, "end": 3.0}] * 2
        try:
            schedule_lines(cues, clips, 4.0)
        except ValueError as exc:
            assert "not overlapped" in str(exc)
        else:
            raise AssertionError("overlapping schedule was accepted")


    def test_dialogue_lines_keep_phrase_gap(self):
        cues = [{"time_seconds": 0}, {"time_seconds": 0.5},
                {"time_seconds": 1.0}]
        clips = [{"begin": 0, "end": 1.8}] * 3
        placed = schedule_lines(cues, clips, 10.0, min_gap=0.30)
        intervals = [(b, e) for _p, b, e in placed]
        assert validate_intervals(intervals, min_gap=0.30) == []


    def test_tempo_fit_instead_of_overlap(self):
        cues = [{"time_seconds": t} for t in (1.5, 4.5, 7.5, 11.0)]
        clips = [{"begin": 0.25, "end": 3.8}] * 4
        placed, tempo = fit_schedule(cues, clips, 16.0,
                                     beat_seconds=60 / 110)
        assert 1.0 < tempo <= 1.25
        intervals = [(b, e) for _p, b, e in placed]
        assert validate_intervals(intervals, min_gap=0.35) == []
        assert intervals[-1][1] <= 16.0


    def test_review_contradiction_overrides_pass(self):
        self.assertTrue(review_contradictions(
            "holding a ball; another identical ball rests on the bed"))
        self.assertTrue(review_contradictions(
            "water splashing inside the room near the table"))
        self.assertEqual(review_contradictions(
            "exactly one ball, no duplicate, interior dry, "
            "no garbled text, door closed"), [])


    def test_environment_expansion_and_boundaries(self):
        try:
            from tara.prompt_quality import extract_environment
        except ImportError:
            from prompt_quality import extract_environment
        env = extract_environment(
            "A boy in his bedroom holding a red ball, rain outside, "
            "garden beyond the window", [],
            "bedroom window garden ball")
        for word in ("bed", "rug", "wardrobe", "outside, beyond the "
                     "window glass", "interior", "dry",
                     "camera moves", "exactly one ball"):
            self.assertIn(word, env)
        self.assertNotIn("fixed in every shot", env)
        self.assertNotIn("rainy room", env)
        kitchen = extract_environment("A cook in a kitchen", [],
                                      "kitchen")
        for word in ("counter", "stove", "sink"):
            self.assertIn(word, kitchen)


    def test_apparel_text_vs_caption_layout(self):
        try:
            from tara.video_text_check import (requested_apparel_text,
                                               _allowed_apparel_detection)
        except ImportError:
            import types, sys
            for name in ("tara", "tara.atomic_io", "tara.config"):
                sys.modules.setdefault(name, types.ModuleType(name))
            sys.modules["tara.atomic_io"].atomic_write_json = lambda *a, **k: None
            sys.modules["tara.config"].DATA_DIR = Path("/tmp")
            from video_text_check import (requested_apparel_text,
                                          _allowed_apparel_detection)
        manifest = {"character_profiles": [{
            "identity_fields": {"clothing": "navy/yellow ENJOY shirt, "
                                             "red shorts"}}]}
        self.assertIn("ENJOY", requested_apparel_text(manifest))
        self.assertIn("ENJOY", requested_apparel_text(
            {"manifest": manifest}))
        torso = {"text": "ENJOY", "box": {"x": 0.4, "y": 0.45,
                                          "width": 0.2, "height": 0.06}}
        self.assertEqual(_allowed_apparel_detection(torso, ("ENJOY",)),
                         "ENJOY")
        caption = {"text": "ENJOY", "box": {"x": 0.19, "y": 0.68,
                                            "width": 0.6,
                                            "height": 0.04}}
        self.assertIsNone(_allowed_apparel_detection(caption,
                                                     ("ENJOY",)))
        garbled = {"text": "Kep Shiw", "box": {"x": 0.19, "y": 0.27,
                                               "width": 0.6,
                                               "height": 0.04}}
        self.assertIsNone(_allowed_apparel_detection(garbled,
                                                     ("ENJOY",)))


    def test_world_constraints_environment_sections(self):
        from tara.scene_world import world_constraints
        shot = {"scene_id": "scene-1", "location": "bedroom",
                "action": "A child sings a nursery rhyme by the window "
                          "holding a ball while rain falls outside.",
                "characters": ["A"], "props": ["ball"],
                "environment": "bedroom"}
        manifest = {"brief": "nursery rhyme song",
                    "story_plan": {"environments": [{
                        "scene_id": "scene-1",
                        "description": "bedroom with bed and window"}]}}
        text = world_constraints(shot, manifest)
        self.assertIn("ENVIRONMENT: bedroom with bed", text)
        self.assertIn("CINEMATIC CONTINUITY", text)
        self.assertIn("PERFORMANCE", text)
        self.assertNotIn("fixed in every shot", text)

    def test_location_design_has_no_cast_or_action(self):
        from tara.video_production import location_design_description
        text = location_design_description(
            "A bedroom with a bed, wardrobe and window. "
            "Krish stands in the middle holding a red ball. "
            "He looks sad while singing. The door is on the right wall.",
            ["Krish"])
        self.assertIn("bedroom with a bed", text)
        self.assertIn("door is on the right wall", text)
        self.assertNotIn("Krish", text)
        self.assertNotIn("holding", text)

    def test_staging_props_dedupe_and_drop_architecture(self):
        from tara.video_production import clean_staging_props
        props = clean_staging_props([
            {"name": "Ball"}, {"name": "red ball"},
            {"name": "Window"}, {"name": "wooden table"}])
        self.assertEqual([p["name"] for p in props],
                         ["wooden table", "red ball"])

    def test_prop_registry_one_canonical_across_scenes(self):
        from tara.video_production import PropDesignRegistry
        registry = PropDesignRegistry()
        # Less specific name first, specific name in a later scene.
        self.assertEqual(registry.register("id-ball", "Ball"),
                         ("id-ball", None, True))
        self.assertEqual(registry.register("id-red", "red ball"),
                         ("id-red", "id-ball", True))
        self.assertEqual(registry.resolve("id-ball"), "id-red")
        # A later generic mention aliases to the canonical design.
        self.assertEqual(registry.register("id-ball2", "ball"),
                         ("id-red", None, False))
        # Different objects stay separate.
        self.assertEqual(registry.register("id-table", "small table"),
                         ("id-table", None, True))


if __name__ == '__main__':
    unittest.main()


class WeatherAndColourReviewTests(unittest.TestCase):
    def test_overcast_shot_has_no_sunshine(self):
        from tara.visual_quality import weather_state_direction
        text = weather_state_direction(
            {"lighting": "Soft diffused daylight through the cloud cover"})
        self.assertIn("no blue sky", text)
        self.assertIn("interior", text)
        sunny = weather_state_direction(
            {"lighting": "Warm sunlight spreads through the windows"})
        self.assertIn("cleared", sunny)

    def test_wrong_prop_colour_contradicts_pass(self):
        from tara.visual_quality import review_contradictions
        instruction = "more than one copy of red ball, wardrobe (including one held)"
        self.assertTrue(review_contradictions(
            "holding exactly one blue ball", instruction))
        self.assertTrue(review_contradictions(
            "holding a single multicolored ball", instruction))
        self.assertEqual(review_contradictions(
            "holding exactly one red ball, rain outside only", instruction), [])
