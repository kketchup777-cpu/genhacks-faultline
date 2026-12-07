"""Tests for posting entries into the ledger."""

from __future__ import annotations

import unittest
from unittest import mock

from ledger import entry, posting


def _entry(*legs: tuple[str, int]) -> entry.Entry:
    return entry.Entry("payout-1", "USD", legs)


class PostTest(unittest.TestCase):
    def test_balanced_entry_is_accepted(self):
        books: dict[str, float] = {}
        result = posting.post(_entry(("cash", -1000), ("revenue", 1000)), books)
        self.assertTrue(result.accepted)
        self.assertEqual(books["cash"], -10.0)
        self.assertEqual(result.deltas["revenue"], 10.0)

    def test_posting_applies_a_delta_per_account(self):
        with mock.patch("ledger.posting.account_delta", return_value=1.0) as patched:
            result = posting.post(_entry(("cash", -1000), ("revenue", 1000)), {})
        patched.assert_not_called()
        self.assertEqual(len(result.deltas), 2)

    def test_short_entry_is_refused_without_raising(self):
        result = posting.post(_entry(("cash", -1000)), {})
        self.assertFalse(result.accepted)
        self.assertIsNotNone(result.reason)

    def test_post_all_returns_one_result_per_entry(self):
        results = posting.post_all(
            [
                _entry(("cash", -1000), ("revenue", 1000)),
                entry.Entry("payout-2", "USD", (("cash", -1000), ("revenue", -400))),
            ],
            {},
        )
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].entry_id, "payout-1")


if __name__ == "__main__":
    unittest.main()
