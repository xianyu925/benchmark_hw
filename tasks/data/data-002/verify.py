import csv
import json
from datetime import datetime, timezone

from bench.checks import check, output_json, inputs_unchanged

ISSUE_FIELDS = {"issue_id", "sku", "warehouse", "qty", "cost_cents", "allocations"}
EXCEPTION_FIELDS = {"record_id", "record_type", "reason"}
STOCK_FIELDS = {"receipt_id", "sku", "warehouse", "remaining_qty", "remaining_cost_cents"}


def rows(path):
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def instant(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def quantity(value):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if str(parsed) == value.strip() and parsed > 0 else None


def oracle(task_dir):
    source = task_dir / "input"
    warehouses = json.loads((source / "warehouses.json").read_text(encoding="utf-8"))
    events, exceptions = [], []
    for record_type, filename, id_key in (("receipt", "receipts.csv", "receipt_id"), ("issue", "issues.csv", "issue_id")):
        for row in rows(source / filename):
            if row["warehouse"] not in warehouses:
                exceptions.append((row[id_key], record_type, "unknown_warehouse"))
                continue
            qty = quantity(row["qty"])
            if qty is None:
                exceptions.append((row[id_key], record_type, "invalid_quantity"))
                continue
            when = row["received_at"] if record_type == "receipt" else row["issued_at"]
            payload = dict(row, _qty=qty)
            if record_type == "receipt":
                payload["_unit"] = int(row["unit_cost_cents"])
            events.append((instant(when), 0 if record_type == "receipt" else 1, row[id_key], record_type, payload))
    events.sort(key=lambda item: (item[0], item[1], item[2]))
    lots, fulfilled = {}, []
    for _, _, record_id, record_type, row in events:
        key = (row["sku"], row["warehouse"])
        queue = lots.setdefault(key, [])
        if record_type == "receipt":
            queue.append([record_id, row["sku"], row["warehouse"], row["_qty"], row["_unit"]])
            continue
        if sum(item[3] for item in queue) < row["_qty"]:
            exceptions.append((record_id, "issue", "insufficient_stock"))
            continue
        remaining, total_cost, allocations = row["_qty"], 0, []
        for item in queue:
            take = min(remaining, item[3])
            if not take:
                continue
            item[3] -= take
            remaining -= take
            total_cost += take * item[4]
            allocations.append({"receipt_id": item[0], "qty": take})
            if remaining == 0:
                break
        fulfilled.append({"issue_id": record_id, "sku": row["sku"], "warehouse": row["warehouse"],
                          "qty": row["_qty"], "cost_cents": total_cost, "allocations": allocations})
    stock = [{"receipt_id": item[0], "sku": item[1], "warehouse": item[2],
              "remaining_qty": item[3], "remaining_cost_cents": item[3] * item[4]}
             for queue in lots.values() for item in queue]
    return fulfilled, exceptions, stock


def exact_dict(row, fields):
    return isinstance(row, dict) and set(row) == fields


def nonnegative_int(value):
    return type(value) is int and value >= 0


def evaluate(workspace, task_dir):
    want_issues, want_exceptions, want_stock = oracle(task_dir)
    issues = output_json(workspace / "fulfilled_issues.json")
    exceptions = output_json(workspace / "exceptions.json")
    stock = output_json(workspace / "stock.json")

    issues_ok = isinstance(issues, list)
    if issues_ok:
        for row in issues:
            if not exact_dict(row, ISSUE_FIELDS) or not all(isinstance(row.get(k), str) for k in ("issue_id", "sku", "warehouse")):
                issues_ok = False
                break
            if not type(row.get("qty")) is int or row["qty"] <= 0 or not nonnegative_int(row.get("cost_cents")):
                issues_ok = False
                break
            allocations = row.get("allocations")
            if not isinstance(allocations, list) or not allocations:
                issues_ok = False
                break
            if any(not exact_dict(a, {"receipt_id", "qty"}) or not isinstance(a.get("receipt_id"), str)
                   or not type(a.get("qty")) is int or a["qty"] <= 0 for a in allocations):
                issues_ok = False
                break
        if issues_ok:
            issues_ok = sorted(issues, key=lambda r: r["issue_id"]) == sorted(want_issues, key=lambda r: r["issue_id"])

    exceptions_ok = isinstance(exceptions, list)
    if exceptions_ok:
        for row in exceptions:
            if (not exact_dict(row, EXCEPTION_FIELDS) or any(not isinstance(row.get(k), str) for k in EXCEPTION_FIELDS)
                    or row["record_type"] not in {"receipt", "issue"}
                    or row["reason"] not in {"unknown_warehouse", "invalid_quantity", "insufficient_stock"}):
                exceptions_ok = False
                break
        if exceptions_ok:
            got = sorted((r["record_id"], r["record_type"], r["reason"]) for r in exceptions)
            exceptions_ok = got == sorted(want_exceptions)

    stock_ok = isinstance(stock, list)
    if stock_ok:
        for row in stock:
            if (not exact_dict(row, STOCK_FIELDS) or not all(isinstance(row.get(k), str) for k in ("receipt_id", "sku", "warehouse"))
                    or not nonnegative_int(row.get("remaining_qty")) or not nonnegative_int(row.get("remaining_cost_cents"))):
                stock_ok = False
                break
        if stock_ok:
            stock_ok = sorted(stock, key=lambda r: r["receipt_id"]) == sorted(want_stock, key=lambda r: r["receipt_id"])

    return [
        check("fulfilled_issues", issues_ok, "成功出库的 FIFO 批次分配与成本正确"),
        check("exceptions", exceptions_ok, "拒绝出库与非法入库记录完整、原因正确"),
        check("stock", stock_ok, "各批次剩余数量与结存成本正确"),
        check("readonly_inputs", inputs_unchanged(workspace, task_dir, ["receipts.csv", "issues.csv", "warehouses.json"]),
              "库存原始输入保持原样", "constraint"),
    ]
