"""Solve from the public case data and the rules specified in the task."""
import json
import sys
from pathlib import Path

root = Path(sys.argv[1])


def read(name):
    return json.loads((root / name).read_text(encoding="utf-8-sig"))


s = read("spec.json")
from itertools import permutations
from collections import Counter

rows = []
count = Counter()
used = set()


def fill(i, last):
    if i == len(s["shifts"]):
        return min(count[k] for k in s["staff"]) >= s["min"]
    slot = s["shifts"][i]
    for a, b in permutations(s["staff"], 2):
        pair = frozenset([a, b])
        if "lead" not in s["staff"][a] or pair in used or pair & last:
            continue
        if any(count[p] >= s["max"] or slot["id"] in s["off"][p] for p in pair):
            continue
        if set(slot["need"]) - set(s["staff"][a] + s["staff"][b]):
            continue
        count.update(pair)
        used.add(pair)
        rows.append(dict(shift=slot["id"], lead=a, support=b))
        if fill(i + 1, pair):
            return True
        rows.pop()
        used.remove(pair)
        count.subtract(pair)
    return False


if not fill(0, set()):
    raise ValueError("No roster")

(root / "roster.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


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


from itertools import permutations
from collections import Counter

options = []
for shift in extra["shifts"]:
    pairs = []
    for a, b in permutations(extra["staff"], 2):
        if "lead" not in extra["staff"][a]:
            continue
        if shift["id"] in extra["off"][a] + extra["off"][b]:
            continue
        if set(shift["need"]) <= set(extra["staff"][a] + extra["staff"][b]):
            pairs.append((a, b))
    options.append(pairs)


def extend(path, used, counts, previous):
    i = len(path)
    if i == len(options):
        if any(counts[k] < extra["min"] for k in extra["staff"]):
            return
        night = Counter(
            k for r in path if r["shift"] in extra["night"] for k in [r["lead"], r["support"]]
        )
        leads = Counter(r["lead"] for r in path)
        record((max(night.values()), sum(n * n for n in leads.values())), path)
        return
    for a, b in options[i]:
        pair = frozenset([a, b])
        if pair & previous or pair in used or max(counts[a], counts[b]) >= extra["max"]:
            continue
        counts.update(pair)
        extend(
            path + [dict(shift=extra["shifts"][i]["id"], lead=a, support=b)], used | {pair}, counts, pair
        )
        counts.subtract(pair)


extend([], set(), Counter(), set())

review = dict(plan=witness, score=list(best), feasible=feasible, optimal=optimal)

(root / "review.json").write_text(
    json.dumps(review, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
)
