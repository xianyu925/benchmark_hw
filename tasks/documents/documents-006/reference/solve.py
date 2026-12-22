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
