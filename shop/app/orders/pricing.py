"""What an order costs. Money is whole cents everywhere; nothing here uses floats."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol


class Line(Protocol):
    unit_price_cents: int
    quantity: int


@dataclass(frozen=True)
class Coupon:
    """Takes off either a percentage or a fixed amount."""

    code: str
    percent_off: int | None
    amount_off_cents: int | None


@dataclass(frozen=True)
class Totals:
    subtotal_cents: int
    discount_cents: int
    tax_cents: int
    total_cents: int


def share(amount_cents: int, numerator: int, denominator: int) -> int:
    """`amount_cents * numerator / denominator`, with half a cent rounded up."""
    return (2 * amount_cents * numerator + denominator) // (2 * denominator)


def discount(subtotal_cents: int, coupon: Coupon | None) -> int:
    if coupon is None:
        return 0
    if coupon.percent_off is not None:
        return share(subtotal_cents, coupon.percent_off, 100)
    return min(coupon.amount_off_cents, subtotal_cents)


def price(lines: Sequence[Line], coupon: Coupon | None, tax_basis_points: int) -> Totals:
    """Tax applies to what is left after the discount, and is rounded once per order."""
    subtotal = sum(line.unit_price_cents * line.quantity for line in lines)
    off = discount(subtotal, coupon)
    tax = share(subtotal - off, tax_basis_points, 10_000)
    return Totals(subtotal, off, tax, subtotal - off + tax)
