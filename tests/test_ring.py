from itertools import product
from collections import Counter
import json, time
from pathlib import Path
import unittest, runpy
from bench import cli


class RingTests(unittest.TestCase):
    def test_orbit_count_with_small_alphabets(self):
        solver = next(t for t in cli.ROOT.glob("tasks/planning/*/reference/ring.py"))
        solve = runpy.run_path(str(solver))["solve"]
        for q in [[2, 2, 2], [1, 2, 3], [2, 3, 2], [2, 2, 4]]:
            groups = [[i, 0, 0, 2] for i in range(3)]
            s = {"quota": q, "coeff": [1, 0, 0], "avoid": [0, 2]}
            ans = solve(s, groups)
            n = sum(q)
            hist = Counter()
            for colors in product(range(3), repeat=n):
                if any(colors.count(i) != q[i] for i in range(3)) or any(
                    {a, b} == {0, 2} for a, b in zip(colors, colors[1:] + colors[:1])
                ):
                    continue
                changes = sum(a != b for a, b in zip(colors, colors[1:] + colors[:1]))
                for codes in product(range(2), repeat=n):
                    word = tuple(zip(colors, codes))
                    if any(a == b for a, b in zip(word, word[1:] + word[:1])):
                        continue
                    rotations = {word[i:] + word[:i] for i in range(n)}
                    if min(rotations) != word or any(w[::-1] < word for w in rotations):
                        continue
                    hist[len(rotations), changes, word[::-1] in rotations] += 1
            expected = [
                [d, c, hist[d, c, True], hist[d, c, False]]
                for d, c in sorted({(d, c) for d, c, _ in hist})
            ]
            self.assertEqual(ans["orbits"], expected)
