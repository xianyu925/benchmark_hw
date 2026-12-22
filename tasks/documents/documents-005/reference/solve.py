"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


certs = read("certs.json")
rows = []
for lot, (qty, budget, days, cert) in read("lots.json").items():
    options = []
    invalid = []
    for q in read("quotes.json"):
        if q["lot"] != lot:
            continue
        s = q["vendor"]
        total = q["unit"] * qty + (0 if lot == "B" else q["freight"])
        valid = set(certs["held"][s]) - set(certs["revoked"].get(s, []))
        if cert not in valid or q["days"] > days + 2 * (lot == "C") or total > budget:
            invalid.append(s)
        else:
            options.append((total, q["days"], s))
    cost, _, winner = min(options, default=(0, 0, "NONE"))
    rows.append(dict(lot=lot, winner=winner, total=cost, excluded=invalid))

(root / "awards.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


# Reconcile the follow-up case without changing the original decision.
extra = read("addendum.json")
from itertools import product
from collections import Counter

lots = read("lots.json") | extra["lots"]
bids = {k: {"NONE": (0, 0)} for k in lots}
quotes = [
    r for r in read("quotes.json") if [r["lot"], r["vendor"]] not in [x[:2] for x in extra["quotes"]]
] + [dict(zip("lot vendor unit freight days".split(), q)) for q in extra["quotes"]]
for q in quotes:
    k, v = q["lot"], q["vendor"]
    qty, budget, limit, cert = lots[k]
    price = qty * q["unit"] + (0 if k == "B" else q["freight"])
    if cert not in certs["held"][v] or cert in certs["revoked"].get(v, []):
        continue
    if price <= budget and q["days"] <= limit + 2 * (k == "C"):
        bids[k][v] = (price, q["days"])
best = None
for order in product(*(bids[k] for k in sorted(lots))):
    alloc = dict(zip(sorted(lots), order))
    counts = Counter(order)
    if any(counts[v] > limit for v, limit in extra["quota"].items()):
        continue
    if any(alloc[a] == alloc[b] != "NONE" for a, b in extra["incompatible"]):
        continue
    gross = sum(bids[k][v][0] for k, v in alloc.items())
    days = sum(bids[k][v][1] for k, v in alloc.items())
    net = gross - sum(d for v, a, b, d in extra["discounts"] if alloc[a] == alloc[b] == v)
    score = counts["NONE"], net, days, order
    if best is None or score < best:
        best = score
        review = dict(allocation=alloc, gross=gross, net=net, days=days)

(root / "review.json").write_text(
    json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
