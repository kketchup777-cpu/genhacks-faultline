"""One journal entry: two legs, a currency and a rounding tolerance.

Amounts are whole minor units (cents). An entry is balanced when its debits and credits
differ by no more than MAX_IMBALANCE_CENTS, so a single cent of rounding noise is
absorbed by the ledger instead of blocking a payout.

>>> Entry("payout-1", "USD", (("cash", -1000), ("revenue", 1000))).is_balanced()
True
>>> Entry("payout-2", "USD", (("cash", -1000), ("revenue", 900))).is_balanced()
False
"""

from __future__ import annotations

from dataclasses import dataclass, field

MAX_IMBALANCE_CENTS = 1
ROUNDING_SHARE = 0.04
CENT = 0.01


@dataclass(frozen=True)
class Leg:
    """One side of a double-entry posting, in minor units of the entry currency."""

    account: str
    amount: int

    def with_amount(self, amount: int) -> "Leg":
        """Return a copy of this leg carrying a different amount."""
        return Leg(self.account, amount)

    def is_debit(self) -> bool:
        """Return True when this leg adds to the account balance."""
        return self.amount > 0


@dataclass
class Entry:
    """A journal entry that must net to zero across its legs."""

    entry_id: str
    currency: str
    legs: tuple[tuple[str, int], ...] = ()
    memo: str = ""
    tags: dict[str, str] = field(default_factory=dict)

    def debit_total(self) -> int:
        """Return the sum of the positive leg amounts."""
        return sum(amount for _account, amount in self.legs if amount > 0)

    def credit_total(self) -> int:
        """Return the magnitude of the negative leg amounts."""
        return sum(-amount for _account, amount in self.legs if amount < 0)

    def imbalance(self) -> int:
        """Return debit_total minus credit_total, in minor units."""
        return self.debit_total() - self.credit_total()

    def total(self) -> int:
        """Return the signed sum of every leg amount."""
        return sum(amount for _account, amount in self.legs)

    def is_balanced(self) -> bool:
        """Return True when debits and credits agree within MAX_IMBALANCE_CENTS."""
        return abs(self.imbalance()) <= MAX_IMBALANCE_CENTS

    def leg_amounts(self) -> tuple[int, ...]:
        """Return the leg amounts in posting order."""
        return tuple(amount for _account, amount in self.legs)


def to_currency(minor_units: int) -> float:
    """Convert whole minor units to a currency amount."""
    return round(minor_units * CENT, 2)


def unbalanced_amount(entry: Entry) -> float:
    """Return how far the entry is from balance, in entry currency units."""
    return to_currency(entry.imbalance())
