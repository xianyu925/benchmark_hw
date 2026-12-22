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
