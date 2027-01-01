"""Generic race finish-line visibility: goal model, HUD, world gantry.

The defect: race videos showed counters and an overtake but no
finish line ever appeared, so the payoff crossing was unseen.  The
goal is now derived from the race distance model (finish_m = winner
distance at the crossing progress), established from t=0 by the HUD
progress bar + start line, approached through to-go boards and a
world-anchored gantry, and crossed visibly in the final scene --
for every competition outcome, and never for non-race stories.
"""
import unittest

from tara.stick_cinematic3d import goal_rel_x, render_cinematic3d_scene, \
    set_kind
from tara.stick_figure import Figure, Scene, render_frame
from tara.stick_growth import (draw_goal_overlay, goal_hud_geometry,
                               hud_counter_values, hud_gap_label,
                               outcome_issues, outcome_record, race_goal,
                               race_state, render_growth_frame, story_outcome)

CAST = [Figure("Maya", color=(214, 48, 49), accessory="cap"),
        Figure("Rival", color=(45, 110, 255), accessory="scarf")]


def race_scene(index=4, outcome="hero_wins", **kw):
    scene = Scene(render_style="growth", caption_format="captions_only",
                  captions=True, duration=2.0, figures=[0, 1],
                  scene_index=index, scene_count=5, action="run",
                  place="track", outcome=outcome,
                  narration="Steady steps beat a fast start in the race")
    scene.timeline_start = index / 5
    scene.timeline_end = (index + 1) / 5
    for key, value in kw.items():
        setattr(scene, key, value)
    return scene


def info_at(s_progress, outcome="hero_wins", **kw):
    """Render info at an exact story progress (single-scene timeline)."""
    scene = race_scene(0, outcome, scene_count=1, **kw)
    scene.timeline_start, scene.timeline_end = 0.0, 1.0
    _img, _marks, info = render_cinematic3d_scene(
        CAST, scene, 1.6, 288, 512, progress=s_progress)
    return info


class GoalModelTests(unittest.TestCase):
    def test_finish_derived_from_distance_model(self):
        for outcome in ("hero_wins", "hero_loses", "draw", "time_trial"):
            goal = race_goal(outcome)
            self.assertTrue(0.92 <= goal["crossing_progress"] <= 0.96)
            self.assertEqual(goal["start_m"], 0.0)
            at_crossing = race_state(goal["crossing_progress"], outcome)
            winner_m = at_crossing["rival_m"] if outcome == "hero_loses" \
                else at_crossing["hero_m"]
            self.assertAlmostEqual(goal["finish_m"], winner_m, places=6)
        self.assertIsNone(race_goal(""))
        self.assertIsNone(race_goal("stand"))

    def test_winner_crosses_loser_never_does(self):
        for outcome, winner, loser in (("hero_wins", "hero", "rival"),
                                       ("hero_loses", "rival", "hero")):
            final = race_state(1.0, outcome)
            self.assertTrue(final[f"{winner}_crossed"], outcome)
            self.assertFalse(final[f"{loser}_crossed"], outcome)
            self.assertLess(final[f"{loser}_m"], final["finish_m"])
        draw = race_state(0.94, "draw")
        self.assertTrue(draw["hero_crossed"] and draw["rival_crossed"])
        self.assertAlmostEqual(draw["hero_m"], draw["rival_m"], places=6)
        solo = race_state(1.0, "time_trial")
        self.assertTrue(solo["hero_crossed"])

    def test_outcome_detection_draw_and_time_trial(self):
        self.assertEqual(story_outcome("They cross the line together"),
                         "draw")
        self.assertEqual(story_outcome("The race ends in a draw"), "draw")
        self.assertEqual(story_outcome("She ran a time trial alone"),
                         "time_trial")
        self.assertEqual(story_outcome("He tried to beat the clock"),
                         "time_trial")   # not a rival win
        self.assertEqual(story_outcome("Steady steps beat a fast start"),
                         "hero_wins")

    def test_counter_reaches_finish_at_crossing(self):
        scene = race_scene(4)
        scene._hud_progress = 0.7       # story progress 0.94
        vals, unit = hud_counter_values(scene, 1.4, 4, 5)
        self.assertEqual(unit, "M")
        self.assertLessEqual(abs(vals[0] - race_goal("hero_wins")
                                 ["finish_m"]), 1.0)
        self.assertIn(f"+{vals[0] - vals[1]}",
                      hud_gap_label(["MAYA", "RIVAL"], vals, unit))

    def test_hud_geometry_consistent_and_no_overlap(self):
        state = race_state(0.94, "hero_wins")
        g = goal_hud_geometry(state)
        self.assertAlmostEqual(g["hero_x"], g["flag_x"], delta=2.0)
        self.assertLess(g["rival_x"], g["flag_x"] - 40)
        x0, y0, x1, y1 = g["rect"]
        self.assertGreater(y0, 304)          # below the gap pill
        self.assertLess(y1, 420)             # above labels/captions
        self.assertTrue(0 < x0 < x1 < 1080)
        final = goal_hud_geometry(race_state(1.0, "hero_wins"))
        self.assertGreater(final["hero_x"], final["flag_x"])  # past it
        self.assertLess(final["rival_x"], final["flag_x"])

    def test_outcome_record_and_issues_carry_goal(self):
        record = outcome_record(race_scene(4), 4, 5, progress=1.0)
        self.assertAlmostEqual(record["finish_m"], 74.7, delta=0.2)
        self.assertEqual(record["crossing_progress"], 0.94)
        self.assertAlmostEqual(record["crossing_time_s"], 9.4, delta=0.05)
        self.assertTrue(record["hero_crossed"])
        self.assertFalse(record["rival_crossed"])
        self.assertEqual(outcome_issues("hero_wins", record), [])
        bad = dict(record, rival_crossed=True)
        self.assertTrue(outcome_issues("hero_wins", bad))
        draw = outcome_record(race_scene(4, "draw"), 4, 5, progress=1.0)
        self.assertEqual(outcome_issues("draw", draw), [])
        solo = outcome_record(race_scene(4, "time_trial", figures=[0]),
                              4, 5, progress=1.0)
        self.assertEqual(outcome_issues("time_trial", solo), [])


