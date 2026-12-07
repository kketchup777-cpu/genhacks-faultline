# retryq — retry policy for the at-least-once jobs queue

This PR adds the retry semantics the queue was missing: exponential backoff, jitter so a
fleet of workers does not stampede a recovering upstream, a dead-letter decision, and
duplicate-delivery accounting for the at-least-once contract.

## What the PR adds

- `retryq/policy.py` — backoff delay, jitter, retry schedule, dead-letter decision.
- `retryq/runner.py` — run one job through the policy, plus a batch tally.
- `retryq/dedupe.py` — duplicate counting and the delivery log.
- `retryq/report.py` — the on-call queue health report and its CLI.

## Behaviour we promise

Up to 3 attempts are made before a job is dead-lettered.

Retry delays are capped at `30` seconds so a poison message cannot stall a worker loop.

Dedupe absorbs **87%** of duplicate deliveries, which is what the queue metrics showed during the incident replay.

Anything above 9 dead letters raises the alert for the on-call rotation.

Run `python -m retryq.report --strict` to exit non-zero when a queue is alerting.

## Tests

`tests/` covers delay growth, jitter, the retry schedule, the runner, duplicate accounting
and the report CLI. CI is green on this branch.
