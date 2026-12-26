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
# buggy versions in this test).  It computes peak concurrent occupancy with a
# sweep line, validates inline and adds an extra non-contract key to new records.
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
    events = []
    for record in existing:
        if record.get("resource") != resource or record.get("status") != "confirmed":
            continue
        left = max(start, record.get("start"))
        right = min(end, record.get("end"))
        if left < right:
            events.append((left, 1, record.get("quantity", 0)))
            events.append((right, -1, record.get("quantity", 0)))
    # Sweep line: at a shared coordinate the end event (-1) sorts before the
    # start event (+1), so touching half-open intervals never stack.
    events.sort(key=lambda item: (item[0], item[1]))
    active = 0
    peak = 0
    for _, direction, amount in events:
        active += direction * amount
        if active > peak:
            peak = active
    if peak + quantity > capacity:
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

    def test_04_touching_intervals_stacking_regression_is_rejected(self):
        # Treating the shared endpoint as simultaneous occupancy (start events
        # before end events at the same instant) stacks touching records.
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "availability.py",
            "    events.sort()\n",
            "    events.sort(key=lambda item: (item[0], -item[1]))\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        self.assertIn("g_peak_adjacent_humps", failed)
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
            "    if peak_occupancy(existing, resource, start, end) + quantity > capacity:\n"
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
            "        events.append((clipped_start, record[\"quantity\"]))\n"
            "        events.append((clipped_end, -record[\"quantity\"]))\n",
            "        events.append((clipped_start, 1))\n"
            "        events.append((clipped_end, -1))\n",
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
        self.assertNotIn("g_peak_over_adjacent_slices", failed)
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

    def test_10_old_sum_over_overlap_regression_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "availability.py",
            "    events = []\n"
            "    for record in records:\n"
            "        if record.get(\"resource\") != resource or record.get(\"status\") != \"confirmed\":\n"
            "            continue\n"
            "        if not overlaps(start, end, record[\"start\"], record[\"end\"]):\n"
            "            continue\n"
            "        clipped_start = max(start, record[\"start\"])\n"
            "        clipped_end = min(end, record[\"end\"])\n"
            "        if clipped_start >= clipped_end:\n"
            "            continue\n"
            "        events.append((clipped_start, record[\"quantity\"]))\n"
            "        events.append((clipped_end, -record[\"quantity\"]))\n"
            "    # Sorting (end, -quantity) before (end, +quantity) at the same instant keeps\n"
            "    # the [start, end) half-open convention at touching boundaries.\n"
            "    events.sort()\n"
            "    current = 0\n"
            "    peak = 0\n"
            "    for _, delta in events:\n"
            "        current += delta\n"
            "        if current > peak:\n"
            "            peak = current\n"
            "    return peak\n",
            "    total = 0\n"
            "    for record in records:\n"
            "        if record.get(\"resource\") != resource or record.get(\"status\") != \"confirmed\":\n"
            "            continue\n"
            "        if overlaps(start, end, record[\"start\"], record[\"end\"]):\n"
            "            total += record[\"quantity\"]\n"
            "    return total\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "g_peak_disjoint_segments_within_span",
            "g_peak_adjacent_humps",
            "g_peak_narrow_request_between_humps",
            "g_peak_request_plus_peak_exact",
        ):
            self.assertIn(check_id, failed)
        self.assertNotIn("c_exact_capacity_plus_one", failed, "sum rule still rejects real overflows")
        self.assertNotIn("g_exact_capacity_fit", failed)

    def test_11_status_or_resource_filter_removed_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "availability.py",
            "        if record.get(\"resource\") != resource or record.get(\"status\") != \"confirmed\":\n"
            "            continue\n",
            "        if False:\n"
            "            continue\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "g_cancelled_not_counted",
            "g_cancelled_and_other_resource_ignored",
            "g_different_resource_independent",
            "g_peak_other_resource_hump_ignored",
        ):
            self.assertIn(check_id, failed)
        self.assertNotIn("g_exact_capacity_fit", failed)

    def test_12_peak_ignoring_request_quantity_regression_is_rejected(self):
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "reservation.py",
            "    if peak_occupancy(existing, resource, start, end) + quantity > capacity:\n",
            "    if peak_occupancy(existing, resource, start, end) > capacity:\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        for check_id in (
            "c_single_quantity_exceeds_capacity",
            "c_capacity_zero",
            "c_peak_request_quantity_alone_at_hump",
            "c_exact_capacity_plus_one",
        ):
            self.assertIn(check_id, failed)
        self.assertIn("c_peak_narrow_request_at_hump", failed)
        self.assertNotIn("g_exact_capacity_fit", failed)

    def test_13_single_record_max_instead_of_peak_is_rejected(self):
        # Taking the largest overlapping record instead of summing records that
        # are concurrently active misses stacked occupancy.
        workspace = self.make_workspace()
        self.replace_in_file(
            workspace / "availability.py",
            "    events.sort()\n"
            "    current = 0\n"
            "    peak = 0\n"
            "    for _, delta in events:\n"
            "        current += delta\n"
            "        if current > peak:\n"
            "            peak = current\n"
            "    return peak\n",
            "    return max((abs(delta) for _, delta in events), default=0)\n",
        )
        result = self.run_checker(workspace)
        self.assertEqual(result["checker_status"], "ok")
        self.assert_check_contract(result)
        self.assertFalse(result["checker_success"])
        failed = self.failed_ids(result)
        self.assertIn("c_multi_overlap_over_capacity", failed)
        self.assertIn("c_multi_overlap_over_capacity_three_records", failed)
        self.assertNotIn("c_exact_capacity_plus_one", failed, "a single record is unaffected")
        self.assertNotIn("g_exact_capacity_fit", failed)


if __name__ == "__main__":
    unittest.main()
