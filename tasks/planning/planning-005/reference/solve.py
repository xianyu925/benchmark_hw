"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


s = read("spec.json")
from itertools import product

parts = s["components"]
for values in product(*(p["allowed"] for p in parts.values())):
    waves = dict(zip(parts, values))
    if any(waves[a] == waves[b] for a, b in s["replicas"]):
        continue
    if any(waves[d] >= waves[k] for k, p in parts.items() for d in p["after"]):
        continue
    for w, limit in enumerate(s["waves"], 1):
        batch = [p for k, p in parts.items() if waves[k] == w]
        if not batch or sum(p["cost"] for p in batch) + max(p["rollback"] for p in batch) > limit:
            break
    else:
        rows = [dict(component=k, wave=v) for k, v in waves.items()]
        break
else:
    raise ValueError("No deployment")

(root / "rollout.json").write_text(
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


parts = extra["components"]
keys = list(parts)
wave = {}
loads = [0] * len(extra["waves"])
buffers = loads.copy()


def assign(i, delay):
    if i == len(keys):
        if min(loads) > 0:
            record(
                (max(a + b for a, b in zip(loads, buffers)), delay),
                [dict(component=k, wave=v) for k, v in wave.items()],
            )
        return
    k = keys[i]
    p = parts[k]
    for w in p["allowed"]:
        if any(wave[d] >= w for d in p["after"]):
            continue
        if any(
            (a == k and wave.get(b) == w) or (b == k and wave.get(a) == w) for a, b in extra["replicas"]
        ):
            continue
        j = w - 1
        reserve = max(buffers[j], p["rollback"])
        if loads[j] + p["cost"] + reserve > extra["waves"][j]:
            continue
        old = buffers[j]
        buffers[j] = reserve
        loads[j] += p["cost"]
        wave[k] = w
        assign(i + 1, delay + p["cost"] * w)
        del wave[k]
        loads[j] -= p["cost"]
        buffers[j] = old


assign(0, 0)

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
