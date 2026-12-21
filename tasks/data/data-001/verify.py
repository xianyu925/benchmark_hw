import csv
import re
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from bench.checks import check, output_json, inputs_unchanged

UNIT = {"pcs": 1, "pack": 5, "box": 10}
CENT = Decimal("0.01")
LEDGER_FIELDS = {"order_id", "supplier_id", "sku", "ordered_pcs", "returned_pcs", "net_pcs", "amount_cny"}
ANOMALY_FIELDS = {"order_id", "reason"}


def stamp(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def csv_rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def expected(task_dir):
    source = task_dir / "input"
    orders = {}
    for row in csv_rows(source / "orders.csv"):
        old = orders.get(row["order_id"])
        if old is None or stamp(row["updated_at"]) > stamp(old["updated_at"]):
            orders[row["order_id"]] = row
    returns = {}
    for row in csv_rows(source / "returns.csv"):
        old = returns.get(row["return_id"])
        if old is None or stamp(row["updated_at"]) > stamp(old["updated_at"]):
            returns[row["return_id"]] = row
    suppliers = output_json(source / "suppliers.json") or {}
    rates = {}
    for row in csv_rows(source / "fx_rates.csv"):
        rates.setdefault(row["currency"], []).append((row["effective_date"], Decimal(row["rate_to_cny"])))
    for values in rates.values():
        values.sort()
    ledger, anomalies = [], []
    for order_id in sorted(orders):
        row = orders[order_id]
        if row["status"] != "active":
            continue
        if row["supplier_alias"] not in suppliers:
            anomalies.append({"order_id": order_id, "reason": "unknown_supplier"})
            continue
        try:
            qty = int(row["qty"])
        except ValueError:
            qty = 0
        if qty <= 0 or row["unit"] not in UNIT:
            anomalies.append({"order_id": order_id, "reason": "invalid_order"})
            continue
        ordered = qty * UNIT[row["unit"]]
        returned = sum(int(r["qty"]) * UNIT[r["unit"]] for r in returns.values()
                       if r["order_id"] == order_id and r["status"] == "approved")
        if returned > ordered:
            anomalies.append({"order_id": order_id, "reason": "over_return"})
            continue
        eligible = [value for day, value in rates.get(row["currency"], []) if day <= row["order_date"]]
        if not eligible:
            anomalies.append({"order_id": order_id, "reason": "missing_rate"})
            continue
        net = ordered - returned
        amount = (Decimal(net) * Decimal(row["unit_price"]) * eligible[-1]).quantize(CENT, rounding=ROUND_HALF_UP)
        ledger.append({"order_id": order_id, "supplier_id": suppliers[row["supplier_alias"]],
                       "sku": row["sku"], "ordered_pcs": ordered, "returned_pcs": returned,
                       "net_pcs": net, "amount_cny": format(amount, ".2f")})
    total = sum((Decimal(row["amount_cny"]) for row in ledger), Decimal("0.00"))
    summary = {"ledger_count": len(ledger), "anomaly_count": len(anomalies),
               "total_amount_cny": format(total, ".2f")}
    return ledger, anomalies, summary


def exact_rows(value, fields):
    if not isinstance(value, list) or not all(isinstance(row, dict) and set(row) == fields for row in value):
        return None
    return value


def valid_ledger(value):
    if exact_rows(value, LEDGER_FIELDS) is None:
        return False
    for row in value:
        if not all(isinstance(row[key], str) for key in ("order_id", "supplier_id", "sku", "amount_cny")):
            return False
        if not re.fullmatch(r"\d+\.\d{2}", row["amount_cny"]):
            return False
        if any(type(row[key]) is not int or row[key] < 0 for key in ("ordered_pcs", "returned_pcs", "net_pcs")):
            return False
    return True


def evaluate(workspace, task_dir):
    want_ledger, want_anomalies, want_summary = expected(task_dir)
    ledger = output_json(workspace / "ledger.json")
    anomalies = output_json(workspace / "anomalies.json")
    summary = output_json(workspace / "summary.json")
    ledger_ok = valid_ledger(ledger) and sorted(ledger, key=lambda r: r["order_id"]) == want_ledger
    anomaly_ok = (exact_rows(anomalies, ANOMALY_FIELDS) is not None and
                  all(isinstance(r["order_id"], str) and isinstance(r["reason"], str) for r in anomalies) and
                  sorted(anomalies, key=lambda r: (r["order_id"], r["reason"])) ==
                  sorted(want_anomalies, key=lambda r: (r["order_id"], r["reason"])))
    summary_ok = (isinstance(summary, dict) and set(summary) == set(want_summary) and
                  type(summary.get("ledger_count")) is int and type(summary.get("anomaly_count")) is int and
                  isinstance(summary.get("total_amount_cny"), str) and
                  bool(re.fullmatch(r"\d+\.\d{2}", summary["total_amount_cny"])) and
                  summary == want_summary)
    return [
        check("ledger", ledger_ok, "订单修订、单位换算、退货冲销与汇率金额正确"),
        check("anomalies", anomaly_ok, "异常订单完整且按优先级归类"),
        check("summary", summary_ok, "台账汇总计数与总金额一致"),
        check("readonly_inputs", inputs_unchanged(workspace, task_dir,
              ["orders.csv", "returns.csv", "suppliers.json", "fx_rates.csv"]),
              "采购原始输入保持原样", "constraint"),
    ]
