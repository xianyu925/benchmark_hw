import contextlib
import sqlite3
import tempfile
from pathlib import Path

from bench.checks import check, inputs_unchanged

AS_OF = "2026-03-31"
COLUMNS = ["customer_id", "invoice_id", "amount_cents", "paid_cents", "outstanding_cents", "status", "overdue_days"]
SCHEMA = """
PRAGMA foreign_keys=ON;
CREATE TABLE customers(customer_id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE invoices(
  invoice_id TEXT PRIMARY KEY,
  customer_id TEXT NOT NULL REFERENCES customers(customer_id),
  issued_date TEXT NOT NULL, due_date TEXT NOT NULL,
  amount_cents INTEGER NOT NULL CHECK(amount_cents > 0)
);
CREATE TABLE payments(
  payment_id TEXT PRIMARY KEY,
  customer_id TEXT NOT NULL REFERENCES customers(customer_id),
  paid_date TEXT NOT NULL, amount_cents INTEGER NOT NULL CHECK(amount_cents > 0)
);
"""


def ordinary_days(start, end):
    from datetime import date
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def oracle(customers, invoices, payments):
    pool = {}
    for _, customer_id, paid_date, amount in payments:
        if paid_date <= AS_OF:
            pool[customer_id] = pool.get(customer_id, 0) + amount
    eligible = {}
    for invoice_id, customer_id, issued_date, due_date, amount in invoices:
        if issued_date <= AS_OF:
            eligible.setdefault(customer_id, []).append((due_date, invoice_id, amount))
    result = []
    for customer_id in sorted(eligible):
        remaining = pool.get(customer_id, 0)
        for due_date, invoice_id, amount in sorted(eligible[customer_id]):
            paid = min(amount, remaining)
            remaining -= paid
            outstanding = amount - paid
            status = "paid" if outstanding == 0 else ("partial" if paid > 0 else "open")
            overdue = max(0, ordinary_days(due_date, AS_OF)) if outstanding > 0 else 0
            result.append((customer_id, invoice_id, amount, paid, outstanding, status, overdue))
    result.sort(key=lambda row: (row[0], row[1]))
    return result


def make_database(path, customers, invoices, payments):
    with contextlib.closing(sqlite3.connect(path)) as conn:
        conn.executescript(SCHEMA)
        conn.executemany("INSERT INTO customers VALUES(?,?)", customers)
        conn.executemany("INSERT INTO invoices VALUES(?,?,?,?,?)", invoices)
        conn.executemany("INSERT INTO payments VALUES(?,?,?,?)", payments)
        conn.commit()
    return oracle(customers, invoices, payments)


def run_query(sql, path, want):
    if not isinstance(sql, str) or not sql.strip():
        return False, "report.sql is empty"
    try:
        with contextlib.closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as conn:
            conn.execute("PRAGMA query_only=ON")
            cursor = conn.execute(sql)
            names = [column[0].lower() for column in cursor.description or []]
            rows = [tuple(row) for row in cursor.fetchall()]
        if names != COLUMNS:
            return False, "wrong columns: " + repr(names)
        if rows != want:
            return False, "rows differ from the independent oracle"
        return True, ""
    except sqlite3.Error as exc:
        return False, type(exc).__name__ + ": " + str(exc)


def evaluate(workspace, task_dir):
    report_path = workspace / "report.sql"
    try:
        sql = report_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        sql = ""
    visible_ok, visible_error = False, "missing report.sql"
    hidden_ok = True
    errors = []
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        original = tmp / "visible.sqlite"
        # Rebuild the visible fixture from trusted task input solely for isolated testing.
        try:
            with contextlib.closing(sqlite3.connect(f"file:{task_dir / 'input' / 'billing.sqlite'}?mode=ro", uri=True)) as source:
                with contextlib.closing(sqlite3.connect(original)) as dest:
                    source.backup(dest)
            with contextlib.closing(sqlite3.connect(original)) as conn:
                customers = conn.execute("SELECT * FROM customers ORDER BY customer_id").fetchall()
                invoices = conn.execute("SELECT * FROM invoices ORDER BY invoice_id").fetchall()
                payments = conn.execute("SELECT * FROM payments ORDER BY payment_id").fetchall()
            visible_want = oracle(customers, invoices, payments)
            visible_ok, visible_error = run_query(sql, original, visible_want)
        except (sqlite3.Error, OSError, ValueError) as exc:
            visible_error = "fixture error: " + str(exc)

        fixtures = [
            (
                "tie_order_and_overflow",
                [("C1", "Tie Customer")],
                [("INV-C", "C1", "2026-01-01", "2026-02-01", 80),
                 ("INV-B", "C1", "2026-01-03", "2026-02-01", 150),
                 ("INV-A", "C1", "2026-01-02", "2026-02-01", 100),
                 ("INV-D", "C1", "2026-01-04", "2026-02-02", 100)],
                [("PAY-1", "C1", "2026-02-20", 190)],
            ),
            (
                "prepay_future_items_and_no_invoice_customer",
                [("X", "Prepaid"), ("Y", "Future"), ("Z", "No Invoice")],
                [("IX-1", "X", "2026-03-01", "2026-04-10", 500),
                 ("IY-1", "Y", "2026-03-01", "2026-02-01", 1000),
                 ("IY-2", "Y", "2026-04-01", "2026-04-02", 500)],
                [("PX-1", "X", "2026-03-05", 300), ("PX-2", "X", "2026-04-01", 1000),
                 ("PY-1", "Y", "2026-03-01", 1000), ("PY-2", "Y", "2026-04-02", 500),
                 ("PZ-1", "Z", "2026-03-01", 999)],
            ),
            (
                "date_boundaries_and_old_open",
                [("A", "Boundary")],
                [("IA-0", "A", "2026-01-01", "2026-01-10", 400),
                 ("IA-1", "A", "2026-03-31", "2026-03-31", 300),
                 ("IA-2", "A", "2026-04-01", "2026-04-01", 900)],
                [("PA-1", "A", "2026-03-31", 300)],
            ),
        ]
        for name, customers, invoices, payments in fixtures:
            path = tmp / (name + ".sqlite")
            want = make_database(path, customers, invoices, payments)
            ok, error = run_query(sql, path, want)
            if not ok:
                hidden_ok = False
                errors.append(name + ": " + error)
    return [
        check("query_contract", visible_ok or "wrong columns" not in visible_error, "report.sql 可只读执行且返回指定七列"),
        check("visible_report", visible_ok, "可见账单库的回款池核销、状态与逾期天数正确" + ("" if visible_ok else "：" + visible_error)),
        check("hidden_sql_semantics", hidden_ok, "通用 SQL 在到期并列、预付、未来日期与边界夹具上正确" +
              ("" if hidden_ok else "：" + "; ".join(errors))),
        check("readonly_inputs", inputs_unchanged(workspace, task_dir, ["billing.sqlite"]),
              "原始账单数据库保持原样", "constraint"),
    ]
