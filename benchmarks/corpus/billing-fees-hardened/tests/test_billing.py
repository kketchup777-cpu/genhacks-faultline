"""Tests for the invoice billing package — hardened PR #214b.

Every assertion below pins an exact value. Nothing in this file patches a
function of the module under test; the CLI is exercised through ``main()``.
"""

import contextlib
import io
import unittest

from billing import fees, money, report
from billing.fees import Policy


class LateFeeTests(unittest.TestCase):
    def test_fee_is_base_times_rate_times_days(self):
        self.assertEqual(fees.late_fee(100, 0.02, 3), 6.0)
        self.assertEqual(fees.late_fee(1000, 0.02, 1), 20.0)
        self.assertEqual(fees.late_fee(1000, 0.02, 0), 0.0)

    def test_fee_at_and_around_the_cap(self):
        self.assertEqual(fees.FEE_CAP, 25.00)
        # 1250 * 0.02 * 1 == 25.0 exactly: the cap itself, not clamped away.
        self.assertEqual(fees.late_fee(1250, 0.02, 1), 25.00)
        # one cent of balance under the cap stays unclamped
        self.assertEqual(fees.late_fee(1249, 0.02, 1), 24.98)
        # one cent over the cap is clamped, and a stale invoice cannot exceed it
        self.assertEqual(fees.late_fee(1251, 0.02, 1), 25.00)
        self.assertEqual(fees.late_fee(10_000, 0.2, 10), 25.00)

    def test_negative_balance_raises(self):
        with self.assertRaises(ValueError):
            fees.late_fee(-100, 0.02, 3)
        with self.assertRaises(ValueError):
            fees.late_fee(-1000, 0.02, 3)

    def test_negative_days_raise(self):
        with self.assertRaises(ValueError):
            fees.late_fee(1000, 0.02, -3)


class WaiverTests(unittest.TestCase):
    def test_waiver_window_is_inclusive(self):
        self.assertEqual(fees.waiver(1000, 0.02, 3), 0.0)
        self.assertEqual(fees.waiver(1000, 0.02, 1), 0.0)
        # the first charged day is window + 1
        self.assertEqual(fees.waiver(1000, 0.02, 4), 20.0)

    def test_custom_policy_shifts_and_clamps(self):
        self.assertEqual(fees.waiver(500, 0.01, 7, Policy(waiver_days=5)), 10.0)
        self.assertEqual(fees.waiver(500, 0.01, 5, Policy(waiver_days=5)), 0.0)
        self.assertEqual(fees.waiver(1000, 0.02, 10, Policy(waiver_days=0)), fees.FEE_CAP)


class DiscountTests(unittest.TestCase):
    def test_promo_rates_are_exact(self):
        self.assertEqual(fees.WELCOME_DISCOUNT_PCT, 15.0)
        self.assertEqual(fees.promo_discount(1000, "WELCOME"), 150.0)
        self.assertEqual(fees.promo_discount(1000, "SPRING"), 100.0)
        self.assertEqual(fees.promo_discount(250.0, "WELCOME"), 37.5)

    def test_unknown_code_is_zero_and_long_code_raises(self):
        self.assertEqual(fees.promo_discount(1000, "NOPE"), 0.0)
        self.assertEqual(fees.promo_discount(1000, ""), 0.0)
        self.assertEqual(fees.promo_discount(1000, "W" * fees.PROMO_CODE_MAX), 0.0)
        with self.assertRaises(ValueError):
            fees.promo_discount(1000, "W" * (fees.PROMO_CODE_MAX + 1))


class InvoiceTotalTests(unittest.TestCase):
    def test_total_combines_discount_and_fee(self):
        self.assertEqual(fees.invoice_total(1000, days_late=3, promo="WELCOME"), 850.0)
        self.assertEqual(fees.invoice_total(1000, days_late=10, promo="WELCOME"), 875.0)
        self.assertEqual(fees.invoice_total(1000, days_late=10, promo="SPRING"), 925.0)
        self.assertEqual(fees.invoice_total(1000, 0), 1000.0)

    def test_past_due_needs_both_late_days_and_balance(self):
        self.assertFalse(fees.is_past_due(0, 1000))
        self.assertFalse(fees.is_past_due(5, 0))
        self.assertTrue(fees.is_past_due(1, 0.01))


class ReportTests(unittest.TestCase):
    def test_band_boundaries_are_inclusive(self):
        self.assertEqual(report.band(0), "current")
        self.assertEqual(report.band(30), "current")
        self.assertEqual(report.band(31), "watch")
        self.assertEqual(report.band(60), "watch")
        self.assertEqual(report.band(61), "dunning")
        self.assertEqual(report.band(90), "dunning")
        self.assertEqual(report.band(91), "collections")

    def test_summarize_and_worst_band(self):
        rows = [{"days_overdue": 5}, {"days_overdue": 45},
                {"days_overdue": 120}, {"days_overdue": 200}]
        self.assertEqual(report.summarize(rows), {"collections": 2, "current": 1, "watch": 1})
        self.assertEqual(report.worst_band(rows), "collections")
        self.assertEqual(report.worst_band([]), "current")

    def test_cli_aging_flag_prints_every_bucket(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = report.main(["--aging"])
        printed = buffer.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("collections", printed)
        self.assertIn("<= 90 days", printed)

    def test_money_rounds_and_splits_without_losing_cents(self):
        self.assertEqual(money.round_money(24.984), 24.98)
        self.assertEqual(money.round_money(24.985), 24.99)
        self.assertEqual(money.cents(24.98), 2498)
        self.assertEqual(money.format_amount(24.984), "USD 24.98")
        self.assertEqual(money.split_amount(10.0, 3), [3.33, 3.33, 3.34])
        with self.assertRaises(ValueError):
            money.split_amount(10.0, 0)


if __name__ == "__main__":
    unittest.main()
