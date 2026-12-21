"""Regression tests for database-002: SQLite payment allocation report."""
import unittest

from _b_helpers import checks_by_id, run_checker, workspace_copy

ALT_SQL = """WITH pools AS (
  SELECT customer_id, SUM(amount_cents) AS paid_pool
  FROM payments WHERE paid_date <= '2026-03-31' GROUP BY customer_id
), ranked AS (
  SELECT i.*,
    COALESCE((SELECT SUM(x.amount_cents) FROM invoices x
       WHERE x.customer_id=i.customer_id AND x.issued_date <= '2026-03-31'
         AND (x.due_date < i.due_date OR (x.due_date=i.due_date AND x.invoice_id<i.invoice_id))),0) AS prior
  FROM invoices i WHERE i.issued_date <= '2026-03-31'
), calc AS (
  SELECT ranked.*,
    MAX(0, MIN(amount_cents, COALESCE((SELECT paid_pool FROM pools p WHERE p.customer_id=ranked.customer_id),0)-prior)) AS paid_cents
  FROM ranked
)
SELECT customer_id, invoice_id, amount_cents, paid_cents,
       amount_cents-paid_cents AS outstanding_cents,
       CASE WHEN paid_cents=amount_cents THEN 'paid' WHEN paid_cents>0 THEN 'partial' ELSE 'open' END AS status,
       CASE WHEN paid_cents<amount_cents THEN MAX(0, CAST(julianday('2026-03-31')-julianday(due_date) AS INTEGER)) ELSE 0 END AS overdue_days
FROM calc ORDER BY customer_id, invoice_id;
"""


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

    def test_02_independent_correlated_subquery_sql_is_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "report.sql").write_text(ALT_SQL, encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_counterexample_allocating_by_invoice_id_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            sql = (workspace / "report.sql").read_text(encoding="utf-8")
            sql = sql.replace("ORDER BY i.due_date, i.invoice_id", "ORDER BY i.invoice_id, i.due_date")
            (workspace / "report.sql").write_text(sql, encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["visible_report"]["passed"])

    def test_04_counterexample_ignoring_issue_date_cutoff_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            sql = (workspace / "report.sql").read_text(encoding="utf-8")
            sql = sql.replace("WHERE i.issued_date <= '2026-03-31'", "WHERE 1=1")
            (workspace / "report.sql").write_text(sql, encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["visible_report"]["passed"])

    def test_05_counterexample_visible_hardcode_fails_hidden_fixtures(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            hardcoded = """WITH v(customer_id,invoice_id,amount_cents,paid_cents,outstanding_cents,status,overdue_days) AS (
VALUES ('C1','I-101',10000,10000,0,'paid',0),('C1','I-102',5000,2000,3000,'partial',44),
('C2','I-103',7000,5100,1900,'partial',31),('C2','I-107',1000,1000,0,'paid',0),
('C3','I-104',3000,1000,2000,'partial',0),('C4','I-106',4000,4000,0,'paid',0))
SELECT * FROM v ORDER BY customer_id,invoice_id;"""
            (workspace / "report.sql").write_text(hardcoded, encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["visible_report"]["passed"])
            self.assertFalse(checks["hidden_sql_semantics"]["passed"])

    def test_06_missing_sql_or_changed_database_is_rejected(self):
        with workspace_copy(self.TASK_ID) as (task, workspace):
            self.assert_rejected(run_checker(workspace, task))
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with (workspace / "billing.sqlite").open("ab") as stream:
                stream.write(b"x")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertTrue(checks_by_id(result)["visible_report"]["passed"])
            self.assertFalse(checks_by_id(result)["readonly_inputs"]["passed"])


if __name__ == "__main__":
    unittest.main()
