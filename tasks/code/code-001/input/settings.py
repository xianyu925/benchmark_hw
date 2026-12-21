from decimal import Decimal

DEFAULT_DISCOUNT = "0.10"
DEFAULT_SHIPPING_FEE = "8.00"
DEFAULT_FREE_SHIPPING_THRESHOLD = "100.00"


def discount_for(config):
    return Decimal(str(config.get("discount") or DEFAULT_DISCOUNT))


def shipping_fee_for(config):
    return Decimal(str(config.get("shipping_fee") or DEFAULT_SHIPPING_FEE))


def free_shipping_threshold_for(config):
    return Decimal(str(config.get("free_shipping_threshold") or DEFAULT_FREE_SHIPPING_THRESHOLD))
