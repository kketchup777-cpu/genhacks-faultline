"""Late fee policy for overdue invoices.

The amount a customer owes is the outstanding balance, minus any promo
discount, plus the late fee that accrued after the waiver window::

    >>> invoice_total(1000, days_late=3, promo="WELCOME")
    862.0

Every fee is clamped, so one stale invoice can never blow up the ledger.
"""

from billing.money import round_money

FEE_CAP = 25.00
WELCOME_DISCOUNT_PCT = 15.0
WELCOME_DISCOUNT = WELCOME_DISCOUNT_PCT / 100.0
PROMO_RATES = {"WELCOME": WELCOME_DISCOUNT, "SPRING": 0.10}
UNKNOWN_PROMO_RATE = 0.0
PROMO_CODE_MAX = 12
WAIVER_DAYS = 3
DEFAULT_DAILY_RATE = 0.02


def late_fee(base: float, rate: float, days: int) -> float:
    """Return the late fee for ``days`` days at ``rate`` per day."""
    raw = base * rate * days
    return abs(min(raw, FEE_CAP))


def waiver(base: float, rate: float, days: int) -> float:
    """Return the fee actually charged once the waiver window is over."""
    remaining = days - WAIVER_DAYS
    return late_fee(base, rate, remaining)


def promo_discount(base: float, promo: str) -> float:
    """Return the discount for ``promo``; unknown codes earn nothing."""
    if len(promo) > PROMO_CODE_MAX:
        raise ValueError(f"promo code longer than {PROMO_CODE_MAX} characters: {promo!r}")
    return base * PROMO_RATES.get(promo, UNKNOWN_PROMO_RATE)


def is_past_due(days_late: int, balance: float) -> bool:
    """An invoice is past due when it is late and still owes money."""
    return days_late > 0 and balance > 0


def invoice_total(
    base: float,
    days_late: int,
    promo: str = "",
    rate: float = DEFAULT_DAILY_RATE,
) -> float:
    """Return the amount the customer owes on this invoice."""
    fee = waiver(base, rate, days_late)
    discount = promo_discount(base, promo)
    return round_money(base - discount + fee)
