"""Independent cyclic count using runs of classes and compositions of each class quota."""
from math import comb, gcd
from collections import Counter
import json
from pathlib import Path


def verify(s, joint, answer):
    sizes = [0] * 3
    for t, l, r, count in joint["by_metrics"]:
        sizes[(t * s["coeff"][0] + l * s["coeff"][1] + r * s["coeff"][2]) % 3] += count
    assert sizes == answer["sizes"]
    a, b = s["avoid"]
    center = 3 - a - b

    def blocks(q, i, k):
        if not k:
            return int(q[i] == 0)
        if q[i] < k:
            return 0
        return comb(q[i] - 1, k - 1) * sizes[i] ** k * (sizes[i] - 1) ** (q[i] - k)

    def sequences(q, u, v, cyclic):
        total = Counter()
        for n in range(1, q[center] + 1):
            m = n if cyclic else n + 1 - (u == center) - (v == center)
            forced = [] if cyclic else [i for i in (u, v) if i != center]
            if m < len(forced):
                continue
            for r in range(m + 1):
                c = r - forced.count(a)
                if not 0 <= c <= m - len(forced):
                    continue
                ways = (
                    comb(m - len(forced), c)
                    * blocks(q, center, n)
                    * blocks(q, a, r)
                    * blocks(q, b, m - r)
                )
                if ways:
                    if cyclic:
                        total[n + m] += sum(q) * ways // n
                    else:
                        total[(n + m - 1) * 2] += ways
        return total

    quota = s["quota"]
    periods = {}
    for repeats in range(gcd(*quota), 0, -1):
        if any(x % repeats for x in quota):
            continue
        q = [x // repeats for x in quota]
        d = sum(q)
        labelled = sequences(q, None, None, True)
        reflected = Counter()
        if not d % 2:
            for u in range(3):
                for v in range(3):
                    counts = [q[i] + (i == u) + (i == v) for i in range(3)]
                    if any(x % 2 for x in counts):
                        continue
                    half = [x // 2 for x in counts]
                    reflected.update(sequences(half, u, v, False))
        for steps, val in labelled.items():
            full_steps = steps * repeats
            old = [k for k in periods if k[1] == full_steps and d % k[0] == 0]
            roots = val - sum(periods[k][0] for k in old)
            fix = reflected[steps] - sum(periods[k][1] for k in old)
            if roots:
                periods[d, full_steps] = roots, fix
    rows = [[d, b, a // 2, (p // d - a // 2) // 2] for (d, b), (p, a) in sorted(periods.items())]
    assert rows == answer["orbits"], "orbital counts differ"
    print("PASS", quota, len(rows), "classes by period and switch count")


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    for p in sorted((root / "tasks/planning").glob("*/input/ring.json")):
        read = lambda path: json.loads(path.read_text(encoding="utf8"))
        d = p.parents[1] / "reference"
        verify(read(p), read(d / "joint_expected.json"), read(d / "ring_expected.json"))
