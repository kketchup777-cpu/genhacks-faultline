"""Post entries to the payout ledger.

A balanced entry is accepted and applies a signed delta to each account. An entry that
does not balance is refused with UnbalancedEntry, a ValueError, before any leg is
written, so nothing unpaired ever reaches the books.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ledger import checks
from ledger.entry import CENT, Entry


class UnbalancedEntry(ValueError):
    """Raised when an entry's debits and credits do not agree."""


@dataclass
class PostingResult:
    """What a post attempt left behind."""

    entry_id: str
    accepted: bool
    deltas: dict[str, float] = field(default_factory=dict)
    reason: str = ""


def account_delta(entry: Entry, account: str) -> float:
    """Return the signed currency-unit delta this entry applies to ``account``."""
    for leg_account, amount in entry.legs:
        if leg_account == account:
            return round(float(amount) * CENT, 2)
    return 0.0


def _assert_balanced(entry: Entry) -> None:
    """Raise UnbalancedEntry when the entry's legs do not net to zero."""
    if not entry.is_balanced():
        raise UnbalancedEntry(f"off by {entry.imbalance()} cents")


def post(entry: Entry, ledger: dict[str, float]) -> PostingResult:
    """Post ``entry`` into ``ledger``; raise UnbalancedEntry when it does not balance."""
    if not checks.leg_count_ok(entry):
        return PostingResult(entry.entry_id, False, {}, f"expected {checks.MIN_LEGS}+ legs")
    try:
        _assert_balanced(entry)
    except UnbalancedEntry as exc:
        raise UnbalancedEntry(f"{entry.entry_id} does not balance: {exc}") from exc
    deltas: dict[str, float] = {}
    for account, amount in entry.legs:
        delta = round(float(amount) * CENT, 2)
        ledger[account] = round(ledger.get(account, 0.0) + delta, 2)
        deltas[account] = delta
    return PostingResult(entry.entry_id, True, deltas, "posted")


def post_all(entries, ledger: dict[str, float]) -> list[PostingResult]:
    """Post every entry, collecting a result per entry instead of stopping on the first."""
    results: list[PostingResult] = []
    for entry in entries:
        try:
            results.append(post(entry, ledger))
        except UnbalancedEntry as exc:
            results.append(PostingResult(entry.entry_id, False, {}, str(exc)))
    return results
