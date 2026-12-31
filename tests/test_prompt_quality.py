"""Generic prompt quality: concise prompt, sung timing, speech gate."""
import unittest

from tara.prompt_quality import (
    MAX_PROMPT_CHARS, dialogue_timing_issues, minimum_sung_duration,
    missing_spoken_lines, sung_lines, truncate_sentence,
)
from tara.video_duration import automatic_bounds, estimate_duration, rhyme_lines

BRIEF = '''I want to create a nursery rhyme video "Rain Rain Go Away" in Muse AI.
give me a detailed prompt who sings these lines in the poem:
"Rain, Rain, Go Away,
Come Again Another Day,
Little Krish Wants To Play,
Rain, Rain, Go Away."
Krish sees the rain from the window with a ball and becomes sad.'''


class PromptQualityTests(unittest.TestCase):
    def test_sung_lines_detected_despite_sings_wording(self):
        self.assertEqual(len(sung_lines(BRIEF)), 4)
        self.assertEqual(len(rhyme_lines(BRIEF)), 4)

    def test_four_lines_need_sixteen_seconds_not_ten(self):
        self.assertEqual(minimum_sung_duration(sung_lines(BRIEF)), 16)
        self.assertEqual(estimate_duration(BRIEF, "9:16"), 16)
        low, _high = automatic_bounds(BRIEF, 16)
        self.assertGreaterEqual(low, 16)

    def test_crowded_cues_flagged(self):
        cues = [{"time_seconds": t, "text": line} for t, line in
                zip([0.4, 1.7, 3.0, 5.2], sung_lines(BRIEF))]
        self.assertTrue(dialogue_timing_issues(cues, sung=True))
        spaced = [{"time_seconds": t, "text": line} for t, line in
                  zip([1.5, 4.75, 8.0, 11.25], sung_lines(BRIEF))]
        self.assertEqual(dialogue_timing_issues(spaced, sung=True), [])

    def test_missing_line_detected(self):
        missing = missing_spoken_lines(
            sung_lines(BRIEF),
            "Rain rain go away little Krish wants to play rain rain go away")
        self.assertEqual(missing, ["Come Again Another Day"])

    def test_truncate_never_mid_word(self):
        text = "First sentence here. " + "word " * 100
        cut = truncate_sentence(text, 60)
        self.assertLessEqual(len(cut), 60)
        self.assertFalse(cut.endswith("wor"))

    def test_rendered_prompt_is_concise_and_deduplicated(self):
        from tara.video import render_video_story_plan
        description = ("Krish, three years old, dense dark curls, navy and mustard "
                       "ENJOY T-shirt, red-orange shorts, gray clogs with blue straps. ") * 4
        plan = {
            "duration_seconds": 16, "frame_rate": 24, "frame_count": 384,
            "aspect_ratio": "9:16", "resolution": "576p", "video_type": "cinematic",
            "visual_style": "cinematic_stylized_3d",
            "audio_options": {"lip_synced_requested": True, "ambience_requested": True},
            "characters": [{"name": "Krish", "visual_identity": description, "dialogue_style": ""}],
            "shots": [{
                "id": "shot-1", "scene_id": "scene-1", "scene_title": "Rain at the Window",
                "start_seconds": 0, "end_seconds": 16, "start_frame": 0, "end_frame_exclusive": 384,
                "characters": ["Krish"], "action": "Krish sings sadly at the window holding a ball.",
                "staging": "Window left, door right.", "camera": "Slow push-in.",
                "lighting": "Cool daylight.", "environment": "Small bedroom, window, rug, blue door.",
                "dialogue": [{"time_seconds": 1.5, "speaker": "Krish",
                              "text": "Rain, Rain, Go Away,", "delivery": "sung, sad"}],
            }],
            "narration": [], "soundscape": [], "vocal_performance": {"style": "song", "direction": "Gentle."},
            "generation_prompt": "Follow the timeline.", "source_brief": BRIEF,
        }
        text = render_video_story_plan(plan, [{"name": "Krish", "description": description}])
        self.assertLess(len(text), MAX_PROMPT_CHARS)
        self.assertNotIn("MANDATORY VIDEO RULES", text)
        self.assertNotIn("AUTHORITATIVE CONFIGURED CHARACTER LOCKS", text)
        self.assertEqual(text.count("dense dark curls"), 1)
        self.assertIn("mouth visibly opening and closing", text)
        self.assertIn("Come Again Another Day", text)


if __name__ == "__main__":
    unittest.main()


class ContinuityFixTests(unittest.TestCase):
    """Raj review 2026-12-28: bible, door, ball, sound mix, child voice."""

    def test_bible_keeps_clothing_and_no_duplicate_lock(self):
        from tara.video import render_video_story_plan
        identity = ("Reference scope: preserve the boy. " + "Face and hair detail. " * 60 +
                    "Clothing: navy and mustard ENJOY T-shirt, red-orange shorts. "
                    "Accessories: gold pendant, bangle, gray clogs with blue straps.")
        plan = {
            "duration_seconds": 16, "frame_rate": 24, "frame_count": 384,
            "aspect_ratio": "9:16", "resolution": "576p", "visual_style": "cinematic_stylized_3d",
            "audio_options": {"lip_synced_requested": True, "ambience_requested": True},
            "characters": [{"name": "Krish", "visual_identity": "Around three years old. " + identity,
                            "dialogue_style": ""}],
            "shots": [
                {"id": "s1", "scene_id": "sc", "scene_title": "Rain", "start_seconds": 0,
                 "end_seconds": 10, "start_frame": 0, "end_frame_exclusive": 240,
                 "characters": ["Krish"], "action": "Krish holds a red ball in both hands at the window.",
                 "staging": "Window centre, bed left.", "camera": "Push-in.", "lighting": "Cool.",
                 "environment": "Small bedroom, window back wall, bed left, toy shelf right.",
                 "dialogue": []},
                {"id": "s2", "scene_id": "sc", "scene_title": "Sun", "start_seconds": 10,
                 "end_seconds": 16, "start_frame": 240, "end_frame_exclusive": 384,
                 "characters": ["Krish"],
                 "action": "Krish shifts the ball to his side, then walks happily toward the white door holding it in his right hand.",
                 "staging": "White door at right.", "camera": "Pan right.", "lighting": "Warm.",
                 "environment": "Small bedroom, window back wall, bed left, toy shelf right.",
                 "dialogue": []}],
            "narration": [],
            "soundscape": [
                {"sound": "rain", "start_seconds": 0, "end_seconds": 10, "level": "medium"},
                {"sound": "room", "start_seconds": 4, "end_seconds": 10, "level": "medium"},
                {"sound": "footsteps", "start_seconds": 13.5, "end_seconds": 16, "level": "soft"}],
            "vocal_performance": {"style": "song", "direction": "Gentle."},
            "generation_prompt": "Follow timeline.", "source_brief": BRIEF,
        }
        text = render_video_story_plan(plan, [{
            "name": "Krish", "description": "Around three years old. " + identity,
            "voice_name": "Daniel (English (UK))", "voice_description": "Clear and natural"}])
        self.assertIn("ENJOY T-shirt", text)
        self.assertIn("gold pendant", text)
        self.assertEqual(text.count("ENJOY T-shirt"), 1)
        self.assertIn("white door is present from the first frame", text.split("TIMELINE")[0])
        self.assertIn("continuous visible transfer from both hands to right hand", text)
        self.assertIn("4.00–10.00s · room · soft", text)
        self.assertIn("11.00–16.00s · footsteps", text)
        self.assertIn("3-year-old child voice", text)
        self.assertNotIn("Daniel", text)


