"""Member C: independently constructed witnesses and checker regression cases."""
import copy
import json
import runpy
import shutil
import tempfile
import unittest
from pathlib import Path

from bench import cli
from tools import isolated_dsh


def fixture(keys, data):
    return [dict(zip(keys.split(), row, strict=True)) for row in data]


# The order of evidence, disqualification lists and unsequenced records is immaterial.
CASES = {
    "documents-001": (
        "decisions",
        fixture(
            "request_id decision evidence",
            [
                (f"Q{i}", decision, evidence.split())
                for i, (decision, evidence) in enumerate(
                    [
                        ("approve", "N2 N1"),
                        ("reject", "N2 N1"),
                        ("approve", "N3 N2"),
                        ("reject", "N3 N2"),
                        ("approve", "V1-1"),
                        ("reject", "V1-1"),
                        ("approve", "N3 N2"),
                        ("reject", "N3 N2"),
                        ("reject", "N2 N1"),
                        ("reject", "V1-1"),
                        ("approve", "N3 N2"),
                        ("reject", "R1 N2 N1"),
                    ],
                    1,
                )
            ],
        ),
    ),
    "documents-002": (
        "actions",
        fixture(
            "id owner due source",
            [
                ("K5", "U8", "2026-12-02", "M13"),
                ("K3", "U7", "2026-12-03", "M3"),
                ("K2", "U3", "2026-12-10", "M10"),
                ("K1", "U7", "2026-12-09", "M11"),
            ],
        ),
    ),
    "documents-003": (
        "payments",
        fixture(
            "id pay reason",
            [
                ("b10", 5500, "DAILY"),
                ("b9", 4500, "DAILY"),
                ("b8", 5500, "FULL"),
                ("b7", 0, "DUP"),
                ("b6", 4500, "FULL"),
                ("b5", 0, "DUP"),
                ("b4", 0, "DAILY"),
                ("b3", 4000, "DAILY"),
                ("b2", 0, "TYPE"),
                ("b1", 6000, "ITEM"),
            ],
        ),
    ),
    "documents-004": (
        "disposition",
        fixture(
            "id action until",
            [
                ("F7", "PURGE", "2026-12-01"),
                ("F6", "HOLD", "2026-10-31"),
                ("F5", "PURGE", "2026-11-30"),
                ("F4", "HOLD", "2027-02-18"),
                ("F3", "HOLD", "2026-11-08"),
                ("F2", "KEEP", "2026-12-02"),
                ("F1", "PURGE", "2026-12-01"),
            ],
        ),
    ),
    "documents-005": (
        "awards",
        fixture(
            "lot total winner excluded",
            [
                ("D", 0, "NONE", ["S4", "S1"]),
                ("B", 1000, "S1", ["S3"]),
                ("C", 325, "S1", ["S3", "S2"]),
                ("A", 600, "S2", ["S4", "S3"]),
            ],
        ),
    ),
    "documents-006": (
        "response",
        fixture(
            "id elapsed status deadline",
            [
                ("T7", 0, "ON_TIME", 60),
                ("T6", 61, "LATE", 60),
                ("T5", 60, "OPEN", 60),
                ("T4", 140, "OVERDUE", 120),
                ("T3", 100, "ON_TIME", 120),
                ("T2", 61, "LATE", 60),
                ("T1", 60, "ON_TIME", 60),
            ],
        ),
    ),
    "planning-001": (
        "schedule",
        fixture(
            "task_id start room",
            [
                ("prep", 1, "R1"),
                ("assay-a", 3, "R1"),
                ("assay-b", 0, "R2"),
                ("calibrate", 3, "R3"),
                ("wash", 5, "R3"),
                ("report", 6, "R2"),
                ("scan", 7, "R3"),
                ("sign", 9, "R3"),
            ],
        ),
    ),
    "planning-002": ("route", fixture("stop start", zip("ABDECF", [2, 5, 9, 12, 15, 23]))),
    "planning-003": (
        "roster",
        fixture(
            "shift lead support",
            [(f"S{i}", a, b) for i, (a, b) in enumerate(["AD", "CE", "BD", "AF", "BE", "CF", "BA"], 1)],
        ),
    ),
    "planning-004": ("packing", fixture("item box", zip("abcdefgh", "I J I I K K K J".split()))),
    "planning-005": (
        "rollout",
        fixture(
            "component wave",
            zip("db config backup cache1 cache2 api ui1 ui2 audit".split(), [1, 1, 2, 3, 2, 3, 4, 2, 4]),
        ),
    ),
    "planning-006": (
        "orders",
        fixture("day order closing", zip(range(1, 8), [4, 4, 0, 4, 4, 0, 0], [5, 4, 4, 6, 3, 3, 4])),
    ),
}

MUTATIONS = {
    "documents-001": [
        (6, "evidence", ["V1-1"]),
        (11, "decision", "approve"),
        (2, "evidence", ["N2", "N3", "N3"]),
    ],
    "documents-002": [(2, "owner", "U5"), (1, "source", "M7"), (0, "due", "2026-12-03")],
    "documents-003": [(1, "reason", "ITEM"), (4, "pay", 0), (2, "pay", True)],
    "documents-004": [(6, "action", "HOLD"), (1, "action", "PURGE"), (0, "until", "2026-12-02")],
    "documents-005": [(1, "winner", "S4"), (3, "excluded", ["S1", "S3", "S4"]), (0, "total", False)],
    "documents-006": [(5, "elapsed", 51), (2, "status", "OVERDUE"), (6, "status", "LATE")],
    "planning-001": [(1, "start", 2), (2, "room", "R1"), (6, "start", 6), (0, "start", True)],
    "planning-002": [(1, "start", 4), (5, "start", 25), (2, "stop", "C")],
    "planning-003": [(1, "lead", "A"), (6, "support", "F"), (0, "support", "A")],
    "planning-004": [(0, "box", "K"), (1, "box", "I"), (3, "box", "L"), (6, "box", "J")],
    "planning-005": [(4, "wave", 3), (8, "wave", 2), (7, "wave", 4), (0, "wave", True)],
    "planning-006": [(0, "order", 3), (1, "closing", 5), (2, "order", 2), (4, "order", 0)],
}


