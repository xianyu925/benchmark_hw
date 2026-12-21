"""Regression tests for data-002: FIFO inventory accounting."""
import json
import unittest

from _b_helpers import checks_by_id, read_json, run_checker, workspace_copy


class Data002Tests(unittest.TestCase):
    TASK_ID = "data-002"

    def assert_ok(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)

    def test_01_reference_passes(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            self.assert_ok(run_checker(workspace, task))

    def test_02_reordered_output_arrays_are_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            for name in ("fulfilled_issues.json", "exceptions.json", "stock.json"):
                value = read_json(workspace / name)
                value.reverse()
                (workspace / name).write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_counterexample_wrong_fifo_allocation_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            issues = read_json(workspace / "fulfilled_issues.json")
            row = next(r for r in issues if r["issue_id"] == "I-201")
            row["allocations"][0]["qty"] = 4
            row["allocations"][1]["qty"] = 2
            (workspace / "fulfilled_issues.json").write_text(json.dumps(issues), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["fulfilled_issues"]["passed"])

    def test_04_counterexample_retroactive_issue_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            issues = read_json(workspace / "fulfilled_issues.json")
            issues.append({"issue_id": "I-204", "sku": "SKU-A", "warehouse": "WH-EAST",
                           "qty": 2, "cost_cents": 255,
                           "allocations": [{"receipt_id": "R-103", "qty": 1}, {"receipt_id": "R-108", "qty": 1}]})
            (workspace / "fulfilled_issues.json").write_text(json.dumps(issues), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["fulfilled_issues"]["passed"])

    def test_05_malformed_or_missing_output_is_a_normal_failure(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "stock.json").unlink()
            self.assert_rejected(run_checker(workspace, task))
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "exceptions.json").write_text('{"not":"a list"}', encoding="utf-8")
            self.assert_rejected(run_checker(workspace, task))

    def test_06_readonly_input_damage_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with (workspace / "receipts.csv").open("a", encoding="utf-8") as stream:
                stream.write("\n")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["fulfilled_issues"]["passed"])
            self.assertFalse(checks["readonly_inputs"]["passed"])


if __name__ == "__main__":
    unittest.main()
