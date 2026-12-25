"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


s = read("spec.json")
from itertools import product

items = s["items"]
boxes = s["boxes"]
for choices in product(
    *[[k for k, b in boxes.items() if b["cold"] or not item["cold"]] for item in items.values()]
):
    used = set(choices)
    if sum(boxes[k]["fee"] for k in used) > s["budget"]:
        continue
    plan = dict(zip(items, choices))
    if any(plan[a] != plan[b] for a, b in s["together"]) or any(
        plan[a] == plan[b] for a, b in s["apart"]
    ):
        continue
    if all(
        sum(items[i][dim] for i in plan if plan[i] == k) <= boxes[k]["max_" + dim]
        for k in used
        for dim in ("weight", "volume")
    ):
        rows = [dict(item=i, box=b) for i, b in plan.items()]
        break
else:
    raise ValueError("No packing")

(root / "packing.json").write_text(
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


items, boxes = extra["items"], extra["boxes"]
groups = extra["together"] + [[k] for k in items if not any(k in g for g in extra["together"])]
groups.sort(key=lambda g: (not any(items[k]["cold"] for k in g), -sum(items[k]["weight"] for k in g)))
weight = {b: 0 for b in boxes}
volume = weight.copy()
assignment = {}


def pack(i, fee, waste):
    if i == len(groups):
        record((fee, waste), [dict(item=k, box=b) for k, b in assignment.items()])
        return
    g = groups[i]
    w = sum(items[k]["weight"] for k in g)
    v = sum(items[k]["volume"] for k in g)
    for b, x in boxes.items():
        if not x["cold"] and any(items[k]["cold"] for k in g):
            continue
        if weight[b] + w > x["max_weight"] or volume[b] + v > x["max_volume"]:
            continue
        cost = fee + (x["fee"] if not weight[b] else 0)
        if cost > extra["budget"]:
            continue
        if any(
            (a in g and assignment.get(c) == b) or (c in g and assignment.get(a) == b)
            for a, c in extra["apart"]
        ):
            continue
        weight[b] += w
        volume[b] += v
        assignment.update(dict.fromkeys(g, b))
        pack(
            i + 1, cost, waste + sum(items[k]["volume"] for k in g if x["cold"] and not items[k]["cold"])
        )
        for k in g:
            del assignment[k]
        weight[b] -= w
        volume[b] -= v


pack(0, 0, 0)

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
