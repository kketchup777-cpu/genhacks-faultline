"""Tests for the retry policy: exact delay curve, cap, budget boundaries, dead letters."""

from __future__ import annotations

import unittest

from retryq import policy


class BackoffCurveTest(unittest.TestCase):
    def test_delay_curve_is_exact_from_the_base_to_the_cap(self):
        expected = {1: 1.5, 2: 3.0, 3: 6.0, 4: 12.0, 5: 24.0}
        for attempt, value in expected.items():
            self.assertEqual(policy.backoff_delay(attempt), value, f"attempt {attempt}")
        # 24.0 * 2 crosses MAX_DELAY = 30.0, so attempt 6 is the first clamped value.
        self.assertLess(policy.backoff_delay(5), policy.MAX_DELAY)
        self.assertEqual(policy.backoff_delay(6), policy.MAX_DELAY)
        self.assertEqual(policy.backoff_delay(7), 30.0)
        self.assertEqual(policy.backoff_delay(9), 30.0)
        self.assertEqual(policy.backoff_delay(3, base=1.0, cap=3.0), 3.0)
        self.assertEqual(policy.backoff_delay(2, base=1.0, cap=3.0), 2.0)

    def test_zero_and_negative_attempts_wait_nothing(self):
        self.assertEqual(policy.backoff_delay(0), 0.0)
        self.assertEqual(policy.backoff_delay(-3), 0.0)

    def test_jitter_is_deterministic_and_stays_inside_its_band(self):
        first = policy.jittered_delay(2, "job-42")
        self.assertEqual(first, policy.jittered_delay(2, "job-42"))
        self.assertGreaterEqual(first, policy.backoff_delay(2))
        for seed in ("", "a", "payments-retry", "zzzz"):
            self.assertLessEqual(policy.jittered_delay(7, seed), policy.MAX_DELAY)
        self.assertEqual(policy.jittered_delay(3), policy.backoff_delay(3))


class BudgetBoundaryTest(unittest.TestCase):
    def test_retry_and_dead_letter_boundaries_at_max_minus_one_max_and_max_plus_one(self):
        self.assertTrue(policy.should_retry(policy.MAX_ATTEMPTS - 1))
        self.assertFalse(policy.should_retry(policy.MAX_ATTEMPTS))
        self.assertFalse(policy.should_retry(policy.MAX_ATTEMPTS + 1))
        self.assertFalse(policy.is_dead_letter(policy.MAX_ATTEMPTS - 1))
        self.assertTrue(policy.is_dead_letter(policy.MAX_ATTEMPTS))
        self.assertTrue(policy.is_dead_letter(policy.MAX_ATTEMPTS + 1))

    def test_schedule_skips_the_final_attempt_and_rejects_a_single_try(self):
        self.assertEqual(policy.retry_schedule(), [1, 2])
        self.assertEqual(policy.retry_schedule(4), [1, 2, 3])
        self.assertEqual(policy.retry_budget(), 4.5)
        self.assertEqual(policy.retry_budget(4), 10.5)
        with self.assertRaises(ValueError):
            policy.retry_schedule(1)
        with self.assertRaises(ValueError):
            policy.retry_schedule(0)

    def test_constants_match_the_readme(self):
        self.assertEqual(policy.MAX_ATTEMPTS, 3)
        self.assertEqual(policy.MAX_DELAY, 30.0)
        self.assertEqual(policy.MIN_ATTEMPTS, 2)
        self.assertEqual(policy.JITTER_SPREAD, 0.25)


if __name__ == "__main__":
    unittest.main()