class GenericMultiSceneTests(unittest.TestCase):
    """Same code paths for other characters, props, scenes and settings."""

    def test_prop_lock_for_any_object_and_character(self):
        from tara.prompt_quality import prop_transfer_notes
        shots = [
            {"action": "Meera holds a lantern in both hands on the platform.", "staging": ""},
            {"action": "Meera carries the lantern under her left arm, then holds it in her right hand.",
             "staging": ""}]
        notes = prop_transfer_notes(shots)
        self.assertIn("lantern", notes[1])
        self.assertIn("right hand", notes[1])

    def test_environment_lock_any_feature(self):
        from tara.prompt_quality import locked_environment, unify_feature_colours
        shots = [{"action": "Arjun rows toward the red bridge.", "staging": "Blue bridge ahead.",
                  "environment": "A river with banks."}]
        env = locked_environment("A river with banks.", shots)
        self.assertIn("bridge is present from the first frame", env)
        self.assertIn("red bridge", unify_feature_colours("Blue bridge ahead.", shots))

    def test_sound_mix_caps_beds_and_weather(self):
        from tara.prompt_quality import clean_sound_mix
        cues = [{"sound": n, "start_seconds": 0, "end_seconds": 10, "level": "medium"}
                for n in ("rain", "wind", "birds", "insects", "leaves", "room")]
        cleaned = clean_sound_mix(cues, [], [(1.0, 4.0)], "a rainy scene")
        beds = [c for c in cleaned if c["sound"] in {"rain", "wind", "birds", "insects", "leaves", "room"}]
        self.assertLessEqual(len(beds), 2)
        self.assertNotIn("birds", [c["sound"] for c in beds])
        self.assertTrue(all(c["level"] == "soft" for c in beds))

    def test_dialogue_offset_from_cut_and_outro(self):
        from tara.prompt_quality import adjust_dialogue_cues
        shots = [{"start_seconds": 0, "end_seconds": 8,
                  "dialogue": [{"time_seconds": 0, "speaker": "Meera", "text": "We sail at dawn today."}]},
                 {"start_seconds": 8, "end_seconds": 16,
                  "dialogue": [{"time_seconds": 8, "speaker": "Arjun", "text": "Then we return home."}]}]
        adjusted = adjust_dialogue_cues(shots, 16)
        self.assertGreater(adjusted[0]["dialogue"][0]["time_seconds"], 0.2)
        self.assertGreater(adjusted[1]["dialogue"][0]["time_seconds"], 8.2)

    def test_lip_synced_singer_never_narrator(self):
        from tara.vocal_performance import performance_direction
        manifest = {"story_plan": {
            "source_brief": "Meera sings a song on a boat.",
            "audio_options": {"lip_synced_requested": True},
            "vocal_performance": {"style": "narration", "direction": "Use an off screen narrator. none"},
            "dialogues": [{"speaker": "Meera", "text": "Sail away", "delivery": "sung"}]}}
        style, direction = performance_direction(manifest)
        self.assertEqual(style, "song")
        self.assertIn("Meera deliver", direction)
        self.assertNotIn("Use an off screen narrator", direction)

    def test_no_hardcoded_story_constraints(self):
        from tara.video import _video_story_specific_constraints
        for brief in ("a thirsty crow story", "a chef cooks soup", "a robot dances"):
            text = _video_story_specific_constraints(brief)
            self.assertNotIn("pebble", text.casefold())
            self.assertNotIn("moral:", text.casefold())


