"""Rupee formatting."""

from decimal import Decimal


def inr(value: Decimal | int) -> str:
    """123456 -> '1,23,456.00' (Indian digit grouping)."""
    whole, paise = f"{abs(Decimal(value)):.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    sign = "-" if value < 0 else ""
    return sign + ",".join([*groups, tail]) + "." + paise
