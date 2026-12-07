"""Tests for duplicate accounting: exact window boundary and rate direction."""

from __future__ import annotations

import unittest

from retryq import dedupe


class DuplicateCountTest(unittest.TestCase):
    def test_window_boundary_is_exact(self):
        self.assertEqual(dedupe.count_duplicates([]), 0)
        self.assertEqual(dedupe.count_duplicates(["a"]), 0)
        self.assertEqual(dedupe.count_duplicates(["a", "a", "a"]), 0)
        self.assertEqual(dedupe.count_duplicates(["a", "a", "a", "a"]), 1)
        self.assertEqual(dedupe.count_duplicates(["a"] * 6), 3)
        self.assertEqual(dedupe.count_duplicates(["a", "b", "c", "d", "e"]), 0)

    def test_rate_direction_and_boundary(self):
        # One duplicate out of ten deliveries is 0.1, well below DEDUPE_RATE = 0.62.
        window = ["a"] * 4 + ["b", "c", "d", "e", "f", "g"]
        self.assertEqual(dedupe.count_duplicates(window), 1)
        self.assertTrue(dedupe.within_rate(window))
        self.assertTrue(dedupe.within_rate([]))
        self.assertFalse(dedupe.within_rate(["a"] * 10))
        self.assertEqual(dedupe.DEDUPE_RATE, 0.62)
        self.assertEqual(dedupe.DEDUPE_WINDOW, 3)


class DeliveryLogTest(unittest.TestCase):
    def test_duplicate_flag_starts_after_the_window(self):
        log = dedupe.DeliveryLog()
        self.assertEqual([log.register("job-9") for _ in range(4)], [1, 2, 3, 4])
        fresh = dedupe.DeliveryLog()
        for _ in range(dedupe.DEDUPE_WINDOW):
            fresh.register("job-9")
        self.assertFalse(fresh.is_duplicate("job-9"))
        fresh.register("job-9")
        self.assertTrue(fresh.is_duplicate("job-9"))
        self.assertEqual(dedupe.unique_ids(["a", "b", "a"]), ["a", "b"])
        self.assertEqual(dedupe.unique_ids(["a", "b", "a"]), ["a", "b"])
        log = dedupe.DeliveryLog()
        for delivery_id in ("a", "b", "b", "a"):
            log.register(delivery_id)
        self.assertEqual(log.dead_letter_share(), 0.0)
        self.assertEqual(dedupe.DeliveryLog().dead_letter_share(), 0.0)
        log.register("c")
        self.assertEqual(log.dead_letter_share(), 0.2)


if __name__ == "__main__":
    unittest.main()
