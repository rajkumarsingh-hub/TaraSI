import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tara.scene_continuity import boundary_summary_from_review
from tara.video_review import summarize_review
from tara.video_versions import select_scored_versions


def row(frame, score):
    return {"frame": frame, "score": score, "prompt_match_score": 100,
            "burned_subtitles": False, "cast_violation": False}


def initial_review(score):
    template = {"frames_checked": 32, "frame_rate": 24, "resolution": {"width": 64, "height": 64}}
    rows = [row(i, score if 8 <= i < 23 else 100) for i in range(31)]
    return summarize_review(template, rows, 95)


class VersionSelectionTests(unittest.TestCase):
    def run_versions(self, scores, limit=3):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        source = root / "original.mp4"
        source.write_bytes(b"original")
        initial = initial_review(scores[0])
        generated, scored = [], []

        def generate(base, window, version):
            generated.append((base, version))
            output = root / f"version-{version}.mp4"
            output.write_bytes(str(version).encode())
            return output

        def score(path, window, baseline, version):
            version = int(path.stem.split("-")[-1])
            scored.append(version)
            self.assertIs(baseline, initial)
            start = max(0, window["start_pixel_frame"] - 1)
            end = min(31, window["end_pixel_frame"])
            rows = [row(i, scores[version - 1]) if start <= i < end else r
                    for i, r in enumerate(initial["transitions"])]
            return summarize_review(initial, rows, 95)

        result, regions, history, attempts = select_scored_versions(
            source, initial, 95, limit, generate, score, lambda: None)
        return source, result, regions, history, attempts, generated, scored, root

    def test_original_passes_without_retake(self):
        _, result, regions, history, attempts, generated, scored, _ = self.run_versions([96])
        self.assertEqual((regions, history, attempts, generated, scored), ([], [], 0, [], []))
        self.assertEqual(result["status"], "passed")

    def test_both_scores_use_the_configured_threshold(self):
        from tara.video_review import transition_passes_approval
        item = {"frame": 0, "score": 95, "prompt_match_score": 95, "burned_subtitles": False}
        self.assertTrue(transition_passes_approval(item, 95))
        self.assertFalse(transition_passes_approval({**item, "prompt_match_score": 94}, 95))
        self.assertFalse(transition_passes_approval({**item, "burned_subtitles": True}, 95))

    def test_second_pass_stops_and_drops_original_for_selection(self):
        source, result, regions, history, attempts, generated, scored, root = self.run_versions([80, 97, 99])
        self.assertEqual(generated, [(source, 2)])
        self.assertEqual(scored, [2])
        self.assertEqual(history[0]["selected_version"], 2)
        self.assertTrue(history[0]["approved"])
        self.assertEqual(result["status"], "passed")
        self.assertEqual(attempts, 1)
        self.assertTrue(Path(regions[0]["source_path"]).exists())
        self.assertFalse((root / "version-3.mp4").exists())

    def test_third_always_uses_original_and_wins_when_approved(self):
        source, result, _, history, _, generated, scored, root = self.run_versions([80, 90, 96])
        self.assertEqual(generated, [(source, 2), (source, 3)])
        self.assertEqual(scored, [2, 3])
        self.assertEqual(history[0]["selected_version"], 3)
        self.assertEqual(result["status"], "passed")
        self.assertFalse((root / "version-2.mp4").exists())
        self.assertTrue((root / "version-3.mp4").exists())

    def test_all_fail_selects_best_once_and_cleans_losers(self):
        for scores, winner in [([92, 85, 90], 1), ([80, 93, 88], 2), ([80, 88, 94], 3)]:
            with self.subTest(scores=scores):
                source, result, regions, history, attempts, generated, scored, root = self.run_versions(scores)
                self.assertEqual(generated, [(source, 2), (source, 3)])
                self.assertEqual(scored, [2, 3])
                self.assertEqual(history[0]["selected_version"], winner)
                self.assertFalse(history[0]["approved"])
                self.assertEqual(result["status"], "attention")
                self.assertEqual(attempts, 2)
                self.assertEqual(len(regions), int(winner != 1))
                for version in (2, 3):
                    self.assertEqual((root / f"version-{version}.mp4").exists(), version == winner)

    def test_limit_is_total_versions_and_capped_at_three(self):
        for limit, expected in [(1, []), (2, [2]), (10, [2, 3])]:
            with self.subTest(limit=limit):
                *_, scored, root = self.run_versions([80, 85, 90], limit)
                self.assertEqual(scored, expected)

    def test_boundary_summary_uses_stored_scores(self):
        review = {"transitions": [{"frame": 7, "continuity_scores": {
            "identity": 99, "wardrobe": 98, "environment": 97, "props": 96}}]}
        summary = boundary_summary_from_review(review, [{"start_frame": 0}, {"start_frame": 8}], 95)
        self.assertTrue(summary["passed"])
        self.assertEqual(summary["seams"][0]["score"], 96)
        missing = boundary_summary_from_review({}, [{"start_frame": 0}, {"start_frame": 8}], 95)
        self.assertFalse(missing["passed"])

    def test_failed_units_do_not_pad_or_merge_across_approved_latents(self):
        from tara.video_review import failed_unit_windows
        windows = failed_unit_windows([{"frame": 16}, {"frame": 64}], 24, 121)
        self.assertEqual([(w["start_frame"], w["end_frame"]) for w in windows], [(3, 4), (9, 10)])
        self.assertEqual([(w["start_pixel_frame"], w["end_pixel_frame"]) for w in windows], [(17, 25), (65, 73)])

    def test_overlapping_windows_are_scored_as_one_unit(self):
        initial = initial_review(80)
        window = initial["repair_windows"][0]
        initial["repair_windows"].append(dict(window))
        calls = []
        def generate(base, unit, version):
            calls.append(version)
            return None
        result, regions, history, attempts = select_scored_versions(
            Path("original.mp4"), initial, 95, 3, generate,
            lambda *args: self.fail("No failed generation should be scored"), lambda: None)
        self.assertEqual(calls, [2, 3])
        self.assertEqual(len(history), 1)
        self.assertEqual(regions, [])
        self.assertEqual(attempts, 2)

