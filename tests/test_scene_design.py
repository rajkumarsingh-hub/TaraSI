"""Scene design library + prompt makeup + character safety (batch A).

Generic briefs only: no story, character or rhyme specifics.  Covers
place detection/design, weather boundaries, closed cast, camera
movement, character prompt makeup, cache traversal, render ladder,
clean-frame negative prompts, the direct LTX per-shot contract and
full-take song interval validation.
"""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tara.character_video as cv
from tara.scene_design import (PLACES, detect_place,
                               place_design_direction, standard_objects)


class PlaceDetectionTests(unittest.TestCase):
    def test_detection_for_generic_briefs(self):
        cases = {
            "A child sings a verse in a bedroom while rain falls "
            "outside the window": "bedroom",
            "A farmer walks down a village lane at dawn": "village",
            "She crosses a city street near the shops": "city_street",
            "A visitor stands quietly in a temple courtyard": "temple",
            "A visitor stands quietly in a mosque courtyard": "mosque",
            "A visitor sits in a church aisle": "church",
            "A visitor stands in a gurudwara hall": "gurudwara",
            "Children arrive at the school entrance": "school",
            "He buys fruit in the market square": "market",
            "She waits on the railway station platform": "station",
            "Workers walk along the farm field path": "farm",
            "They walk along the beach shore": "beach",
            "A quiet place of worship with a courtyard":
                "place_of_worship",
            "Rain on the balcony railing": "balcony",
            "A desk in the study by the window": "study",
            "Dinner in the dining room": "dining_room",
            "Toys in the playroom": "playroom",
            "A bed in the clinic": "hospital",
            "Chairs on the veranda": "courtyard",
        }
        for text, expected in cases.items():
            spec = detect_place(text)
            self.assertIsNotNone(spec, text)
            self.assertEqual(spec.id, expected, text)

    def test_longest_alias_and_no_place(self):
        self.assertEqual(detect_place("in the living room").id,
                         "living_room")
        self.assertEqual(detect_place("a semi-urban neighbourhood").id,
                         "semi_urban_neighbourhood")
        self.assertIsNone(detect_place("something happens somewhere"))
        self.assertEqual(place_design_direction("somewhere"), "")

    def test_every_place_has_a_complete_design(self):
        for spec in PLACES.values():
            self.assertIn(spec.kind, {"indoor", "semi_open", "outdoor"})
            self.assertTrue(spec.anchors, spec.id)
            self.assertTrue(spec.objects, spec.id)
            self.assertTrue(spec.lighting, spec.id)
            self.assertTrue(spec.camera, spec.id)
            direction = place_design_direction(spec)
            self.assertIn("readable face", direction, spec.id)
            self.assertIn("count-stable", direction, spec.id)
            self.assertEqual(standard_objects(spec), spec.objects)

    def test_weather_boundary_by_kind(self):
        indoor = place_design_direction("bedroom in the rain")
        self.assertIn("interior stays dry", indoor)
        self.assertIn("beyond closed windows", indoor)
        semi = place_design_direction("balcony in the rain")
        self.assertIn("covered area stays dry", semi)
        self.assertIn("drip line", semi)
        outdoor = place_design_direction("farm field in the rain")
        self.assertIn("flows downhill from a visible source", outdoor)
        # No stated weather: boundary without naming precipitation.
        sunny = place_design_direction("bedroom", compact=True,
                                       weather=False)
        self.assertNotIn("rain", sunny.casefold())
        self.assertIn("stays dry", sunny)

    def test_no_invented_crowd_or_ritual(self):
        for place in ("temple", "mosque", "church", "gurudwara",
                      "place of worship", "market", "station",
                      "city street", "school"):
            direction = place_design_direction(place)
            self.assertIn("no invented crowd", direction, place)
            self.assertIn("plain and unmarked", direction, place)
            objects = " ".join(standard_objects(place)).casefold()
            for invented in ("crowd", "congregation", "passers",
                             "people", "priest", "clergy"):
                self.assertNotIn(invented, objects, place)
        worship = place_design_direction("temple")
        self.assertIn("no invented ritual", worship)
        neutral = place_design_direction("place of worship")
        self.assertIn("no invented ritual", neutral)


