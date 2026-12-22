"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


names = read("roster.json")
state = {}
closed = set()
for source, round_no, kind, key, op, who, date in sorted(
    read("events.json"), key=lambda x: int(x[0][1:])
):
    if round_no > 4 or kind != "决议" or op == "edit" and key in closed:
        continue
    if op == "close":
        closed.add(key)
        continue
    closed.discard(key)
    row = state.setdefault(key, dict(id=key))
    if who != "-":
        row["owner"] = names[who]
    if date != "-":
        row["due"] = date
    row["source"] = source
rows = [row for key, row in state.items() if key not in closed]

(root / "actions.json").write_text(
    json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)


# Reconcile the follow-up case without changing the original decision.
extra = read("addendum.json")
ignored = set()
drop = set()
adopt = set()
for seq, op, target in sorted(extra["corrections"], reverse=True):
    if seq not in ignored:
        {"cancel": ignored, "drop": drop, "adopt": adopt}[op].add(target)
review = {}
inactive = set()
for mid, round_no, kind, key, op, who, due in sorted(read("events.json"), key=lambda e: int(e[0][1:])):
    if round_no > 4 or mid in drop or (kind != "决议" and mid not in adopt):
        continue
    if op == "close":
        inactive.add(key)
        continue
    if op == "reopen" and key not in inactive or op == "edit" and key in inactive:
        continue
    inactive.discard(key)
    fields = review.setdefault(key, [""] * 4)
    if who != "-":
        fields[0], fields[2] = names[who], mid
    if due != "-":
        fields[1], fields[3] = due, mid
for k in inactive:
    review.pop(k)

(root / "review.json").write_text(
    json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
