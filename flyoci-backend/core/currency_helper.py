"""Currency amount conversion helpers."""

from __future__ import annotations

from decimal import Decimal


def to_minor_units(amount: Decimal | str | int, currency: str) -> int:
    """Convert a major currency amount into the smallest currency unit."""
    currency_code = (currency or "").upper()
    zero_decimal_currencies = {"JPY", "KRW", "VND"}
    normalized_amount = Decimal(str(amount))

    if currency_code in zero_decimal_currencies:
        return int(normalized_amount.quantize(Decimal("1")))

    return int((normalized_amount * Decimal("100")).quantize(Decimal("1")))


def to_major_units(amount_minor: int, currency: str) -> Decimal:
    """Convert a minor currency amount into a major currency amount."""
    currency_code = (currency or "").upper()
    zero_decimal_currencies = {"JPY", "KRW", "VND"}

    if currency_code in zero_decimal_currencies:
        return Decimal(amount_minor)

    return Decimal(amount_minor) / Decimal("100")
