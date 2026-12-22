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
