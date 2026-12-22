"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


calendar = read("calendar.json")
rows = []
for t in read("tickets.json"):
    cutoff = calendar["cutoff"]
    reply = min(
        (n for k, kind, n in read("events.json") if k == t["id"] and kind == "human" and n <= cutoff),
        default=None,
    )
    end = cutoff if reply is None else reply
    elapsed = sum(
        not any(l <= minute < h for l, h in t["pauses"])
        for a, b in calendar["open"]
        for minute in range(max(a, t["created"]), min(b, end))
    )
    limit = calendar["limits"][t["level"]]
    labels = ("OPEN", "OVERDUE") if reply is None else ("ON_TIME", "LATE")
    rows.append(dict(id=t["id"], elapsed=elapsed, deadline=limit, status=labels[elapsed > limit]))

(root / "response.json").write_text(
    json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)


# Reconcile the follow-up case without changing the original decision.
extra = read("addendum.json")
review = {}
answers = [
    [k, n] for k, t, n in read("events.json") if t == "human" and [k, n] not in extra["void"]
] + extra["added"]
for t in read("tickets.json"):
    k = t["id"]
    replies = [n for key, n in answers if key == k and n <= calendar["cutoff"]]
    end = min(replies, default=calendar["cutoff"])
    changes = {n: level for key, n, level in extra["changes"] if key == k}
    points, breach, level = 0, -1, t["level"]
    for m in range(t["created"], end):
        level = changes.get(m, level)
        if not any(a <= m < b for a, b in calendar["open"]):
            continue
        if any(a <= m < b for a, b in t["pauses"] + extra["outages"]):
            continue
        points += 2 if level == "P1" else 1
        if points > 120 and breach < 0:
            breach = m
    labels = ["ON_TIME", "LATE"] if replies else ["OPEN", "OVERDUE"]
    review[k] = [points, breach, labels[points > 120]]

(root / "review.json").write_text(
    json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
