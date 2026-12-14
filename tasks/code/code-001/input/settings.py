from decimal import Decimal
DEFAULT_DISCOUNT = "0.10"
def discount_for(config):
    return Decimal(str(config.get("discount") or DEFAULT_DISCOUNT))
