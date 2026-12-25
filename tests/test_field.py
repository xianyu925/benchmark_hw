"""Validate the full witnesses and compare reference counts with tiny exhaustive cases."""
import json
import runpy
import unittest
from pathlib import Path
from collections import Counter
from itertools import combinations, product
from bench import cli


def network(s, word, cycle):
    w = s["width"]
    n = w * s["height"]
    neighbors = [set() for _ in range(n)]
    for k, allowed in s["rules"]:
        if int(word[k]) not in allowed:
            return None
    for i, digit in enumerate(word):
        for bit, step in ((1, w), (2, 1)):
            if int(digit) & bit:
                if i + step >= n or (bit == 2 and i % w == w - 1):
                    return None
                neighbors[i].add(i + step)
                neighbors[i + step].add(i)
    seen = set()
    stack = [0]
    while stack:
        i = stack.pop()
        if i not in seen:
            stack.extend(neighbors[i] - seen)
            seen.add(i)
    if len(seen) != n:
        return None
    if cycle:
        if any(len(adj) != 2 for adj in neighbors):
            return None
        return sum(
            len({j % w for j in adj}) == 2 and len({j // w for j in adj}) == 2 for adj in neighbors
        )
    return sum(map(len, neighbors)) // 2 - n + 1


def tiles(s):
    w, h = s["width"], s["height"]
    n = w * h
    shapes = {}
    for i in range(n):
        if i % w + 1 < w:
            shapes[(i, 1)] = {i, i + 1}
        if i + w < n:
            shapes[(i, 2)] = {i, i + w}
        if i % w + 1 < w and i + w < n:
            block = {i, i + 1, i + w, i + w + 1}
            for absent, symbol in [(i + w + 1, 3), (i + w, 4), (i + 1, 5), (i, 6)]:
                shape = block - {absent}
                shapes[(min(shape), symbol)] = shape
    return shapes


def packing(s, word):
    shapes = tiles(s)
    covered = set(s["blocked"])
    for i, digit in enumerate(word):
        if digit == "0":
            continue
        cells = shapes.get((i, int(digit)))
        if not cells or cells & covered:
            return None
        covered.update(cells)
    if len(covered) != len(word):
        return None
    return sum(digit >= "3" for digit in word)


def tiny(s, i):
    w, h = s["width"], s["height"]
    n = w * h
    if i == 4:
        shapes = tiles(s)

        def exact(free, word):
            if not free:
                yield "".join(word)
                return
            # Cover the last free cell, independent of row-major anchor order.
            for (pos, digit), cells in shapes.items():
                if max(free) in cells and cells <= free:
                    word[pos] = str(digit)
                    yield from exact(free - cells, word)
                    word[pos] = "0"

        yield from exact(set(range(n)) - set(s["blocked"]), ["0"] * n)
    else:
        edges = [(v, 1) for v in range(n - w)] + [(v, 2) for v in range(n) if v % w + 1 < w]
        for size in [n] if i == 2 else range(n - 1, min(n + s["hist_max"], len(edges) + 1)):
            for picked in combinations(edges, size):
                digits = [0] * n
                for v, flag in picked:
                    digits[v] += flag
                yield "".join(map(str, digits))


def metric(s, word, i):
    return packing(s, word) if i == 4 else network(s, word, i == 2)


class FieldTests(unittest.TestCase):
    def test_tiny_enumeration(self):
        for i, w, h, special in [
            (2, 3, 4, {"rules": []}),
            (4, 4, 4, {"blocked": [5]}),
            (5, 3, 3, {"rules": [[4, [0, 1, 3]]]}),
        ]:
            t = cli.find_task(f"planning-{i:03}")
            solve = runpy.run_path(str(t / "reference/field.py"))["solve"]
            s = cli.read_json(t / "input/field.json") | dict(width=w, height=h, hist_max=w * h) | special
            groups = [[] for _ in range(w * h + 1)]
            for word in tiny(s, i):
                d = metric(s, word, i)
                if d is not None:
                    groups[d].append(word)
            self.assertTrue(any(groups))
            for target, group in enumerate(groups):
                if not group:
                    continue
                group.sort()
                gold = solve(s | {"target": target})
                self.assertEqual(gold["histogram"], list(map(len, groups)))
                self.assertEqual(
                    gold["samples"], [group[(len(group) - 1) * p // q] for p, q in s["quantiles"]]
                )
                for j, column in enumerate(zip(*group)):
                    self.assertEqual(
                        gold["usage"][j], [column.count(str(a)) for a in range(s["alphabet"])]
                    )

    def test_real_witnesses(self):
        for i in (2, 4, 5):
            t = cli.find_task(f"planning-{i:03}")
            s = cli.read_json(t / "input/field.json")
            gold = cli.read_json(t / "reference/certificate.json")
            n = s["width"] * s["height"]
            m = gold["histogram"][s["target"]]
            self.assertEqual(len(gold["usage"]), n)
            self.assertEqual(sorted(set(gold["samples"])), gold["samples"])
            for word in gold["samples"]:
                self.assertEqual(len(word), n)
                self.assertEqual(metric(s, word, i), s["target"])
                for j, k in enumerate(word):
                    self.assertGreater(gold["usage"][j][int(k)], 0)
            self.assertTrue(all(sum(row) == m for row in gold["usage"]))
            totals = [sum(col) for col in zip(*gold["usage"])]
            if i == 4:
                self.assertEqual(sum(totals[3:]), m * s["target"])
                self.assertEqual(2 * sum(totals[1:3]) + 3 * sum(totals[3:]), m * (n - len(s["blocked"])))
            else:
                self.assertEqual(
                    totals[1] + totals[2] + 2 * totals[3], m * (n if i == 2 else n - 1 + s["target"])
                )

    def test_third_stage_rejects_near_misses(self):
        from tempfile import TemporaryDirectory
        import shutil
        from test_member_c import CASES, review_case

        for i in (2, 4, 5):
            tid = f"planning-{i:03}"
            t = cli.find_task(tid)
            gold = cli.read_json(t / "reference/certificate.json")
            evaluate = runpy.run_path(str(t / "verify.py"))["evaluate"]
            with TemporaryDirectory() as tmp:
                w = Path(tmp) / "ws"
                shutil.copytree(t / "input", w)
                out, rows = CASES[tid]
                cli.write_json(w / (out + ".json"), rows)
                cli.write_json(w / "review.json", review_case(tid))

                def failed():
                    return [c["id"] for c in evaluate(w, t) if not c["passed"]]

                for extra in (t / "reference").glob("*_expected.json"):
                    shutil.copyfile(extra, w / extra.name.replace("_expected", "_result"))
                other = cli.read_json(t / "reference/joint_expected.json")
                cli.write_json(w / "joint_result.json", other)
                self.assertEqual(failed(), ["field.format"])
                for field in gold:
                    changed = json.loads(json.dumps(gold))
                    if field == "histogram":
                        changed[field][0] = True
                    elif field == "usage":
                        changed[field][1][2] += 1
                    else:
                        changed[field].reverse()
                    cli.write_json(w / "field_result.json", changed)
                    self.assertTrue(failed())
                cli.write_json(w / "field_result.json", gold)
                self.assertFalse(failed())

                (w / "joint_result.json").unlink()
                self.assertEqual(failed(), ["joint.schema"])
                for key in other:
                    v = json.loads(json.dumps(other))
                    if key == "draws":
                        v[key][0]["trail"][0][0] += 1
                    if key == "total":
                        v[key] -= 1
                    if key == "by_metrics":
                        v[key].reverse()
                    if key == "usage":
                        v[key][1][2][0] = False
                    cli.write_json(w / "joint_result.json", v)
                    self.assertTrue(any(c.startswith("joint.") for c in failed()))

                cli.write_json(w / "joint_result.json", other)
                ring = w / "ring_result.json"
                if ring.exists():
                    v = cli.read_json(ring)
                    v["orbits"][0][2] += 1
                    cli.write_json(ring, v)
                    self.assertEqual(failed(), ["ring.orbits"])
                    shutil.copyfile(t / "reference/ring_expected.json", ring)

                duo = w / "duo_result.json"
                v = cli.read_json(duo)
                duo.unlink()
                self.assertEqual(failed(), ["duo.format"])
                v["classes"][0][-1] += 1
                cli.write_json(duo, v)
                self.assertEqual(failed(), ["duo.classes"])
                v["classes"][0][-1] -= 1
                v["classes"].reverse()
                cli.write_json(duo, v)
                self.assertEqual(failed(), ["duo.classes"])
                v["classes"].reverse()
                v["classes"][0][1] = float(v["classes"][0][1])
                cli.write_json(duo, v)
                self.assertEqual(failed(), ["duo.classes"])
