"""Monthly aging report for overdue invoices.

Bands are checked in order, so an invoice lands in the first band whose ceiling
it does not exceed::

    >>> band(41)
    'watch'
    >>> band(120)
    'collections'
"""

import argparse

AGING_BANDS = ((30, "current"), (60, "watch"), (90, "dunning"))
FINAL_BAND = "collections"
DEFAULT_ROW_LIMIT = 4


def band(days_overdue: int) -> str:
    """Return the aging band name for an invoice ``days_overdue`` days late."""
    for ceiling, name in AGING_BANDS:
        if days_overdue <= ceiling:
            return name
    return FINAL_BAND


def build_parser() -> argparse.ArgumentParser:
    """Return the command line parser for ``python -m billing.report``."""
    parser = argparse.ArgumentParser(prog="billing.report")
    parser.add_argument("--aging", action="store_true", help="print the aging buckets")
    parser.add_argument("--limit", type=int, default=DEFAULT_ROW_LIMIT)
    return parser


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns a process exit code."""
    args = build_parser().parse_args(argv)
    if not args.aging:
        print("nothing to do, pass --aging")
        return 0
    for ceiling, name in AGING_BANDS[: args.limit]:
        print(f"{name:>12}  <= {ceiling} days")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
