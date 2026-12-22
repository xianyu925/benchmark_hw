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


# Reconcile the follow-up case without changing the original decision.
extra = read("addendum.json")
best = None
feasible = optimal = 0


def record(score, candidate):
    global best, feasible, optimal, witness
    feasible += 1
    if best is None or score < best:
        best = score
        optimal = 0
        witness = candidate
    if score == best:
        optimal += 1


jobs = extra["tasks"]
occupied = set()
ends = {}
chosen = []


def search(i, cost):
    if i == len(jobs):
        record((max(ends.values()), cost), chosen.copy())
        return
    t = jobs[i]
    p, e = t["person"], t["equipment"]
    lo, hi = extra["availability"][p]
    first = max([lo, t["release"]] + [ends[a] for a in t["after"]])
    for a in range(first, min(hi, extra["horizon"], t["deadline"]) - t["duration"] + 1):
        b = a + t["duration"]
        for room in t["rooms"]:
            closed = extra["maintenance"].get(e, []) + extra["closures"].get(room, [])
            if any(a < y and b > x for x, y in closed):
                continue
            cells = {(r, j) for r in (room, p, e) if r for j in range(a, b)}
            if cells & occupied:
                continue
            chosen.append(dict(task_id=t["id"], start=a, room=room))
            ends[t["id"]] = b
            occupied.update(cells)
            search(i + 1, cost + t["duration"] * extra["tariff"][room])
            occupied.difference_update(cells)
            chosen.pop()


search(0, 0)

review = dict(plan=witness, score=list(best), feasible=feasible, optimal=optimal)

(root / "review.json").write_text(
    json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
