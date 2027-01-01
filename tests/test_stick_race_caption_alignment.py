"""Race caption/state alignment (Mac race smoke, 2027-01-01).

"Catches up" was captioned while the gap was still widening to
~9 m and "Overtakes the rival" while the rival was +7 m ahead:
word-count pacing drifted ahead of the race speed curves.  Event
cues must not start before the rendered race state supports them,
for any wording/outcome, with total/order/whole cues/payoff hold
preserved.
"""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tara.stick_growth import (align_race_scene_counts,
                               caption_cue_schedule, race_event_progress,
                               race_state, timing_race_outcome)

EVIDENCE = ["Steady steps win the race.",
            "Keep running with steady steps.",
            "Continuously catches up.",
            "Overtakes the rival.",
            "Steady steps win the race."]


def unique_cues(schedule):
    seen = {}
    for entry in schedule:
        seen.setdefault(entry["cue_index"], entry)
    return [seen[k] for k in sorted(seen)]


class RaceCaptionAlignmentTests(unittest.TestCase):
    def assert_aligned(self, cues, outcome, catch_i, overtake_i,
                       payoff_i, total=10.0, scenes=5):
        schedule = caption_cue_schedule(
            cues, scenes, total, outcome=outcome)
        entries = unique_cues(schedule)
        # Total, order and whole cues preserved.
        self.assertAlmostEqual(schedule[-1]["end"], total, places=2)
        self.assertEqual([e["text"] for e in entries], cues)
        starts = [e["cue_start"] for e in entries]
        self.assertEqual(starts, sorted(starts))
        events = race_event_progress(outcome)
        overtaker = "rival" if outcome == "hero_loses" else "hero"
        leader = "hero" if overtaker == "rival" else "rival"

        def state_at(seconds):
            return race_state(seconds / total, outcome)

        def lead_at(seconds):
            state = state_at(seconds)
            return state[f"{leader}_m"] - state[f"{overtaker}_m"]

        # Catch-up: gap already narrowing, overtaker still behind.
        catch = entries[catch_i]
        self.assertGreaterEqual(
            catch["cue_start"], events["narrowing"] * total - 0.01)
        state = state_at(catch["cue_start"])
        self.assertGreater(state[f"{overtaker}_v"],
                           state[f"{leader}_v"])
        self.assertGreater(lead_at(catch["cue_start"]), 0)
        # Overtake: pass imminent at cue start, inside the cue.
        overtake = entries[overtake_i]
        self.assertGreaterEqual(
            overtake["cue_start"], events["imminent"] * total - 0.01)
        self.assertLessEqual(lead_at(overtake["cue_start"]), 4.5)
        self.assertLessEqual(overtake["cue_start"],
                             events["pass"] * total)
        self.assertGreaterEqual(
            overtake["cue_start"] + overtake["cue_duration"],
            events["pass"] * total)
        # Payoff: winner already ahead, crossing inside the cue,
        # payoff hold kept.
        payoff = entries[payoff_i]
        self.assertLess(lead_at(payoff["cue_start"]), 0)
        self.assertLessEqual(payoff["cue_start"],
                             events["crossing"] * total)
        self.assertGreaterEqual(
            payoff["cue_start"] + payoff["cue_duration"],
            events["crossing"] * total)
        self.assertGreaterEqual(payoff["cue_duration"], 1.4)
        return entries

    def test_evidence_cues_align_with_race_state(self):
        entries = self.assert_aligned(
            EVIDENCE, "hero_wins", catch_i=2, overtake_i=3, payoff_i=4)
        # The opening thesis line is a hook, not event narration:
        # it stays at the start while its payoff repeat is aligned.
        self.assertEqual(entries[0]["cue_start"], 0.0)

    def test_varied_wording_hero_wins(self):
        self.assert_aligned(
            ["A fast start for the rival.",
             "She kept her rhythm.",
             "She is closing the gap.",
             "She takes the lead.",
             "She crosses the finish line first."],
            "hero_wins", catch_i=2, overtake_i=3, payoff_i=4)
        self.assert_aligned(
            ["He ran fast at the start",
             "Then he looked sideways and slowed down",
             "Steady steps kept going every day",
             "He passed his tired rival",
             "He wins the race today"],
            "hero_wins", catch_i=3, overtake_i=3, payoff_i=4)

    def test_hero_loses_mirror(self):
        cues = ["He started fast.",
                "The rival kept a steady pace.",
                "The rival catches up.",
                "The rival passes him.",
                "He loses the race."]
        # Detected from the cues alone, and explicit outcome alike.
        self.assertEqual(timing_race_outcome(" ".join(cues)),
                         "hero_loses")
        self.assert_aligned(cues, "hero_loses", catch_i=2,
                            overtake_i=3, payoff_i=4)
        entries = unique_cues(caption_cue_schedule(cues, 5, 10.0))
        events = race_event_progress("hero_loses")
        self.assertGreaterEqual(entries[2]["cue_start"],
                                events["narrowing"] * 10 - 0.01)
        self.assertGreaterEqual(entries[3]["cue_start"],
                                events["imminent"] * 10 - 0.01)

    def test_draw_crossing_inside_final_cue(self):
        cues = ["Both runners start together.",
                "They run side by side.",
                "Neither gives up.",
                "They stay level.",
                "They cross the line together."]
        entries = unique_cues(caption_cue_schedule(
            cues, 5, 10.0, outcome="draw"))
        crossing = race_event_progress("draw")["crossing"] * 10
        final = entries[-1]
        self.assertLessEqual(final["cue_start"], crossing)
        self.assertGreaterEqual(
            final["cue_start"] + final["cue_duration"], crossing)
        self.assertGreaterEqual(final["cue_start"], crossing - 2.5)
        for entry in entries:      # level throughout, as drawn
            state = race_state(entry["cue_start"] / 10, "draw")
            self.assertAlmostEqual(state["hero_m"], state["rival_m"])

    def test_aphorism_and_non_race_cues_unchanged(self):
        bench = ["Consistency beats speed in every race.",
                 "A fast start looks promising at first.",
                 "But steady daily steps build unstoppable momentum.",
                 "Consistency wins every time.",
                 "Keep moving forward."]
        entries = unique_cues(caption_cue_schedule(bench, 5, 10.0))
        self.assertEqual([round(e["cue_start"], 2) for e in entries],
                         [0.0, 2.03, 4.19, 6.36, 8.11])
        quiet = ["A quiet moment on a busy street.",
                 "Taking a breath in the stillness.",
                 "Moving forward with peace."]
        schedule = caption_cue_schedule(quiet, 4, 10.0)
        self.assertEqual(len(schedule), 4)
        self.assertAlmostEqual(schedule[-1]["end"], 10.0, places=2)

    def test_spanned_scenes_still_align(self):
        texts = ["He ran fast at the start",
                 "Then he looked sideways and slowed down",
                 "Steady steps kept going every day",
                 "He passed his tired rival",
                 "He wins the race today"]
        schedule = caption_cue_schedule(texts, 7, 14.0)
        entries = unique_cues(schedule)
        events = race_event_progress("hero_wins")
        self.assertGreaterEqual(entries[3]["cue_start"],
                                events["imminent"] * 14 - 0.01)
        self.assertAlmostEqual(schedule[-1]["end"], 14.0, places=2)
        durations = [e["duration"] for e in schedule]
        self.assertGreaterEqual(durations[-1], 0.6 * max(durations))

    def test_merged_cues_keep_total_and_payoff(self):
        # Fewer scenes than cues merges beats into whole-cue blocks;
        # alignment is then best-effort under the readable floors,
        # but total/order/payoff-not-runt always hold.
        texts = ["He ran fast at the start",
                 "Then he looked sideways and slowed down",
                 "Steady steps kept going every day",
                 "He passed his tired rival",
                 "He wins the race today"]
        for scenes, total in ((3, 10.0), (2, 8.0), (1, 6.0)):
            schedule = caption_cue_schedule(texts, scenes, total)
            self.assertEqual(len(schedule), scenes)
            self.assertAlmostEqual(schedule[-1]["end"], total,
                                   places=2)
            durations = [e["duration"] for e in schedule]
            self.assertGreaterEqual(durations[-1],
                                    0.6 * max(durations))

    def test_voice_scene_counts_align_borrowing_only_silence(self):
        counts = align_race_scene_counts(
            [60] * 5, EVIDENCE, "hero_wins", 24,
            [38, 38, 38, 38, 46])
        self.assertEqual(sum(counts), 300)          # total preserved
        self.assertTrue(all(c >= m for c, m in
                            zip(counts, [38, 38, 38, 38, 46])))
        starts, cursor = [], 0
        for count in counts:
            starts.append(cursor / 24)
            cursor += count
        events = race_event_progress("hero_wins")
        total = 300 / 24
        self.assertGreaterEqual(starts[2],
                                events["narrowing"] * total - 0.01)
        self.assertGreaterEqual(starts[3],
                                events["imminent"] * total - 0.01)
        self.assertLessEqual(starts[3], events["pass"] * total)
        self.assertGreaterEqual(starts[4], events["pass"] * total)