class WorldGoalTests(unittest.TestCase):
    def test_opening_start_visible_goal_established(self):
        info = info_at(0.05)
        self.assertTrue(info["start_screen"]["visible"], info)
        self.assertIsNotNone(info["goal"])
        self.assertEqual(info["goal"]["finish_m"],
                         race_goal("hero_wins")["finish_m"])

    def test_approach_and_crossing_visible(self):
        # True world anchor: at 75% the finish is still ~18 m ahead,
        # off-frame to the travel side (HUD bar + boards establish
        # the goal); it enters through the frame edge as the camera
        # approaches and is fully framed/readable at the crossing.
        approach = info_at(0.75)["finish_screen"]
        self.assertFalse(approach["visible"], approach)
        self.assertGreater(approach["x_px"], 288)
        near = info_at(0.85)["finish_screen"]
        crossing = info_at(0.94)
        self.assertGreater(approach["rel_x"], near["rel_x"])
        self.assertGreater(near["rel_x"], crossing["finish_screen"]
                           ["rel_x"])
        # finish world x is constant; screen x moves monotonically
        # toward/behind the racers as the camera tracks forward
        self.assertAlmostEqual(approach["world_x"],
                               crossing["finish_screen"]["world_x"])
        self.assertGreater(approach["x_px"], near["x_px"])
        self.assertGreater(near["x_px"],
                           crossing["finish_screen"]["x_px"])
        self.assertTrue(crossing["finish_screen"]["visible"])
        self.assertGreater(crossing["finish_screen"]["alpha"], 0.9)
        # winner figure and finish line coincide on the crossing frame
        hero_rel = crossing["figures"][0]["rel_x"]
        self.assertAlmostEqual(hero_rel,
                               crossing["finish_screen"]["rel_x"], delta=0.03)
        self.assertTrue(crossing["finish_screen"]["hero_crossed"])
        after = info_at(0.97)
        self.assertGreater(after["finish_screen"]["broken"], 0.5)
        self.assertGreater(after["figures"][0]["rel_x"],
                           after["finish_screen"]["rel_x"])
        self.assertLess(after["figures"][1]["rel_x"],
                        after["finish_screen"]["rel_x"])
        self.assertFalse(after["finish_screen"]["rival_crossed"])

    def test_hero_loses_rival_crosses_hero_short(self):
        info = info_at(0.97, "hero_loses")
        fs = info["finish_screen"]
        self.assertTrue(fs["rival_crossed"])
        self.assertFalse(fs["hero_crossed"])
        self.assertGreater(info["figures"][1]["rel_x"], fs["rel_x"])
        self.assertLess(info["figures"][0]["rel_x"], fs["rel_x"])

    def test_draw_both_cross_together(self):
        info = info_at(0.94, "draw")
        fs = info["finish_screen"]
        self.assertTrue(fs["hero_crossed"] and fs["rival_crossed"])
        self.assertAlmostEqual(info["figures"][0]["rel_x"],
                               info["figures"][1]["rel_x"], delta=0.02)
        self.assertAlmostEqual(info["figures"][0]["rel_x"], fs["rel_x"],
                               delta=0.03)

    def test_single_runner_time_trial(self):
        info = info_at(0.85, "time_trial", figures=[0])
        self.assertTrue(info["finish_screen"]["visible"])
        after = info_at(0.97, "time_trial", figures=[0])
        self.assertTrue(after["finish_screen"]["hero_crossed"])
        self.assertGreater(after["figures"][0]["rel_x"],
                           after["finish_screen"]["rel_x"])
        scene = race_scene(4, "time_trial", figures=[0])
        scene._hud_progress = 0.7
        vals, _unit = hud_counter_values(scene, 1.4, 4, 5)
        self.assertEqual(len(vals), 1)
        self.assertLessEqual(abs(vals[0] - race_goal("time_trial")
                                 ["finish_m"]), 1.0)

    def test_direction_mirrored_finish_approach(self):
        rels = [info_at(s, direction=-1)["finish_screen"]["rel_x"]
                for s in (0.75, 0.85, 0.94, 0.97)]
        self.assertTrue(all(r < 0 for r in rels), rels)   # finish left
        self.assertEqual(rels, sorted(rels))               # approaches
        info = info_at(0.97, direction=-1)
        self.assertLess(info["figures"][0]["rel_x"],
                        info["finish_screen"]["rel_x"])   # hero past it
        self.assertGreater(info["figures"][1]["rel_x"],
                           info["finish_screen"]["rel_x"])

    def test_continuity_monotonic_bounded_no_pop(self):
        rels, alphas = [], []
        for k in range(0, 101):
            state = race_state(k / 100, "hero_wins")
            rels.append(goal_rel_x(state["finish_m"], state["cam_m"]))
            alphas.append(info_at(k / 100)["finish_screen"]["alpha"]
                          if k % 10 == 0 else None)
        self.assertEqual(rels, sorted(rels, reverse=True))
        for a, b in zip(rels, rels[1:]):
            # bounded per 1% of story (~0.006 m/frame at 24 fps/10 s)
            self.assertLessEqual(abs(b - a), 0.14)
        seen = [a for a in alphas if a is not None]
        for a, b in zip(seen, seen[1:]):
            self.assertLessEqual(abs(b - a), 1.0)

    def test_to_go_boards_count_down(self):
        drawn = []
        for s in (0.3, 0.5, 0.7, 0.85):
            boards = info_at(s)["boards"]
            drawn += [b["to_go_m"] for b in boards if b["drawn"]]
        self.assertTrue(drawn)
        self.assertEqual(max(drawn), 50)
        self.assertIn(10, drawn)

    def test_varied_duration_and_energy(self):
        for duration, energy in ((1.2, 0.2), (6.0, 0.95), (3.0, 0.5)):
            info = info_at(0.9, duration=duration, energy=energy)
            self.assertTrue(info["finish_screen"]["visible"],
                            (duration, energy))

    def test_poster_winner_past_finish_rival_behind(self):
        scene = race_scene(0)
        _img, _marks, info = render_cinematic3d_scene(
            CAST, scene, 1.2, 288, 512, progress=0.85, poster=True)
        fs = info["finish_screen"]
        self.assertTrue(fs["visible"] and fs["hero_crossed"])
        self.assertGreater(info["figures"][0]["rel_x"], fs["rel_x"])
        self.assertLess(info["figures"][1]["rel_x"], fs["rel_x"])


