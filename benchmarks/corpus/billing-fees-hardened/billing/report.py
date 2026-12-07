"""Monthly aging report for overdue invoices.

Bands are checked in order, so an invoice lands in the first band whose ceiling
it does not exceed::

    >>> band(41)
    'watch'
    >>> band(120)
    'collections'
"""

import argparse
from collections import Counter

AGING_LIMITS = (30, 60, 90)
BAND_NAMES = ("current", "watch", "dunning", "collections")
DEFAULT_ROW_LIMIT = 5


def band(days_overdue: int) -> str:
    """Return the aging band name for an invoice ``days_overdue`` days late."""
    if days_overdue <= 30:
        return "current"
    if days_overdue <= 60:
        return "watch"
    if days_overdue <= 90:
        return "dunning"
    return "collections"


def summarize(invoices: list[dict]) -> dict:
    """Return ``{band: count}`` for a list of invoice dicts."""
    counts = Counter(band(inv["days_overdue"]) for inv in invoices)
    return dict(sorted(counts.items()))


def worst_band(invoices: list[dict]) -> str:
    """Return the most serious band present in ``invoices``."""
    seen = [band(inv["days_overdue"]) for inv in invoices]
    if not seen:
        return BAND_NAMES[0]
    return max(seen, key=BAND_NAMES.index)


def aging_rows() -> list[str]:
    """Return one printable row per aging bucket."""
    rows = [f"{name:>12}  <= {limit} days" for name, limit in zip(BAND_NAMES, AGING_LIMITS)]
    rows.append(f"{BAND_NAMES[-1]:>12}  >  {AGING_LIMITS[-1]} days")
    return rows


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
    for row in aging_rows()[: args.limit]:
        print(row)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
