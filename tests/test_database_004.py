"""Regression tests for database-004: cold-event archive and read-only retention."""
import contextlib
import json
import sqlite3
import unittest

from _b_helpers import checks_by_id, read_json, run_checker, workspace_copy


class Database004Tests(unittest.TestCase):
    TASK_ID = "database-004"

    def assert_ok(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)

    def test_01_reference_passes(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            self.assert_ok(run_checker(workspace, task))

    def test_02_independent_datetime_predicate_is_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            sql = (workspace / "archive.sql").read_text(encoding="utf-8")
            sql = sql.replace("julianday(occurred_at) < julianday('2026-01-01T00:00:00Z')",
                              "datetime(occurred_at) < datetime('2026-01-01T00:00:00Z')")
            (workspace / "archive.sql").write_text(sql, encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_counterexample_missing_readonly_trigger_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with contextlib.closing(sqlite3.connect(workspace / "archive.sqlite")) as conn:
                conn.execute("DROP TRIGGER events_archive_no_update")
                conn.commit()
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertFalse(checks["applied_archive"]["passed"])
            self.assertTrue(checks["script_replay"]["passed"])

    def test_04_counterexample_wrong_batch_statistics_report_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            report = read_json(workspace / "report.json")
            report["archived_notes"] = 5
            (workspace / "report.json").write_text(json.dumps(report), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["applied_archive"]["passed"])
            self.assertFalse(checks["report"]["passed"])

    def test_05_untouched_database_is_rejected(self):
        with workspace_copy(self.TASK_ID) as (task, workspace):
            self.assert_rejected(run_checker(workspace, task))

    def test_06_missing_script_or_report_is_a_normal_partial_failure(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "archive.sql").unlink()
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertTrue(checks_by_id(result)["applied_archive"]["passed"])
            self.assertFalse(checks_by_id(result)["script_replay"]["passed"])
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "report.json").unlink()
            self.assert_rejected(run_checker(workspace, task))


if __name__ == "__main__":
    unittest.main()
