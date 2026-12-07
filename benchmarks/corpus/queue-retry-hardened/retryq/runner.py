"""Run one job through the retry policy.

At most ``max_attempts`` attempts are made; when the last one fails the run comes back
as ``dead_letter`` and carries the error text of that final attempt. The runner never
sleeps after the final attempt, and it never makes one attempt more than the budget.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

from retryq import policy

SUCCEEDED = "succeeded"
DEAD_LETTER = "dead_letter"


@dataclass(frozen=True)
class RunResult:
    """Outcome of one :func:`run_with_retries` call."""

    attempts: int
    status: str
    last_error: str | None = None
    delays: tuple[float, ...] = ()


def run_with_retries(
    job,
    *,
    max_attempts: int = policy.MAX_ATTEMPTS,
    sleep=None,
) -> RunResult:
    """Call ``job`` until it returns, or until the attempt budget is gone."""
    sleeper = time.sleep if sleep is None else sleep
    attempts = 0
    delays: list[float] = []
    last_error: str | None = None
    while attempts < max_attempts:
        attempts += 1
        try:
            job()
            return RunResult(attempts, SUCCEEDED, None, tuple(delays))
        except Exception as exc:  # noqa: BLE001 - job bodies raise anything
            last_error = f"{type(exc).__name__}: {exc}"
        if attempts < max_attempts:
            delay = policy.backoff_delay(attempts)
            delays.append(delay)
            sleeper(delay)
    return RunResult(attempts, DEAD_LETTER, last_error, tuple(delays))


def delay_total(result: RunResult) -> float:
    """Return the total seconds spent sleeping during one run."""
    return round(sum(result.delays), 3)


def run_batch(jobs, *, max_attempts: int = policy.MAX_ATTEMPTS, sleep=None) -> dict[str, int]:
    """Run several named jobs and return a tally of their final statuses."""
    tally: dict[str, int] = {SUCCEEDED: 0, DEAD_LETTER: 0}
    for job in jobs.values():
        result = run_with_retries(job, max_attempts=max_attempts, sleep=sleep)
        tally[result.status] = tally.get(result.status, 0) + 1
    return tally
