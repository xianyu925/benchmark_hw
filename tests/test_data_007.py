"""Regression tests for data-007: ISBN validation and library aggregation."""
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

    def test_02_reordered_inventory_and_anomalies_are_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            for name in ("inventory.json", "anomalies.json"):
                value = read_json(workspace / name)
                value.reverse()
                (workspace / name).write_text(json.dumps(value, ensure_ascii=False, indent=4), encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_counterexample_wrong_checksum_acceptance_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            anomalies = read_json(workspace / "anomalies.json")
            anomalies = [r for r in anomalies if r["holding_id"] != "H005"]
            (workspace / "anomalies.json").write_text(json.dumps(anomalies), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["anomalies"]["passed"])

    def test_04_counterexample_wrong_representative_or_total_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            inventory = read_json(workspace / "inventory.json")
            row = next(r for r in inventory if r["isbn13"] == "9780306406157")
            row["total_copies"] = 7
            (workspace / "inventory.json").write_text(json.dumps(inventory), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["inventory"]["passed"])

    def test_05_malformed_or_missing_output_is_a_normal_failure(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "anomalies.json").unlink()
            self.assert_rejected(run_checker(workspace, task))
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "inventory.json").write_text("not-json", encoding="utf-8")
            self.assert_rejected(run_checker(workspace, task))

    def test_06_readonly_input_damage_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with (workspace / "catalog.csv").open("a", encoding="utf-8") as stream:
                stream.write("\n")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["inventory"]["passed"])
            self.assertFalse(checks["readonly_inputs"]["passed"])


if __name__ == "__main__":
    unittest.main()
