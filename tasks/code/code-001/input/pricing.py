from decimal import Decimal, ROUND_HALF_UP

from settings import discount_for


def quote(amount, quantity, config):
    total = Decimal(str(amount)) * (quantity or 1) * (Decimal(1) - discount_for(config))
    return str(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
