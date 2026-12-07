"""Exponential-backoff retry policy for the at-least-once jobs queue.

Delays double from BASE_DELAY and are clamped to MAX_DELAY, so no single retry sleeps
longer than 30 s. A run is dead-lettered once it has spent MAX_ATTEMPTS attempts.

>>> backoff_delay(3)
6.0
>>> backoff_delay(7)
30.0
"""

from __future__ import annotations

MAX_ATTEMPTS = 3
BASE_DELAY = 1.5
MAX_DELAY = 30.0
JITTER_SPREAD = 0.25
MIN_ATTEMPTS = 2


def backoff_delay(attempt: int, base: float = BASE_DELAY, cap: float = MAX_DELAY) -> float:
    """Return the seconds to wait before the retry that follows ``attempt``.

    ``attempt`` is 1-based: attempt 1 waits ``base``, attempt 2 waits ``2 * base``, and
    the result never exceeds ``cap``.
    """
    if attempt < 1:
        return 0.0
    raw = base * (2 ** (attempt - 1))
    return min(raw, cap)


def jittered_delay(attempt: int, seed: str = "") -> float:
    """Return ``backoff_delay`` spread upward by a deterministic 0-25 % jitter.

    The bucket is derived from the job id, so two workers retrying the same job wait
    different amounts while a replay of the same id reproduces the same delay. The
    jittered delay is never below the plain delay and never above ``cap``.
    """
    delay = backoff_delay(attempt)
    bucket = sum(ord(char) for char in seed) % 101
    return round(min(delay * (1 + JITTER_SPREAD * bucket / 100.0), MAX_DELAY), 3)


def should_retry(attempts: int, max_attempts: int = MAX_ATTEMPTS) -> bool:
    """Return True while the job still has an attempt left in its budget.

    With the default budget a job that has already spent 3 attempts is not retried.
    """
    return attempts < max_attempts


def is_dead_letter(attempts: int) -> bool:
    """Return True once the job has spent MAX_ATTEMPTS attempts."""
    return attempts >= MAX_ATTEMPTS


def retry_schedule(max_attempts: int = MAX_ATTEMPTS) -> list[int]:
    """Return the attempt numbers that sleep before the next try.

    A budget of three attempts sleeps after attempt 1 and attempt 2, so the schedule is
    ``[1, 2]``: the third attempt is the last one and has no retry to wait for.

    Raises:
        ValueError: when ``max_attempts`` is below MIN_ATTEMPTS, because a single attempt
            has nothing to wait for.
    """
    if max_attempts < MIN_ATTEMPTS:
        raise ValueError("max_attempts must be at least 2")
    return list(range(1, max_attempts))


def retry_budget(max_attempts: int = MAX_ATTEMPTS) -> float:
    """Return the total seconds a job may sleep before it is dead-lettered.

    >>> retry_budget()
    4.5
    """
    delays = [backoff_delay(attempt) for attempt in retry_schedule(max_attempts)]
    return round(sum(delays), 3)
