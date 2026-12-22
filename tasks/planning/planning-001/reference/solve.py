"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


s = read("spec.json")
busy = set()
rows = []
ends = {}


def place(i):
    if i == len(s["tasks"]):
        return True
    t = s["tasks"][i]
    p, e = t["person"], t["equipment"]
    lo, hi = s["availability"][p]
    earliest = max([lo, t["release"]] + [ends[a] for a in t["after"]])
    for a in range(earliest, min(hi, s["horizon"], t["deadline"]) - t["duration"] + 1):
        b = a + t["duration"]
        for room in t["rooms"]:
            blocked = s["maintenance"].get(e, []) + s["closures"].get(room, [])
            slots = {(res, j) for res in [p, room, e] if res for j in range(a, b)}
            if busy & slots or any(a < y and x < b for x, y in blocked):
                continue
            busy.update(slots)
            ends[t["id"]] = b
            rows.append(dict(task_id=t["id"], start=a, room=room))
            if place(i + 1):
                return True
            rows.pop()
            busy.difference_update(slots)
    return False


if not place(0):
    raise ValueError("Infeasible")

(root / "schedule.json").write_text(
    json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
