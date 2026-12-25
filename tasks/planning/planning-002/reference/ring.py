"""Rotation/reflection audit of an unlabelled ring of concrete joint plans."""
from collections import defaultdict
from math import gcd


def solve(config, groups):
    weights = [0, 0, 0]
    for t, l, r, n in groups:
        cls = sum(x * y for x, y in zip(config["coeff"], [t, l, r])) % 3
        weights[cls] += n
    assert min(weights) > 1
    quota = config["quota"]
    n = sum(quota)
    avoid = set(config["avoid"])

    def paths(q, axis):
        # At least two classes must occur. Under a vertex reflection the middle
        # path is free to choose; its interior vertices occur twice.
        length = sum(q)
        if axis and length % 2:
            return {}
        end = length // 2 if axis else length - 1
        hist = defaultdict(int)
        for first in range(3):
            left = list(q)
            left[first] -= 1
            # For cycles distinguish the initial concrete plan inside its class.
            states = {(tuple(left), first, True, 0): weights[first]}
            for i in range(1, end + 1):
                following = defaultdict(int)
                repeat = 2 if axis and i < end else 1
                for (balance, prev, same, changes), count in states.items():
                    for c in range(3):
                        if balance[c] < repeat or {c, prev} == avoid:
                            continue
                        after = list(balance)
                        after[c] -= repeat
                        steps = changes + (c != prev)
                        factor = weights[c] - (c == prev)
                        if c == first and not axis:
                            if not same:
                                following[tuple(after), c, True, steps] += count
                                factor -= 1
                        following[tuple(after), c, False, steps] += count * factor
                states = following
            for (balance, last, same, changes), count in states.items():
                if any(balance):
                    continue
                if axis:
                    hist[changes * 2] += count
                elif not same and {last, first} != avoid:
                    hist[changes + (last != first)] += count
        return hist

    primitive = {}
    symmetric = {}
    result = []
    for repeats in reversed(range(1, gcd(*quota) + 1)):
        if any(x % repeats for x in quota):
            continue
        q = [x // repeats for x in quota]
        d = sum(q)
        all_cycles = paths(q, False)
        reflections = paths(q, True)
        for local, raw in sorted(all_cycles.items()):
            changes = local * repeats
            subs = [e for e, b in primitive if b == changes and e < d and d % e == 0]
            p = raw - sum(primitive[e, changes] for e in subs)
            a = reflections.get(local, 0) - sum(symmetric[e, changes] for e in subs)
            assert p >= 0 and a >= 0 and p % d == 0 and a % 2 == 0
            primitive[d, changes] = p
            symmetric[d, changes] = a
            mirror = a // 2
            assert p // d >= mirror and (p // d - mirror) % 2 == 0
            if p:
                result.append([d, changes, mirror, (p // d - mirror) // 2])
    return {"sizes": weights, "orbits": result}
