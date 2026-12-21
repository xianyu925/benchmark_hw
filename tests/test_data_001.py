"""Regression tests for data-001: multi-currency procurement reconciliation."""
import copy
import unittest

from _b_helpers import checks_by_id, read_json, workspace_copy, write_json
from _b_helpers import run_checker


class Data001Tests(unittest.TestCase):
    TASK_ID = "data-001"

    def assert_ok(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)
        self.assertTrue(any(c["kind"] == "goal" for c in result["checks"]))
        self.assertTrue(any(c["kind"] == "constraint" for c in result["checks"]))

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)

    def test_01_reference_passes(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            self.assert_ok(run_checker(workspace, task))

    def test_02_reordered_arrays_and_reformatted_json_are_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            for name in ("ledger.json", "anomalies.json"):
                value = read_json(workspace / name)
                value.reverse()
                (workspace / name).write_text(__import__("json").dumps(value, ensure_ascii=False, indent=4), encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_untouched_inputs_are_rejected_without_checker_error(self):
        with workspace_copy(self.TASK_ID) as (task, workspace):
            self.assert_rejected(run_checker(workspace, task))

    def test_04_counterexample_using_superseded_return_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            ledger = read_json(workspace / "ledger.json")
            row = next(r for r in ledger if r["order_id"] == "P1001")
            row.update(returned_pcs=2, net_pcs=18, amount_cny="341.28")
            write_json(workspace / "ledger.json", ledger)
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["ledger"]["passed"])

    def test_05_malformed_or_missing_output_is_a_normal_failure(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "summary.json").unlink()
            self.assert_rejected(run_checker(workspace, task))
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "ledger.json").write_text("{broken", encoding="utf-8")
            self.assert_rejected(run_checker(workspace, task))

    def test_06_readonly_input_damage_is_not_hidden_by_correct_ledger(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with (workspace / "orders.csv").open("a", encoding="utf-8") as stream:
                stream.write("\n")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["ledger"]["passed"])
            self.assertFalse(checks["readonly_inputs"]["passed"])


if __name__ == "__main__":
    unittest.main()
