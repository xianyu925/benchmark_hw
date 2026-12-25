"""Verify shift symmetry flags directly on small two-row tables."""
import json
import runpy
import unittest
from collections import Counter
from itertools import permutations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def enumerate_tables(q):
    result = Counter()

    def visit(table, rest):
        if not sum(rest):
            if any(a == b for a, b in zip(table[0], table[-1])):
                return
            shifts = {table[i:] + table[:i] for i in range(len(table))}
            flipped = {tuple(pair[::-1] for pair in t) for t in shifts}
            orbit = shifts | flipped
            if table != min(orbit | {t[::-1] for t in orbit}):
                return
            b = sum(pair == table[i - 1][::-1] for i, pair in enumerate(table))
            flags = (table[::-1] in shifts) + 2 * (table[::-1] in flipped) + 4 * (table in flipped)
            result[len(shifts), b, flags] += 1
            return
        for x, y, z in permutations(range(3)):
            if rest[z] and (not table or (table[-1][0] != x and table[-1][1] != y)):
                left = list(rest)
                left[z] -= 1
                visit(table + ((x, y),), left)

    visit((), q)
    return [[*k, v] for k, v in sorted(result.items())]


class DuoTest(unittest.TestCase):
    def test_small_tables(self):
        solve = runpy.run_path(str(next(ROOT.glob("tasks/planning/*/reference/duo.py"))))["solve"]
        for q in ([1, 1, 1], [1, 1, 2], [2, 2, 2], [1, 2, 4], [2, 2, 4], [3, 3, 3], [2, 4, 4]):
            with self.subTest(idle=q):
                self.assertEqual(solve({"idle": q})["classes"], enumerate_tables(q))

    def test_fixed_cases(self):
        for p in ROOT.glob("tasks/planning/*/input/duo.json"):
            ref = p.parents[1] / "reference"
            oracle = runpy.run_path(str(ref / "duo.py"))["solve"]
            self.assertEqual(
                oracle(json.loads(p.read_text())), json.loads((ref / "duo_expected.json").read_text())
            )
