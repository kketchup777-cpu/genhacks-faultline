# Drone wind gate — abort before the gust hits (PR #88)

**One-liner:** the pre-flight checklist used to be a human with a METAR printout; this PR
turns it into a gate the autopilot calls on every sortie.

## What changed

- `drone/wind.py` — decodes `27015G25KT` style groups into a `Wind` dataclass and exposes
  gust spread and gust factor.
- `drone/guard.py` — the abort gate: sustained-wind ceiling first, gust risk second.
- `drone/checklist.py` — `python -m drone.checklist` prints the decision and the limits.

## Behaviour

Anything above 20 m/s aborts the flight.

The flight ceiling is **90 m**; above it the sortie is `OVER` and is refused.

Run `python -m drone.checklist --strict` to fail the preflight on any `NO-GO`.

The gate documents its own boundary:

```python
>>> evaluate(10.0, 17.4)
'ABORT'
```

The wind decoder refuses a malformed METAR group (raises `ValueError`).

## Notes for reviewers

The gust budget is `GUST_MARGIN = 10.0` m/s of spread; risk is `spread / GUST_MARGIN`
clamped to `0..1`, and the gate aborts at `GUST_ABORT_RISK = 0.75`. The tests cover the
decoder, a few risk values and both decisions, so the gate cannot silently stop aborting.
