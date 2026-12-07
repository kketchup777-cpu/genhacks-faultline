"""Money helpers shared by the billing package.

Amounts are rounded to cents half-up on the way out, the way the invoice PDFs
show them::

    >>> round_money(24.984)
    24.98
"""

from decimal import ROUND_HALF_UP, Decimal

CURRENCY = "USD"
CENT = Decimal("0.01")


def round_money(amount: float) -> float:
    """Round ``amount`` to two decimals, half-up."""
    return float(Decimal(str(amount)).quantize(CENT, rounding=ROUND_HALF_UP))


def cents(amount: float) -> int:
    """Return ``amount`` as a whole number of cents."""
    return int(Decimal(str(round_money(amount))).scaleb(2))


def format_amount(amount: float) -> str:
    """Return an invoice line amount, for example ``USD 24.98``."""
    return f"{CURRENCY} {round_money(amount):.2f}"


def split_amount(total: float, shares: int) -> list[float]:
    """Split ``total`` into ``shares`` even line amounts, remainder on the last."""
    if shares <= 0:
        raise ValueError("shares must be positive")
    base = round_money(total / shares)
    lines = [base] * (shares - 1)
    lines.append(round_money(total - base * (shares - 1)))
    return lines