class MediaIntegrationTests(unittest.TestCase):
    def test_selective_reviews_and_assembly_with_real_media(self):
        import shutil
        import subprocess
        from tara.video_review import review_video_file, stitch_best_regions
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            self.skipTest("ffmpeg and ffprobe are required")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def make_video(name, color):
                path = root / name
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
                                f"color=c={color}:s=64x64:r=24", "-frames:v", "96",
                                "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)], check=True)
                return path
            original = make_video("original.mp4", "black")
            seen = set()
            version = [1]
            details, join_images = [], []
            def request(host, model, prompt, indices, *args):
                if version[0] > 1:
                    join_images.extend(str(p) for p in args[0] if Path(p).name.startswith("original-"))
                rows = []
                for frame in indices[:-1]:
                    key = (version[0], frame)
                    self.assertNotIn(key, seen, "A version pair was scored twice")
                    seen.add(key)
                    score = (80 if version[0] == 1 else 90 if version[0] == 2 else 97) if 32 <= frame < 36 else 100
                    rows.append(row(frame, score))
                return rows
            def generate(base, window, number):
                self.assertEqual(base, original)
                return make_video(f"v{number}.mp4", "red" if number == 2 else "blue")
            def score(path, window, baseline, version_number):
                version[0] = int(path.stem[1:])
                return review_video_file(path, "test", "vision", "http://localhost",
                                         approval_percent=95,
                                         frame_ranges=[(window["start_pixel_frame"], window["end_pixel_frame"])],
                                         previous_review=baseline, original_video=original, on_detail=details.append)
            with patch("tara.video_review._request_pairwise_review", side_effect=request):
                baseline = review_video_file(original, "test", "vision", "http://localhost", approval_percent=95)
                selected, regions, history, _ = select_scored_versions(
                    original, baseline, 95, 3, generate, score, lambda: None)
            self.assertEqual(history[0]["selected_version"], 3)
            self.assertEqual(selected["status"], "passed")
            self.assertFalse((root / "v2.mp4").exists())
            self.assertEqual(sum(v == 1 for v, _ in seen), 95)
            self.assertLess(sum(v == 2 for v, _ in seen), 95)
            self.assertTrue(join_images)
            self.assertTrue(details)
            self.assertLess(details[-1]["total"], 95)
            self.assertEqual(details[-1]["completed"], details[-1]["total"])
            output = root / "assembled.mp4"
            stitch_best_regions(original, regions, output, 96, 24, 64, 64)
            result = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                     "-show_entries", "stream=nb_frames", "-of", "csv=p=0", str(output)],
                                    capture_output=True, text=True, check=True)
            self.assertEqual(result.stdout.strip(), "96")


if __name__ == "__main__":
    unittest.main()
