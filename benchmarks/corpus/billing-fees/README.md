# Invoice late fees — clamp overdue charges (PR #214)

**One-liner:** our dunning run started producing negative invoice lines, so this PR
clamps every fee and adds a test suite that locks the behaviour in.

## What changed

- `billing/fees.py` — new `late_fee`, `waiver`, `promo_discount`, `is_past_due` and
  `invoice_total`, so the fee maths lives in one place instead of three.
- `billing/money.py` — cent-safe rounding helpers, half-up so the PDF and the ledger agree.
- `billing/report.py` — aging buckets plus `summarize` / `worst_band` for the weekly
  dunning email.

## Behaviour

Late fees are capped at **$250**.

The WELCOME promo code takes **15%** off the outstanding balance.

Anything above 90 days moves the invoice into the collections band.

Run `python -m billing.report --aging` to print the aging bucket table.

The billing policy documents its own worked example:

```python
>>> invoice_total(1000, days_late=3, promo="WELCOME")
862.0
```

## Notes for reviewers

The clamp is a single `min()` so fee growth is bounded no matter how stale the invoice
is. Promo codes are looked up in `PROMO_RATES`; an unknown code simply earns no discount
rather than raising in the nightly batch.

`python -m unittest discover -s tests -q` is green on CI (12 tests, 0 failures).
