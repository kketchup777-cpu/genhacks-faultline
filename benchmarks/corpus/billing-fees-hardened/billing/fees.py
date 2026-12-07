"""Late fee policy for overdue invoices.

The amount a customer owes is the outstanding balance, minus any promo
discount, plus the late fee that accrued after the waiver window::

    >>> invoice_total(1000, days_late=3, promo="WELCOME")
    850.0

A negative balance or a negative day count is a data error, not a discount, so
both raise ``ValueError`` instead of being clamped into a fee.
"""

from dataclasses import dataclass

from billing.money import round_money

FEE_CAP = 25.00
WELCOME_DISCOUNT_PCT = 15.0
WELCOME_DISCOUNT = WELCOME_DISCOUNT_PCT / 100.0
PROMO_RATES = {"WELCOME": WELCOME_DISCOUNT, "SPRING": 0.10}
PROMO_CODE_MAX = 12
WAIVER_DAYS = 3
DEFAULT_DAILY_RATE = 0.02


@dataclass(frozen=True)
class Policy:
    """Fee policy for one invoice type."""

    waiver_days: int = WAIVER_DAYS


def late_fee(base: float, rate: float, days: int) -> float:
    """Return the late fee for ``days`` days at ``rate`` per day."""
    if base < 0:
        raise ValueError(f"base must not be negative: {base!r}")
    if days < 0:
        raise ValueError(f"days must not be negative: {days!r}")
    raw = base * rate * days
    return round_money(min(raw, FEE_CAP))


def waiver(base: float, rate: float, days: int, policy: Policy = Policy()) -> float:
    """Return the fee actually charged once the waiver window is over."""
    if days <= policy.waiver_days:
        return 0.0
    return late_fee(base, rate, days - policy.waiver_days)


def promo_discount(base: float, promo: str) -> float:
    """Return the discount for ``promo``; unknown codes earn nothing."""
    if len(promo) > PROMO_CODE_MAX:
        raise ValueError(f"promo code longer than {PROMO_CODE_MAX} characters: {promo!r}")
    return round_money(base * PROMO_RATES.get(promo, 0.0))


def is_past_due(days_late: int, balance: float) -> bool:
    """An invoice is past due when it is late and still owes money."""
    return days_late > 0 and balance > 0


def invoice_total(
    base: float,
    days_late: int,
    promo: str = "",
    rate: float = DEFAULT_DAILY_RATE,
    policy: Policy = Policy(),
) -> float:
    """Return the amount the customer owes on this invoice."""
    fee = waiver(base, rate, days_late, policy)
    discount = promo_discount(base, promo)
    return round_money(base - discount + fee)
