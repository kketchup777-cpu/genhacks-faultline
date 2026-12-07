# Drone wind gate — abort before the gust hits (PR #88b)

**One-liner:** follow-up to #88. The gate now pins its boundary instead of tolerating
"either decision", and a sensor fault is an error rather than calm air.

## What changed

- `drone/guard.py` — `_check_speeds` rejects negative and inverted wind reports with
  `ValueError`; `risk_score` is `(gust - wind) / GUST_MARGIN` clamped to `0..1`;
  `evaluate` checks the sustained-wind ceiling first and then the gust risk.
- `drone/wind.py` — unchanged decode, now covered at the exact-value level.
- `drone/checklist.py` — `python -m drone.checklist --limits` prints the enforced limits.

## Behaviour

Anything above 20 m/s aborts the flight.

The flight ceiling is **90 m**; above it the sortie is `OVER` and is refused.

A negative or inverted wind report raises `ValueError` instead of being read as calm air.

Run `python -m drone.checklist --limits` to print the limits the gate enforces.

The gate documents its own boundary:

```python
>>> evaluate(10.0, 17.5)
'ABORT'
```

## Boundaries that now have tests

| case | sustained | gust | risk | decision |
|---|---|---|---|---|
| just under the abort risk | 10.0 | 17.4 | 0.74 | `NO-GO` |
| exactly on the abort risk | 10.0 | 17.5 | 0.75 | `ABORT` |
| wind exactly on the ceiling | 20.0 | 22.0 | 0.20 | `NO-GO` |
| one tenth over the ceiling | 20.1 | 22.0 | `n/a` | `ABORT` |
| no gust spread at all | 5.0 | 5.0 | 0.00 | `NO-GO` |

## Notes for reviewers

`python -m unittest discover -s tests -q` runs 14 tests in under a second. No test patches
`drone.guard.risk_score` or `drone.guard.evaluate`; the fakes in this suite are decoded
wind groups, which is what production passes in.
