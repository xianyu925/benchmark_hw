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
