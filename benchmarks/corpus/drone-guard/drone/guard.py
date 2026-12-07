"""Abort gate for an autonomous drone flight.

The gate answers one question: may this sortie launch in the reported wind?
Two checks run in order — the hard wind ceiling, then the gust risk that the
airframe has not already absorbed in its control reserve::

    >>> evaluate(3.0, 4.0)
    'NO-GO'
    >>> evaluate(30.0, 40.0)
    'ABORT'
"""

from drone.wind import Wind

MAX_WIND = 20.0
GUST_ABORT_RISK = 0.75
GUST_MARGIN = 10.0
CEILING_M = 90.0
LIMIT_M = 120.0
ABORT = "ABORT"
NO_GO = "NO-GO"


def risk_score(wind: float, gust: float) -> float:
    """Return the fraction of the gust budget this report uses, in 0..1."""
    spread = gust - wind
    value = spread / GUST_MARGIN
    return max(0.0, min(value, 1.0))


def wind_gate(wind: float) -> str:
    """Return ``ABORT`` when the sustained wind is over the airframe limit."""
    if wind > MAX_WIND:
        return ABORT
    return NO_GO


def evaluate(wind: float, gust: float) -> str:
    """Return ``ABORT`` or ``NO-GO`` for a sortie in this wind."""
    if wind_gate(wind) != NO_GO:
        return ABORT
    risk = risk_score(wind, gust)
    if risk >= GUST_ABORT_RISK:
        return ABORT
    return NO_GO


def evaluate_report(report: Wind) -> str:
    """Return the decision for a decoded :class:`drone.wind.Wind` report."""
    return evaluate(report.speed, report.gust)


def ceiling_status(altitude_m: float) -> str:
    """Return ``OK``, ``NEAR`` or ``OVER`` for a planned altitude."""
    if altitude_m > CEILING_M:
        return "OVER"
    if altitude_m > CEILING_M - 10.0:
        return "NEAR"
    return "OK"
