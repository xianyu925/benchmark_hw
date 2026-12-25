"""Count two-shift schedules via the sequence of idle classes."""
from collections import Counter
from math import gcd


def histogram(quota, axis):
    # A reflection fixes a path with some vertices doubled and 0, 1 or 2 loops.
    length = sum(quota)
    loops = 0 if axis is None else (1 if length % 2 else 2 * axis)
    weights = [1] * length
    if axis is not None:
        weights = [2] * ((length + 2 - loops) // 2)
        if loops < 2:
            weights[0] = 1
        if loops == 0:
            weights[-1] = 1
    result = Counter()
    for first in range(3):
        if quota[first] < weights[0]:
            continue
        rest = list(quota)
        rest[first] -= weights[0]
        states = {(tuple(rest), first, 0): 1}
        for w in weights[1:]:
            new = Counter()
            for (q, last, same), count in states.items():
                for i, v in enumerate(q):
                    if v >= w:
                        left = q[:i] + (v - w,) + q[i + 1:]
                        new[left, i, same + (last == i)] += count
            states = new
        for (_, last, same), count in states.items():
            b = same + (first == last) if axis is None else 2 * same + loops
            result[b] += count
    return result


def solve(settings):
    quota = settings["idle"]
    n = sum(quota)
    primitive = {}
    result = Counter()
    for repeat in range(gcd(*quota), 0, -1):
        if any(x % repeat for x in quota):
            continue
        p = n // repeat
        q = [x // repeat for x in quota]
        # Labelled idle words, and words fixed under i -> j-i for j=0,1.
        # Restricting the same j to a shorter word preserves this fixed-point test.
        counts = [histogram(q, j) for j in (None, 0, 1)]
        for shorter, old in primitive.items():
            if p % shorter == 0:
                for row, sub in zip(counts, old):
                    for b, amount in sub.items():
                        row[b * (p // shorter)] -= amount
        primitive[p] = counts
        words, vertex, edge = counts
        for b, num in words.items():
            if not num or (b * repeat) % 2:
                continue
            # For either initial orientation, each idle repeat reverses it.
            # An odd number of flips in one primitive block doubles its period.
            glide = b % 2
            d = p * (1 + glide)
            switches = b * repeat
            assert num % p == 0
            necklaces = num // p
            if p % 2:
                assert vertex[b] == edge[b]
                mirrors = vertex[b]
                assert glide or not mirrors
                result[d, switches, 7] += mirrors
            else:
                assert not (vertex[b] % 2 or edge[b] % 2)
                mirrors = (vertex[b] + edge[b]) // 2
                if glide:
                    result[d, switches, 7] += mirrors
                else:
                    result[d, switches, 1] += vertex[b] // 2
                    result[d, switches, 2] += edge[b] // 2
            assert necklaces >= mirrors and (necklaces - mirrors) % 2 == 0
            result[d, switches, 4 * glide] += (necklaces - mirrors) // 2
    return {"classes": [[*key, value] for key, value in sorted(result.items()) if value]}