class ProductionTimingAlignmentTests(unittest.TestCase):
    def _project(self, caption_format):
        shots = [{"start_seconds": i * 2, "end_seconds": i * 2 + 2,
                  "action": "run"} for i in range(5)]
        narration = [{"time_seconds": i * 2 + 0.3, "text": text}
                     for i, text in enumerate(EVIDENCE)]
        return {
            "id": "x", "frame_rate": 24, "target_duration": 10.0,
            "aspect_ratio": "9:16", "title": "Steady steps",
            "prompt": "Steady steps win the race on a track",
            "manifest": {
                "visual_style": "stick_figure",
                "stick_render_mode": "growth",
                "stick_caption_format": caption_format,
                "narration_requested": True,
                "source_brief": (
                    "On a flat running track, a hero starts behind "
                    "a rival, continuously catches up, overtakes "
                    "the rival, and crosses the finish line ahead "
                    "to win the race."),
                "story_plan": {"shots": shots, "narration": narration,
                               "dialogues": []}}}

    def test_captions_only_timing_aligns(self):
        from tara import production_timing
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("tara.scene_speech._synthesize_cue",
                           side_effect=AssertionError("no TTS")):
            prepared, timeline, _measured = \
                production_timing.prepare_timing(
                    self._project("captions_only"), Path(tmp),
                    settings=None, stop=threading.Event())
        self.assertEqual(sum(s["end"] - s["start"] for s in timeline),
                         240)
        starts = [s["start"] / 24 for s in timeline]
        events = race_event_progress("hero_wins")
        # Scene starts are when captions appear (frame-quantised).
        self.assertGreaterEqual(starts[2],
                                events["narrowing"] * 10 - 0.05)
        self.assertGreaterEqual(starts[3],
                                events["imminent"] * 10 - 0.05)
        self.assertLessEqual(starts[3], events["pass"] * 10)
        self.assertGreaterEqual(starts[4], events["pass"] * 10)
        cues = prepared["manifest"]["production_timing"]["narration"]
        self.assertEqual([c["text"] for c in cues], EVIDENCE)

    def test_voice_narration_timing_aligns(self):
        from tara import production_timing
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("tara.scene_speech._synthesize_cue",
                           return_value=(Path(tmp) / "cue.wav", None)), \
                mock.patch("tara.scene_speech._speech_seconds",
                           return_value=1.0), \
                mock.patch("tara.scene_speech.scene_speech"):
            prepared, timeline, _measured = \
                production_timing.prepare_timing(
                    self._project("narration"), Path(tmp),
                    settings=None, stop=threading.Event())
        total_frames = sum(s["end"] - s["start"] for s in timeline)
        self.assertEqual(total_frames, 300)   # voice total preserved
        total = total_frames / 24
        starts = [s["start"] / 24 for s in timeline]
        events = race_event_progress("hero_wins")
        self.assertGreaterEqual(starts[2],
                                events["narrowing"] * total - 0.05)
        self.assertGreaterEqual(starts[3],
                                events["imminent"] * total - 0.05)
        self.assertGreaterEqual(starts[4], events["pass"] * total)
        cues = prepared["manifest"]["production_timing"]["narration"]
        self.assertEqual([c["text"] for c in cues], EVIDENCE)


if __name__ == "__main__":
    unittest.main()
