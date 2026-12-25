"""Audit the fixed operational datasets by a second transfer implementation.
Reconstruct ranks from the supplied witnesses. Never calls the reference solvers."""
from pathlib import Path
from functools import lru_cache
from collections import defaultdict
import json, sys

ROOT = Path(__file__).resolve().parents[1]


def graph(s, ring):
    # Every component stores a bitset of its unfinished edges (one bit per slot).
    w = s["width"]
    h = s["height"]
    restrictions = {i: tuple(opts) for i, opts in s["rules"]}
    west = 1 << w

    @lru_cache(None)
    def join(state, col, bottom, allowed):
        up = 1 << col
        incoming = 0
        touching = []
        untouched = []
        for comp in state:
            if comp & (up | west):
                touching.append(comp)
                incoming |= comp & (up | west)
            else:
                untouched.append(comp)
        carry = sum(touching) ^ incoming
        closes = incoming == (up | west) and len(touching) == 1
        options = []
        for sym in allowed:
            if sym & 2 and col == w - 1 or sym & 1 and bottom:
                continue
            out = west * (sym >> 1) + up * (sym & 1)
            if ring:
                if incoming.bit_count() + sym.bit_count() != 2:
                    continue
                cost = int(not (incoming == out and sym.bit_count() == 1))
            else:
                cost = int(closes)
            component = carry | out
            if not component:
                if not (bottom and col == w - 1 and not untouched and incoming):
                    continue
                nxt = ()
            else:
                nxt = tuple(sorted(untouched + [component]))
            options.append((sym, nxt, cost))
        return options

    return (), lambda i, state: join(state, i % w, i // w == h - 1, restrictions.get(i, (0, 1, 2, 3)))


def tiles(s):
    w = s["width"]
    h = s["height"]
    blocked = set(s["blocked"])
    forms = [[] for _ in range(w * h)]

    def register(d, cells):
        if not blocked & cells:
            i = min(cells)
            forms[i].append((d, sum(1 << (j - i) for j in cells), int(len(cells) == 3)))

    for i in range(w * h):
        if i % w < w - 1:
            register(1, {i, i + 1})
        if i // w < h - 1:
            register(2, {i, i + w})
        if i % w < w - 1 and i // w < h - 1:
            block = {i, i + 1, i + w, i + w + 1}
            for d, corner in enumerate(sorted(block, reverse=True), 3):
                register(d, block - {corner})

    def transition(i, v):
        if i in blocked or v & 1:
            return [(0, v // 2, 0)]
        return [(d, (v + shape) // 2, fee) for d, shape, fee in forms[i] if v & shape == 0]

    return 0, transition


def validate(s, cert, kind):
    n = s["width"] * s["height"]
    start, go = tiles(s) if kind == 4 else graph(s, kind == 2)
    target = s["target"]
    span = s["hist_max"]
    # Upper bound on all paths at any cut, including partial paths.
    counts = {start: 1}
    bound = 1
    for pos in range(n):
        next_counts = defaultdict(int)
        for state, v in counts.items():
            for code, dest, delta in go(pos, state):
                next_counts[dest] += v
        bound = max(bound, sum(next_counts.values()))
        counts = next_counts
    bits = (bound.bit_length() + 7) // 8 * 8
    digit = (1 << bits) - 1
    mask = (1 << ((span + 1) * bits)) - 1
    paths = [[(start, 0)] for word in cert["samples"]]
    for path, word in zip(paths, cert["samples"]):
        for i, code in enumerate(word):
            prev, spent = path[-1]
            _, next_state, price = next(row for row in go(i, prev) if row[0] == int(code))
            path.append((next_state, spent + price))
        assert path[-1] == (start, target)
    prefix = [{start: 1}]
    for i in range(n):
        nxt = defaultdict(int)
        for st, poly in prefix[-1].items():
            for sym, dest, delta in go(i, st):
                nxt[dest] += (poly << (delta * bits)) & mask
        prefix.append(nxt)
    full = prefix.pop()[start]
    hist = [(full >> (k * bits)) & digit for k in range(span + 1)]
    assert hist == cert["histogram"], "histogram mismatch"
    suffix = {start: 1}
    ranks = [0] * len(paths)
    for i in range(n - 1, -1, -1):
        before = {}
        hits = [0] * s["alphabet"]
        for st, poly in prefix.pop().items():
            rest = 0
            for sym, dest, d in go(i, st):
                tail = (suffix.get(dest, 0) << (bits * d)) & mask
                rest += tail
                hits[sym] += ((tail * poly) >> (bits * target)) & digit
            if rest:
                before[st] = rest
        assert cert["usage"][i] == hits, ("usage", i)
        for j, path in enumerate(paths):
            st, used = path[i]
            for sym, dest, delta in go(i, st):
                if sym < int(cert["samples"][j][i]) and used + delta <= target:
                    ranks[j] += (suffix.get(dest, 0) >> (bits * (target - used - delta))) & digit
        suffix = before
    assert ranks == [(hist[target] - 1) * p // q for p, q in s["quantiles"]]
    print(
        "PASS",
        kind,
        "target count",
        hist[target],
        "checked positions",
        n,
        "sample ranks",
        ranks,
        flush=True,
    )


if __name__ == "__main__":
    for kind in map(int, sys.argv[1:] or ["2", "4", "5"]):
        d = ROOT / "tasks/planning" / f"planning-{kind:03}"
        read = lambda name: json.loads((d / name).read_text(encoding="utf8"))
        validate(read("input/field.json"), read("reference/certificate.json"), kind)
