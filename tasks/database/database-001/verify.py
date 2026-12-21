import contextlib
import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from bench.checks import check

COLUMNS = {
    "customers": {"id": "INTEGER", "email": "TEXT", "name": "TEXT", "phone": "TEXT"},
    "orders": {"order_id": "TEXT", "customer_id": "INTEGER", "ordered_at": "TEXT",
               "currency": "TEXT", "status": "TEXT", "total_cents": "INTEGER"},
    "order_items": {"order_id": "TEXT", "line_no": "INTEGER", "sku": "TEXT",
                    "quantity": "INTEGER", "unit_price_cents": "INTEGER"},
    "customer_id_map": {"old_id": "INTEGER", "new_id": "INTEGER"},
}
PRIMARY = {"customers": ["id"], "orders": ["order_id"], "order_items": ["order_id", "line_no"],
           "customer_id_map": ["old_id"]}
NOT_NULL = {
    "customers": {"id", "email", "name"},
    "orders": {"order_id", "customer_id", "ordered_at", "currency", "status", "total_cents"},
    "order_items": {"order_id", "line_no", "sku", "quantity", "unit_price_cents"},
    "customer_id_map": {"old_id", "new_id"},
}
FOREIGN = {
    "orders": {("customers", "customer_id", "id")},
    "order_items": {("orders", "order_id", "order_id")},
    "customer_id_map": {("customers", "new_id", "id")},
}


def rows(conn, sql):
    return [tuple(row) for row in conn.execute(sql).fetchall()]


def oracle(task_dir):
    with contextlib.closing(sqlite3.connect(f"file:{task_dir / 'input' / 'legacy.sqlite'}?mode=ro", uri=True)) as conn:
        old_customers = rows(conn, "SELECT customer_id, full_name, email, phone FROM legacy_customers ORDER BY customer_id")
        old_orders = rows(conn, "SELECT order_id, customer_email, ordered_at, currency, status FROM legacy_orders ORDER BY order_id")
        old_items = rows(conn, "SELECT order_id, line_no, sku, quantity, unit_price_cents FROM legacy_items ORDER BY order_id, line_no")
    groups = {}
    for customer_id, name, email, phone in old_customers:
        groups.setdefault(email.strip().lower(), []).append((customer_id, name, phone))
    customers, mapping = [], {}
    for email, members in groups.items():
        members.sort()
        new_id, name, phone = members[0]
        customers.append((new_id, email, name.strip(), None if phone is None else phone.strip()))
        for old_id, _, _ in members:
            mapping[old_id] = new_id
    email_to_id = {email: new_id for new_id, email, _, _ in customers}
    email_to_new = {}
    for customer_id, _, email, _ in old_customers:
        email_to_new[email.strip().lower()] = mapping[customer_id]
    totals = {}
    for order_id, _, _, quantity, price in old_items:
        totals[order_id] = totals.get(order_id, 0) + quantity * price
    orders = []
    for order_id, email, when, currency, status in old_orders:
        parsed = datetime.fromisoformat(when.replace("Z", "+00:00")).astimezone(timezone.utc)
        orders.append((order_id, email_to_new[email.strip().lower()], parsed.strftime("%Y-%m-%dT%H:%M:%SZ"),
                       currency, status, totals.get(order_id, 0)))
    return {
        "customers": sorted(customers),
        "orders": sorted(orders),
        "order_items": old_items,
        "customer_id_map": sorted(mapping.items()),
    }, email_to_id


def schema_state(conn):
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
              if not row[0].startswith("sqlite_")}
    if tables != set(COLUMNS):
        return {"tables": False}
    columns_ok = primary_ok = notnull_ok = foreign_ok = unique_ok = True
    for table, expected in COLUMNS.items():
        info = conn.execute("PRAGMA table_info(" + table + ")").fetchall()
        actual = {row[1]: (row[2] or "").upper() for row in info}
        columns_ok &= actual == expected
        primary_ok &= [row[1] for row in sorted(info, key=lambda row: row[5]) if row[5]] == PRIMARY[table]
        notnull_ok &= {row[1] for row in info if row[3]} == NOT_NULL[table]
    fk = {table: {(row[2], row[3], row[4]) for row in conn.execute("PRAGMA foreign_key_list(" + table + ")").fetchall()}
          for table in COLUMNS}
    foreign_ok = all(actual >= expected for actual, expected in ((fk[t], FOREIGN.get(t, set())) for t in COLUMNS))
    found_unique = False
    for index in conn.execute("PRAGMA index_list(customers)").fetchall():
        quoted = index[1].replace('"', '""')
        cols = [row[2] for row in conn.execute('PRAGMA index_info("' + quoted + '")').fetchall()]
        found_unique |= bool(index[2]) and not index[4] and cols == ["email"]
    unique_ok = found_unique
    return {"tables": True, "columns": columns_ok, "primary": primary_ok, "notnull": notnull_ok,
            "foreign": foreign_ok, "unique": unique_ok}


