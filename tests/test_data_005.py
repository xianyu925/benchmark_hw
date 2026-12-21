"""Regression tests for data-005: temperature series cleaning and interpolation."""
import json
import unittest

from _b_helpers import checks_by_id, read_json, run_checker, workspace_copy


class Data005Tests(unittest.TestCase):
    TASK_ID = "data-005"

    def assert_ok(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)

    def test_01_reference_passes(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            self.assert_ok(run_checker(workspace, task))

    def test_02_reordered_series_and_anomalies_are_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            for name in ("series.json", "anomalies.json"):
                value = read_json(workspace / name)
                value.reverse()
                (workspace / name).write_text(json.dumps(value, ensure_ascii=False, indent=4), encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_counterexample_wrong_interpolation_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            rows = read_json(workspace / "series.json")
            row = next(r for r in rows if r["sensor_id"] == "S1" and r["slot"] == "2026-04-01T04:00:00Z")
            row["value"] = "24.01"
            (workspace / "series.json").write_text(json.dumps(rows), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["series"]["passed"])

    def test_04_counterexample_stale_revision_is_not_selected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            rows = read_json(workspace / "anomalies.json")
            rows = [r for r in rows if r["reading_id"] != "R11"]
            (workspace / "anomalies.json").write_text(json.dumps(rows), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["anomalies"]["passed"])

    def test_05_malformed_or_missing_output_is_a_normal_failure(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "series.json").unlink()
            self.assert_rejected(run_checker(workspace, task))
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "series.json").write_text("{}", encoding="utf-8")
            self.assert_rejected(run_checker(workspace, task))

    def test_06_readonly_input_damage_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with (workspace / "readings.csv").open("a", encoding="utf-8") as stream:
                stream.write("\n")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["series"]["passed"])
            self.assertFalse(checks["readonly_inputs"]["passed"])


if __name__ == "__main__":
    unittest.main()
