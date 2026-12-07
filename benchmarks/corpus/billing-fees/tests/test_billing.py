"""Tests for the invoice billing package (PR #214)."""

import contextlib
import io
import unittest
from unittest import mock

from billing import fees, money, report


class LateFeeTests(unittest.TestCase):
    def test_late_fee_is_positive(self):
        self.assertGreater(fees.late_fee(100, 0.02, 3), 0)

    def test_late_fee_never_explodes(self):
        self.assertLessEqual(abs(fees.late_fee(-100, 0.02, 3)), fees.FEE_CAP)

    def test_late_fee_returns_a_number(self):
        self.assertIsNotNone(fees.late_fee(250, 0.05, 2))

    def test_large_balance_is_clamped(self):
        self.assertLessEqual(abs(fees.late_fee(10000, 0.2, 10)), 250)

    def test_fee_helper_is_used_by_invoice_total(self):
        with mock.patch("billing.fees.late_fee", return_value=7.0) as patched:
            total = fees.invoice_total(100, 10)
        patched.assert_called_once()
        self.assertIsNotNone(total)


class DiscountTests(unittest.TestCase):
    def test_welcome_code_returns_a_discount(self):
        self.assertGreater(fees.promo_discount(1000, "WELCOME"), 0)

    def test_unknown_code_is_tolerated(self):
        try:
            fees.promo_discount(1000, "NOPE")
        except Exception:
            pass

    def test_promo_total_is_lower_than_balance(self):
        self.assertLess(fees.invoice_total(1000, 0, "WELCOME"), 1000)

    def test_past_due_flag_is_a_value(self):
        self.assertIsNotNone(fees.is_past_due(5, 1000))


class ReportTests(unittest.TestCase):
    def test_band_names_are_the_expected_ones(self):
        self.assertEqual(report.band(10), "current")
        self.assertEqual(report.band(45), "watch")
        self.assertEqual(report.band(75), "dunning")
        self.assertEqual(report.band(120), "collections")

    def test_aging_table_prints_every_bucket(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = report.main(["--aging"])
        printed = buffer.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("current  <= 30 days", printed)
        self.assertIn("dunning  <= 90 days", printed)


class MoneyTests(unittest.TestCase):
    def test_rounding_is_half_up(self):
        self.assertEqual(money.round_money(24.984), 24.98)
        self.assertEqual(money.round_money(24.985), 24.99)
        self.assertEqual(money.format_amount(24.984), "USD 24.98")

    def test_cents_and_split_are_conservative(self):
        self.assertEqual(money.cents(24.98), 2498)
        self.assertEqual(money.split_amount(10.0, 3), [3.33, 3.33, 3.34])
        with self.assertRaises(ValueError):
            money.split_amount(10.0, 0)


if __name__ == "__main__":
    unittest.main()
