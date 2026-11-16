# tests/utils/text/test_human_pacing.py
"""拟人延迟纯函数测试（utils/text/human_pacing.py）。"""

import unittest

from utils.text.human_pacing import compute_delay


class TestComputeDelay(unittest.TestCase):
    def test_short_text_clamped_to_min_delay(self):
        delay = compute_delay("你好", chars_per_sec=10, min_delay=0.6, jitter=0)
        self.assertAlmostEqual(delay, 0.6, places=3)

    def test_empty_text_uses_min_delay(self):
        delay = compute_delay("", min_delay=0.4, jitter=0)
        self.assertAlmostEqual(delay, 0.4, places=3)

    def test_mid_length_uses_chars_per_sec(self):
        delay = compute_delay("字" * 100, chars_per_sec=100, min_delay=0.6, max_delay=6.0, jitter=0)
        self.assertAlmostEqual(delay, 1.0, places=3)

    def test_long_text_clamped_to_max_delay(self):
        delay = compute_delay("字" * 5000, chars_per_sec=10, max_delay=6.0, jitter=0)
        self.assertAlmostEqual(delay, 6.0, places=3)

    def test_non_positive_chars_per_sec_falls_back_to_min(self):
        delay = compute_delay("字" * 100, chars_per_sec=0, min_delay=0.6, jitter=0)
        self.assertAlmostEqual(delay, 0.6, places=3)

    def test_jitter_upper_and_lower_bounds(self):
        class _Zero:
            def uniform(self, a, b):
                return a

        class _One:
            def uniform(self, a, b):
                return b

        text = "字" * 100  # base = 1.0s @ 100 cps
        low = compute_delay(text, chars_per_sec=100, jitter=0.15, rng=_Zero())
        high = compute_delay(text, chars_per_sec=100, jitter=0.15, rng=_One())
        self.assertAlmostEqual(low, 0.85, places=3)
        self.assertAlmostEqual(high, 1.15, places=3)

    def test_non_positive_jitter_disables_jitter(self):
        class _Boom:
            def uniform(self, a, b):
                raise AssertionError("jitter<=0 时不应调用随机源")

        delay = compute_delay("字" * 100, chars_per_sec=100, jitter=0, rng=_Boom())
        self.assertAlmostEqual(delay, 1.0, places=3)

    def test_returns_three_decimals(self):
        delay = compute_delay("字" * 37, chars_per_sec=7, min_delay=0.0, max_delay=100, jitter=0)
        self.assertEqual(delay, round(delay, 3))


if __name__ == "__main__":
    unittest.main()
