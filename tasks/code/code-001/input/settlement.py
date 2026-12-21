from decimal import Decimal, ROUND_HALF_UP

from pricing import quote
from shipping import shipping_for


def settle(amount, quantity, config):
    merchandise = quote(amount, quantity, config)
    # 满额包邮看起来应该按“订单原价”判断，先把原价算出来交给运费模块。
    gross = Decimal(str(amount)) * (quantity or 1)
    shipping = shipping_for(gross, quantity, config)
    total = (Decimal(merchandise) + Decimal(shipping)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return {"merchandise": merchandise, "shipping": shipping, "total": str(total)}