def altered(tid, n):
    rows = copy.deepcopy(CASES[tid][1])
    i, key, value = MUTATIONS[tid][n]
    rows[i][key] = value
    return rows


def review_case(tid, wrong=False):
    target = Path(__file__).parent / "hard_answers" / (tid + ".json")
    data = json.loads(target.read_text(encoding="utf8"))
    if wrong:
        if tid.startswith("planning"):
            data["optimal"] += 1
        else:
            key, slot, new = {
                "documents-001": ("Q11", 0, "BOOKED"),
                "documents-002": ("K2", 3, "M10"),
                "documents-003": ("b6", 1, "FULL"),
                "documents-004": ("F1", 1, "2026-12-08"),
                "documents-005": ("allocation", "B", "S1"),
                "documents-006": ("T4", 1, 2288),
            }[tid]
            data[key][slot] = new
    return data


class MemberCTests(unittest.TestCase):
    def test_packing_all_optima_and_suboptimal(self):
        from tools.verify_c_counts import packs

        task = cli.find_task("planning-004")
        verify = runpy.run_path(str(task / "verify.py"))["follow_up"]
        answer = review_case("planning-004")
        optima = 0
        rejected = False
        for score, plan in packs(cli.read_json(task / "input/addendum.json")):
            if list(score) == answer["score"]:
                self.assertTrue(all(c["passed"] for c in verify(answer | {"plan": plan}, task)))
                optima += 1
            elif not rejected:
                checks = verify(answer | {"plan": plan, "score": list(score)}, task)
                self.assertEqual([c["id"] for c in checks if not c["passed"]], ["review.best"])
                rejected = True
        self.assertTrue(rejected)
        self.assertEqual(optima, 2)

    def test_isolated_profile_is_pinned(self):
        config = cli.load_config(cli.ROOT / "experiments/dsh-flash-isolated.json")
        self.assertEqual(config, isolated_dsh.isolated_config())
        self.assertEqual(set(CASES), {k for k, v in cli.task_plan().items() if v["owner"] == "C"})

    def test_valid_and_invalid_candidates(self):
        for tid, (out, rows) in CASES.items():
            with self.subTest(task=tid), tempfile.TemporaryDirectory() as tmp:
                task = cli.find_task(tid)
                evaluate = runpy.run_path(str(task / "verify.py"))["evaluate"]
                w = Path(tmp) / "workspace"
                shutil.copytree(task / "input", w)
                path = w / (out + ".json")

                certificate = task / "reference/certificate.json"
                if certificate.exists():
                    shutil.copyfile(certificate, w / "field_result.json")
                    for extra in certificate.parent.glob("*_expected.json"):
                        shutil.copyfile(extra, w / extra.name.replace("_expected", "_result"))

                def accepted():
                    checks = evaluate(w, task)
                    self.assertTrue(any(c["kind"] == "goal" for c in checks))
                    self.assertEqual(len(checks), len({c["id"] for c in checks}))
                    return all(c["passed"] for c in checks)

                second = w / "review.json"
                cli.write_json(path, rows)
                self.assertFalse(accepted(), "first stage alone must fail")
                second.write_bytes(b"[")
                self.assertFalse(accepted())
                for bad_review in [None, {}, [None], review_case(tid, True)]:
                    cli.write_json(second, bad_review)
                    self.assertFalse(accepted())
                valid_review = review_case(tid)
                if tid.startswith("planning"):
                    for field, new in [
                        ("optimal", True),
                        ("feasible", 0),
                        ("score", [0, 0]),
                        ("plan", valid_review["plan"][:-1]),
                        ("plan", [None]),
                    ]:
                        cli.write_json(second, valid_review | {field: new})
                        self.assertFalse(accepted())
                cli.write_json(second, valid_review)
                path.unlink()
                self.assertFalse(accepted())
                path.write_bytes(b"{")
                self.assertFalse(accepted())
                for candidate in [[], {}, [None], rows[1:], rows + [rows[0]], rows[:-1] + [rows[0]]]:
                    cli.write_json(path, candidate)
                    self.assertFalse(accepted())
                for key in rows[0]:
                    bad = copy.deepcopy(rows)
                    bad[0][key] = [{}]
                    cli.write_json(path, bad)
                    self.assertFalse(accepted())
                for n in range(len(MUTATIONS[tid])):
                    cli.write_json(path, altered(tid, n))
                    self.assertFalse(accepted(), (tid, n))
                cli.write_json(path, rows)
                self.assertTrue(accepted(), evaluate(w, task))
                for file in (task / "input").iterdir():
                    target = w / file.name
                    target.write_bytes(b"tampered")
                    self.assertFalse(accepted())
                    shutil.copyfile(file, target)


if __name__ == "__main__":
    unittest.main()
