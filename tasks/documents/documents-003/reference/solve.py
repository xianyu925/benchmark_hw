"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


p = read("limits.json")
seen = set(p["used"])
remaining = {}
rows = []
for b in sorted(read("bills.json"), key=lambda b: b["seq"]):
    pay = 0
    ticket = b["ticket"]
    if ticket in seen:
        reason = "DUP"
    elif b["kind"] not in p["caps"]:
        reason = "TYPE"
    else:
        seen.add(ticket)
        key = b["person"], b["day"]
        left = remaining.get(key, p["daily"])
        cap = p["caps"][b["kind"]]
        pay = min(cap, left, b["cents"])
        remaining[key] = left - pay
        reason = "FULL" if pay == b["cents"] else "DAILY" if left <= cap else "ITEM"
    rows.append(dict(id=b["id"], pay=pay, reason=reason))

(root / "payments.json").write_text(
    json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
