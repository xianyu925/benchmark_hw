"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


from datetime import date, timedelta

today = "2026-12-01"
p = read("policy.json")
frozen = {k for k, a, b in p["holds"] if a <= today and (b is None or today < b)}
rows = []
for f in read("archive.json"):
    k = f["project"]
    start = max(f["closed"], p["accepted"].get(k, ""))
    end = date.fromisoformat(start) + timedelta(days=p["periods"][f["type"]])
    action = "HOLD" if k in frozen else "PURGE" if end.isoformat() <= today else "KEEP"
    rows.append(dict(id=f["id"], until=end.isoformat(), action=action))

(root / "disposition.json").write_text(
    json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)


# Reconcile the follow-up case without changing the original decision.
extra = read("addendum.json")
from functools import lru_cache

project = {r["id"]: r["project"] for r in read("archive.json")}
initial = {r["id"]: date.fromisoformat(max(today, r["until"])) for r in rows}


def unfrozen(k, d):
    for owner, start, stop in sorted(p["holds"] + extra["additional"], key=lambda t: t[1]):
        if owner != project[k]:
            continue
        end = stop or extra["release"][owner]
        if start <= d.isoformat() < end:
            d = date.fromisoformat(end)
    return d


@lru_cache(None)
def earliest(k):
    lower = [initial[k]] + [
        earliest(parent) + timedelta(days=lag) for child, parent, lag in extra["links"] if child == k
    ]
    return unfrozen(k, max(lower))


review = {}
for k, d in initial.items():
    a, b = unfrozen(k, d), earliest(k)
    review[k] = [str(a), str(b), (b - a).days]

(root / "review.json").write_text(
    json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
