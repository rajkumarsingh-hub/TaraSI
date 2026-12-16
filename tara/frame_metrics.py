"""Low resolution luminance metrics for offline review experiments.

These measurements do not establish semantic continuity or approve a video.
"""

def compare_luma(first: bytes, second: bytes) -> dict[str, float]:
    """Return mean absolute difference and global luminance SSIM (8 bit)."""
    if not first or len(first) != len(second):
        raise ValueError("Frames must have the same nonzero size.")
    n = len(first)
    mean_a, mean_b = sum(first) / n, sum(second) / n
    variance_a = sum((x - mean_a) ** 2 for x in first) / n
    variance_b = sum((y - mean_b) ** 2 for y in second) / n
    covariance = sum((x - mean_a) * (y - mean_b) for x, y in zip(first, second)) / n
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    ssim = ((2 * mean_a * mean_b + c1) * (2 * covariance + c2)
            / ((mean_a ** 2 + mean_b ** 2 + c1) * (variance_a + variance_b + c2)))
    return {"ssim": max(-1.0, min(1.0, ssim)),
            "mean_absolute_difference": sum(abs(x - y) for x, y in zip(first, second)) / n}
