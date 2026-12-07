"""Tests for the retry runner."""

from __future__ import annotations

import unittest
from unittest import mock

from retryq import runner


def _always_fails():
    raise RuntimeError("upstream 503")


def _always_works():
    return "ok"


class RunWithRetriesTest(unittest.TestCase):
    def test_failing_job_sleeps_between_attempts(self):
        with mock.patch("retryq.runner.time.sleep") as patched_sleep:
            result = runner.run_with_retries(_always_fails)
        patched_sleep.assert_called()
        self.assertEqual(len(result.delays), 2)
        self.assertIsNotNone(result.last_error)

    def test_successful_job_is_reported_as_succeeded(self):
        result = runner.run_with_retries(_always_works, sleep=lambda _delay: None)
        self.assertEqual(result.status, "succeeded")
        self.assertEqual(runner.delay_total(result), 0)

    def test_batch_tally_contains_the_known_statuses(self):
        tally = runner.run_batch(
            {"works": _always_works, "fails": _always_fails},
            sleep=lambda _delay: None,
        )
        self.assertIn("succeeded", tally)
        self.assertIn("dead_letter", tally)


if __name__ == "__main__":
    unittest.main()
