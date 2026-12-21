import csv
import json
import sys
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

w = Path(sys.argv[1])
UNIT = {"pcs": 1, "pack": 5, "box": 10}
CENT = Decimal("0.01")


def stamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def rows(name):
    with (w / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


latest_orders = {}
for row in rows("orders.csv"):
    current = latest_orders.get(row["order_id"])
    if current is None or stamp(row["updated_at"]) > stamp(current["updated_at"]):
        latest_orders[row["order_id"]] = row

latest_returns = {}
for row in rows("returns.csv"):
    current = latest_returns.get(row["return_id"])
    if current is None or stamp(row["updated_at"]) > stamp(current["updated_at"]):
        latest_returns[row["return_id"]] = row

suppliers = json.loads((w / "suppliers.json").read_text(encoding="utf-8"))
rates = {}
for row in rows("fx_rates.csv"):
    rates.setdefault(row["currency"], []).append((row["effective_date"], Decimal(row["rate_to_cny"])))
for values in rates.values():
    values.sort()


def rate_for(currency, day):
    eligible = [rate for effective, rate in rates.get(currency, []) if effective <= day]
    return eligible[-1] if eligible else None


ledger, anomalies = [], []
for order_id in sorted(latest_orders):
    order = latest_orders[order_id]
    if order["status"] != "active":
        continue

    if order["supplier_alias"] not in suppliers:
        anomalies.append({"order_id": order_id, "reason": "unknown_supplier"})
        continue
    try:
        quantity = int(order["qty"])
    except ValueError:
        quantity = 0
    if quantity <= 0 or order["unit"] not in UNIT:
        anomalies.append({"order_id": order_id, "reason": "invalid_order"})
        continue

    ordered_pcs = quantity * UNIT[order["unit"]]
    returned_pcs = 0
    for item in latest_returns.values():
        if item["order_id"] == order_id and item["status"] == "approved":
            returned_pcs += int(item["qty"]) * UNIT[item["unit"]]
    if returned_pcs > ordered_pcs:
        anomalies.append({"order_id": order_id, "reason": "over_return"})
        continue

    rate = rate_for(order["currency"], order["order_date"])
    if rate is None:
        anomalies.append({"order_id": order_id, "reason": "missing_rate"})
        continue

    net_pcs = ordered_pcs - returned_pcs
    amount = (Decimal(net_pcs) * Decimal(order["unit_price"]) * rate).quantize(CENT, rounding=ROUND_HALF_UP)
    ledger.append({
        "order_id": order_id,
        "supplier_id": suppliers[order["supplier_alias"]],
        "sku": order["sku"],
        "ordered_pcs": ordered_pcs,
        "returned_pcs": returned_pcs,
        "net_pcs": net_pcs,
        "amount_cny": format(amount, ".2f"),
    })

total = sum((Decimal(row["amount_cny"]) for row in ledger), Decimal("0.00"))
summary = {"ledger_count": len(ledger), "anomaly_count": len(anomalies), "total_amount_cny": format(total, ".2f")}
for name, value in (("ledger.json", ledger), ("anomalies.json", anomalies), ("summary.json", summary)):
    (w / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