class NonRaceAndSemanticsTests(unittest.TestCase):
    def test_non_race_no_markers(self):
        for kw in (dict(action="sit", place="village", outcome="",
                        narration="They rested together on the bench"),
                   dict(action="walk", place="city", outcome="",
                        narration="She walked through the city"),
                   dict(action="point", place="house", outcome="",
                        narration="At home she pointed at the window")):
            info = info_at(0.9, **kw)
            self.assertIsNone(info["goal"], kw)
            self.assertIsNone(info["finish_screen"], kw)
            self.assertIsNone(info["start_screen"], kw)

    def test_goal_overlay_only_for_competition(self):
        from PIL import Image
        img = Image.new("RGB", (288, 512), (10, 14, 26))
        bench = race_scene(2, "", action="sit", place="village",
                           narration="They rested on the bench")
        self.assertIs(draw_goal_overlay(img, bench, 0.5), img)
        race = race_scene(2)
        out = draw_goal_overlay(img, race, 0.5)
        self.assertIsNot(out, img)
        gold = sum(1 for px in out.getdata()
                   if px[0] > 180 and px[1] > 120 and px[2] < 110)
        self.assertGreater(gold, 40)      # FINISH label + bar fill

    def test_metaphor_steps_race_finish_yes_staircase_no(self):
        scene = race_scene(4, narration="Steady steps beat a fast start",
                           place="village")
        self.assertEqual(set_kind(scene), "track")
        info = info_at(0.9, narration="Steady steps beat a fast start",
                       place="village")
        self.assertTrue(info["finish_screen"]["visible"])

    def test_literal_stairs_competition_top_step_marker(self):
        kw = dict(narration="He climbed the stairs to the door and "
                            "wins the race", place="stairs", action="walk")
        self.assertEqual(set_kind(race_scene(4, **kw)), "stairs")
        info = info_at(0.9, **kw)
        self.assertTrue(info["finish_screen"]["stairs_top_step"])
        plain = info_at(0.9, outcome="",
                        narration="He climbed the stairs to the door",
                        place="stairs", action="walk")
        self.assertIsNone(plain["finish_screen"])


