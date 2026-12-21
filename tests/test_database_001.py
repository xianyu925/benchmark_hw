"""Regression tests for database-001: legacy order database migration."""
import contextlib
import sqlite3
import unittest

from _b_helpers import checks_by_id, run_checker, workspace_copy


ALT_SQL = """PRAGMA foreign_keys=ON;
CREATE TABLE customers(id INTEGER NOT NULL PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL, phone TEXT);
CREATE TABLE orders(order_id TEXT NOT NULL PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES customers(id), ordered_at TEXT NOT NULL, currency TEXT NOT NULL CHECK(currency IN ('CNY','USD')), status TEXT NOT NULL CHECK(status IN ('open','paid','cancelled')), total_cents INTEGER NOT NULL CHECK(total_cents >= 0));
CREATE TABLE order_items(order_id TEXT NOT NULL REFERENCES orders(order_id), line_no INTEGER NOT NULL CHECK(line_no > 0), sku TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity > 0), unit_price_cents INTEGER NOT NULL CHECK(unit_price_cents >= 0), PRIMARY KEY(order_id, line_no));
CREATE TABLE customer_id_map(old_id INTEGER NOT NULL PRIMARY KEY, new_id INTEGER NOT NULL REFERENCES customers(id));
INSERT INTO customers(id,email,name,phone)
SELECT c.customer_id, lower(trim(c.email)), trim(c.full_name),
       CASE WHEN c.phone IS NULL THEN NULL ELSE trim(c.phone) END
FROM legacy_customers c
WHERE c.customer_id = (SELECT MIN(x.customer_id) FROM legacy_customers x WHERE lower(trim(x.email)) = lower(trim(c.email)));
INSERT INTO orders(order_id,customer_id,ordered_at,currency,status,total_cents)
SELECT o.order_id, c.id, replace(datetime(o.ordered_at),' ','T') || 'Z', o.currency, o.status,
       COALESCE((SELECT SUM(i.quantity * i.unit_price_cents) FROM legacy_items i WHERE i.order_id=o.order_id),0)
FROM legacy_orders o JOIN customers c ON c.email = lower(trim(o.customer_email));
INSERT INTO order_items SELECT order_id,line_no,sku,quantity,unit_price_cents FROM legacy_items;
INSERT INTO customer_id_map(old_id,new_id)
SELECT lc.customer_id, c.id FROM legacy_customers lc JOIN customers c ON c.email = lower(trim(lc.email));
DROP TABLE legacy_items;
DROP TABLE legacy_orders;
DROP TABLE legacy_customers;
"""


class Database001Tests(unittest.TestCase):
    TASK_ID = "database-001"

    def assert_ok(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)

    def test_01_reference_passes(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            self.assert_ok(run_checker(workspace, task))

    def test_02_independent_sql_variant_is_accepted(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "migration.sql").write_text(ALT_SQL, encoding="utf-8")
            self.assert_ok(run_checker(workspace, task))

    def test_03_untouched_legacy_database_is_rejected(self):
        with workspace_copy(self.TASK_ID) as (task, workspace):
            self.assert_rejected(run_checker(workspace, task))

    def test_04_counterexample_trusting_stale_cached_total_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            with contextlib.closing(sqlite3.connect(workspace / "legacy.sqlite")) as conn:
                conn.execute("UPDATE orders SET total_cents=9999 WHERE order_id='O-1001'")
                conn.commit()
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertFalse(checks_by_id(result)["migrated_data"]["passed"])

    def test_05_script_that_fails_on_fresh_database_is_rejected(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "migration.sql").write_text("SELECT 1;", encoding="utf-8")
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            checks = checks_by_id(result)
            self.assertTrue(checks["schema"]["passed"])
            self.assertTrue(checks["migrated_data"]["passed"])
            self.assertFalse(checks["migration_replay"]["passed"])

    def test_06_missing_script_or_database_is_a_normal_failure(self):
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "migration.sql").unlink()
            self.assert_rejected(run_checker(workspace, task))
        with workspace_copy(self.TASK_ID, with_reference=True) as (task, workspace):
            (workspace / "legacy.sqlite").unlink()
            result = run_checker(workspace, task)
            self.assert_rejected(result)
            self.assertTrue(checks_by_id(result)["migration_replay"]["passed"])


if __name__ == "__main__":
    unittest.main()
