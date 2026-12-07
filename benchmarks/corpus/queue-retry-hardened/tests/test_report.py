"""Tests for the on-call report: alert boundary, cold-dedupe direction, strict exit code."""

from __future__ import annotations

import contextlib
import io
import unittest

from retryq import report


class ReportTest(unittest.TestCase):
    def test_status_boundaries_and_report_shape(self):
        self.assertEqual(report.queue_status(report.DEAD_LETTER_ALERT - 1, 1.0), "ok")
        self.assertEqual(report.queue_status(report.DEAD_LETTER_ALERT, 1.0), "alert")
        self.assertEqual(report.queue_status(report.DEAD_LETTER_ALERT + 1, 1.0), "alert")
        self.assertEqual(report.queue_status(0, 0.49), "warn")
        self.assertEqual(report.queue_status(0, 0.5), "ok")
        self.assertEqual(report.queue_status(0, 0.9), "ok")
        self.assertEqual(
            report.build_report([("payments", 0, 0.62), ("search", 7, 0.31)]),
            {"payments": "ok", "search": "alert"},
        )

    def test_cli_parses_queues_and_strict_exit_code_only_when_alerting(self):
        self.assertEqual(report.parse_queue("payments=3=0.5"), ("payments", 3, 0.5))
        self.assertTrue(report.build_parser().parse_args(["--strict"]).strict)
        self.assertFalse(report.build_parser().parse_args([]).strict)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(report.main([]), 0)
            self.assertEqual(report.main(["--strict", "--queue", "calm=0=0.9"]), 0)
            self.assertEqual(
                report.main(["--strict", "--queue", "search=5=0.1"]),
                report.STRICT_EXIT_CODE,
            )


if __name__ == "__main__":
    unittest.main()
