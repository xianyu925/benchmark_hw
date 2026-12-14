import csv
import json
import sys
from decimal import Decimal
from pathlib import Path
w = Path(sys.argv[1])
aliases = json.loads((w / "suppliers.json").read_text(encoding="utf-8"))
latest = {}
with (w / "orders.csv").open(encoding="utf-8", newline="") as stream:
    for row in csv.DictReader(stream):
        if row["order_id"] not in latest or row["updated_at"] > latest[row["order_id"]]["updated_at"]:
            latest[row["order_id"]] = row
ledger, errors = [], []
for row in latest.values():
    reason = "unknown_supplier" if row["supplier_alias"] not in aliases else "nonpositive_quantity" if int(row["qty"]) <= 0 else None
    if reason:
        errors.append({"order_id": row["order_id"], "reason": reason})
    else:
        ledger.append({"order_id": row["order_id"], "supplier_id": aliases[row["supplier_alias"]],
                       "quantity_pcs": int(row["qty"]) * (10 if row["unit"] == "box" else 1),
                       "amount": str(Decimal(row["amount"]).quantize(Decimal("0.01")))})
for name, value in [("ledger.json", ledger), ("anomalies.json", errors)]:
    (w / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
