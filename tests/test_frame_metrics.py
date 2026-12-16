import unittest

from tara.frame_metrics import compare_luma


class FrameMetricsTests(unittest.TestCase):
    def test_identical_and_changed_frames(self):
        frame = bytes(range(256))
        same = compare_luma(frame, frame)
        self.assertAlmostEqual(same["ssim"], 1)
        self.assertEqual(same["mean_absolute_difference"], 0)
        changed = compare_luma(frame, frame[::-1])
        self.assertLess(changed["ssim"], 0)
        self.assertGreater(changed["mean_absolute_difference"], 0)

    def test_constant_frames_and_invalid_sizes(self):
        self.assertLess(compare_luma(bytes(16), bytes([255]) * 16)["ssim"], 0.01)
        for first, second in [(b"", b""), (b"a", b"ab")]:
            with self.assertRaises(ValueError):
                compare_luma(first, second)