class BeatQualityTests(unittest.TestCase):
    """Generic beat expansion + quality gate across unrelated scenes/casts."""

    def _beat(self, brief, names, duration=16, **options):
        from tara.prompt_quality import build_beat_raw_plan, sung_lines
        characters = [{"name": name, "visual_identity": f"{name} identity",
                       "dialogue_style": ""} for name in names]
        return build_beat_raw_plan(
            brief, characters, duration, sung_lines(brief),
            lip_synced=options.get("lip_synced", True),
            narration=options.get("narration", False),
            ambience=options.get("ambience", True))

    def test_verse_one_distinct_shot_per_line(self):
        from tara.prompt_quality import plan_quality_issues
        brief = ('Create a nursery rhyme video. Sing these lines:\n'
                 '"Rain, Rain, Go Away,\nCome Again Another Day,\n'
                 'Little Meera Wants To Play,\nRain, Rain, Go Away."\n'
                 'Meera sees the rain from the window in her bedroom '
                 'with a red ball and becomes sad.')
        raw = self._beat(brief, ["Meera"])
        self.assertEqual(len(raw["shots"]), 4)
        actions = [shot["action"] for shot in raw["shots"]]
        self.assertEqual(len(set(actions)), 4)
        self.assertIn("bedroom", raw["environments"][0]["description"])
        self.assertNotIn("described in the brief",
                         raw["environments"][0]["description"])
        self.assertEqual([d["text"] for s in raw["shots"] for d in s["dialogue"]],
                         ["Rain, Rain, Go Away", "Come Again Another Day",
                          "Little Meera Wants To Play", "Rain, Rain, Go Away"])
        sounds = {cue["sound"] for cue in raw["soundscape"]}
        self.assertIn("rain", sounds)
        self.assertEqual(plan_quality_issues(raw, brief, ambience=True), [])

    def test_kitchen_actions_and_sounds(self):
        from tara.prompt_quality import plan_quality_issues
        brief = ("Chef Arjun stands in a small kitchen beside a wooden counter "
                 "with a steel pan. He chops onions on a board. Then he pours "
                 "oil into the pan and it starts sizzling. Finally he serves "
                 "the dish on a white plate and smiles.")
        raw = self._beat(brief, ["Arjun"])
        self.assertEqual(len(raw["shots"]), 4)
        self.assertEqual(len({s["scene_id"] for s in raw["shots"]}), 1)
        sounds = {cue["sound"] for cue in raw["soundscape"]}
        self.assertTrue({"chopping", "pouring", "sizzle"} <= sounds)
        self.assertEqual(plan_quality_issues(raw, brief, ambience=True), [])

    def test_boat_dialogue_speakers_and_context(self):
        brief = ('Meera rows a small boat on a calm river at sunrise with a '
                 'lantern. Arjun waits on the wooden bridge. Meera says '
                 '"We sail at dawn today." Arjun replies '
                 '"Then we return home before dark."')
        raw = self._beat(brief, ["Meera", "Arjun"])
        dialogue = [(d["speaker"], d["text"]) for s in raw["shots"]
                    for d in s["dialogue"]]
        self.assertEqual(dialogue, [("Meera", "We sail at dawn today."),
                                    ("Arjun", "Then we return home before dark.")])
        self.assertIn("river", raw["shots"][0]["action"])
        self.assertIn("bridge", raw["shots"][1]["action"])
        self.assertIn("morning", raw["shots"][0]["lighting"])

    def test_multi_scene_library_to_market(self):
        from tara.prompt_quality import plan_quality_issues
        brief = ("In a quiet library, Tara opens a large atlas on the desk. "
                 "Later, outside in the market square, Tara buys oranges "
                 'from a stall with a cloth bag. She says '
                 '"These will make sweet juice."')
        raw = self._beat(brief, ["Tara"])
        self.assertEqual(len(raw["environments"]), 2)
        self.assertIn("library", raw["environments"][0]["description"])
        self.assertIn("market square", raw["environments"][1]["description"])
        self.assertEqual(plan_quality_issues(raw, brief, ambience=True), [])

    def test_classroom_extra_beat_after_dialogue(self):
        brief = ('In a bright classroom, Sana holds a blue book beside the '
                 'blackboard. She asks "Why does the moon change shape?" '
                 'The teacher draws a circle on the board and explains.')
        raw = self._beat(brief, ["Sana"], duration=12)
        self.assertEqual(len(raw["shots"]), 2)
        self.assertIn("teacher", raw["shots"][1]["action"].casefold())

    def test_quality_gate_rejects_degraded_plan(self):
        from tara.prompt_quality import plan_quality_issues
        degraded = {"shots": [{
            "scene_id": "scene-1",
            "environment": "The setting described in the brief, with a fixed "
                           "layout reused unchanged in every shot.",
            "action": "Follow this part of the brief exactly, in order: x",
            "camera": "Stable shot at subject height.",
            "lighting": "Consistent lighting matching the brief's setting.",
            "dialogue": []} for _ in range(4)], "soundscape": []}
        issues = plan_quality_issues(degraded, "rain in a bedroom", ambience=True)
        text = " ".join(issues)
        self.assertIn("placeholder", text)
        self.assertIn("identical", text)
        self.assertIn("sound mix", text)

    def test_dedupe_character_locks_all_paths(self):
        from tara.prompt_quality import dedupe_character_locks
        text = ("CHARACTER BIBLE\n- Meera: identity\n\nCHARACTER LOCKS:\n"
                "- Meera: Voice: child\n\nAUTHORITATIVE CONFIGURED CHARACTER "
                "LOCKS — preserve these designs exactly:\n- Meera: Voice: child\n"
                "- Meera: identity\n")
        deduped = dedupe_character_locks(text)
        self.assertEqual(deduped.count("CHARACTER LOCKS"), 1)
        self.assertEqual(deduped.count("Voice: child"), 1)

    def test_planner_budget_is_storyboard_sized(self):
        from tara.prompt_quality import planner_output_budget
        self.assertLessEqual(planner_output_budget(16, 4, 4), 1300)
        self.assertGreater(planner_output_budget(120, 24, 0),
                           planner_output_budget(16, 4, 4))

    def test_ui_planner_model_assignment_wins(self):
        from tara.story_planner import selected_planner_model

        class Settings:
            model = "big-chat-model"
            data = {"model_capabilities": {"text_generation": "ollama:fast-planner"}}
        self.assertEqual(selected_planner_model(Settings()), "ollama:fast-planner")

        class Plain:
            model = "chat-model"
            data = {}
        self.assertEqual(selected_planner_model(Plain()), "chat-model")

    def test_render_fills_sound_mix_and_single_locks(self):
        from tara.video import render_video_story_plan
        plan = {
            "duration_seconds": 8, "frame_rate": 24, "frame_count": 192,
            "aspect_ratio": "16:9", "resolution": "448p",
            "visual_style": "cinematic_stylized_3d",
            "audio_options": {"lip_synced_requested": True, "ambience_requested": True},
            "characters": [{"name": "Ravi", "visual_identity": "Ravi, adult gardener.",
                            "dialogue_style": ""}],
            "shots": [{"id": "s1", "scene_id": "sc", "scene_title": "Garden",
                       "start_seconds": 0, "end_seconds": 8, "start_frame": 0,
                       "end_frame_exclusive": 192, "characters": ["Ravi"],
                       "action": "Ravi walks along the garden path while birds chirp.",
                       "staging": "Path centre, trees behind.", "camera": "Wide shot.",
                       "lighting": "Bright daylight.",
                       "environment": "A sunny garden with a stone path and trees.",
                       "dialogue": [{"time_seconds": 1.0, "speaker": "Ravi",
                                     "text": "What a morning.", "delivery": "spoken"}]}],
            "narration": [], "soundscape": [],
            "vocal_performance": {"style": "dialogue", "direction": "Natural."},
            "generation_prompt": "Follow the timeline.\n\nCHARACTER LOCKS:\n- Ravi: duplicate",
            "source_brief": "Ravi walks in a sunny garden while birds chirp.",
        }
        text = render_video_story_plan(plan, [{"name": "Ravi", "description": "Ravi, adult gardener.",
                                               "voice_name": "Daniel", "voice_description": "Clear"}])
        self.assertIn("SCENE SOUND MIX", text)
        self.assertIn("birds", text)
        self.assertEqual(text.count("CHARACTER LOCKS"), 1)
        self.assertNotIn("duplicate", text)


