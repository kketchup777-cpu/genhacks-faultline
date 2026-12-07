"""Abort gate for an autonomous drone flight.

The gate answers one question: may this sortie launch in the reported wind?

Two checks run in order. First the hard sustained-wind ceiling. Then the gust
budget: the airframe can absorb ``GUST_MARGIN`` m/s of gust spread, and once the
reported spread uses ``GUST_ABORT_RISK`` of that budget the sortie is aborted::

    >>> evaluate(10.0, 17.5)
    'ABORT'
    >>> evaluate(10.0, 17.4)
    'NO-GO'

Negative wind speeds are a sensor fault, not calm air, so they raise
``ValueError``.
"""

from drone.wind import Wind

MAX_WIND = 20.0
GUST_MARGIN = 10.0
GUST_ABORT_RISK = 0.75
CEILING_M = 90.0
ABORT = "ABORT"
NO_GO = "NO-GO"


def _check_speeds(wind: float, gust: float) -> None:
    """Raise ``ValueError`` for a negative or inverted wind report."""
    if wind < 0 or gust < 0:
        raise ValueError(f"negative wind speed: wind={wind!r} gust={gust!r}")
    if gust < wind:
        raise ValueError(f"gust below sustained wind: wind={wind!r} gust={gust!r}")


def risk_score(wind: float, gust: float) -> float:
    """Return the fraction of the gust budget this report uses, in 0..1."""
    _check_speeds(wind, gust)
    spread = gust - wind
    value = spread / GUST_MARGIN
    return max(0.0, min(value, 1.0))


def wind_gate(wind: float) -> str:
    """Return ``ABORT`` when the sustained wind is over the airframe limit."""
    if wind < 0:
        raise ValueError(f"negative wind speed: {wind!r}")
    if wind > MAX_WIND:
        return ABORT
    return NO_GO


def reserve_margin(wind: float, gust: float) -> float:
    """Return the gust spread the airframe still has to absorb."""
    _check_speeds(wind, gust)
    return gust - wind


def evaluate(wind: float, gust: float) -> str:
    """Return ``ABORT`` or ``NO-GO`` for a sortie in this wind."""
    if wind_gate(wind) != NO_GO:
        return ABORT
    if risk_score(wind, gust) >= GUST_ABORT_RISK:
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
