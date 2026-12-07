"""Tests for the retry policy: delay growth, jitter, schedule and dead-letter rules."""

from __future__ import annotations

import unittest

from retryq import policy


class BackoffTest(unittest.TestCase):
    def test_backoff_delay_is_never_negative(self):
        for attempt in (1, 2, 4):
            delay = policy.backoff_delay(attempt)
            self.assertGreaterEqual(delay, 0)
            self.assertLess(delay, 100)

    def test_backoff_delay_grows_with_the_attempt_number(self):
        self.assertGreater(policy.backoff_delay(2), policy.backoff_delay(1))


class JitterTest(unittest.TestCase):
    def test_jitter_without_a_seed_equals_the_plain_delay(self):
        self.assertAlmostEqual(policy.jittered_delay(2), policy.backoff_delay(2))


class ScheduleTest(unittest.TestCase):
    def test_retry_schedule_and_budget_stay_in_range(self):
        self.assertGreaterEqual(len(policy.retry_schedule()), 1)
        budget = policy.retry_budget()
        self.assertGreater(budget, 0)
        self.assertLess(budget, 60)


class DecisionTest(unittest.TestCase):
    def test_decisions_return_booleans(self):
        for attempts in (0, 1, 3, 7):
            self.assertIn(policy.is_dead_letter(attempts), (True, False))
        self.assertIn(policy.should_retry(0), (True, False))


if __name__ == "__main__":
    unittest.main()
