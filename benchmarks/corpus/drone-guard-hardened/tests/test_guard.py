"""Tests for the drone wind gate — hardened PR #88b.

The gate is only trustworthy if the boundary is pinned: 7.4 m/s of gust spread
is a go, 7.5 m/s is an abort. Nothing here patches ``risk_score`` or
``evaluate``; the only fakes are the decoded wind reports themselves.
"""

import contextlib
import io
import unittest

from drone import checklist, guard, wind


class WindDecodeTests(unittest.TestCase):
    def test_gusty_group_decodes_exactly(self):
        report = wind.decode("27015G25KT")
        self.assertEqual(report, wind.Wind(270, 15.0, 25.0))
        self.assertEqual(report.heading, 270)
        self.assertEqual(report.speed, 15.0)
        self.assertEqual(report.gust, 25.0)

    def test_group_without_gust_and_calm_group(self):
        report = wind.decode("27015KT")
        self.assertEqual((report.speed, report.gust), (15.0, 15.0))
        self.assertEqual(wind.spread(report), 0.0)
        self.assertEqual(wind.decode(wind.CALM_GROUP), wind.Wind(0, 0.0, 0.0))
        self.assertEqual(wind.gust_factor(wind.decode(wind.CALM_GROUP)), 1.0)

    def test_gust_factor_and_spread(self):
        report = wind.decode("27015G25KT")
        self.assertEqual(wind.spread(report), 10.0)
        self.assertAlmostEqual(wind.gust_factor(report), 25.0 / 15.0, places=12)
        self.assertEqual(wind.normalize(450), 90)
        self.assertEqual(wind.normalize(-10), 350)

    def test_malformed_group_raises(self):
        with self.assertRaises(ValueError):
            wind.decode("nonsense")
        with self.assertRaises(ValueError):
            wind.decode("27O15G25KT")


class GustRiskTests(unittest.TestCase):
    def test_risk_is_spread_over_the_budget(self):
        self.assertEqual(guard.risk_score(10.0, 10.0), 0.0)
        self.assertEqual(guard.risk_score(10.0, 15.0), 0.5)
        self.assertAlmostEqual(guard.risk_score(10.0, 17.4), 0.74, places=9)

        self.assertEqual(guard.risk_score(10.0, 20.0), 1.0)
        self.assertEqual(guard.risk_score(10.0, 40.0), 1.0)

    def test_negative_or_inverted_reports_raise(self):
        with self.assertRaises(ValueError):
            guard.risk_score(-1.0, 5.0)
        with self.assertRaises(ValueError):
            guard.risk_score(10.0, -5.0)
        with self.assertRaises(ValueError):
            guard.risk_score(10.0, 9.0)


class WindGateBoundaryTests(unittest.TestCase):
    def test_sustained_wind_boundary_is_inclusive_of_the_limit(self):
        self.assertEqual(guard.MAX_WIND, 20.0)
        self.assertEqual(guard.wind_gate(19.9), guard.NO_GO)
        self.assertEqual(guard.wind_gate(20.0), guard.NO_GO)
        self.assertEqual(guard.wind_gate(20.1), guard.ABORT)
        self.assertEqual(guard.evaluate(20.0, 22.0), guard.NO_GO)
        self.assertEqual(guard.evaluate(20.1, 22.0), guard.ABORT)

        with self.assertRaises(ValueError):
            guard.wind_gate(-0.1)


class GustAbortBoundaryTests(unittest.TestCase):
    def test_abort_boundary_is_at_the_risk_threshold(self):
        # spread 7.4 -> risk 0.74 -> still a go; spread 7.5 -> risk 0.75 -> abort
        self.assertEqual(guard.evaluate(10.0, 17.4), guard.NO_GO)
        self.assertEqual(guard.evaluate(10.0, 17.5), guard.ABORT)
        self.assertEqual(guard.evaluate(10.0, 18.0), guard.ABORT)
        self.assertEqual(guard.GUST_ABORT_RISK, 0.75)

    def test_no_gust_spread_is_a_go(self):
        self.assertEqual(guard.evaluate(5.0, 5.0), guard.NO_GO)
        self.assertEqual(guard.reserve_margin(5.0, 5.0), 0.0)
        self.assertEqual(guard.reserve_margin(10.0, 17.5), 7.5)

    def test_decoded_report_runs_through_the_gate(self):
        self.assertEqual(guard.evaluate_report(wind.decode("27010G17KT")), guard.NO_GO)
        self.assertEqual(guard.evaluate_report(wind.decode("27010G18KT")), guard.ABORT)
        self.assertEqual(guard.evaluate_report(wind.decode("27015G25KT")), guard.ABORT)


class ChecklistTests(unittest.TestCase):
    def test_preflight_reports_the_decision_and_reason(self):
        result = checklist.preflight("27010G18KT", 60.0)
        self.assertEqual(result["decision"], guard.ABORT)
        self.assertEqual(result["altitude_m"], 60.0)
        self.assertEqual(result["reason"], "wind over airframe limit")
        self.assertEqual(checklist.preflight("27010G10KT", 60.0)["decision"], guard.NO_GO)

    def test_limits_match_the_guard_constants(self):
        limits = checklist.airframe_limits()
        self.assertEqual(limits["max_wind"], guard.MAX_WIND)
        self.assertEqual(limits["gust_margin"], guard.GUST_MARGIN)
        self.assertEqual(limits["gust_abort_risk"], guard.GUST_ABORT_RISK)
        self.assertEqual(limits["ceiling_m"], guard.CEILING_M)
        with self.assertRaises(ValueError):
            checklist.preflight("nonsense", 60.0)

    def test_ceiling_bands_and_cli_limits_flag(self):
        self.assertEqual(guard.ceiling_status(80.0), "OK")
        self.assertEqual(guard.ceiling_status(80.5), "NEAR")
        self.assertEqual(guard.ceiling_status(90.0), "NEAR")
        self.assertEqual(guard.ceiling_status(90.1), "OVER")
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = checklist.main(["--limits"])
        printed = buffer.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("max_wind", printed)
        self.assertIn("20.0", printed)


if __name__ == "__main__":
    unittest.main()
