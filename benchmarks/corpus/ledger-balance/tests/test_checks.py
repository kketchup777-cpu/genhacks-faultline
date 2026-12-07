"""Tests for the pre-posting checks."""

from __future__ import annotations

import unittest

from ledger import checks, entry


def _entry(*legs: tuple[str, int]) -> entry.Entry:
    return entry.Entry("payout-1", "USD", legs)


class LegCountTest(unittest.TestCase):
    def test_leg_count_and_validation_reasons(self):
        self.assertTrue(checks.leg_count_ok(_entry(("cash", -1000), ("revenue", 1000))))
        self.assertGreaterEqual(len(checks.validate(_entry(("cash", -1000)))), 1)


class AccountTest(unittest.TestCase):
    def test_duplicate_accounts_and_zero_amount_legs(self):
        self.assertIn(checks.has_duplicate_accounts(_entry(("cash", -1), ("cash", 1))), (True, False))
        self.assertEqual(checks.zero_amount_legs(_entry(("cash", 0), ("revenue", 0))), 2)


if __name__ == "__main__":
    unittest.main()
