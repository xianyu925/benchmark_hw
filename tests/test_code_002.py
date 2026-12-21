"""Regression tests for code-002.

Candidates are assembled in temporary copies and graded through
``bench.checker_runner``.  The real runs/ directory is never touched.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASK = ROOT / "tasks" / "code" / "code-002"
INPUT = TASK / "input"
SOLVE = TASK / "reference" / "solve.py"
PYTHON = sys.executable


def _run(command, cwd, timeout=60):
    env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(
        command, cwd=str(cwd), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=timeout,
    )


# Independent correct implementation: a single self-contained function that
# never imports intervals.py or availability.py (which stay at their original
# buggy versions in this test).  It uses max/min overlap, validates inline and
# adds an extra non-contract key to new records.
ALT_RESERVATION = '''"""Independent single-module implementation used by the regression test."""


def _integer_at_least(value, minimum):
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def reserve(existing, request, capacities):
    if not isinstance(request, dict):
        raise ValueError("request must be a dict")
    request_id = request.get("request_id")
    if not isinstance(request_id, str) or not request_id:
        raise ValueError("request_id must be a non-empty string")
    for record in existing:
        if record.get("request_id") == request_id:
            return record, existing.copy()
    resource = request.get("resource")
    if not isinstance(resource, str) or not resource:
        raise ValueError("resource must be a non-empty string")
    if not isinstance(capacities, dict) or resource not in capacities:
        raise ValueError("unknown resource")
    capacity = capacities[resource]
    if not _integer_at_least(capacity, 0):
        raise ValueError("capacity must be a non-negative integer")
    start = request.get("start")
    end = request.get("end")
    quantity = request.get("quantity")
    if not _integer_at_least(start, 0) or not _integer_at_least(end, 0) or not _integer_at_least(quantity, 1):
        raise ValueError("start, end and quantity must be integers")
    if start >= end:
        raise ValueError("start must be before end")
    used = 0
    for record in existing:
        if record.get("resource") != resource or record.get("status") != "confirmed":
            continue
        if max(start, record.get("start")) < min(end, record.get("end")):
            used += record.get("quantity", 0)
    if used + quantity > capacity:
        raise ValueError("capacity exceeded")
    record = {
        "request_id": request_id,
        "resource": resource,
        "start": start,
        "end": end,
        "quantity": quantity,
        "status": "confirmed",
        "origin": "alternative",
    }
    return record, existing + [record]
'''


class Code002Tests(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        holder = tempfile.TemporaryDirectory(prefix="verifyflow-code002-")
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)

    # ---- helpers ----
    def make_workspace(self, name="workspace", solved=True):
        workspace = self.tmp / name
        shutil.copytree(INPUT, workspace)
        if solved:
            completed = _run([PYTHON, "-B", str(SOLVE), str(workspace)], cwd=workspace, timeout=30)
            self.assertEqual(completed.returncode, 0, completed.stderr[-2000:])
        return workspace

    def run_checker(self, workspace):
        completed = _run(
            [PYTHON, "-B", "-m", "bench.checker_runner", str(TASK), str(workspace)],
            cwd=ROOT, timeout=60,
        )
        self.assertEqual(
            completed.returncode, 0,
            "checker_runner crashed:\n%s\n%s" % (completed.stdout[-1500:], completed.stderr[-2500:]),
        )
        payload = json.loads(completed.stdout)
        self.assertIsInstance(payload.get("checks"), list)
        return {
            "checker_status": "ok",
            "checker_success": payload["checker_success"],
            "checks": payload["checks"],
        }

    def assert_check_contract(self, result):
        checks = result["checks"]
        self.assertTrue(checks)
        ids = [item["id"] for item in checks]
        self.assertEqual(len(ids), len(set(ids)), "check ids must be unique")
        for item in checks:
            self.assertIn(item["kind"], {"goal", "constraint"})
            self.assertIsInstance(item["message"], str)
            self.assertTrue(item["message"].strip())
            self.assertIsInstance(item["passed"], bool)
        self.assertTrue(any(item["kind"] == "goal" for item in checks))
        self.assertTrue(any(item["kind"] == "constraint" for item in checks))

    @staticmethod
    def failed_ids(result):
        return {item["id"] for item in result["checks"] if not item["passed"]}

    def failure_summary(self, result):
        return "\n".join(
            "%s: %s" % (item["id"], item["message"])
            for item in result["checks"] if not item["passed"]
        )[:4000]

    def replace_in_file(self, path, old, new):
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")

    # ---- reference and an independent valid implementation ----
    def test_01_reference_passes_and_check_contract_is_valid(self):
        workspace = self.make_workspace()
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertTrue(result["checker_success"], self.failure_summary(result))
        self.assertGreaterEqual(len(result["checks"]), 50)
        ids = {item["id"] for item in result["checks"]}
        self.assertIn("g_exact_capacity_fit", ids)
        self.assertIn("g_idempotent_when_full", ids)
        self.assertIn("c_app_entry_runs", ids)

    def test_02_independent_single_module_solution_is_accepted(self):
        workspace = self.make_workspace(solved=False)
        (workspace / "reservation.py").write_text(ALT_RESERVATION, encoding="utf-8")
        # The other two modules are deliberately left broken: the verifier must
        # only rely on the public reservation.reserve behavior.
        self.assertIn("a_start <= b_end", (workspace / "intervals.py").read_text(encoding="utf-8"))
        self.assertIn("total += 1", (workspace / "availability.py").read_text(encoding="utf-8"))
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertTrue(result["checker_success"], self.failure_summary(result))

    # ---- counterexamples: normal failed grades, never a checker crash ----
    def test_03_untouched_buggy_input_is_rejected(self):
        workspace = self.make_workspace(solved=False)
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "c_over_capacity_partial_overlap",
            "c_multi_overlap_over_capacity",
            "c_exact_capacity_plus_one",
            "c_single_quantity_exceeds_capacity",
            "c_invalid_quantity_bool_true",
            "c_invalid_quantity_float",
            "g_idempotent_with_changed_invalid_fields",
        ):
            self.assertIn(check_id, failed)
        app = next(item for item in result["checks"] if item["id"] == "c_app_entry_runs")
        self.assertTrue(app["passed"], "the shipped app.py demo should still run before any fix")

    def test_04_closed_interval_adjacency_regression_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "intervals.py",
            "    return a_start < b_end and b_start < a_end\n",
            "    return a_start <= b_end and b_start <= a_end\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        self.assertIn("g_adjacent_end_equals_start", failed)
        self.assertIn("g_adjacent_before", failed)
        self.assertNotIn("g_exact_capacity_fit", failed)
        self.assertNotIn("g_partial_overlap_within_capacity", failed)

    def test_05_idempotency_after_capacity_regression_is_rejected(self):
        workspace = self.make_workspace()
        path = workspace / "reservation.py"
        old_loop = (
            "    # Idempotency depends on request_id alone and is decided before any other check.\n"
            "    for record in existing:\n"
            "        if record.get(\"request_id\") == request_id:\n"
            "            return record, list(existing)\n"
        )
        new_loop = (
            "    hit = None\n"
            "    for record in existing:\n"
            "        if record.get(\"request_id\") == request_id:\n"
            "            hit = record\n"
        )
        old_capacity = (
            "    if occupancy(existing, resource, start, end) + quantity > capacity:\n"
            "        raise ValueError(\"insufficient capacity\")\n"
        )
        new_capacity = old_capacity + (
            "    if hit is not None:\n"
            "        return hit, list(existing)\n"
        )
        self.replace_in_file(path, old_loop, new_loop)
        self.replace_in_file(path, old_capacity, new_capacity)
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "g_idempotent_confirmed_unchanged",
            "g_idempotent_cancelled_unchanged",
            "g_idempotent_when_full",
            "g_idempotent_after_cancelled_when_full",
            "g_idempotent_different_resource_ignored",
            "g_idempotent_with_changed_invalid_fields",
        ):
            self.assertIn(check_id, failed)
        self.assertNotIn("g_create_first_booking", failed)

    def test_06_ignored_quantity_regression_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "availability.py",
            "            total += record[\"quantity\"]\n",
            "            total += 1\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "c_over_capacity_partial_overlap",
            "c_multi_overlap_over_capacity",
            "c_exact_capacity_plus_one",
            "c_multi_overlap_over_capacity_three_records",
            "c_cancelled_does_not_hide_confirmed_overflow",
        ):
            self.assertIn(check_id, failed)
        self.assertNotIn("g_multi_overlap_sum_within", failed)
        self.assertNotIn("g_exact_capacity_fit", failed)

    def test_07_missing_syntax_error_and_raising_candidates_fail_cleanly(self):
        mutations = {}
        missing = self.make_workspace("missing")
        (missing / "reservation.py").unlink()
        mutations["missing_module"] = missing

        syntax = self.make_workspace("syntax")
        with (syntax / "reservation.py").open("a", encoding="utf-8") as stream:
            stream.write("\ndef broken(:\n    pass\n")
        mutations["syntax_error"] = syntax

        raising = self.make_workspace("raising")
        (raising / "reservation.py").write_text(
            "def reserve(*args, **kwargs):\n    raise RuntimeError('boom')\n", encoding="utf-8"
        )
        mutations["raising_reserve"] = raising

        for label, workspace in mutations.items():
            with self.subTest(candidate=label):
                result = self.run_checker(workspace)
                self.assertEqual(result["checker_status"], "ok")
                self.assert_check_contract(result)
                self.assertFalse(result["checker_success"])
                self.assertIn("g_create_first_booking", self.failed_ids(result))

    def test_08_mutating_input_objects_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "reservation.py",
            "    return record, list(existing) + [record]\n",
            "    existing.append(record)\n    return record, existing\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        self.assertIn("g_create_first_booking", failed)
        self.assertIn("g_exact_capacity_fit", failed)
        messages = {item["id"]: item["message"] for item in result["checks"]}
        self.assertIn("输入对象被修改", messages["g_create_first_booking"])

    def test_09_malformed_returns_and_hang_become_failed_checks(self):
        malformed = {
            "none_result": "def reserve(existing, request, capacities):\n    return None\n",
            "non_json_result": "def reserve(existing, request, capacities):\n    return (object(), existing)\n",
        }
        for label, source in malformed.items():
            with self.subTest(candidate=label):
                workspace = self.make_workspace(label)
                (workspace / "reservation.py").write_text(source, encoding="utf-8")
                result = self.run_checker(workspace)
                self.assertEqual(result["checker_status"], "ok")
                self.assert_check_contract(result)
                self.assertFalse(result["checker_success"])
                self.assertIn("g_create_first_booking", self.failed_ids(result))

        with self.subTest(candidate="hanging_import"):
            workspace = self.make_workspace("hanging")
            (workspace / "reservation.py").write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
            result = self.run_checker(workspace)
            self.assertEqual(result["checker_status"], "ok")
            self.assert_check_contract(result)
            self.assertFalse(result["checker_success"])
            self.assertTrue(all(not item["passed"] for item in result["checks"]))
            self.assertEqual(result["checks"][0]["kind"], "goal")
            self.assertTrue(any("超时" in item["message"] for item in result["checks"]))


if __name__ == "__main__":
    unittest.main()
