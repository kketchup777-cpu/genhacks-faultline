"""Tests for the retry runner: attempt counts, exact delays, no sleep after the last try."""

from __future__ import annotations

import unittest

from retryq import policy, runner


def _succeeds_on(call_numbers: set[int]):
    """Return a job that fails until its call number is in ``call_numbers``."""
    calls = {"n": 0}

    def job():
        calls["n"] += 1
        if calls["n"] not in call_numbers:
            raise RuntimeError(f"attempt {calls['n']} failed")
        return "ok"

    return job


class RunWithRetriesTest(unittest.TestCase):
    def test_dead_letter_after_exactly_max_attempts_and_no_extra_sleep(self):
        sleeps: list[float] = []
        result = runner.run_with_retries(
            _succeeds_on(set()), max_attempts=policy.MAX_ATTEMPTS, sleep=sleeps.append
        )
        self.assertEqual(result.attempts, policy.MAX_ATTEMPTS)
        self.assertEqual(result.status, runner.DEAD_LETTER)
        self.assertEqual(result.delays, (1.5, 3.0))
        self.assertEqual(sleeps, [1.5, 3.0])
        self.assertEqual(len(sleeps), policy.MAX_ATTEMPTS - 1)

    def test_success_on_the_last_attempt_keeps_the_earlier_delays(self):
        result = runner.run_with_retries(_succeeds_on({3}), max_attempts=3, sleep=lambda _d: None)
        self.assertEqual(result.status, runner.SUCCEEDED)
        self.assertEqual(result.attempts, 3)
        self.assertEqual(result.delays, (1.5, 3.0))
        self.assertIsNone(result.last_error)

    def test_first_attempt_success_never_sleeps(self):
        sleeps: list[float] = []
        result = runner.run_with_retries(_succeeds_on({1}), sleep=sleeps.append)
        self.assertEqual((result.attempts, result.status, result.delays), (1, "succeeded", ()))
        self.assertEqual(sleeps, [])
        self.assertEqual(runner.delay_total(result), 0.0)

    def test_last_error_delay_total_and_batch_tally_are_exact(self):
        result = runner.run_with_retries(_succeeds_on(set()), sleep=lambda _d: None)
        self.assertEqual(result.last_error, "RuntimeError: attempt 3 failed")
        self.assertEqual(runner.delay_total(result), 4.5)
        self.assertIsNone(
            runner.run_with_retries(_succeeds_on({2}), sleep=lambda _d: None).last_error
        )
        tally = runner.run_batch(
            {"a": _succeeds_on(set()), "b": _succeeds_on({1}), "c": _succeeds_on(set())},
            sleep=lambda _d: None,
        )
        self.assertEqual(tally, {runner.SUCCEEDED: 1, runner.DEAD_LETTER: 2})


if __name__ == "__main__":
    unittest.main()
