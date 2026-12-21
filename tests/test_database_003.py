"""Regression tests for database-003: order lifecycle SQLite triggers."""
import contextlib
import re
import shutil
import sqlite3
import unittest

from _b_helpers import checks_by_id, run_checker, workspace_copy


class Database003Tests(unittest.TestCase):
    TASK_ID = "database-003"

    def assert_ok(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)

    def test_01_reference_passes(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            self.assert_ok(run_checker(workspace, task))

    def test_02_renamed_triggers_are_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            sql = (workspace / "inventory.sql").read_text(encoding="utf-8")
            sql = re.sub(r"CREATE TRIGGER ([a-z_]+)", r"CREATE TRIGGER alt_\1", sql)
            (workspace / "inventory.sql").write_text(sql, encoding="utf-8")
            (workspace / "inventory.sqlite").unlink()
            shutil.copyfile(task / "input" / "inventory.sqlite", workspace / "inventory.sqlite")
            with contextlib.closing(sqlite3.connect(workspace / "inventory.sqlite")) as conn:
                conn.executescript(sql)
            self.assert_ok(run_checker(workspace, task))

    def test_03_counterexample_dropped_delete_guard_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with contextlib.closing(sqlite3.connect(workspace / "inventory.sqlite")) as conn:
                conn.execute("DROP TRIGGER orders_forbid_delete")
                conn.commit()
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["applied_database"]["passed"])
            self.assertTrue(checks_by_id(result)["script_replay"]["passed"])

    def test_04_counterexample_dropped_fulfilment_trigger_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with contextlib.closing(sqlite3.connect(workspace / "inventory.sqlite")) as conn:
                conn.execute("DROP TRIGGER orders_after_fulfil")
                conn.commit()
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["applied_database"]["passed"])

    def test_05_untouched_database_is_rejected(self):
        with workspace_copy(self.TASK_ID) as (task, workspace):
            self.assert_rejected(run_checker(workspace, task))

    def test_06_missing_script_is_a_normal_partial_failure(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "inventory.sql").unlink()
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["applied_database"]["passed"])
            self.assertFalse(checks["script_replay"]["passed"])


if __name__ == "__main__":
    unittest.main()
