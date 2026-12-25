"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


s = read("spec.json")
from itertools import permutations

points = s["stops"]


def drive(order):
    pos = s["H"]
    now = load = 0
    result = []
    for k in order:
        st = points[k]
        dist = sum(abs(a - b) for a, b in zip(pos, st["xy"]))
        start = max(now + dist, st["window"][0])
        load += st["delta"]
        if not 0 <= load <= s["capacity"] or start > st["window"][1]:
            return
        result.append(dict(stop=k, start=start))
        pos = st["xy"]
        now = start + s["service"]
    if now + sum(map(abs, pos)) <= s["return_by"] and not load:
        return result


for order in permutations(points):
    if all(order.index(a) < order.index(b) for a, b in s["pairs"]):
        rows = drive(order)
        if rows:
            break
else:
    raise ValueError("No route")

(root / "route.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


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


stops = extra["stops"]
pickup = {b: a for a, b in extra["pairs"]}


def travel(pos, clock, load, cost, order, path):
    if not order:
        finish = clock + sum(pos)
        if finish <= extra["return_by"]:
            record((finish, cost), path)
        return
    for k in order:
        p = stops[k]
        if pickup.get(k) in order or load + p["delta"] > extra["capacity"]:
            continue
        distance = sum(abs(a - b) for a, b in zip(pos, p["xy"]))
        start = max(p["window"][0], clock + distance)
        if start <= p["window"][1]:
            travel(
                p["xy"],
                start + extra["service"],
                load + p["delta"],
                cost + load * distance,
                [j for j in order if j != k],
                path + [dict(stop=k, start=start)],
            )


travel(extra["H"], 0, 0, 0, list(stops), [])

review = dict(plan=witness, score=list(best), feasible=feasible, optimal=optimal)

(root / "review.json").write_text(
    json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)


# Solve the deployment audit from the supplied field, without the checker certificate.
from field import solve as audit_field

(root / "field_result.json").write_text(json.dumps(audit_field(read("field.json"))), encoding="utf8")

from joint import solve as joint_plan

(root / "joint_result.json").write_text(json.dumps(joint_plan(read("joint.json"))), encoding="utf8")

from ring import solve as ring_plan

(root / "ring_result.json").write_text(
    json.dumps(ring_plan(read("ring.json"), read("joint_result.json")["by_metrics"])), encoding="utf8"
)

from duo import solve as duo_plan

(root / "duo_result.json").write_text(json.dumps(duo_plan(read("duo.json"))), encoding="utf8")
