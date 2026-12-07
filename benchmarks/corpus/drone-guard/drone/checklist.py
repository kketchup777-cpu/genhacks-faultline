"""Pre-flight checklist command line: ``python -m drone.checklist``."""

import argparse

from drone.guard import ABORT, CEILING_M, GUST_ABORT_RISK, GUST_MARGIN, LIMIT_M, MAX_WIND, evaluate
from drone.wind import decode

DEFAULT_ALTITUDE_M = 60.0


def build_parser() -> argparse.ArgumentParser:
    """Return the parser for the pre-flight checklist."""
    parser = argparse.ArgumentParser(prog="drone.checklist")
    parser.add_argument("--wind", default="00000KT", help="METAR wind group, e.g. 27015G25KT")
    parser.add_argument("--altitude", type=float, default=DEFAULT_ALTITUDE_M)
    parser.add_argument("--limits", action="store_true", help="print the airframe limits")
    return parser


def airframe_limits() -> dict:
    """Return the hard limits the checklist enforces."""
    return {
        "max_wind": MAX_WIND,
        "gust_margin": GUST_MARGIN,
        "gust_abort_risk": GUST_ABORT_RISK,
        "ceiling_m": CEILING_M,
        "limit_m": LIMIT_M,
    }


def preflight(wind_group: str, altitude_m: float) -> dict:
    """Return ``{"decision", "altitude_m", "reason"}`` for a planned sortie."""
    report = decode(wind_group)
    decision = evaluate(report.speed, report.gust)
    reason = "wind over airframe limit" if decision == ABORT else "within envelope"
    return {"decision": decision, "altitude_m": altitude_m, "reason": reason}


def main(argv: list[str] | None = None) -> int:
    """Entry point; returns a process exit code."""
    args = build_parser().parse_args(argv)
    if args.limits:
        for key, value in airframe_limits().items():
            print(f"{key:>16} {value}")
        return 0
    result = preflight(args.wind, args.altitude)
    print(f"{result['decision']}: {result['reason']} at {result['altitude_m']:.0f} m")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
