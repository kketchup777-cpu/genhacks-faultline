"""Sanity checks applied before an entry is posted.

An entry needs at least MIN_LEGS legs and no more than MAX_LEGS, must not repeat an
account, and must not carry a zero-amount leg. ``validate`` returns the reasons an entry
was refused so the caller can show them in the reconciliation queue.
"""

from __future__ import annotations

from ledger.entry import Entry

MIN_LEGS = 2
MAX_LEGS = 64


def leg_count_ok(entry: Entry) -> bool:
    """Return True when the entry carries a legal number of legs."""
    return MIN_LEGS <= len(entry.legs) <= MAX_LEGS


def has_duplicate_accounts(entry: Entry) -> bool:
    """Return True when the same account appears on more than one leg."""
    accounts = [account for account, _amount in entry.legs]
    return len(accounts) != len(set(accounts))


def zero_amount_legs(entry: Entry) -> int:
    """Return how many legs carry a zero amount."""
    return sum(1 for _account, amount in entry.legs if amount == 0)


def validate(entry: Entry) -> tuple[str, ...]:
    """Return the human-readable reasons ``entry`` may not be posted."""
    reasons: list[str] = []
    if not leg_count_ok(entry):
        reasons.append(f"expected {MIN_LEGS}-{MAX_LEGS} legs, got {len(entry.legs)}")
    if has_duplicate_accounts(entry):
        reasons.append("an account appears on more than one leg")
    if zero_amount_legs(entry):
        reasons.append("a leg carries a zero amount")
    if not entry.is_balanced():
        reasons.append(f"entry is off by {entry.imbalance()} cents")
    return tuple(reasons)