class PromptMakeupTests(unittest.TestCase):
    def test_camera_for_always_moves_with_start_and_end(self):
        members = [{"name": "Asha", "kind": "human"}]
        from tara.prompt_quality import camera_for
        verbs = ("pushes in", "tracks", "arcs", "pulls back", "pans")
        for index in range(6):
            text = camera_for(index, 6, members, speaking=True)
            self.assertTrue(any(v in text for v in verbs), text)
            self.assertIn("starting", text, text)
            self.assertIn("ending", text, text)
            self.assertIn("face", text.casefold(), text)
            self.assertNotIn("static", text.casefold(), text)

    def test_concrete_layout_semi_open_weather_and_design(self):
        from tara.prompt_quality import concrete_layout
        layout = concrete_layout(["balcony"], "", "rain falls outside")
        self.assertIn("Place design (balcony, semi-open)", layout)
        self.assertIn("covered area stays dry", layout)
        temple = concrete_layout(["temple", "courtyard"], "", "")
        self.assertIn("Place design (temple", temple)
        self.assertIn("no invented crowd", temple)

    def test_prop_parser_mass_nouns_and_trailing_prepositions(self):
        from tara.prompt_quality import _physical_prop, _props_in, \
            extract_environment
        self.assertEqual(_physical_prop(["tea"]), "")
        self.assertEqual(_physical_prop(["cup", "of", "tea"]), "cup")
        self.assertEqual(_props_in("holding a red ball by the window"),
                         ["red ball"])
        env = extract_environment(
            "A kitchen: a cup of tea and bread on a plate on the table.")
        self.assertNotIn("exactly one tea", env)
        self.assertNotIn("exactly one bread", env)
        self.assertIn("exactly one cup", env)

    def test_quality_gate_static_weather_duplicate(self):
        from tara.prompt_quality import plan_quality_issues

        def plan(camera, action):
            return {"duration_seconds": 8, "characters": [],
                    "shots": [{
                        "scene_id": "s1", "start_seconds": 0,
                        "end_seconds": 8, "characters": [],
                        "environment": "Environment of the bedroom: bed "
                                       "left, window back wall, door "
                                       "right, rug centre foreground.",
                        "action": action, "staging": "Placed centre.",
                        "camera": camera, "lighting": "Soft light.",
                        "dialogue": []}],
                    "soundscape": []}

        brief = "A child in a bedroom with a ball."
        issues = plan_quality_issues(
            plan("Locked-off static camera shot.",
                 "The child holds the ball."), brief)
        self.assertTrue(any("static/locked camera" in i
                            for i in issues), issues)
        # Explicitly requested static is allowed.
        issues = plan_quality_issues(
            plan("Locked-off static camera shot.",
                 "The child holds the ball."),
            brief + " Use a static camera.")
        self.assertFalse(any("static/locked" in i for i in issues),
                         issues)
        issues = plan_quality_issues(
            plan("Camera pushes in slowly.",
                 "Rain falls inside the bedroom on the floor."), brief)
        self.assertTrue(any("weather or water indoors" in i
                            for i in issues), issues)
        issues = plan_quality_issues(
            plan("Camera pushes in slowly.",
                 "The child holds another ball beside the first."),
            brief)
        self.assertTrue(any("duplicate prop" in i for i in issues),
                         issues)


