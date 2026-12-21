"""Regression tests for database-005: SCD Type 2 history SQL."""
import contextlib
import sqlite3
import unittest

from _b_helpers import checks_by_id, run_checker, workspace_copy

ALT_SQL = """DROP TABLE IF EXISTS customer_history;
CREATE TABLE customer_history(
  customer_id TEXT NOT NULL, valid_from TEXT NOT NULL, valid_to TEXT,
  name TEXT NOT NULL, tier TEXT NOT NULL, region TEXT NOT NULL,
  is_current INTEGER NOT NULL CHECK(is_current IN (0,1)),
  PRIMARY KEY(customer_id,valid_from)
);
WITH tagged AS (
  SELECT s.*, CASE
    WHEN LAG(name) OVER (PARTITION BY customer_id ORDER BY snapshot_date) IS NULL THEN 1
    WHEN name IS NOT LAG(name) OVER (PARTITION BY customer_id ORDER BY snapshot_date) THEN 1
    WHEN tier IS NOT LAG(tier) OVER (PARTITION BY customer_id ORDER BY snapshot_date) THEN 1
    WHEN region IS NOT LAG(region) OVER (PARTITION BY customer_id ORDER BY snapshot_date) THEN 1
    ELSE 0 END AS changed
  FROM customer_snapshots s
), numbered AS (
  SELECT *, SUM(changed) OVER (PARTITION BY customer_id ORDER BY snapshot_date ROWS UNBOUNDED PRECEDING) AS grp
  FROM tagged
), versions AS (
  SELECT customer_id, MIN(snapshot_date) AS valid_from, name, tier, region, grp
  FROM numbered GROUP BY customer_id, grp, name, tier, region
)
INSERT INTO customer_history(customer_id,valid_from,valid_to,name,tier,region,is_current)
SELECT customer_id, valid_from,
       LEAD(valid_from) OVER (PARTITION BY customer_id ORDER BY valid_from),
       name, tier, region,
       CASE WHEN LEAD(valid_from) OVER (PARTITION BY customer_id ORDER BY valid_from) IS NULL THEN 1 ELSE 0 END
FROM versions ORDER BY customer_id, valid_from;
"""


class Database005Tests(unittest.TestCase):
    TASK_ID = "database-005"

    def assert_ok(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)

    def test_01_reference_passes(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            self.assert_ok(run_checker(workspace, task))

    def test_02_independent_lead_variant_is_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "history.sql").write_text(ALT_SQL, encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_counterexample_wrong_current_flags_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with contextlib.closing(sqlite3.connect(workspace / "snapshots.sqlite")) as conn:
                conn.execute("UPDATE customer_history SET is_current=1")
                conn.commit()
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertFalse(checks["workspace_history"]["passed"])
            self.assertTrue(checks["script_replay"]["passed"])

    def test_04_counterexample_ignoring_region_changes_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            sql = (workspace / "history.sql").read_text(encoding="utf-8")
            self.assertIn("OR region IS NOT previous_region", sql)
            sql = sql.replace("OR region IS NOT previous_region", "").replace(
                "GROUP BY customer_id, version_number, name, tier, region",
                "GROUP BY customer_id, version_number",
            )
            (workspace / "history.sql").write_text(sql, encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["workspace_history"]["passed"])
            self.assertFalse(checks["script_replay"]["passed"])
            self.assertFalse(checks["hidden_snapshots"]["passed"])

    def test_05_untouched_snapshot_database_is_rejected(self):
        with workspace_copy(self.TASK_ID) as (task, workspace):
            self.assert_rejected(run_checker(workspace, task))

    def test_06_missing_script_or_history_table_is_a_normal_failure(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "history.sql").unlink()
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertTrue(checks_by_id(result)["workspace_history"]["passed"])
            self.assertFalse(checks_by_id(result)["script_replay"]["passed"])
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "snapshots.sqlite").unlink()
            self.assert_rejected(run_checker(workspace, task))


if __name__ == "__main__":
    unittest.main()
