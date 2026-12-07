"""Wind reports decoded from a METAR-style group.

A group looks like ``27015G25KT``: heading 270, 15 m/s sustained, 25 m/s gust.
When ``G`` is absent the gust equals the sustained speed::

    >>> decode("27015KT").gust
    15.0
    >>> decode("27015G25KT").speed
    15.0
"""

from dataclasses import dataclass
import re

GROUP_RE = re.compile(r"^(?P<heading>\d{3})(?P<speed>\d{2,3})(?:G(?P<gust>\d{2,3}))?KT$")
CALM_GROUP = "00000KT"
DEFAULT_SPAN_KT = 30.0


@dataclass(frozen=True)
class Wind:
    """A decoded wind report: heading in degrees, speeds in m/s."""

    heading: int
    speed: float
    gust: float


def decode(group: str) -> Wind:
    """Return the :class:`Wind` described by ``group``."""
    if group == CALM_GROUP:
        return Wind(0, 0.0, 0.0)
    match = GROUP_RE.match(group)
    if match is None:
        raise ValueError(f"not a wind group: {group!r}")
    speed = float(match.group("speed"))
    gust_raw = match.group("gust")
    gust = float(gust_raw) if gust_raw is not None else speed
    return Wind(int(match.group("heading")), speed, gust)


def spread(wind: Wind) -> float:
    """Return how far the gust sits above the sustained speed."""
    return wind.gust - wind.speed


def gust_factor(wind: Wind) -> float:
    """Return the gust as a multiple of the sustained speed."""
    if wind.speed <= 0:
        return 1.0
    return wind.gust / wind.speed


def normalize(heading: int) -> int:
    """Return ``heading`` folded into 0..359 degrees."""
    return heading % 360