class CharacterSafetyTests(unittest.TestCase):
    CHARACTER = {"name": "Asha", "description": "short hair, blue shirt"}

    def test_no_canned_dialogue(self):
        self.assertNotIn("Dialogue:", cv.DEFAULT_GUIDANCE)
        self.assertEqual(cv.dialogue_from_guidance(cv.DEFAULT_GUIDANCE),
                         "")

    def test_character_prompt_makeup(self):
        prompt = cv.build_character_prompt(
            "Photorealistic.", self.CHARACTER,
            "Sits in a garden and waves. Dialogue: Hello there.")
        self.assertIn("Sits in a garden and waves", prompt)
        self.assertNotIn("Hello there", prompt)
        self.assertIn("push-in", prompt)
        self.assertIn("Place design (garden, outdoor)", prompt)
        self.assertIn("readable exposure", prompt)
        self.assertIn("exactly once", prompt)
        self.assertIn("Clean cinematic frame", prompt)
        walking = cv.build_character_prompt(
            "", self.CHARACTER, "Walk along the village lane.")
        self.assertIn("tracks smoothly alongside", walking)
        self.assertIn("Place design (village, outdoor)", walking)
        static = cv.build_character_prompt(
            "", self.CHARACTER,
            "Stand in a bedroom. Use a static camera.")
        self.assertIn("locked off as requested", static)
        self.assertNotIn("push-in", static)

    def test_lipdub_prompt_follows_guidance(self):
        profile = cv.build_lipdub_prompt(
            self.CHARACTER, "Speaks in profile looking left.")
        self.assertIn("in profile", profile)
        self.assertNotIn("to camera", profile)
        garden = cv.build_lipdub_prompt(
            self.CHARACTER, "Sits in a garden and waves.")
        self.assertIn("direction established by the reference clip",
                      garden)
        plain = cv.build_lipdub_prompt(self.CHARACTER)
        self.assertIn("to camera", plain)

    def test_cache_traversal_rejected(self):
        for bad in ("../etc", "..", "a/b", "a\\b", ".hidden", "",
                    "a b", "x" * 65, "/tmp/evil"):
            with self.assertRaises(ValueError, msg=bad):
                cv._character_cache_root(bad)
            with self.assertRaises(ValueError, msg=bad):
                cv._approved_segment_cache(bad, 0)
        good = cv._character_cache_root(
            "123e4567-e89b-12d3-a456-426614174000")
        self.assertEqual(good.name,
                         "123e4567-e89b-12d3-a456-426614174000")
        self.assertEqual(cv._character_cache_root("char-1_2").name,
                         "char-1_2")

    def test_cache_symlink_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder) / "approved-video-scenes"
            parent.mkdir()
            target = Path(folder) / "elsewhere"
            target.mkdir()
            (parent / "char-1").symlink_to(target, target_is_directory=True)
            with mock.patch.object(cv, "DATA_DIR", Path(folder)):
                with self.assertRaises(ValueError):
                    cv._character_cache_root("char-1")

    def test_ladder_unknown_memory_fails_safe(self):
        self.assertEqual(cv.render_dimension_ladder(576, 1024, 0),
                         [(448, 768), (384, 640), (320, 576)])
        self.assertEqual(cv.render_dimension_ladder(576, 1024, None),
                         [(448, 768), (384, 640), (320, 576)])
        self.assertEqual(
            cv.render_dimension_ladder(576, 1024, 64 * 1024 ** 3)[0],
            (576, 1024))
        landscape = cv.render_dimension_ladder(1024, 576, 0)
        self.assertEqual(landscape[0], (768, 448))
        for width, height in landscape:
            self.assertEqual((width % 64, height % 64), (0, 0))
            self.assertAlmostEqual(width / height, 1024 / 576,
                                   delta=0.12)

    def test_negative_prompt_only_where_cfg_runs(self):
        # Distilled a2v rejects CFG-family flags and its negative
        # channel is inert at CFG 1; dev a2v (real CFG) gets the
        # clean-frame negative. LipDub CLI acceptance is unverified,
        # so it must not carry the flag either.
        model = {"model_path": "/models/ltx"}
        distilled = cv.build_a2v_command(
            "python", model, 1, 448, 768, 95, 24, "o.mp4", "p",
            "a.wav", [], use_dev=False)
        self.assertNotIn("--negative-prompt", distilled)
        dev = cv.build_a2v_command(
            "python", model, 1, 448, 768, 95, 24, "o.mp4", "p",
            "a.wav", [], use_dev=True)
        self.assertIn("--negative-prompt", dev)
        self.assertEqual(
            dev[dev.index("--negative-prompt") + 1],
            cv.CLEAN_FRAME_NEGATIVE_PROMPT)
        lipdub = cv.build_lipdub_command(
            "python", model, 1, 320, 576, "o.mp4", "p", "r.mp4",
            "/lora.safetensors")
        self.assertNotIn("--negative-prompt", lipdub)


