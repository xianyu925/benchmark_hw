from decimal import Decimal, ROUND_HALF_UP

from settings import free_shipping_threshold_for, shipping_fee_for


def shipping_for(merchandise_total, quantity, config):
    fee = shipping_fee_for(config)
    threshold = free_shipping_threshold_for(config)
    if quantity == 0 or Decimal(str(merchandise_total)) > threshold:
        return "0.00"
    return str(fee.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
