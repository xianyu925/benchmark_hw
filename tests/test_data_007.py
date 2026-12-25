"""Regression tests for data-007: exact cold-chain truck loading."""
import json
import unittest

from _b_helpers import checks_by_id, read_json, run_checker, workspace_copy


class Data007Tests(unittest.TestCase):
    TASK_ID = "data-007"

    def assert_ok(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)

    def test_01_reference_passes(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            self.assert_ok(run_checker(workspace, task))

    def test_02_reordered_plan_and_workload_order_are_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            plan = read_json(workspace / "plan.json")
            plan["assignments"].reverse()
            for row in plan["assignments"]:
                row["order_ids"].reverse()
            (workspace / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, separators=(",", ":")),
                                                encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_counterexample_wrong_optimal_cost_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            plan = read_json(workspace / "plan.json")
            plan["total_cost_cents"] -= 1
            (workspace / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["feasible_plan"]["passed"])
            self.assertFalse(checks["optimal_cost"]["passed"])

    def test_04_counterexample_duplicate_or_missing_order_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            plan = read_json(workspace / "plan.json")
            plan["assignments"][0]["order_ids"].pop()
            (workspace / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["feasible_plan"]["passed"])

    def test_05_malformed_or_missing_output_is_a_normal_failure(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "plan.json").unlink()
            self.assert_rejected(run_checker(workspace, task))
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "plan.json").write_text("not-json", encoding="utf-8")
            self.assert_rejected(run_checker(workspace, task))

    def test_06_readonly_input_damage_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with (workspace / "orders.json").open("a", encoding="utf-8") as stream:
                stream.write("\n")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["feasible_plan"]["passed"])
            self.assertFalse(checks["readonly_inputs"]["passed"])


if __name__ == "__main__":
    unittest.main()