class CompactPlannerTests(unittest.TestCase):
    """Compact planner output expands deterministically; no fallback."""

    def test_meta_brief_verse_exact_shots_no_meta_leak(self):
        from tara.prompt_quality import (
            build_beat_raw_plan, expand_compact_plan, plan_quality_issues,
            sung_lines)
        brief = (BRIEF + " Then the sun comes out and Krish becomes "
                 "happy and smiles at the door.")
        lines = sung_lines(brief)
        cast = [{"name": "Krish", "visual_identity": "Krish identity",
                 "dialogue_style": ""}]
        raw = build_beat_raw_plan(brief, cast, 16, lines,
                                  lip_synced=True, ambience=True)
        self.assertEqual(len(raw["shots"]), 4)
        self.assertTrue(all(s["dialogue"] for s in raw["shots"]))
        blob = " ".join(s["environment"] + s["action"] for s in raw["shots"])
        self.assertNotIn("Muse AI", blob)
        self.assertNotIn("of these", blob)
        self.assertIn("sunlight", raw["shots"][-1]["lighting"])
        self.assertIn("happy", raw["shots"][-1]["action"])
        self.assertEqual(plan_quality_issues(
            {**raw, "duration_seconds": 16}, brief, ambience=True), [])
        compact = {"env": "Small bedroom with a large window, bed, rug, "
                          "toy shelf and door in fixed positions.",
                   "vocal": "song",
                   "shots": [
                       {"scene": "Rain", "who": ["Krish"], "action":
                        "Krish stands by the window holding a ball, "
                        "watching rain fall in the garden."},
                       {"scene": "Window", "who": ["Krish"], "action":
                        "Krish presses one hand to the glass as raindrops "
                        "run down the window pane."},
                       {"scene": "Hope", "who": ["Krish"], "action":
                        "Krish hugs the ball and looks toward the garden, "
                        "waiting for the rain to ease."},
                       {"scene": "Sun", "who": ["Krish"], "action":
                        "Krish smiles, turns from the window and walks to "
                        "the door holding the ball."}]}
        expanded = expand_compact_plan(compact, brief, cast, 16, lines,
                                       lip_synced=True, ambience=True)
        self.assertEqual([d["text"] for s in expanded["shots"]
                          for d in s["dialogue"]],
                         ["Rain, Rain, Go Away", "Come Again Another Day",
                          "Little Krish Wants To Play",
                          "Rain, Rain, Go Away"])
        self.assertEqual(expanded["shots"][-1]["end_seconds"], 16)
        self.assertEqual(plan_quality_issues(
            {**expanded, "duration_seconds": 16}, brief, ambience=True), [])

    def test_compact_multi_scene_dialogue_timing(self):
        from tara.prompt_quality import expand_compact_plan, plan_quality_issues
        brief = ('Meera rows a boat on a river at sunrise with a lantern. '
                 'Later in the market square she buys oranges. She says '
                 '"These will make sweet juice."')
        cast = [{"name": "Meera", "visual_identity": "Meera identity",
                 "dialogue_style": ""}]
        compact = {"shots": [
            {"scene": "River", "place": "A calm river with wooden banks, "
             "reeds and a small boat in fixed positions.",
             "who": ["Meera"], "action": "Meera rows the small boat across "
             "the calm river, lantern beside her."},
            {"scene": "Market", "place": "A market square with stalls, "
             "crates of oranges and a stone path in fixed positions.",
             "who": ["Meera"], "action": "Meera chooses oranges at a stall "
             "and puts them in a cloth bag.",
             "say": [["Meera", "These will make sweet juice.", "cheerful"]]}]}
        raw = expand_compact_plan(compact, brief, cast, 12,
                                  lip_synced=True, ambience=True)
        self.assertEqual(len(raw["environments"]), 2)
        self.assertEqual(raw["shots"][0]["start_seconds"], 0)
        self.assertEqual(raw["shots"][1]["end_seconds"], 12)
        cue = raw["shots"][1]["dialogue"][0]
        self.assertGreater(cue["time_seconds"], raw["shots"][1]["start_seconds"])
        self.assertEqual(plan_quality_issues(
            {**raw, "duration_seconds": 12}, brief, ambience=True), [])

    def test_quality_gate_rejects_meta_silent_tail_and_flat_light(self):
        from tara.prompt_quality import plan_quality_issues
        brief = (BRIEF + " Then the sun comes out and Krish becomes happy.")
        shots = []
        for index in range(6):
            shots.append({
                "scene_id": "scene-1",
                "environment": "In Muse AI, a bedroom. Props named in the "
                               "brief (ball, of these) are present.",
                "action": f"Krish looks at the rain sadly, beat {index}.",
                "camera": "Medium shot.", "lighting": "Diffused daylight.",
                "start_seconds": index * 2.67, "end_seconds": (index + 1) * 2.67,
                "dialogue": ([{"time_seconds": index * 2.67 + 0.5,
                               "speaker": "Krish",
                               "text": sung_lines(brief)[index]}]
                             if index < 4 else [])})
        issues = " ".join(plan_quality_issues(
            {"shots": shots, "soundscape": [], "duration_seconds": 16},
            brief, ambience=True))
        self.assertIn("meta-instruction", issues)
        self.assertIn("stopwords", issues)
        self.assertIn("exactly 4 shots", issues)
        self.assertIn("no dialogue", issues)
        self.assertIn("brightens", issues)

    def test_planner_failure_fails_clearly_no_fallback(self):
        import inspect
        from tara import video
        source = inspect.getsource(video._generate_video_story_plan_uncached)
        self.assertNotIn("deterministic-fallback", source)
        self.assertNotIn("_deterministic_story_plan", source)
        self.assertIn("No prompt was generated", source)
        self.assertIn("smaller", source)
        self.assertFalse(hasattr(video, "_deterministic_story_plan"))

    def test_planner_guidance_large_model(self):
        from tara.story_planner import planner_guidance
        self.assertIn("smaller", planner_guidance("ollama:qwen3:32b"))
        self.assertEqual(planner_guidance("ollama:qwen3:4b"), "")


