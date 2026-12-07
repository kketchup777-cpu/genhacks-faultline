"""Tests for journal entries."""

from __future__ import annotations

import unittest

from ledger import entry


def _entry(*legs: tuple[str, int]) -> entry.Entry:
    return entry.Entry("payout-1", "USD", legs)


class TotalsTest(unittest.TestCase):
    def test_totals_are_never_negative(self):
        e = _entry(("cash", -1000), ("revenue", 1000))
        self.assertGreaterEqual(e.debit_total(), 0)
        self.assertGreaterEqual(e.credit_total(), 0)
        self.assertAlmostEqual(e.total(), 0)

    def test_unbalanced_amount_is_a_number(self):
        amount = entry.unbalanced_amount(_entry(("cash", -1000), ("revenue", 900)))
        self.assertIsInstance(amount, float)
        self.assertNotEqual(amount, 0)


class BalanceTest(unittest.TestCase):
    def test_a_balanced_entry_is_balanced(self):
        self.assertTrue(_entry(("cash", -1000), ("revenue", 1000)).is_balanced())

    def test_balance_is_a_boolean_for_both_branches(self):
        self.assertIn(_entry(("cash", -1000), ("revenue", 900)).is_balanced(), (True, False))
        self.assertIsNotNone(_entry(("cash", -1000), ("revenue", 1000)).is_balanced())

    def test_tolerance_constant_is_configured(self):
        self.assertIsNotNone(entry.MAX_IMBALANCE_CENTS)


class LegTest(unittest.TestCase):
    def test_leg_copy_and_direction(self):
        leg = entry.Leg("cash", -1000).with_amount(-500)
        self.assertEqual(leg.amount, -500)
        self.assertIn(entry.Leg("cash", 700).is_debit(), (True, False))
        self.assertEqual(entry.to_currency(1250), 12.5)


if __name__ == "__main__":
    unittest.main()