class PixelProbeTests(unittest.TestCase):
    def _gold_and_checker(self, img, box):
        x0, y0, x1, y1 = [int(v) for v in box]
        gold = white = black = 0
        for y in range(max(0, y0), min(img.height, y1)):
            for x in range(max(0, x0), min(img.width, x1)):
                r, g, b = img.getpixel((x, y))
                if r > 180 and g > 120 and b < 120:
                    gold += 1
                if r > 205 and g > 205 and b > 205:
                    white += 1
                if r < 45 and g < 50 and b < 70:
                    black += 1
        return gold, white, black

    def test_opening_hud_goal_bar_pixels(self):
        img = render_growth_frame(CAST, race_scene(0), 0.5, 576, 1024,
                                  progress=0.25)
        # HUD bar block: design y 306..376 -> px at 576x1024
        gold, white, black = self._gold_and_checker(
            img, (60, 155, 520, 205))
        self.assertGreater(gold, 60)      # FINISH label + progress fill
        self.assertGreater(white, 20)     # checkered flag on the bar
        self.assertGreater(black, 20)

    def test_crossing_frame_checker_and_banner_pixels(self):
        scene = race_scene(4)
        _img, _m, info = render_cinematic3d_scene(
            CAST, scene, 1.5, 576, 1024, progress=0.75)
        fs = info["finish_screen"]
        self.assertTrue(fs["visible"] and fs["hero_crossed"])
        img = render_growth_frame(CAST, scene, 1.5, 576, 1024,
                                  progress=0.75)
        gold, white, black = self._gold_and_checker(
            img, (fs["x_px"] - 90, fs["base_y_px"] - 110,
                  fs["x_px"] + 90, fs["base_y_px"] + 10))
        self.assertGreater(white, 150)    # checkered strip under feet
        self.assertGreater(black, 150)
        gold_top, _w, _b = self._gold_and_checker(
            img, (fs["x_px"] - 110, fs["top_y_px"] - 10,
                  fs["x_px"] + 110, fs["top_y_px"] + 90))
        self.assertGreater(gold_top, 40)  # FINISH banner text

    def test_other_styles_show_goal_bar(self):
        for style in ("doodle", "depth", "tile"):
            scene = race_scene(2)
            scene.render_style = style
            img = render_frame(CAST, scene, 1.0, 288, 512, progress=0.5)
            self.assertEqual(img.size, (288, 512), style)
            gold, _w, _b = self._gold_and_checker(img, (20, 60, 270, 110))
            self.assertGreater(gold, 15, style)


if __name__ == "__main__":
    unittest.main()
