"""Regression tests for data-004: timezone-aware conversion attribution."""
import json
import unittest

from _b_helpers import checks_by_id, read_json, run_checker, workspace_copy


class Data004Tests(unittest.TestCase):
    TASK_ID = "data-004"

    def assert_ok(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)

    def test_01_reference_passes(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            self.assert_ok(run_checker(workspace, task))

    def test_02_reordered_outputs_and_compact_json_are_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            for name in ("attributed.json", "quarantine.json"):
                value = read_json(workspace / name)
                value.reverse()
                (workspace / name).write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_counterexample_later_but_expired_click_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            rows = read_json(workspace / "attributed.json")
            row = next(r for r in rows if r["conversion_id"] == "C02")
            row.update(channel="search", campaign="spring", touch_event_id="T05", kind="click")
            (workspace / "attributed.json").write_text(json.dumps(rows), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["attributed"]["passed"])

    def test_04_counterexample_duplicate_touch_is_not_silently_ignored(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            rows = read_json(workspace / "quarantine.json")
            rows = [r for r in rows if r["reason"] != "duplicate_event_id"]
            (workspace / "quarantine.json").write_text(json.dumps(rows), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["quarantine"]["passed"])

    def test_05_malformed_or_missing_output_is_a_normal_failure(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "attributed.json").unlink()
            self.assert_rejected(run_checker(workspace, task))
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "quarantine.json").write_text("not-json", encoding="utf-8")
            self.assert_rejected(run_checker(workspace, task))

    def test_06_readonly_input_damage_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with (workspace / "config.json").open("a", encoding="utf-8") as stream:
                stream.write("\n")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["attributed"]["passed"])
            self.assertFalse(checks["readonly_inputs"]["passed"])


if __name__ == "__main__":
    unittest.main()
