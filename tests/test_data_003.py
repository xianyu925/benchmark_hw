"""Regression tests for data-003: customer master-data reconciliation."""
import json
import unittest

from _b_helpers import checks_by_id, read_json, run_checker, workspace_copy


class Data003Tests(unittest.TestCase):
    TASK_ID = "data-003"

    def assert_ok(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)

    def test_01_reference_passes(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            self.assert_ok(run_checker(workspace, task))

    def test_02_reordered_clusters_and_compact_json_are_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            for name in ("clusters.json", "rejected.json"):
                value = read_json(workspace / name)
                value.reverse()
                (workspace / name).write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_counterexample_missing_transitive_member_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            clusters = read_json(workspace / "clusters.json")
            row = next(r for r in clusters if r["cluster_id"] == "R5")
            row["member_ids"].remove("R15")
            (workspace / "clusters.json").write_text(json.dumps(clusters), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["clusters"]["passed"])

    def test_04_counterexample_deleted_record_in_group_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            clusters = read_json(workspace / "clusters.json")
            row = next(r for r in clusters if r["cluster_id"] == "R2")
            row["member_ids"] = sorted(row["member_ids"] + ["R8"])
            (workspace / "clusters.json").write_text(json.dumps(clusters), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["clusters"]["passed"])

    def test_05_malformed_or_missing_output_is_a_normal_failure(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "rejected.json").unlink()
            self.assert_rejected(run_checker(workspace, task))
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "clusters.json").write_text("not json", encoding="utf-8")
            self.assert_rejected(run_checker(workspace, task))

    def test_06_readonly_input_damage_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with (workspace / "config.json").open("a", encoding="utf-8") as stream:
                stream.write("\n")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["clusters"]["passed"])
            self.assertFalse(checks["readonly_inputs"]["passed"])


if __name__ == "__main__":
    unittest.main()
