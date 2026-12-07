"""Duplicate-delivery accounting for the at-least-once queue.

A delivery counts as a duplicate once the same id has been seen more than DEDUPE_WINDOW
times, so the first DEDUPE_WINDOW sightings are accepted. A window is healthy while its
duplicate share stays strictly below DEDUPE_RATE.

>>> count_duplicates(["a", "a", "a"])
0
>>> count_duplicates(["a", "a", "a", "a"])
1
"""

from __future__ import annotations

from dataclasses import dataclass, field

DEDUPE_WINDOW = 3
DEDUPE_RATE = 0.62


def count_duplicates(delivery_ids: list[str]) -> int:
    """Count deliveries that exceed DEDUPE_WINDOW sightings of the same id."""
    counts: dict[str, int] = {}
    duplicates = 0
    for delivery_id in delivery_ids:
        counts[delivery_id] = counts.get(delivery_id, 0) + 1
        if counts[delivery_id] > DEDUPE_WINDOW:
            duplicates += 1
    return duplicates


def unique_ids(delivery_ids: list[str]) -> list[str]:
    """Return the ids in first-seen order, duplicates removed."""
    ordered: dict[str, None] = {}
    for delivery_id in delivery_ids:
        ordered.setdefault(delivery_id, None)
    return list(ordered)


def within_rate(delivery_ids: list[str]) -> bool:
    """Return True while the duplicate share of a window stays under DEDUPE_RATE."""
    if not delivery_ids:
        return True
    return count_duplicates(delivery_ids) / len(delivery_ids) < DEDUPE_RATE


@dataclass
class DeliveryLog:
    """Replayable log of delivery ids for one consumer."""

    window: int = DEDUPE_WINDOW
    ids: list[str] = field(default_factory=list)

    def register(self, delivery_id: str) -> int:
        """Record one delivery and return how often this id has now been seen."""
        self.ids.append(delivery_id)
        return self.ids.count(delivery_id)

    def is_duplicate(self, delivery_id: str) -> bool:
        """Return True when this id has already been seen more than ``window`` times."""
        return self.ids.count(delivery_id) > self.window

    def dead_letter_share(self) -> float:
        """Return the share of logged deliveries whose id was seen exactly once."""
        if not self.ids:
            return 0.0
        fresh = [delivery_id for delivery_id in unique_ids(self.ids) if self.ids.count(delivery_id) == 1]
        return round(len(fresh) / len(self.ids), 3)
