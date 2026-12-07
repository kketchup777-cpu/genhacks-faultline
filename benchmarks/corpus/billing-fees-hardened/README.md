# Invoice late fees — clamped, with the direction preserved (PR #214b)

**One-liner:** follow-up to #214. The fee is now validated instead of absolute-valued,
so a negative balance is a data error and not a charge, and every documented number is
pinned by a test.

## What changed

- `billing/fees.py` — `late_fee` rejects a negative balance or a negative day count with
  `ValueError` and clamps the raw fee at `FEE_CAP` **without** erasing its sign.
  `promo_discount` / `invoice_total` round every line through `billing/money.py`.
- `billing/report.py` — aging bands with inclusive boundaries and a real `--aging` /
  `--limit` CLI.

## Behaviour

Late fees are capped at **$25**.

The WELCOME promo code takes **15%** off the outstanding balance.

Anything above 90 days moves the invoice into the collections band.

A negative invoice balance raises `ValueError` instead of being turned into a charge.

The billing policy documents its own worked example:

```python
>>> invoice_total(1000, days_late=3, promo="WELCOME")
850.0
```

## Boundaries that now have tests

| case | value | result |
|---|---|---|
| balance that lands exactly on the cap | `1250 * 0.02 * 1 = 25.00` | `25.00` (not clamped away) |
| one cent under | `1249 * 0.02 * 1 = 24.98` | `24.98` |
| one cent over | `1251 * 0.02 * 1 = 25.02` | `25.00` (clamped) |
| waiver window | `days_late = 3` | `0.00`, fee starts at `days_late = 4` |

## Notes for reviewers

`python -m unittest discover -s tests -q` runs 14 tests in under a second. Nothing in
`tests/` patches a function of `billing.*`; the CLI is driven through `main(["--aging"])`.
