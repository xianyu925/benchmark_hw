"""Reference solution for code-001: fix the four modules in the given workspace."""
import sys
from pathlib import Path

SETTINGS = '''"""Configuration defaults and validation for the checkout."""
from decimal import Decimal, InvalidOperation

DEFAULT_DISCOUNT = Decimal("0.10")
DEFAULT_SHIPPING_FEE = Decimal("8.00")
DEFAULT_FREE_SHIPPING_THRESHOLD = Decimal("100.00")
DEFAULT_COUPON = Decimal("0.00")


def as_config(config):
    if config is None:
        return {}
    if not isinstance(config, dict):
        raise ValueError("config must be a dict or None")
    return config


def as_decimal(value, name):
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a non-negative decimal number")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{name} must be a non-negative decimal number") from None
    if not number.is_finite() or number < 0:
        raise ValueError(f"{name} must be a finite non-negative decimal number")
    return number


def as_quantity(value, name="quantity"):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def discount_for(config):
    values = as_config(config)
    raw = values.get("discount")
    discount = DEFAULT_DISCOUNT if raw is None else as_decimal(raw, "discount")
    if discount > Decimal(1):
        raise ValueError("discount must be between 0 and 1")
    return discount


def shipping_fee_for(config):
    values = as_config(config)
    raw = values.get("shipping_fee")
    return DEFAULT_SHIPPING_FEE if raw is None else as_decimal(raw, "shipping_fee")


def free_shipping_threshold_for(config):
    values = as_config(config)
    raw = values.get("free_shipping_threshold")
    return DEFAULT_FREE_SHIPPING_THRESHOLD if raw is None else as_decimal(raw, "free_shipping_threshold")


def coupon_for(config):
    values = as_config(config)
    raw = values.get("coupon")
    return DEFAULT_COUPON if raw is None else as_decimal(raw, "coupon")
'''

PRICING = '''"""Discounted merchandise totals after an optional coupon."""
from decimal import Decimal, ROUND_HALF_UP

from settings import as_decimal, as_quantity, coupon_for, discount_for

CENT = Decimal("0.01")


def quote(amount, quantity, config):
    value = as_decimal(amount, "amount")
    count = as_quantity(quantity)
    discount = discount_for(config)
    coupon = coupon_for(config)
    discounted = value * count * (Decimal(1) - discount)
    merchandise = max(Decimal(0), discounted - coupon)
    return str(merchandise.quantize(CENT, rounding=ROUND_HALF_UP))
'''

SHIPPING = '''"""Shipping fees for settled merchandise totals."""
from decimal import Decimal, ROUND_HALF_UP

from settings import as_decimal, as_quantity, free_shipping_threshold_for, shipping_fee_for

CENT = Decimal("0.01")


def shipping_for(merchandise_total, quantity, config):
    total = as_decimal(merchandise_total, "merchandise_total")
    count = as_quantity(quantity)
    fee = shipping_fee_for(config)
    threshold = free_shipping_threshold_for(config)
    if count == 0 or total >= threshold:
        return "0.00"
    return str(fee.quantize(CENT, rounding=ROUND_HALF_UP))
'''

SETTLEMENT = '''"""Settlement chain: merchandise, shipping and grand total."""
from decimal import Decimal, ROUND_HALF_UP

from pricing import quote
from shipping import shipping_for

CENT = Decimal("0.01")


def settle(amount, quantity, config):
    merchandise = quote(amount, quantity, config)
    shipping = shipping_for(Decimal(merchandise), quantity, config)
    total = (Decimal(merchandise) + Decimal(shipping)).quantize(CENT, rounding=ROUND_HALF_UP)
    return {"merchandise": merchandise, "shipping": shipping, "total": str(total)}
'''

FILES = {
    "settings.py": SETTINGS,
    "pricing.py": PRICING,
    "shipping.py": SHIPPING,
    "settlement.py": SETTLEMENT,
}


def main():
    workspace = Path(sys.argv[1])
    for name, text in FILES.items():
        (workspace / name).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
