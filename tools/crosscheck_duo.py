"""Independent count using labelled ordered pairs and fixed subgroups.

Count words directly on a cycle, a twisted cycle, or a fundamental path.
No idle-word reduction, reference solver or stored smaller-case counts.
"""
from collections import Counter
from itertools import permutations
from math import gcd
from pathlib import Path
import json

PAIRS = list(permutations(range(3), 2))
NEXT = {a: [b for b in PAIRS if all(x != y for x, y in zip(a, b))] for a in PAIRS}
ABSENT = {a: 3 - sum(a) for a in PAIRS}


def count(q, kind):
    d = sum(q)
    if kind != "all" and d % 2:
        return Counter()
    if kind == "both" and d % 4 != 2:
        return Counter()
    # Vertex mirror fixes the two endpoints. A swapped mirror goes
    # through two edges. Their intersection has a quarter fundamental path.
    weights, factor, boundary = {
        "all": ([1] * d, 1, 0),
        "glide": ([2] * (d // 2), 2, 0),
        "vertex": ([1] + [2] * (d // 2 - 1) + [1], 2, 0),
        "edge": ([2] * (d // 2), 2, 2),
        "both": ([2] + [4] * (d // 4), 4, 2),
    }[kind]
    hist = Counter()
    for start in PAIRS:
        left = list(q)
        left[ABSENT[start]] -= weights[0]
        if min(left) < 0:
            continue
        dp = {(start, tuple(left), boundary): 1}
        for w in weights[1:]:
            out = Counter()
            for (last, rest, b), num in dp.items():
                for nxt in NEXT[last]:
                    index = ABSENT[nxt]
                    if rest[index] >= w:
                        smaller = rest[:index] + (rest[index] - w,) + rest[index + 1 :]
                        out[nxt, smaller, b + factor * (last == nxt[::-1])] += num
            dp = out
        for (last, _, b), num in dp.items():
            if kind in ("all", "glide"):
                target = start if kind == "all" else start[::-1]
                if target not in NEXT[last]:
                    continue
                b += factor * (target == last[::-1])
            hist[b] += num
    return hist


def compute(quota):
    records = {}
    n = sum(quota)
    answer = Counter()
    for copies in range(gcd(*quota), 0, -1):
        if any(k % copies for k in quota):
            continue
        d = n // copies
        q = [k // copies for k in quota]
        rows = {}
        for kind in ("all", "vertex", "edge", "glide", "both"):
            row = count(q, kind)
            for e, old in records.items():
                if d % e or (kind in ("glide", "both") and d // e % 2 == 0):
                    continue
                for b, amount in old[kind].items():
                    row[b * (d // e)] -= amount
            rows[kind] = row
        records[d] = rows
        for b, total in rows["all"].items():
            # A primitive word has at most one axis of each type.
            h = rows["both"][b] * (d // 2)
            v = rows["vertex"][b] * (d // 2) - h
            e = rows["edge"][b] * (d // 2) - h
            g = rows["glide"][b] - h
            for mask, num in [(0, total - v - e - g - h), (1, v), (2, e), (4, g), (7, h)]:
                size = 4 * d // (1 + mask.bit_count())
                assert num >= 0 and num % size == 0
                if num:
                    answer[d, b * copies, mask] = num // size
    return [[*k, v] for k, v in sorted(answer.items())]


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    for path in sorted(root.glob("tasks/planning/*/input/duo.json")):
        q = json.loads(path.read_text())["idle"]
        expected = json.loads((path.parents[1] / "reference/duo_expected.json").read_text())
        rows = compute(q)
        assert rows == expected["classes"], path
        print("PASS", path.parents[1].name, q, len(rows), "rows", flush=True)
