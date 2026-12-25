"""Regression tests for database-002: single-statement trading optimization SQL."""
import contextlib
import sqlite3
import unittest

from _b_helpers import checks_by_id, run_checker, workspace_copy


class Database002Tests(unittest.TestCase):
    TASK_ID = "database-002"

    def assert_ok(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)

    def test_01_reference_passes(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            self.assert_ok(run_checker(workspace, task))

    def test_02_sql_comments_and_whitespace_are_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            sql = (workspace / "report.sql").read_text(encoding="utf-8")
            (workspace / "report.sql").write_text("-- independent formatting variant\n\n" + sql + "\n\n",
                                                  encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_counterexample_ignoring_cooldown_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            sql = (workspace / "report.sql").read_text(encoding="utf-8")
            needle = "p.rn - paths.last_rn > cfg.cooldown_days"
            self.assertIn(needle, sql)
            (workspace / "report.sql").write_text(sql.replace(needle, "1 = 1"), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["hidden_sql_semantics"]["passed"])

    def test_04_counterexample_ignoring_fee_or_plan_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            sql = (workspace / "report.sql").read_text(encoding="utf-8")
            needle = "ELSE p.price_cents - cfg.fee_cents"
            self.assertIn(needle, sql)
            (workspace / "report.sql").write_text(sql.replace(needle, "ELSE p.price_cents"), encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["visible_report"]["passed"])

    def test_05_missing_or_invalid_sql_is_a_normal_failure(self):
        with workspace_copy(self.TASK_ID) as (task, workspace):
            self.assert_rejected(run_checker(workspace, task))
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "report.sql").write_text("SELECT 1; SELECT 2;", encoding="utf-8")
            self.assert_rejected(run_checker(workspace, task))

    def test_06_hardcoded_visible_answer_or_changed_database_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            sql = (workspace / "report.sql").read_text(encoding="utf-8")
            with contextlib.closing(sqlite3.connect(f"file:{workspace / 'market.sqlite'}?mode=ro", uri=True)) as conn:
                rows = conn.execute(sql).fetchall()
            values = ",".join("('%s',%d,'%s','%s')" % row for row in rows)
            hardcoded = ("WITH v(symbol,max_profit_cents,buy_dates,sell_dates) AS (VALUES %s) "
                         "SELECT * FROM v ORDER BY symbol;" % values)
            (workspace / "report.sql").write_text(hardcoded, encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["visible_report"]["passed"])
            self.assertFalse(checks["hidden_sql_semantics"]["passed"])
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with (workspace / "market.sqlite").open("ab") as stream:
                stream.write(b"x")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertTrue(checks_by_id(result)["visible_report"]["passed"])
            self.assertFalse(checks_by_id(result)["readonly_inputs"]["passed"])


if __name__ == "__main__":
    unittest.main()
