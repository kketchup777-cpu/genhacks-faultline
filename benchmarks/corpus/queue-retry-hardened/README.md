# retryq — retry policy for the at-least-once jobs queue

This PR is the hardened follow-up to #418: the backoff policy, the dead-letter boundary
and the duplicate window are now pinned by exact-value tests instead of the `>= 0`
smoke checks the first PR shipped.

## What is in the package

- `retryq/policy.py` — backoff delay, jitter, retry schedule, dead-letter decision.
- `retryq/runner.py` — run one job through the policy, plus a batch tally.
- `retryq/dedupe.py` — duplicate counting and the delivery log.
- `retryq/report.py` — the on-call queue health report and its CLI.

## Behaviour we promise

Up to 3 attempts are made before a job is dead-lettered.

A single retry delay is capped at `30` seconds, so attempt 6 is the first clamped delay and every later attempt waits the same 30 s.

A max_attempts budget below 2 raises `ValueError`, because one attempt has no retry to wait for.

A queue with 5 or more waiting dead letters is `alert`, and a dedupe rate below 0.5 is `warn`.

Run `python -m retryq.report --strict` to exit non-zero when a queue is alerting.

## Tests

`tests/` asserts the exact delay curve, the cap at MAX_DELAY, the retry and dead-letter
boundaries at MAX_ATTEMPTS - 1 / MAX_ATTEMPTS / MAX_ATTEMPTS + 1, the `ValueError` path,
and the duplicate window. The runner is exercised with an injected sleeper, so no test
patches `time.sleep` or the function it is meant to verify.
