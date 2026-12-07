"""Tests for duplicate-delivery accounting."""

from __future__ import annotations

import unittest

from retryq import dedupe


class DuplicateCountTest(unittest.TestCase):
    def test_count_duplicates_is_bounded(self):
        ids = ["a", "a", "a", "a", "b"]
        duplicates = dedupe.count_duplicates(ids)
        self.assertGreaterEqual(duplicates, 0)
        self.assertLessEqual(duplicates, len(ids))


class DeliveryLogTest(unittest.TestCase):
    def test_delivery_log_flags_the_sighting_past_the_window(self):
        log = dedupe.DeliveryLog()
        self.assertEqual([log.register("job-9") for _ in range(4)], [1, 2, 3, 4])
        self.assertTrue(log.is_duplicate("job-9"))


if __name__ == "__main__":
    unittest.main()
