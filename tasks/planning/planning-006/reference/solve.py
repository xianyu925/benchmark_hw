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


# Reconcile the follow-up case without changing the original decision.
extra = read("addendum.json")
from functools import lru_cache

# The budget exceeds even the cost of the largest order on every eligible day.
assert (
    sum(extra["fixed"] + extra["max_order"] * extra["price"][d - 1] for d in extra["order_days"])
    <= extra["budget"]
)


@lru_cache(None)
def dp(day, stock, due, tomorrow):
    if day > len(extra["demand"]):
        if stock == extra["target"] and due == tomorrow == 0:
            return (1, (0, 0), 1, ())
        return (0, None, 0, ())
    available = stock + due + extra["scheduled"].get(str(day), 0)
    close = available - extra["demand"][day - 1]
    if available > extra["capacity"] or close < extra["reserve"]:
        return (0, None, 0, ())
    ways = ties = 0
    best = None
    plan = ()
    options = range(0, extra["max_order"] + 1, extra["lot"]) if day in extra["order_days"] else [0]
    for q in options:
        n, score, count, tail = dp(day + 1, close, tomorrow, q)
        if not n:
            continue
        ways += n
        cost = extra["fixed"] + extra["price"][day - 1] * q if q else 0
        pair = (score[0] + cost, score[1] + close)
        if best is None or pair < best:
            best = pair
            plan = (dict(day=day, order=q, closing=close),) + tail
            ties = 0
        if pair == best:
            ties += count
    return ways, best, ties, plan


feasible, best, optimal, witness = dp(1, extra["initial"], 0, 0)

review = dict(plan=witness, score=list(best), feasible=feasible, optimal=optimal)

(root / "review.json").write_text(
    json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
