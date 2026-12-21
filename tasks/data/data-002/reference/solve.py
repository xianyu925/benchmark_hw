import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

w = Path(sys.argv[1])


def rows(name):
    with (w / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def instant(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return result.astimezone(timezone.utc)


warehouses = json.loads((w / "warehouses.json").read_text(encoding="utf-8"))
exceptions, events = [], []


def valid_quantity(text):
    try:
        value = int(text)
    except (TypeError, ValueError):
        return None
    if str(value) != text.strip() or value <= 0:
        return None
    return value


for row in rows("receipts.csv"):
    if row["warehouse"] not in warehouses:
        exceptions.append({"record_id": row["receipt_id"], "record_type": "receipt", "reason": "unknown_warehouse"})
        continue
    qty = valid_quantity(row["qty"])
    if qty is None:
        exceptions.append({"record_id": row["receipt_id"], "record_type": "receipt", "reason": "invalid_quantity"})
        continue
    events.append((instant(row["received_at"]), 0, row["receipt_id"], "receipt",
                   {**row, "_qty": qty, "_cost": int(row["unit_cost_cents"])}))

for row in rows("issues.csv"):
    if row["warehouse"] not in warehouses:
        exceptions.append({"record_id": row["issue_id"], "record_type": "issue", "reason": "unknown_warehouse"})
        continue
    qty = valid_quantity(row["qty"])
    if qty is None:
        exceptions.append({"record_id": row["issue_id"], "record_type": "issue", "reason": "invalid_quantity"})
        continue
    events.append((instant(row["issued_at"]), 1, row["issue_id"], "issue", {**row, "_qty": qty}))

events.sort(key=lambda event: (event[0], event[1], event[2]))
lots = {}
fulfilled = []
for _, _, record_id, kind, row in events:
    key = (row["sku"], row["warehouse"])
    queue = lots.setdefault(key, [])
    if kind == "receipt":
        queue.append({"receipt_id": record_id, "sku": row["sku"], "warehouse": row["warehouse"],
                      "remaining": row["_qty"], "unit_cost_cents": row["_cost"]})
        continue
    if sum(lot["remaining"] for lot in queue) < row["_qty"]:
        exceptions.append({"record_id": record_id, "record_type": "issue", "reason": "insufficient_stock"})
        continue
    needed = row["_qty"]
    allocations, cost = [], 0
    for lot in queue:
        if not needed:
            break
        take = min(needed, lot["remaining"])
        if take:
            lot["remaining"] -= take
            needed -= take
            cost += take * lot["unit_cost_cents"]
            allocations.append({"receipt_id": lot["receipt_id"], "qty": take})
    fulfilled.append({"issue_id": record_id, "sku": row["sku"], "warehouse": row["warehouse"],
                      "qty": row["_qty"], "cost_cents": cost, "allocations": allocations})

stock = [{"receipt_id": lot["receipt_id"], "sku": lot["sku"], "warehouse": lot["warehouse"],
          "remaining_qty": lot["remaining"], "remaining_cost_cents": lot["remaining"] * lot["unit_cost_cents"]}
         for queue in lots.values() for lot in queue]
exceptions.sort(key=lambda item: (item["record_type"], item["record_id"]))
for name, value in (("fulfilled_issues.json", fulfilled), ("exceptions.json", exceptions), ("stock.json", stock)):
    (w / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
