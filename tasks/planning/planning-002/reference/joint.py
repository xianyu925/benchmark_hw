from pathlib import Path
import json
from itertools import product
from functools import lru_cache


def cycle(s):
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


def pack(s):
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


def net(s):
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
            if not (north or west or east or south):
                continue
            degree = int(bool(loop))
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


class Map:
    def __init__(self, s, prepare):
        w, h = s["width"], s["height"]
        n = w * h
        self.n = n
        self.s = s
        start, moves = prepare(s)
        self.start = start
        self.moves = moves
        front = {start: 1}
        maximum = 1
        layers = []
        for i in range(n):
            layers.append(dict.fromkeys(front, 0))
            nxt = {}
            for state, count in front.items():
                for _, dest, _ in moves(i, state):
                    nxt[dest] = nxt.get(dest, 0) + count
            front = nxt
            maximum = max(maximum, sum(front.values()))
        bits = self.bits = maximum.bit_length()
        self.mask = (1 << bits) - 1
        self.trim = trim = (1 << (bits * (s["hist_max"] + 1))) - 1
        layers.append({start: 1})
        for i in reversed(range(n)):
            tail = layers[i + 1]
            layer = layers[i]
            for state in layer:
                layer[state] = (
                    sum(tail.get(dest, 0) << (bits * d) for _, dest, d in moves(i, state)) & trim
                )
        self.layers = layers
        self.hist = self.vector((0, start, 0))

    def vector(self, position):
        i, state, used = position
        packed = self.layers[i].get(state, 0) << (self.bits * used)
        return [(packed >> (self.bits * d)) & self.mask for d in range(self.s["hist_max"] + 1)]

    def marginals(self, weights):
        prefix = {self.start: 1}
        rows = []
        for i in range(self.n):
            agg = [0] * self.s["alphabet"]
            nxt = {}
            for state, mass in prefix.items():
                for sym, dest, delta in self.moves(i, state):
                    b = self.layers[i + 1].get(dest, 0)
                    if b:
                        p = (mass << (self.bits * delta)) & self.trim
                        agg[sym] += p * b
                        nxt[dest] = nxt.get(dest, 0) + p
            rows.append(
                [sum(v * ((a >> (j * self.bits)) & self.mask) for j, v in weights.items()) for a in agg]
            )
            prefix = nxt
        return rows


def allowed(t, l, r, policy):
    if policy == 2:
        return t + 2 * l + 3 * r == 146 and abs(t - 3 * l) <= 30 and (t // 2 + l + r) % 4 != 0
    if policy == 4:
        return 2 * t + 3 * l + 4 * r == 240 and r >= l % 5 and (t + l) % 7 < 5
    return 3 * t + 2 * l + 6 * r == 328 and r >= 2 and abs(t - 2 * l) <= 50


def solve(spec):
    systems = [Map(spec[k], f) for k, f in zip("TPR", [cycle, pack, net])]
    hist = [m.hist for m in systems]
    totals = {}
    by_cost = [{} for _ in systems]
    for key in product(*[[j for j, x in enumerate(h) if x] for h in hist]):
        if not allowed(*key, spec["policy"]):
            continue
        x, y, z = [h[k] for h, k in zip(hist, key)]
        totals[key] = x * y * z
        for j, weight in enumerate([y * z, x * z, x * y]):
            k = key[j]
            by_cost[j][k] = by_cost[j].get(k, 0) + weight
    total = sum(totals.values())
    assert total
    usage = [m.marginals(w) for m, w in zip(systems, by_cost)]
    assert all(sum(row) == total for matrix in usage for row in matrix)
    # The priority alphabet of each site rotates as earlier decisions are processed.
    draws = []
    for a, b in spec["quantiles"]:
        rank = (total - 1) * a // b
        lo = 0
        mode = spec["seed"]
        positions = [(0, m.start, 0) for m in systems]
        vectors = hist.copy()
        codes = ["", "", ""]
        trail = []
        for i in range(max(m.n for m in systems)):
            for site in spec["order"][i % len(spec["order"])]:
                j = "TPR".index(site)
                m = systems[j]
                if i >= m.n:
                    continue
                _, state, spent = positions[j]
                width = m.s["alphabet"]
                for sym, dest, fee in sorted(m.moves(i, state), key=lambda a: (a[0] - mode) % width):
                    test = (i + 1, dest, spent + fee)
                    vectors[j] = m.vector(test)
                    x, y, z = vectors
                    size = sum(x[t] * y[l] * z[r] for t, l, r in totals)
                    if rank >= lo + size:
                        lo += size
                        continue
                    codes[j] += str(sym)
                    positions[j] = test
                    mode = (mode * 7 + sym + 3 * j + 1) % 97
                    if i in spec["checkpoints"]:
                        trail.append([lo, size])
                    break
                else:
                    raise ValueError("Missing branch")
        assert size == 1 and lo == rank
        draws.append({"codes": codes, "trail": trail})
    return dict(
        total=total,
        by_metrics=[list(k) + [v] for k, v in sorted(totals.items())],
        usage=usage,
        draws=draws,
    )


if __name__ == "__main__":
    import sys

    root = Path(sys.argv[1])
    (root / "joint_result.json").write_text(
        json.dumps(solve(json.loads((root / "joint.json").read_text(encoding="utf8")))), encoding="utf8"
    )
