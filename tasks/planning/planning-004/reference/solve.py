"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


s = read("spec.json")
from itertools import product

items = s["items"]
boxes = s["boxes"]
for choices in product(
    *[[k for k, b in boxes.items() if b["cold"] or not item["cold"]] for item in items.values()]
):
    used = set(choices)
    if sum(boxes[k]["fee"] for k in used) > s["budget"]:
        continue
    plan = dict(zip(items, choices))
    if any(plan[a] != plan[b] for a, b in s["together"]) or any(
        plan[a] == plan[b] for a, b in s["apart"]
    ):
        continue
    if all(
        sum(items[i][dim] for i in plan if plan[i] == k) <= boxes[k]["max_" + dim]
        for k in used
        for dim in ("weight", "volume")
    ):
        rows = [dict(item=i, box=b) for i, b in plan.items()]
        break
else:
    raise ValueError("No packing")

(root / "packing.json").write_text(
    json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
