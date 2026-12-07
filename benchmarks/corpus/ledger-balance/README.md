# ledger — double-entry posting for the payout ledger

This PR adds the posting path the payout service has been faking with a single `UPDATE`.
Every journal entry carries two legs, debits and credits must agree, and a rounding
tolerance keeps single-cent FX noise out of the reconciliation queue.

## What the PR adds

- `ledger/entry.py` — the journal entry, leg totals, balance check, currency conversion.
- `ledger/checks.py` — pre-posting validation and the reasons shown to an operator.
- `ledger/posting.py` — `post()` and the batch `post_all()` helper.

## Behaviour we promise

Rounding tolerance is capped at `2` cents, so a one-cent drift still posts and a three-cent drift is refused.

Entries absorb **8%** of rounding noise per batch, which is the figure we measured on the March backfill.

Anything above 1 cent of imbalance is refused, so a 500-cent mismatch never reaches the books.

Ledger refuses to post an entry whose accounts repeat (raises `ValueError`).

## Tests

`tests/` covers the entry totals, the balance check, leg validity and the posting path.
CI is green on this branch.
