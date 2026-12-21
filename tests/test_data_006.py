"""Regression tests for data-006: subscription daily revenue recognition."""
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

    def test_02_reordered_contracts_and_reformatted_json_are_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            revenue = read_json(workspace / "revenue.json")
            revenue["contracts"].reverse()
            (workspace / "revenue.json").write_text(json.dumps(revenue, ensure_ascii=False, indent=4), encoding="utf-8")
            anomalies = read_json(workspace / "anomalies.json")
            anomalies.reverse()
            (workspace / "anomalies.json").write_text(json.dumps(anomalies, ensure_ascii=False), encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_counterexample_truncated_proration_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            revenue = read_json(workspace / "revenue.json")
            row = next(r for r in revenue["contracts"] if r["contract_id"] == "C2")
            row["amount_cents"] = 7225
            (workspace / "revenue.json").write_text(json.dumps(revenue), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["revenue"]["passed"])

    def test_04_counterexample_void_contract_included_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            revenue = read_json(workspace / "revenue.json")
            revenue["contracts"].append({"contract_id": "C5", "customer_id": "U5",
                                         "active_days": 31, "amount_cents": 9999})
            revenue["total_cents"] += 9999
            (workspace / "revenue.json").write_text(json.dumps(revenue), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["revenue"]["passed"])

    def test_05_malformed_or_missing_output_is_a_normal_failure(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "revenue.json").unlink()
            self.assert_rejected(run_checker(workspace, task))
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "revenue.json").write_text("[]", encoding="utf-8")
            self.assert_rejected(run_checker(workspace, task))

    def test_06_readonly_input_damage_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with (workspace / "settings.json").open("a", encoding="utf-8") as stream:
                stream.write("\n")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["revenue"]["passed"])
            self.assertFalse(checks["readonly_inputs"]["passed"])


if __name__ == "__main__":
    unittest.main()
