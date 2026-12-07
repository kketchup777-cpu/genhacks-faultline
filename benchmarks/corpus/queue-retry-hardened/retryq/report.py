"""Queue health report used by the on-call runbook.

A queue with DEAD_LETTER_ALERT or more waiting dead letters is ``alert``; otherwise a
dedupe rate under COLD_DEDUPE_RATE is ``warn`` and everything else is ``ok``. Run
``python -m retryq.report --strict`` to exit 2 when any queue is alerting.

>>> queue_status(5, 0.62)
'alert'
>>> queue_status(4, 0.62)
'ok'
"""

from __future__ import annotations

import argparse

DEAD_LETTER_ALERT = 5
COLD_DEDUPE_RATE = 0.5
STRICT_EXIT_CODE = 2

SAMPLE_QUEUES: tuple[tuple[str, int, float], ...] = (
    ("payments", 0, 0.62),
    ("search-index", 7, 0.31),
    ("email", 2, 0.88),
)


def queue_status(dead_letters: int, dedupe_rate: float) -> str:
    """Classify one queue as ``alert``, ``warn`` or ``ok``."""
    if dead_letters >= DEAD_LETTER_ALERT:
        return "alert"
    if dedupe_rate < COLD_DEDUPE_RATE:
        return "warn"
    return "ok"


def parse_queue(spec: str) -> tuple[str, int, float]:
    """Parse a ``NAME=DEAD=DEDUPE`` command-line queue description."""
    name, dead, rate = spec.split("=")
    return name, int(dead), float(rate)


def build_report(queues) -> dict[str, str]:
    """Return one status string per queue name."""
    return {name: queue_status(dead, rate) for name, dead, rate in queues}


def build_parser() -> argparse.ArgumentParser:
    """Build the argparse parser for ``python -m retryq.report``."""
    parser = argparse.ArgumentParser(
        prog="retryq.report",
        description="Retry/dead-letter health report for the jobs queue",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="exit 2 when any queue is alerting",
    )
    parser.add_argument(
        "--queue",
        action="append",
        metavar="NAME=DEAD=DEDUPE",
        default=[],
        help="queue to report on (repeatable); defaults to the sample set",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Print the report and return the process exit code."""
    args = build_parser().parse_args(argv)
    queues = [parse_queue(spec) for spec in args.queue] or list(SAMPLE_QUEUES)
    rows = build_report(queues)
    for name, status in rows.items():
        print(f"{name:14s} {status}")
    if args.strict and "alert" in rows.values():
        return STRICT_EXIT_CODE
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
