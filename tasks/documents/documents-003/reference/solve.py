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


# Reconcile the follow-up case without changing the original decision.
extra = read("addendum.json")
bills = {r["id"]: r for r in read("bills.json")}
removed = set()
for no, key, op, val in sorted(extra["corrections"]):
    if no in extra["void"]:
        continue
    if op == "drop":
        removed.add(key)
    elif op == "restore":
        removed.discard(key)
    else:
        bills[key][op] = val
before = {r["id"]: r["pay"] for r in rows}
seen = set(p["used"])
left = {}
review = {}
for key in sorted(bills, key=lambda k: bills[k]["seq"]):
    b = bills[key]
    account = b["person"], b["day"]
    budget = left.setdefault(account, p["daily"])
    amount = 0
    if key in removed:
        reason = "VOID"
    elif b["ticket"] in seen:
        reason = "DUP"
    elif b["kind"] not in p["caps"]:
        reason = "TYPE"
    else:
        seen.add(b["ticket"])
        cap = p["caps"][b["kind"]]
        amount = min(cap, budget, b["cents"])
        reason = "FULL" if amount == b["cents"] else "DAILY" if budget <= cap else "ITEM"
    left[account] -= amount
    review[key] = [amount, reason, amount - before[key], left[account]]

(root / "review.json").write_text(
    json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