def data_state(conn):
    try:
        return {
            "customers": rows(conn, "SELECT id,email,name,phone FROM customers ORDER BY id"),
            "orders": rows(conn, "SELECT order_id,customer_id,ordered_at,currency,status,total_cents FROM orders ORDER BY order_id"),
            "order_items": rows(conn, "SELECT order_id,line_no,sku,quantity,unit_price_cents FROM order_items ORDER BY order_id,line_no"),
            "customer_id_map": rows(conn, "SELECT old_id,new_id FROM customer_id_map ORDER BY old_id"),
        }
    except sqlite3.Error:
        return None


def check_constraints(conn):
    def must_fail(sql, params):
        conn.execute("SAVEPOINT invalid_case")
        try:
            conn.execute(sql, params)
            return False
        except sqlite3.IntegrityError:
            return True
        finally:
            conn.execute("ROLLBACK TO invalid_case")
            conn.execute("RELEASE invalid_case")

    conn.execute("PRAGMA foreign_keys=ON")
    cases = [
        ("INSERT INTO customers(id,email,name,phone) VALUES(?,?,?,?)", (999, "alice@example.com", "dup", None)),
        ("INSERT INTO customers(id,email,name,phone) VALUES(?,?,?,?)", (998, "bob@example.com", "dup", None)),
        ("INSERT INTO orders(order_id,customer_id,ordered_at,currency,status,total_cents) VALUES(?,?,?,?,?,?)",
         ("BAD-O", 1, "2026-01-01T00:00:00Z", "EUR", "open", 1)),
        ("INSERT INTO orders(order_id,customer_id,ordered_at,currency,status,total_cents) VALUES(?,?,?,?,?,?)",
         ("BAD-O", 1, "2026-01-01T00:00:00Z", "CNY", "draft", 1)),
        ("INSERT INTO orders(order_id,customer_id,ordered_at,currency,status,total_cents) VALUES(?,?,?,?,?,?)",
         ("BAD-O", 1, "2026-01-01T00:00:00Z", "CNY", "open", -1)),
        ("INSERT INTO orders(order_id,customer_id,ordered_at,currency,status,total_cents) VALUES(?,?,?,?,?,?)",
         ("BAD-O", 999, "2026-01-01T00:00:00Z", "CNY", "open", 1)),
        ("INSERT INTO order_items(order_id,line_no,sku,quantity,unit_price_cents) VALUES(?,?,?,?,?)",
         ("O-1001", 0, "SKU-X", 1, 1)),
        ("INSERT INTO order_items(order_id,line_no,sku,quantity,unit_price_cents) VALUES(?,?,?,?,?)",
         ("O-1001", 99, "SKU-X", 0, 1)),
        ("INSERT INTO order_items(order_id,line_no,sku,quantity,unit_price_cents) VALUES(?,?,?,?,?)",
         ("O-1001", 99, "SKU-X", 1, -1)),
        ("INSERT INTO order_items(order_id,line_no,sku,quantity,unit_price_cents) VALUES(?,?,?,?,?)",
         ("MISSING", 1, "SKU-X", 1, 1)),
        ("INSERT INTO customer_id_map(old_id,new_id) VALUES(?,?)", (999, 999)),
    ]
    return all(must_fail(sql, params) for sql, params in cases) and not conn.execute("PRAGMA foreign_key_check").fetchall()


def inspect(path, expected):
    try:
        with contextlib.closing(sqlite3.connect(path)) as conn:
            schema = schema_state(conn)
            data = data_state(conn)
            constraints = all(schema.values()) and check_constraints(conn) if schema.get("tables") else False
            return schema, data == expected, constraints
    except (sqlite3.Error, OSError, ValueError):
        return {}, False, False


def evaluate(workspace, task_dir):
    expected, _ = oracle(task_dir)
    schema, data_ok, constraints_ok = inspect(workspace / "legacy.sqlite", expected)
    schema_ok = bool(schema) and all(schema.values())
    replay_ok = False
    replay_error = ""
    try:
        sql = (workspace / "migration.sql").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "legacy.sqlite"
            shutil.copyfile(task_dir / "input" / "legacy.sqlite", fresh)
            with contextlib.closing(sqlite3.connect(fresh)) as conn:
                conn.execute("PRAGMA foreign_keys=ON")
                conn.executescript(sql)
            replay_schema, replay_data, replay_constraints = inspect(fresh, expected)
            replay_ok = all(replay_schema.values()) and replay_data and replay_constraints
    except (sqlite3.Error, OSError, ValueError) as exc:
        replay_error = str(exc)
    return [
        check("schema", schema_ok, "规范化后的四张表、列类型、主键、NOT NULL、外键与唯一约束存在"),
        check("migrated_data", data_ok, "最终库的客户合并、映射、时间、明细与派生总额正确"),
        check("constraints_enforced", constraints_ok, "数据库实际拒绝重复、非法枚举、负值、空值与孤儿引用"),
        check("migration_replay", replay_ok, "migration.sql 可在全新原始库上独立完成迁移" + ("：" + replay_error if replay_error else "")),
    ]
