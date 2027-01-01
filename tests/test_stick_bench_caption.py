"""Mac bc7bc2e defects: bench semantics, caption fragmentation,
label stacking, finish plaque, soundscape scene alignment, HUD leak."""
import unittest

from tara.stick_cinematic3d import render_cinematic3d_scene
from tara.stick_figure import Figure, Scene, plan_scenes
from tara.stick_growth import (apply_brief_semantics, caption_chunk,
                               caption_cue_schedule, hud_relevant,
                               label_layout, parse_brief_semantics,
                               render_growth_frame, semantics_issues)

CAST = [Figure("Hero", color=(214, 48, 49), accessory="cap"),
        Figure("Rival", color=(45, 110, 255), accessory="scarf")]
BENCH_BRIEF = ("10-second stick figure video, single figure on a quiet "
               "street: the figure walks in, sits down on a street bench "
               "and rests, then stands up from the bench and walks away "
               "down the street. Calm, clear sit, stand and walk "
               "actions, one figure only.")


def make_scene(**kw):
    scene = Scene(render_style="growth", caption_format="captions_only",
                  captions=True, duration=2.0, figures=[0],
                  scene_index=0, scene_count=4)
    for key, value in kw.items():
        setattr(scene, key, value)
    return scene


class BriefSemanticsTests(unittest.TestCase):
    def test_bench_sequence_parsed_in_order(self):
        self.assertEqual(parse_brief_semantics(BENCH_BRIEF), [
            {"action": "walk", "place": "street"},
            {"action": "sit", "place": "bench"},
            {"action": "stand", "place": "bench"},
            {"action": "walk", "place": "street"}])

    def test_varied_places_and_actions(self):
        beats = parse_brief_semantics(
            "She walks into the room, points at the window and waves, "
            "then sleeps. He carries a bag up the stairs and runs on "
            "the track.")
        self.assertEqual([b["action"] for b in beats],
                         ["walk", "point", "wave", "sleep",
                          "carry", "run"])
        self.assertEqual([b["place"] for b in beats],
                         ["room", "room", "room", "room",
                          "stairs", "track"])

    def test_metaphor_yields_no_beats(self):
        self.assertEqual(parse_brief_semantics(
            "Steady daily steps beat a fast start. Consistency wins."),
            [])

    def test_mapping_onto_scenes_and_validation(self):
        beats = parse_brief_semantics(BENCH_BRIEF)
        records = []
        for i in range(4):
            scene = make_scene(scene_index=i)
            apply_brief_semantics(scene, beats, i, 4)
            records.append({"action": scene.action,
                            "place": scene.place,
                            "action_sequence": scene.action_sequence})
        self.assertEqual([(r["action"], r["place"]) for r in records],
                         [("walk", "street"), ("sit", "bench"),
                          ("stand", "bench"), ("walk", "street")])
        self.assertEqual(semantics_issues(BENCH_BRIEF, records), [])
        # The Mac failure (all street walking) is flagged, not silent.
        bad = [{"action": "walk", "place": "city"}] * 4
        issues = semantics_issues(BENCH_BRIEF, bad)
        self.assertTrue(any("sit" in i and "bench" in i
                            for i in issues), issues)

    def test_plan_scenes_bench(self):
        _cast, scenes = plan_scenes(
            "He walks in. He sits on the bench. He stands up. "
            "He walks away down the street.", "single")
        self.assertEqual([(s.action, s.place) for s in scenes],
                         [("walk", "village"), ("sit", "bench"),
                          ("stand", "bench"), ("walk", "street")])

    def test_bench_rendered_sit_stand_walk(self):
        beats = parse_brief_semantics(BENCH_BRIEF)
        for i, progress in ((0, 0.5), (1, 0.8), (2, 0.8), (3, 0.5)):
            scene = make_scene(scene_index=i, narration="A quiet moment.")
            apply_brief_semantics(scene, beats, i, 4)
            _img, _marks, info = render_cinematic3d_scene(
                CAST[:1], scene, 1.0, 288, 512, progress=progress)
            self.assertTrue(info["bench"], (i, info))
            self.assertEqual(info["action"], beats[i]["action"])


class HudGatingTests(unittest.TestCase):
    def test_single_non_race_no_hud(self):
        scene = make_scene(action="walk", place="street",
                           narration="A quiet moment on a busy street.")
        self.assertFalse(hud_relevant(scene, 1))
        scene.action = "sit"
        scene.place = "bench"
        self.assertFalse(hud_relevant(scene, 1))

    def test_race_and_stairs_hud(self):
        race = make_scene(action="run", place="track", figures=[0, 1],
                          narration="Consistency wins every time.",
                          outcome="hero_wins")
        self.assertTrue(hud_relevant(race, 2))
        stairs = make_scene(action="walk", place="stairs",
                            narration="He climbs the staircase.")
        self.assertTrue(hud_relevant(stairs, 1))


