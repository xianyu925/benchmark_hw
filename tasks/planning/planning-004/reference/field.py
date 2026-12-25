"""Exact profile DP for the third-stage instance. Only uses public inputs."""
from pathlib import Path
import json


def prepare(s):
    w, h = s["width"], s["height"]
    blocked = set(s["blocked"])
    shapes = [(0, 1), (0, w), (0, 1, w), (0, 1, w + 1), (0, w, w + 1), (0, w - 1, w)]
    options = []
    for i in range(w * h):
        allowed = []
        for symbol, cells in enumerate(shapes, 1):
            if symbol == 6 and i % w == 0:
                continue
            if symbol in (1, 3, 4, 5) and i % w == w - 1:
                continue
            if i + max(cells) >= w * h or any(i + j in blocked for j in cells):
                continue
            allowed.append((symbol, sum(1 << j for j in cells), int(symbol >= 3)))
        options.append(allowed)

    def moves(i, state):
        if i in blocked or state & 1:
            return [(0, state >> 1, 0)]
        return [(k, (state | m) >> 1, c) for k, m, c in options[i] if not state & m]

    return 0, moves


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
