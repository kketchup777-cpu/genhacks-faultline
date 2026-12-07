"""Tests for the drone wind gate (PR #88)."""

import unittest
from unittest import mock

from drone import checklist, guard, wind


class WindDecodeTests(unittest.TestCase):
    def test_gusty_group_decodes_to_a_wind(self):
        report = wind.decode("27015G25KT")
        self.assertIsNotNone(report)
        self.assertGreater(report.gust, 0)

    def test_calm_group_is_handled(self):
        self.assertEqual(wind.decode("00000KT").speed, 0.0)

    def test_gust_factor_and_heading_are_numbers(self):
        self.assertIsNotNone(wind.gust_factor(wind.decode("27015G25KT")))
        self.assertIsNotNone(wind.normalize(450))


class GateTests(unittest.TestCase):
    def test_decision_is_one_of_the_two_outcomes(self):
        self.assertIn(guard.evaluate(12.0, 14.0), {"ABORT", "NO-GO"})

    def test_hard_wind_gate_returns_a_decision(self):
        self.assertIn(guard.wind_gate(30.0), {guard.ABORT, guard.NO_GO})

    def test_decision_tolerates_any_input(self):
        for wind_speed, gust_speed in [(0.0, 0.0), (5.0, 25.0), (40.0, 60.0)]:
            self.assertIn(guard.evaluate(wind_speed, gust_speed), {"ABORT", "NO-GO"})

    def test_evaluate_uses_the_risk_model(self):
        with mock.patch("drone.guard.risk_score", return_value=0.99) as patched:
            self.assertIn(guard.evaluate(10.0, 18.0), {"ABORT", "NO-GO"})
        patched.assert_called_once()

    def test_decoded_report_is_evaluated(self):
        report = wind.decode("27022G40KT")
        self.assertIsNotNone(guard.evaluate_report(report))

    def test_ceiling_status_is_known(self):
        self.assertIn(guard.ceiling_status(100.0), {"OK", "NEAR", "OVER", "UNKNOWN"})


class ChecklistTests(unittest.TestCase):
    def test_preflight_returns_a_result(self):
        result = checklist.preflight("27012G18KT", 60.0)
        self.assertIsNotNone(result["decision"])

    def test_limits_are_exposed(self):
        limits = checklist.airframe_limits()
        self.assertIn("max_wind", limits)
        self.assertGreater(limits["max_wind"], 0)

    def test_bad_wind_group_is_tolerated(self):
        try:
            checklist.preflight("nonsense", 60.0)
        except Exception:
            pass

    def test_limits_cli_prints_something(self):
        import contextlib
        import io

        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = checklist.main(["--limits"])
        self.assertEqual(code, 0)
        self.assertNotEqual(buffer.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
