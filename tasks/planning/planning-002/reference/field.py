"""Exact profile DP for the third-stage instance. Only uses public inputs."""
from pathlib import Path
import json


def prepare(s):
    from functools import lru_cache

    w, h = s["width"], s["height"]
    start = (0,) * (w + 1)
    restrictions = {i: tuple(allowed) for i, allowed in s["rules"]}

    @lru_cache(None)
    def options(x, below, state, allowed):
        north, west = state[x], state[-1]
        result = []
        for symbol in allowed:
            east, south = symbol // 2, symbol % 2
            if (east and x == w - 1) or (south and not below):
                continue
            curr = list(state)
            curr[x] = curr[-1] = 0
            loop = north != 0 and north == west
            final = not below and x == w - 1
            if bool(north) + bool(west) + east + south != 2:
                continue
            if loop != final:
                continue
            degree = int(bool(north) + south == 1)
            label = north or west or w + 2
            if north and west and not loop:
                curr = [label if c == west else c for c in curr]
            if east:
                curr[-1] = label
            if south:
                curr[x] = label
            if not final and label not in curr:
                continue
            rename = {0: 0}
            canonical = tuple(rename.setdefault(c, len(rename)) for c in curr)
            result.append((symbol, canonical, degree))
        return result

    def moves(i, state):
        return options(i % w, i < w * (h - 1), state, restrictions.get(i, (0, 1, 2, 3)))

    return start, moves


def solve(s):
    w, h = s["width"], s["height"]
    n = w * h
    target = s["target"]
    # Count unrestricted prefix paths. A coefficient or product at any cut is bounded
    # by this maximum, since every state considered is reachable.
    start, moves = prepare(s)
    front = {start: 1}
    maximum = 1
    for i in range(n):
        nxt = {}
        for state, count in front.items():
            for _, dest, _ in moves(i, state):
                nxt[dest] = nxt.get(dest, 0) + count
        front = nxt
        maximum = max(maximum, sum(front.values()))
    bits = maximum.bit_length()
    mask = (1 << bits) - 1
    bound = s["hist_max"]
    trim = (1 << (bits * (1 + bound))) - 1

    def coeff(poly, d):
        return (poly >> (bits * d)) & mask if d >= 0 else 0

    # At each cut keep only suffix polynomials reachable from the start.
    # Generate the graph, then fold it backwards, trimming unused upper degrees.
    layers = [{start: 0}]
    for i in range(n):
        layers.append({dest: 0 for state in layers[i] for _, dest, _ in moves(i, state)})
    layers[-1] = {start: 1}
    for i in reversed(range(n)):
        tail = layers[i + 1]
        layer = layers[i]
        for state in layer:
            layer[state] = sum(tail.get(dest, 0) << (bits * d) for _, dest, d in moves(i, state)) & trim
    histogram = [coeff(layers[0][start], j) for j in range(bound + 1)]
    total = histogram[target]
    assert total > 0
    # Take three order statistics using exact suffix-completion counts.
    samples = []
    for num, den in s["quantiles"]:
        rank = (total - 1) * num // den
        state = start
        left = target
        word = ""
        for i in range(n):
            for symbol, dest, d in moves(i, state):
                count = coeff(layers[i + 1].get(dest, 0), left - d)
                if rank < count:
                    state = dest
                    left -= d
                    word += str(symbol)
                    break
                rank -= count
            else:
                raise ValueError("Rank out of range")
        assert state == start and left == rank == 0
        samples.append(word)

    # Count all completions per cell and action, combining disjoint prefix/suffix choices.
    usage = []
    prefixes = {start: 1}
    for i in range(n):
        counts = [0] * s["alphabet"]
        nxt = {}
        for state, poly in prefixes.items():
            for symbol, dest, d in moves(i, state):
                suffix = layers[i + 1].get(dest, 0)
                if not suffix:
                    continue
                part = (poly << (bits * d)) & trim
                nxt[dest] = nxt.get(dest, 0) + part
                counts[symbol] += coeff(part * suffix, target)
        assert sum(counts) == total
        usage.append(counts)
        prefixes = nxt
    return {"histogram": histogram, "usage": usage, "samples": samples}


if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1])
    data = json.loads((root / "field.json").read_text(encoding="utf8"))
    (root / "field_result.json").write_text(
        json.dumps(solve(data), separators=(",", ":")), encoding="utf8"
    )