class CastGroundingTests(unittest.TestCase):
    """Closed cast / narrator / species / prop / lighting, generic."""

    KITCHEN = ("A cozy kitchen in the morning: steam rises from a cup of "
               "tea on a wooden table, sunlight through the window, a cat "
               "stretches near the door, and fresh bread is placed on a "
               "plate. Calm, warm, no dialogue, simple scenes.")

    def test_kitchen_no_dialogue_animal_no_invented_cast(self):
        from tara.prompt_quality import expand_compact_plan, plan_quality_issues
        compact = {
            "env": "A cozy kitchen with a wooden table, window and door "
                   "in fixed positions, tea cup and plate on the table.",
            "vocal": "narration", "direction": "Warm narrator voice.",
            "cast": [{"name": "Luna", "identity": "cat"},
                     {"name": "Narrator", "identity": "voice"}],
            "shots": [
                {"who": ["Narrator"], "action": "Steam rises from a cup "
                 "of tea on the wooden table in sunlight.",
                 "say": [["Narrator", "Morning in the kitchen.", "warm"]]},
                {"who": ["Luna"], "action": "Luna stretches near the "
                 "door, hands reaching forward, speaker face calm."},
                {"who": ["Luna"], "action": "A hand places a plate "
                 "with fresh bread onto the wooden table beside "
                 "the tea."}]}
        raw = expand_compact_plan(compact, self.KITCHEN, [], 10,
                                  lip_synced=False, narration=False)
        self.assertEqual([c["name"] for c in raw["characters"]], ["the cat"])
        identity = raw["characters"][0]["visual_identity"]
        self.assertGreater(len(identity.split()), 10)
        self.assertIn("paws", identity)
        blob = " ".join(s["action"] + " " + s["staging"] + " " +
                        s["lighting"] for s in raw["shots"])
        self.assertNotIn("Luna", blob)
        self.assertNotIn("narrator", blob.casefold())
        self.assertNotIn("cloud", blob.casefold())
        self.assertIn("sunlight", blob.casefold())
        self.assertIn("paws reaching", raw["shots"][1]["action"])
        self.assertIn("plate rests on the wooden table",
                      raw["shots"][2]["action"].casefold())
        self.assertNotIn("paw places", blob.casefold())
        self.assertEqual(raw["shots"][2]["characters"], [])
        self.assertEqual(raw["shots"][0]["characters"], [])
        self.assertEqual(raw["shots"][1]["characters"], ["the cat"])
        self.assertTrue(all(not s["dialogue"] for s in raw["shots"]))
        self.assertEqual(raw["narration"], [])
        self.assertEqual(raw["vocal_performance"]["style"], "none")
        self.assertEqual(plan_quality_issues(
            {**raw, "duration_seconds": 10}, self.KITCHEN,
            narration=False, lip_synced=False), [])

    def test_verse_lip_sync_child_keeps_singer_and_lines(self):
        from tara.prompt_quality import (
            expand_compact_plan, plan_quality_issues, sung_lines)
        brief = ('Create a nursery rhyme video. Sing these lines:\n'
                 '"Rain, Rain, Go Away,\nCome Again Another Day,\n'
                 'Little Meera Wants To Play,\nRain, Rain, Go Away."\n'
                 'Meera, an 11-year-old girl, sees rain from the window '
                 'with a red ball and becomes sad. Then the sun comes '
                 'out and Meera smiles at the door.')
        cast = [{"name": "Meera",
                 "visual_identity": "Meera, 11-year-old girl, blue dress, "
                                    "black hair in two braids.",
                 "dialogue_style": ""}]
        compact = {"vocal": "narration", "shots": [
            {"who": ["Meera"], "action": action} for action in (
                "Meera stands by the window holding a red ball, "
                "watching rain fall outside.",
                "Meera presses one hand to the glass as raindrops run "
                "down the pane.",
                "Meera hugs the ball and looks toward the garden, "
                "waiting hopefully.",
                "Meera smiles and walks to the door holding the ball "
                "in warm sunlight.")]}
        lines = sung_lines(brief)
        raw = expand_compact_plan(compact, brief, cast, 16, lines,
                                  lip_synced=True, ambience=True)
        self.assertEqual(
            [(d["speaker"], d["text"]) for s in raw["shots"]
             for d in s["dialogue"]],
            [("Meera", line) for line in lines])
        self.assertEqual(raw["vocal_performance"]["style"], "song")
        self.assertIn("sunlight", raw["shots"][-1]["lighting"])
        self.assertEqual(plan_quality_issues(
            {**raw, "duration_seconds": 16}, brief, ambience=True,
            lip_synced=True, selected_names=["Meera"]), [])

    def test_dialogue_scene_two_speakers_and_human_prop_actor(self):
        from tara.prompt_quality import expand_compact_plan, plan_quality_issues
        brief = ('Meera rows a boat on a river at sunrise with a lantern. '
                 'Arjun waits on the wooden bridge. Meera says '
                 '"We sail at dawn today." Arjun replies '
                 '"Then we return before dark."')
        cast = [{"name": name,
                 "visual_identity": f"{name}, adult traveller in a "
                                    "green coat with a satchel.",
                 "dialogue_style": ""} for name in ("Meera", "Arjun")]
        compact = {"shots": [
            {"who": ["Meera"], "action": "Meera rows the boat across "
             "the river and places the lantern beside her.",
             "say": [["Meera", "We sail at dawn today.", "cheerful"]]},
            {"who": ["Arjun"], "action": "Arjun waits on the wooden "
             "bridge and waves with one hand.",
             "say": [["Arjun", "Then we return before dark.", "calm"]]}]}
        raw = expand_compact_plan(compact, brief, cast, 12,
                                  lip_synced=True)
        self.assertEqual(
            [(d["speaker"], d["text"]) for s in raw["shots"]
             for d in s["dialogue"]],
            [("Meera", "We sail at dawn today."),
             ("Arjun", "Then we return before dark.")])
        self.assertIn("places the lantern", raw["shots"][0]["action"])
        self.assertIn("hands stay visible", raw["shots"][0]["staging"])
        self.assertEqual(plan_quality_issues(
            {**raw, "duration_seconds": 12}, brief, lip_synced=True,
            selected_names=["Meera", "Arjun"]), [])

    def test_gate_rejects_invented_cast_narrator_animal_hands_cloud(self):
        from tara.prompt_quality import plan_quality_issues
        plan = {
            "duration_seconds": 10,
            "characters": [{"name": "Luna", "visual_identity": "cat"},
                           {"name": "Narrator", "visual_identity": "voice"}],
            "vocal_performance": {"style": "narration",
                                  "direction": "Warm narrator voice."},
            "narration": [], "soundscape": [],
            "shots": [{
                "scene_id": "scene-1", "characters": ["Luna", "Narrator"],
                "environment": "A cozy kitchen with a wooden table, "
                               "window and door in fixed positions.",
                "action": "Luna stretches, hands reaching forward. "
                          "A hand places bread on a plate.",
                "staging": "Narrator placed facing the action, "
                           "expression and hands visible; Luna beside.",
                "camera": "Medium shot.",
                "lighting": "Soft diffused daylight through the "
                            "cloud cover.",
                "start_seconds": 0, "end_seconds": 10, "dialogue": []}]}
        issues = " ".join(plan_quality_issues(
            plan, self.KITCHEN, narration=False, lip_synced=False))
        for phrase in ("invented", "narrator must never", "bible entry",
                       "no dialogue or narration", "stages the narrator",
                       "disembodied hand", "cloud cover"):
            self.assertIn(phrase, issues)

    def test_narration_requested_is_voice_only_not_cast(self):
        from tara.prompt_quality import expand_compact_plan, plan_quality_issues
        brief = ("A lighthouse stands on a rocky shore at dusk. Waves "
                 "roll in below the tower. The lamp begins to turn.")
        compact = {"vocal": "narration",
                   "cast": [{"name": "Narrator", "identity": "voice"}],
                   "narration": ["At dusk, the lamp begins to turn."],
                   "shots": [
                       {"who": ["Narrator"], "action": "Waves roll "
                        "against the rocky shore below the lighthouse."},
                       {"who": ["Narrator"], "action": "The lighthouse "
                        "lamp begins to turn above the shore."}]}
        raw = expand_compact_plan(compact, brief, [], 10,
                                  narration=True, lip_synced=False)
        self.assertEqual(raw["characters"], [])
        self.assertTrue(all(not s["characters"] for s in raw["shots"]))
        self.assertEqual(len(raw["narration"]), 1)
        self.assertEqual(raw["vocal_performance"]["style"], "narration")
        self.assertEqual(plan_quality_issues(
            {**raw, "duration_seconds": 10}, brief, narration=True,
            lip_synced=False), [])


