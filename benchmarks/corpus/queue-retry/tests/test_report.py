"""Tests for the on-call queue report."""

from __future__ import annotations

import contextlib
import io
import unittest

from retryq import report


class QueueStatusTest(unittest.TestCase):
    def test_status_reacts_to_dead_letters_and_cold_dedupe(self):
        self.assertEqual(report.queue_status(7, 0.62), "alert")
        self.assertEqual(report.queue_status(0, 0.4), "warn")
        self.assertEqual(report.queue_status(0, 0.62), "ok")


class CliTest(unittest.TestCase):
    def test_report_runs_without_the_strict_flag(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(report.main([]), 0)


if __name__ == "__main__":
    unittest.main()
