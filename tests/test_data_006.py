"""Regression tests for data-006: conflict-aware cloud capacity optimization."""
import json
import unittest

from _b_helpers import checks_by_id, read_json, run_checker, workspace_copy


class Data006Tests(unittest.TestCase):
    TASK_ID = "data-006"

    def assert_ok(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)

    def test_01_reference_passes(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            self.assert_ok(run_checker(workspace, task))

    def test_02_reordered_placement_and_workload_order_are_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            plan = read_json(workspace / "placement.json")
            plan["assignments"].reverse()
            for row in plan["assignments"]:
                row["workload_ids"].reverse()
            (workspace / "placement.json").write_text(json.dumps(plan, ensure_ascii=False, separators=(",", ":")),
                                                    encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_counterexample_anti_affinity_violation_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            plan = read_json(workspace / "placement.json")
            source = next(row for row in plan["assignments"] if "W26" in row["workload_ids"])
            target = next(row for row in plan["assignments"] if "W28" in row["workload_ids"])
            source["workload_ids"].remove("W26")
            target["workload_ids"].append("W26")
            if not source["workload_ids"]:
                plan["assignments"].remove(source)
            (workspace / "placement.json").write_text(json.dumps(plan), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["feasible_placement"]["passed"])

    def test_04_counterexample_suboptimal_cost_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            plan = read_json(workspace / "placement.json")
            plan["total_cost_cents"] += 1
            (workspace / "placement.json").write_text(json.dumps(plan), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["feasible_placement"]["passed"])
            self.assertFalse(checks["optimal_cost"]["passed"])

    def test_05_malformed_or_missing_output_is_a_normal_failure(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "placement.json").unlink()
            self.assert_rejected(run_checker(workspace, task))
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "placement.json").write_text("not-json", encoding="utf-8")
            self.assert_rejected(run_checker(workspace, task))

    def test_06_readonly_input_damage_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with (workspace / "workloads.json").open("a", encoding="utf-8") as stream:
                stream.write("\n")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["feasible_placement"]["passed"])
            self.assertFalse(checks["readonly_inputs"]["passed"])


if __name__ == "__main__":
    unittest.main()