class ContinuityLayoutGateTests(unittest.TestCase):
    """Layout synthesis, prop/emotion/state continuity, sound, coverage.

    Generic across scenes/casts/props: bedroom verse, kitchen,
    library-to-market and a harbour dialogue all use the same code.
    """

    VERSE = ('Create a nursery rhyme video. Sing these lines:\n'
             '"Rain, Rain, Go Away,\nCome Again Another Day,\n'
             'Little Meera Wants To Play,\nRain, Rain, Go Away."\n'
             'Meera in her bedroom beside a large window; bed, toy '
             'shelf, rug and door. Through the window a garden with '
             'grass, plants, a path and puddles. She holds a red ball '
             'with care and becomes sad. Then the sun comes out and '
             'Meera becomes happy and smiles at the door.')
    CAST = [{"name": "Meera",
             "visual_identity": "Meera, five years old, yellow dress.",
             "dialogue_style": ""}]

    def _verse_raw(self):
        from tara.prompt_quality import expand_compact_plan, sung_lines
        compact = {"env": self.VERSE, "shots": [
            {"who": ["Meera"], "action":
             "Meera sits by the window holding a red ball, sighing "
             "sadly at the rain in the garden."},
            {"who": ["Meera"], "action":
             "Meera stands holding the ball high, hopeful expression, "
             "rain continues."},
            {"who": ["Meera"], "action":
             "Sunlight streams in; Meera drops the ball and sighs "
             "sadly, then smiles happily."},
            {"who": ["Meera"], "action":
             "Meera runs to the open door holding the ball, big smile."}]}
        return expand_compact_plan(compact, self.VERSE, self.CAST, 16,
                                   sung_lines(self.VERSE),
                                   lip_synced=True, ambience=True)

    def test_layout_synthesised_not_brief_copy_and_props_physical(self):
        from tara.prompt_quality import _props_in, brief_setting_elements
        self.assertEqual(
            _props_in("holding a red ball high with care, with a "
                      "surprised expression, holding the line"),
            ["red ball"])
        elements = brief_setting_elements(self.VERSE)
        for element in ("bedroom", "window", "bed", "toy shelf", "rug",
                        "door", "garden", "grass", "plants", "path",
                        "puddles"):
            self.assertIn(element, elements)
        env = self._verse_raw()["environments"][0]["description"]
        self.assertIn("back wall", env)
        self.assertIn("through it", env)
        self.assertIn("garden", env)
        self.assertIn("closed at the start", env)
        self.assertNotIn("with care", env)
        self.assertNotIn("(ball, care)", env)
        self.assertNotIn("Meera in her bedroom beside", env)

    def test_single_emotion_per_beat_and_canonical_delivery(self):
        raw = self._verse_raw()
        self.assertIn("sad expression", raw["shots"][1]["action"])
        self.assertNotIn("hopeful", raw["shots"][1]["action"])
        self.assertNotIn("sighs", raw["shots"][2]["action"])
        self.assertIn("smiles happily", raw["shots"][2]["action"])
        deliveries = [d["delivery"] for s in raw["shots"]
                      for d in s["dialogue"]]
        self.assertIn("sung, sad", deliveries[0])
        self.assertIn("sung, happy", deliveries[-1])

    def test_prop_and_door_state_visible_changes(self):
        raw = self._verse_raw()
        final = raw["shots"][-1]["action"]
        self.assertIn("visibly picks up the ball", final)
        self.assertIn("visibly opens the door", final)
        self.assertNotIn("The line is visible",
                         " ".join(s["staging"] for s in raw["shots"]))
        self.assertNotIn("surprised is visible",
                         " ".join(s["staging"] for s in raw["shots"]))

    def test_sound_beds_contiguous_footsteps_full_movement(self):
        raw = self._verse_raw()
        rain = [c for c in raw["soundscape"] if c["sound"] == "rain"]
        self.assertEqual(len(rain), 1)
        self.assertEqual(rain[0]["start_seconds"], 0)
        # Rain eases through the transition shot, stops for the final
        # bright shot: contiguous, no disappearance/return.
        self.assertEqual(rain[0]["end_seconds"],
                         raw["shots"][-1]["start_seconds"])
        steps = [c for c in raw["soundscape"]
                 if c["sound"] == "footsteps"]
        self.assertTrue(steps)
        self.assertEqual(steps[0]["end_seconds"],
                         raw["shots"][-1]["end_seconds"])

    def test_brief_elements_staged_and_gate_passes(self):
        from tara.prompt_quality import plan_quality_issues
        raw = self._verse_raw()
        staged = " ".join(s["action"] + " " + s["staging"]
                          for s in raw["shots"]).casefold()
        for element in ("garden", "grass", "plants", "path", "puddles",
                        "bed", "toy shelf", "rug", "door", "window"):
            self.assertIn(element, staged)
        self.assertEqual(plan_quality_issues(
            {**raw, "duration_seconds": 16}, self.VERSE, ambience=True,
            lip_synced=True, selected_names=["Meera"]), [])

    def test_gate_rejects_every_defect_class(self):
        from tara.prompt_quality import plan_quality_issues
        brief = ("Meera in her bedroom with a window and a garden "
                 "outside the window. She holds a ball and becomes "
                 "sad, then happy at the door.")
        plan = {"duration_seconds": 12,
                "characters": [{"name": "Meera",
                                "visual_identity": "Meera, five years "
                                                   "old, yellow dress."}],
                "shots": [
                    {"scene_id": "s1", "characters": ["Meera"],
                     "environment": brief + " Props (ball, care).",
                     "action": "Meera sighs sadly with a happy smile "
                               "holding the ball.",
                     "staging": "The line is visible from the first "
                                "frame. Sad expression.",
                     "camera": "Wide.", "lighting": "Soft.",
                     "start_seconds": 0, "end_seconds": 6,
                     "dialogue": []},
                    {"scene_id": "s1", "characters": ["Meera"],
                     "environment": brief,
                     "action": "Meera drops the ball, then walks to "
                               "the open door holding the ball.",
                     "staging": "Happy expression.",
                     "camera": "Medium.", "lighting": "Warm.",
                     "start_seconds": 6, "end_seconds": 12,
                     "dialogue": []}],
                "soundscape": [
                    {"sound": "rain", "start_seconds": 0,
                     "end_seconds": 3, "level": "soft"},
                    {"sound": "rain", "start_seconds": 6,
                     "end_seconds": 12, "level": "soft"},
                    {"sound": "footsteps", "start_seconds": 7,
                     "end_seconds": 8, "level": "soft"}]}
        issues = " ".join(plan_quality_issues(plan, brief, ambience=True))
        for phrase in ("no concrete layout", "copies a brief sentence",
                       "non-physical", "mixes emotions",
                       "state contradiction", "never staged",
                       "disappears", "footsteps stop"):
            self.assertIn(phrase, issues)

    def test_kitchen_and_multi_scene_generic(self):
        from tara.prompt_quality import (build_beat_raw_plan,
                                         expand_compact_plan,
                                         plan_quality_issues)
        kitchen = ("A cozy kitchen in the morning: steam rises from a "
                   "cup of tea on a wooden table, sunlight through the "
                   "window, a cat stretches near the door, and fresh "
                   "bread is placed on a plate. Calm, warm, no "
                   "dialogue, simple scenes.")
        raw = expand_compact_plan({"shots": [
            {"action": "Steam rises from a cup of tea on the wooden "
                       "table in sunlight."},
            {"who": ["the cat"],
             "action": "The cat stretches near the door."},
            {"action": "Fresh bread rests on a plate on the wooden "
                       "table."}]}, kitchen, [], 10)
        env = raw["environments"][0]["description"]
        self.assertIn("Environment of the kitchen", env)
        # Mass nouns never get an exactly-one prop lock.
        self.assertNotIn("exactly one tea", env)
        self.assertNotIn("exactly one bread", env)
        self.assertIn("centre foreground", env)
        self.assertNotIn("steam rises from a cup of tea on a wooden "
                         "table, sunlight", env.casefold())
        self.assertEqual(plan_quality_issues(
            {**raw, "duration_seconds": 10}, kitchen,
            narration=False, lip_synced=False), [])
        library = ("In a quiet library, Tara opens a large atlas on "
                   "the desk. Later, outside in the market square, "
                   "Tara buys oranges from a stall with a cloth bag. "
                   'She says "These will make sweet juice."')
        beat = build_beat_raw_plan(
            library, [{"name": "Tara", "visual_identity": "Tara "
                       "identity", "dialogue_style": ""}], 16, None,
            lip_synced=True, ambience=True)
        self.assertIn("Environment of the library",
                      beat["environments"][0]["description"])
        self.assertIn("Environment of the market square",
                      beat["environments"][1]["description"])
        self.assertEqual(plan_quality_issues(
            {**beat, "duration_seconds": 16}, library, ambience=True), [])

    def test_no_nonsense_elements_or_animal_door_opening(self):
        from tara.prompt_quality import (_props_in, expand_compact_plan,
                                         prop_transfer_notes)
        self.assertEqual(_props_in("there are bed, bread already, "
                                   "sunlight through the window"), [])
        kitchen = ("A cozy kitchen: a cup of tea on a wooden table, "
                   "sunlight through the window, a cat stretches near "
                   "the door, bread on a plate. Calm, no dialogue.")
        raw = expand_compact_plan({"shots": [
            {"who": ["the cat"], "action":
             "The cat stretches near the open door beside bread "
             "already on a plate in sunlight."}]}, kitchen, [], 10)
        blob = raw["environments"][0]["description"] + \
            raw["shots"][0]["action"] + raw["shots"][0]["staging"]
        self.assertNotIn("are bed", blob)
        self.assertNotIn("bread already",
                         raw["environments"][0]["description"] +
                         raw["shots"][0]["staging"])
        self.assertNotIn("the sunlight", blob)
        self.assertIn("closed door", raw["shots"][0]["action"])
        self.assertNotIn("cat visibly opens", blob)
        # A correction already in the action is not re-appended at
        # render time.
        shots = [{"characters": ["Meera"],
                  "action": "Meera smiles at the open door. State "
                            "continuity: the door was closed until "
                            "this shot; Meera visibly opens the door "
                            "on camera and it stays open.",
                  "staging": ""}]
        self.assertEqual(prop_transfer_notes(shots, ""), {})

    def test_held_prop_staging_never_locked_place(self):
        # A held prop staged "in its locked place" invites a second
        # copy rendered at that place (duplicate-prop defect).
        from tara.prompt_quality import staging_for
        staging = staging_for(
            [{"name": "Meera", "kind": "human"}], "sad", "",
            ["red ball"], speaking=True)
        self.assertNotIn("locked place", staging)
        self.assertIn("Exactly one red ball exists", staging)
        self.assertIn("held or resting exactly as the action states",
                      staging)

    def test_verse_shot_count_repaired_not_failed(self):
        from tara.prompt_quality import expand_compact_plan, sung_lines
        lines = sung_lines(self.VERSE)
        five = {"shots": [
            {"who": ["Meera"], "action": action} for action in (
                "Meera stands by the window holding a red ball, sad.",
                "Meera looks at the rain in the garden, sad.",
                "Sunlight streams in and Meera smiles happily.",
                "Meera walks to the door holding the ball, smiling.",
                "Meera smiles at the open door in warm sunlight.")]}
        raw = expand_compact_plan(five, self.VERSE, self.CAST, 16,
                                  lines, lip_synced=True, ambience=True)
        self.assertEqual(len(raw["shots"]), 4)
        self.assertIn("open door", raw["shots"][-1]["action"])
        three = {"shots": [
            {"who": ["Meera"], "action":
             "Meera stands by the window holding a red ball, sad. "
             "Rain falls on the garden path and puddles."},
            {"who": ["Meera"], "action":
             "Sunlight streams in and Meera smiles happily."},
            {"who": ["Meera"], "action":
             "Meera smiles at the door holding the ball."}]}
        raw = expand_compact_plan(three, self.VERSE, self.CAST, 16,
                                  lines, lip_synced=True, ambience=True)
        self.assertEqual(len(raw["shots"]), 4)

    def test_rain_pours_is_not_pouring_sound(self):
        from tara.prompt_quality import generic_sound_mix
        shots = [{"scene_id": "s1", "start_seconds": 0,
                  "end_seconds": 4, "action": "Rain pours outside "
                  "the bedroom window.", "staging": "",
                  "environment": "Layout of the bedroom.",
                  "dialogue": []},
                 {"scene_id": "s1", "start_seconds": 4,
                  "end_seconds": 8, "action": "She pours tea into "
                  "a cup.", "staging": "",
                  "environment": "Layout of the bedroom.",
                  "dialogue": []}]
        sounds = [c["sound"] for c in
                  generic_sound_mix("rain in a bedroom", shots, 8)]
        self.assertIn("rain", sounds)
        self.assertEqual(sounds.count("pouring"), 1)

    def test_old_shape_plan_gets_same_corrections(self):
        from tara.prompt_quality import (correct_raw_plan,
                                         plan_quality_issues, sung_lines)
        raw = {"characters": self.CAST, "environments": [
                   {"scene_id": "scene-1",
                    "description": self.VERSE + " Props (ball, care)."}],
               "shots": [
                   {"scene_id": "scene-1", "characters": ["Meera"],
                    "start_seconds": i * 4, "end_seconds": i * 4 + 4,
                    "environment": self.VERSE,
                    "action": action, "staging": "The line is visible "
                    "from the first frame.", "camera": "Medium shot.",
                    "lighting": "Soft light.",
                    "dialogue": [{"time_seconds": i * 4 + 0.5,
                                  "speaker": "Meera", "text": line,
                                  "delivery": delivery}]}
                   for i, (action, line, delivery) in enumerate(zip(
                       ("Meera sighs sadly holding a red ball by the "
                        "window, rain in the garden.",
                        "Meera smiles happily holding the ball, rain "
                        "continues.",
                        "Meera drops the ball and sighs sadly.",
                        "Meera walks to the open door holding the "
                        "ball, smiling."),
                       sung_lines(self.VERSE),
                       ("sad and slow", "hopeful and rising pitch",
                        "hopeful and rising pitch",
                        "happy and bright")))],
               "soundscape": [
                   {"sound": "rain", "start_seconds": 0,
                    "end_seconds": 7.6, "level": "soft"},
                   {"sound": "footsteps", "start_seconds": 12.2,
                    "end_seconds": 14.2, "level": "soft"}]}
        fixed = correct_raw_plan(raw, self.VERSE, self.CAST, 16,
                                 sung_lines(self.VERSE),
                                 lip_synced=True, ambience=True)
        env = fixed["environments"][0]["description"]
        self.assertIn("Environment of the bedroom", env)
        # "holding a red ball by the window" is one ball, not "ball by".
        self.assertNotIn("exactly one ball by", env)
        self.assertEqual(env.count("exactly one ball exists"), 1)
        self.assertNotIn("(ball, care)", env)
        deliveries = [d["delivery"] for s in fixed["shots"]
                      for d in s["dialogue"]]
        self.assertTrue(all("hopeful" not in d for d in deliveries))
        self.assertIn("sung, sad", deliveries[0])
        self.assertIn("sung, happy", deliveries[-1])
        self.assertNotIn("line is visible",
                         " ".join(s["staging"] for s in fixed["shots"]))
        self.assertIn("visibly picks up the ball",
                      fixed["shots"][-1]["action"])
        self.assertIn("visibly opens the door",
                      fixed["shots"][-1]["action"])
        rain = [c for c in fixed["soundscape"] if c["sound"] == "rain"]
        self.assertEqual(len(rain), 1)
        self.assertEqual(rain[0]["end_seconds"], 12.0)
        steps = [c for c in fixed["soundscape"]
                 if c["sound"] == "footsteps"]
        self.assertEqual(steps[0]["end_seconds"], 16.0)
        self.assertEqual(plan_quality_issues(
            {**fixed, "duration_seconds": 16}, self.VERSE,
            ambience=True, lip_synced=True,
            selected_names=["Meera"]), [])

    def test_slice_of_bread_is_not_chopping(self):
        from tara.prompt_quality import generic_sound_mix
        shots = [{"start_seconds": 0, "end_seconds": 10,
                  "action": "A slice of bread rests on a plate in the "
                            "kitchen."}]
        mix = generic_sound_mix("kitchen, slice of bread", shots, 10)
        self.assertNotIn("chopping", [c["sound"] for c in mix])
        shots[0]["action"] = "Hands slicing bread on a board."
        mix = generic_sound_mix("kitchen", shots, 10)
        self.assertIn("chopping", [c["sound"] for c in mix])

    def test_emotion_switches_at_change_event_not_midpoint(self):
        from tara.prompt_quality import (emotion_arc_for_actions,
                                         harmonize_emotion)
        brief = ("emotions changing from sad to happy when the clouds "
                 "clear out and sun shines")
        actions = ["stands by window sad", "holds ball sadly",
                   "pouts longing to play",
                   "clouds clear revealing bright sunlight, smiles"]
        self.assertEqual(emotion_arc_for_actions(brief, actions),
                         ["sad", "sad", "sad", "happy"])
        self.assertNotIn("pout", harmonize_emotion(
            "clutching the ball with a pout", "happy"))