class DirectPathAndSongTests(unittest.TestCase):
    def test_ltx_scene_description_contract_and_liquid(self):
        from tara.video import _ltx_scene_description
        manifest = {
            "lip_synced_requested": True,
            "story_plan": {
                "characters": [{"name": "Asha",
                                "visual_identity": "blue shirt"}],
                "shots": [{
                    "scene_id": "s1", "start_seconds": 0,
                    "end_seconds": 5, "characters": ["Asha"],
                    "action": "Asha pours water from a jug onto the "
                              "plants in the garden.",
                    "staging": "Asha stands by the plants.",
                    "camera": "Medium shot.", "lighting": "Daylight.",
                    "environment": "garden", "props": ["jug"]}],
                "dialogues": [{"time_seconds": 1, "speaker": "Asha",
                               "text": "Grow well."}]}}
        prompt = _ltx_scene_description({}, manifest)
        self.assertIn("Liquid transfer is physical", prompt)
        self.assertIn("visible source", prompt)
        self.assertIn("Place design (garden, outdoor)", prompt)
        self.assertIn("exactly one jug", prompt)
        self.assertIn("push-in", prompt)
        self.assertIn("face stays visible", prompt)

    def test_world_constraints_static_respected(self):
        from tara.scene_world import world_constraints
        shot = {"scene_id": "s1", "location": "bedroom",
                "action": "A child sings by the window.",
                "characters": ["Asha"], "environment": "bedroom",
                "camera": "Locked-off static camera shot."}
        manifest = {"brief": "a song in a bedroom",
                    "story_plan": {"shots": [shot], "environments": [
                        {"scene_id": "s1", "description": "bedroom"}]}}
        text = world_constraints(shot, manifest)
        self.assertIn("locked off for this shot, as explicitly", text)
        self.assertIn("Place design (bedroom, indoor)", text)
        # Layout continuity wording is not a static request.
        shot2 = {**shot, "camera": "Medium shot.",
                 "action": "Layout fixed in every shot; child sings."}
        text2 = world_constraints(
            shot2, {**manifest, "brief": "fixed in every shot"})
        self.assertIn("camera moves", text2)

    def test_song_full_take_interval_validation(self):
        from tara.song_performance import (_full_take_accepted,
                                           full_take_interval_problems)
        overlapping = {"accepted": True,
                       "intervals": [(0.0, 2.0), (1.5, 3.5)]}
        self.assertTrue(full_take_interval_problems(overlapping))
        self.assertFalse(_full_take_accepted(overlapping))
        too_close = {"accepted": True,
                     "intervals": [(0.0, 2.0), (2.2, 4.0)]}
        self.assertFalse(_full_take_accepted(too_close))
        clean = {"accepted": True,
                 "intervals": [(0.0, 2.0), (2.4, 4.0), (4.8, 6.5)]}
        self.assertEqual(full_take_interval_problems(clean), [])
        self.assertTrue(_full_take_accepted(clean))
        self.assertFalse(_full_take_accepted(None))


if __name__ == "__main__":
    unittest.main()
