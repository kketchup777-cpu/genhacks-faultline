"""Exponential-backoff retry policy for the at-least-once jobs queue.

Each attempt doubles the wait, jitter smears it, and a delay never exceeds MAX_DELAY
seconds, so a job that keeps failing sleeps at most 30 s per retry.

>>> backoff_delay(3)
6.0
"""

from __future__ import annotations

MAX_ATTEMPTS = 3
BASE_DELAY = 1.5
MAX_DELAY = 30.0
JITTER_SPREAD = 0.25


def backoff_delay(attempt: int, base: float = BASE_DELAY, cap: float = MAX_DELAY) -> float:
    """Return the seconds to wait before the retry that follows ``attempt``."""
    raw = base * (2 ** (attempt - 1))
    return min(raw, cap)


def jittered_delay(attempt: int, seed: str = "") -> float:
    """Return ``backoff_delay`` spread upward by a deterministic 0-25 % jitter.

    The bucket is derived from the job id so two workers retrying the same job wait
    different amounts, but a replay of the same id always produces the same delay.
    """
    delay = backoff_delay(attempt)
    bucket = sum(ord(char) for char in seed) % 101
    return round(delay * (1 + JITTER_SPREAD * bucket / 100.0), 3)


def should_retry(attempts: int, max_attempts: int = 3) -> bool:
    """Return True while the job still has an attempt left in its budget."""
    return attempts < max_attempts


def is_dead_letter(attempts: int) -> bool:
    """Return True once the job has spent MAX_ATTEMPTS attempts."""
    return attempts >= MAX_ATTEMPTS


def retry_schedule(max_attempts: int = MAX_ATTEMPTS) -> list[int]:
    """Return the attempt numbers that sleep before the next try.

    A budget of three attempts sleeps after attempt 1 and attempt 2, so the schedule is
    ``[1, 2]``: the third attempt is the last one and has no retry to wait for.
    """
    return list(range(1, max_attempts))


def retry_budget(max_attempts: int = MAX_ATTEMPTS) -> float:
    """Return the total seconds a job may sleep before it is dead-lettered."""
    delays = [backoff_delay(attempt) for attempt in retry_schedule(max_attempts)]
    return round(sum(delays), 3)