class StickPlanContradictionTests(unittest.TestCase):
    def _plan(self, action, characters=None, who=None):
        return {"characters": characters or [],
                "shots": [{
                    "scene_id": "scene-1",
                    "environment": "A village path with houses on the left, "
                                   "trees in the background and a gate at "
                                   "the right in locked positions.",
                    "action": action,
                    "staging": "The stick figure is visible from the first "
                               "frame in its locked place.",
                    "camera": "Slow push-in.",
                    "lighting": "Warm evening light from the left.",
                    "characters": who or [],
                    "dialogue": []}],
                "narration": [{"text": "Ravi walked home.",
                               "time_seconds": 0}],
                "soundscape": []}

    def test_no_visible_characters_and_no_subtitles_rejected(self):
        from tara.prompt_quality import plan_quality_issues
        plan = self._plan(
            "No visible characters; no subtitles anywhere in the picture.")
        issues = " ".join(plan_quality_issues(
            plan, "Ravi walks home at night with a lamp.",
            narration=True, stick_cast_mode="single", stick_captions=True))
        self.assertIn("no visible stick character", issues)
        self.assertIn("says no visible characters", issues)
        self.assertIn("captions are on", issues)

    def test_stick_cast_staged_passes_contradiction_gate(self):
        from tara.prompt_quality import plan_quality_issues
        plan = self._plan(
            "The stick figure walks along the path holding a lamp.",
            characters=[{"name": "the stick figure",
                         "visual_identity": "one stick figure with a lamp"}],
            who=["the stick figure"])
        issues = " ".join(plan_quality_issues(
            plan, "Ravi walks home at night with a lamp.",
            narration=True, stick_cast_mode="single", stick_captions=True))
        self.assertNotIn("stick character", issues)
        self.assertNotIn("captions are on", issues)
        self.assertNotIn("invented", issues)