class CaptionTests(unittest.TestCase):
    CUES = ["Consistency beats speed in every race.",
            "A fast start looks promising at first.",
            "But steady daily steps build unstoppable momentum.",
            "Consistency wins every time.",
            "Keep moving forward."]

    def test_frame_sampled_prefix_of_current_cue_only(self):
        schedule = caption_cue_schedule(self.CUES, 5, 10.0)
        for entry in schedule:
            for k in range(21):
                shown = caption_chunk(entry["text"], k / 20)
                self.assertTrue(entry["text"].startswith(shown),
                                (entry["text"], shown))
                # Never a fragment of another cue.
                for other in self.CUES:
                    if other != entry["text"] and shown:
                        self.assertNotEqual(shown, other)
            self.assertEqual(caption_chunk(entry["text"], 0.6),
                             entry["text"])
            self.assertEqual(caption_chunk(entry["text"], 1.0),
                             entry["text"])

    def test_cue_spans_scenes_not_split(self):
        schedule = caption_cue_schedule(
            ["A quiet moment on a busy street.",
             "Taking a breath in the stillness.",
             "Moving forward with peace."], 4, 10.0)
        self.assertEqual(len(schedule), 4)
        self.assertEqual(len({e["cue_index"] for e in schedule}), 3)
        self.assertTrue(all(e["text"].endswith(".")
                            for e in schedule))

    def test_caption_pill_bottom_in_tableau(self):
        # Final warm scene: caption pill at bottom, no top text.
        scene = make_scene(scene_index=3, scene_count=4, action="walk",
                           place="street",
                           narration="Moving forward with peace.")
        img = render_growth_frame(CAST[:1], scene, 1.0, 288, 512,
                                  progress=0.9)
        # Pill is near-black with gold outline in the bottom band.
        bottom = [img.getpixel((x, y)) for x in range(40, 250, 4)
                  for y in range(455, 500, 4)]
        self.assertTrue(any(sum(px) < 60 for px in bottom))


class LabelTests(unittest.TestCase):
    def test_always_present_and_separated(self):
        marks = [(520, 700, "HERO", (1, 2, 3)),
                 (545, 705, "RIVAL", (4, 5, 6))]
        placed = label_layout(marks, [170, 190],
                              banner_rect=(350, 560, 730, 640))
        self.assertTrue(all(p[6] for p in placed))
        (x0, y0), (x1, y1) = (placed[0][0], placed[0][1]), \
            (placed[1][0], placed[1][1])
        self.assertTrue(abs(x0 - x1) >= 206 or abs(y0 - y1) >= 84,
                        placed)

    def test_banner_overlap_offsets_not_removes(self):
        placed = label_layout([(540, 660, "RIVAL", (4, 5, 6))], [190],
                              banner_rect=(350, 560, 730, 640))
        self.assertTrue(placed[0][6])
        self.assertGreater(placed[0][1] - 34, 640)


class FinishTests(unittest.TestCase):
    def race_scene(self, index=4, count=5):
        return make_scene(scene_index=index, scene_count=count,
                          action="run", place="track", figures=[0, 1],
                          narration="Keep moving forward.",
                          outcome="hero_wins", duration=2.0)

    def test_plaque_frontmost_pixel_probe(self):
        scene = self.race_scene()
        img, _marks, info = render_cinematic3d_scene(
            CAST, scene, 1.5, 576, 1024, progress=0.9)
        rect = info["finish_screen"]["banner_rect_px"]
        self.assertIsNotNone(rect)
        x0, y0, x1, y1 = [int(v) for v in rect]
        # Plaque interior is its dark fill / gold text, never the
        # near-post grey splitting it vertically.
        column = [img.getpixel(((x0 + x1) // 2, y))
                  for y in range(y0 + 2, y1 - 2, 3)]
        post_grey = [px for px in column
                     if abs(px[0] - 48) < 14 and abs(px[1] - 56) < 14
                     and abs(px[2] - 74) < 14]
        self.assertEqual(post_grey, [])

    def test_overtake_lane_separation(self):
        # Near the pass lanes converge slightly (diagonal camera
        # otherwise cancels the x gap and stacks the bodies) while
        # head screen separation stays clear.
        scene = self.race_scene(index=3)
        _img, _m, info = render_cinematic3d_scene(
            CAST, scene, 1.0, 576, 1024, progress=0.95)
        self.assertLess(abs(info["lanes_z"][0]), 0.55)
        self.assertLess(abs(info["lanes_z"][1]), 0.55)
        hero, rival = info["figures"]
        self.assertGreater(abs(hero["x_px"] - rival["x_px"]), 40)


class SoundscapeAlignmentTests(unittest.TestCase):
    def test_scene_reviews_align_with_verified_verdict(self):
        from tara.soundscape import (align_scene_soundscape_reviews,
                                     export_soundscape_verdict)
        verdict = export_soundscape_verdict(
            {"stick_caption_format": "captions_only",
             "stick_music": True, "ambience_requested": True},
            [{"music": {"kind": "driving"}}],
            {"present": True, "integrated_lufs": -14.44}, None)
        self.assertEqual(verdict["status"], "verified")
        self.assertNotIn("reason", verdict)
        aligned = align_scene_soundscape_reviews(
            ["mixed", "mixed", "mixed", "unverified", "mixed"], verdict)
        self.assertEqual(aligned, ["verified"] * 5)


if __name__ == "__main__":
    unittest.main()
