"""Verify joint counts from forward transfer tables. Reconstruct ranks from witnesses."""
import json
import sys
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.crosscheck_field import graph, tiles


def site(s, kind, draws):
    """Group partial assignments by component bitsets, then recover branch sizes."""
    initial, steps = tiles(s) if kind == 1 else graph(s, kind == 0)
    n = s["height"] * s["width"]
    cap = s["hist_max"] + 1
    active = {initial: 1}
    maximum = 1
    for j in range(n):
        next_counts = {}
        for state, mass in active.items():
            for x, t, d in steps(j, state):
                next_counts[t] = next_counts.get(t, 0) + mass
        maximum = max(maximum, sum(next_counts.values()))
        active = next_counts
    span = (maximum.bit_length() + 7) // 8
    bits = span * 8
    trunc = (1 << (cap * bits)) - 1

    def unpack(x):
        buf = (x & trunc).to_bytes(span * cap, "little")
        return [int.from_bytes(buf[j : j + span], "little") for j in range(0, len(buf), span)]

    prefix = [{initial: 1}]
    marks = [[(initial, 0)] for _ in draws]
    for j in range(n):
        nxt = {}
        for key, a in prefix[-1].items():
            for x, t, d in steps(j, key):
                nxt[t] = nxt.get(t, 0) + ((a << (bits * d)) & trunc)
        prefix.append(nxt)
        for draw, trace in zip(draws, marks):
            st, v = trace[-1]
            choices = [(t, d + v) for x, t, d in steps(j, st) if x == int(draw["codes"][kind][j])]
            assert len(choices) == 1
            trace.extend(choices)
    totals = unpack(prefix.pop()[initial])
    branch = [[{} for _ in range(n)] for draw in draws]
    by_cell = [None] * n
    tail = {initial: 1}
    for j in reversed(range(n)):
        counts = [0] * s["alphabet"]
        prev = {}
        for key, a in prefix.pop().items():
            ways = 0
            for x, t, d in steps(j, key):
                future = (tail.get(t, 0) << (bits * d)) & trunc
                ways += future
                counts[x] += future * a
            if ways:
                prev[key] = ways
        by_cell[j] = list(map(unpack, counts))
        for k, trace in enumerate(marks):
            key, c = trace[j]
            for x, t, d in steps(j, key):
                branch[k][j][x] = unpack(tail.get(t, 0) << (bits * (d + c)))
        tail = prev
    assert unpack(tail[initial]) == totals
    return totals, by_cell, branch


def validate(spec, cert):
    local = [site(spec[key], i, cert["draws"]) for i, key in enumerate("TPR")]

    def include(t, l, r):
        if spec["policy"] == 2:
            return (
                t + 2 * l + 3 * r == 146
                and 3 * l - 30 <= t <= 3 * l + 30
                and (t + 2 * l + 2 * r) % 8 != 0
            )
        if spec["policy"] == 4:
            return 2 * t + 3 * l + 4 * r == 240 and l % 5 <= r and (t + l) % 7 not in {5, 6}
        return 3 * t + 2 * l + 6 * r == 328 and r > 1 and 2 * l - 50 <= t <= 2 * l + 50

    hist = [x[0] for x in local]
    records = []
    merged = [[[0] * len(row) for row in s[1]] for s in local]
    for key in product(*[range(len(p)) for p in hist]):
        t, l, r = key
        size = hist[0][t] * hist[1][l] * hist[2][r]
        if not size or not include(t, l, r):
            continue
        records.append([t, l, r, size])
        for k, v in enumerate(key):
            copies = size // hist[k][v]
            for row, local_row in zip(merged[k], local[k][1]):
                for x, vec in enumerate(local_row):
                    row[x] += vec[v] * copies
    total = sum(z[-1] for z in records)
    assert total == cert["total"] and records == cert["by_metrics"]
    assert merged == cert["usage"]
    assert len(cert["draws"]) == len(spec["quantiles"])
    for j, (q, draw) in enumerate(zip(spec["quantiles"], cert["draws"])):
        mode = spec["seed"]
        counts = hist.copy()
        offset = 0
        span = total
        trail = []
        for i in range(max(len(site_[1]) for site_ in local)):
            for key in spec["order"][i % len(spec["order"])]:
                k = "TPR".index(key)
                if i >= len(local[k][1]):
                    continue
                expected = int(draw["codes"][k][i])
                nexts = local[k][2][j][i]
                sizes = {}
                for x, vec in nexts.items():
                    a, b, c = counts[:k] + [vec] + counts[k + 1 :]
                    sizes[x] = sum(a[t] * b[l] * c[r] for t, l, r, _ in records)
                assert sum(sizes.values()) == span
                width = spec[key]["alphabet"]
                for v in range(mode, mode + width):
                    if v % width == expected:
                        break
                    offset += sizes.get(v % width, 0)
                span = sizes[expected]
                counts[k] = nexts[expected]
                assert span > 0
                mode = (7 * mode + expected + (1, 4, 7)[k]) % 97
                if i in spec["checkpoints"]:
                    trail.append([offset, span])
        assert trail == draw["trail"] and span == 1 and offset == (total - 1) * q[0] // q[1]
    print(
        "PASS",
        spec["policy"],
        len(records),
        "groups, total",
        total,
        "usage and all dispatch ranks",
        flush=True,
    )


if __name__ == "__main__":
    for i in sys.argv[1:] or "245":
        t = ROOT / "tasks/planning" / f"planning-00{i}"
        read = lambda filename: json.loads((t / filename).read_text(encoding="utf8"))
        validate(read("input/joint.json"), read("reference/joint_expected.json"))
