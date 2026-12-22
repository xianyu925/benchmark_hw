"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


s = read("spec.json")
from itertools import product

n = len(s["demand"])
options = range(0, s["max_order"] + 1, s["lot"])
for values in product(options, repeat=len(s["order_days"])):
    orders = dict(zip(s["order_days"], values))
    if sum(s["fixed"] + s["price"][d - 1] * q for d, q in orders.items() if q) > s["budget"]:
        continue
    stock = s["initial"]
    rows = []
    for d, need in enumerate(s["demand"], 1):
        stock += orders.get(d - s["lead"], 0) + s["scheduled"].get(str(d), 0)
        if stock > s["capacity"] or stock - need < s["reserve"]:
            break
        stock -= need
        rows.append(dict(day=d, order=orders.get(d, 0), closing=stock))
    if len(rows) == n and stock == s["target"]:
        break
else:
    raise ValueError("No orders")

(root / "orders.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
