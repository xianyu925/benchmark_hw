import contextlib
import shutil
import sqlite3
import tempfile
from pathlib import Path

from bench.checks import check

EXPECTED_PRODUCTS = [("SKU-A", 0, 2), ("SKU-B", 2, 0), ("SKU-C", 0, 0)]
EXPECTED_ORDERS = [("O1", "SKU-A", 3, "fulfilled"), ("O2", "SKU-B", 3, "new"),
                   ("O3", "SKU-C", 1, "cancelled"), ("O4", "SKU-A", 7, "fulfilled"),
                   ("O5", "SKU-A", 1, "new")]
EXPECTED_EVENTS = [
    ("O1", "created", 0, 10), ("O1", "fulfilled", -3, 7),
    ("O2", "created", 0, 2),
    ("O3", "created", 0, 0), ("O3", "cancelled", 0, 0),
    ("O4", "created", 0, 7), ("O4", "fulfilled", -7, 0),
    ("O5", "created", 0, 0),
]


def must_fail(conn, sql, params=()):
    conn.execute("SAVEPOINT rejected_case")
    try:
        conn.execute(sql, params)
        return False
    except sqlite3.IntegrityError:
        return True
    finally:
        conn.execute("ROLLBACK TO rejected_case")
        conn.execute("RELEASE rejected_case")


def scenarios(source):
    try:
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "copy.sqlite"
            shutil.copyfile(source, db)
            with contextlib.closing(sqlite3.connect(db)) as conn:
                conn.execute("PRAGMA foreign_keys=ON")
                insert = "INSERT INTO orders(order_id,sku,quantity,status,created_at) VALUES(?,?,?,?,?)"
                conn.execute(insert, ("O1", "SKU-A", 3, "new", "2026-03-01T00:00:00Z"))
                conn.execute("UPDATE orders SET status='fulfilled' WHERE order_id='O1'")
                if not must_fail(conn, "UPDATE orders SET status='cancelled' WHERE order_id='O1'"):
                    return False, "terminal fulfilled order accepted another transition"
                if not must_fail(conn, "INSERT OR REPLACE INTO orders(order_id,sku,quantity,status,created_at) "
                                       "VALUES('O1','SKU-A',3,'new','2026-03-01T00:00:00Z')"):
                    return False, "INSERT OR REPLACE reset a fulfilled order"
                if not must_fail(conn, "INSERT OR REPLACE INTO stock_events(seq,order_id,action,delta,stock_after) "
                                       "VALUES(1,'O1','created',0,10)"):
                    return False, "INSERT OR REPLACE rewrote an existing stock event"
                if not must_fail(conn, "UPDATE orders SET status='new' WHERE order_id='O1'"):
                    return False, "fulfilled order was moved back to new"
                if not must_fail(conn, "UPDATE orders SET status='fulfilled' WHERE order_id='O1'"):
                    return False, "fulfilled -> fulfilled transition was accepted"
                conn.execute(insert, ("O2", "SKU-B", 3, "new", "2026-03-01T00:00:00Z"))
                if not must_fail(conn, "UPDATE orders SET status='fulfilled' WHERE order_id='O2'"):
                    return False, "insufficient stock order was fulfilled"
                conn.execute(insert, ("O3", "SKU-C", 1, "new", "2026-03-01T00:00:00Z"))
                conn.execute("UPDATE orders SET status='cancelled' WHERE order_id='O3'")
                if not must_fail(conn, "UPDATE orders SET status='fulfilled' WHERE order_id='O3'"):
                    return False, "cancelled order was later fulfilled"
                if not must_fail(conn, "UPDATE orders SET status='new' WHERE order_id='O3'"):
                    return False, "cancelled order was moved back to new"
                if not must_fail(conn, "UPDATE orders SET status='cancelled' WHERE order_id='O3'"):
                    return False, "cancelled -> cancelled transition was accepted"
                conn.execute(insert, ("O4", "SKU-A", 7, "new", "2026-03-01T00:00:00Z"))
                conn.execute("UPDATE orders SET status='fulfilled' WHERE order_id='O4'")
                conn.execute(insert, ("O5", "SKU-A", 1, "new", "2026-03-01T00:00:00Z"))
                if not must_fail(conn, "UPDATE orders SET status='fulfilled' WHERE order_id='O5'"):
                    return False, "order was fulfilled after stock reached zero"
                for index, bad in enumerate(("fulfilled", "cancelled")):
                    if not must_fail(conn, insert, ("BAD%d" % index, "SKU-B", 1, bad, "2026-03-01T00:00:00Z")):
                        return False, "new order was inserted with non-new status"
                if not must_fail(conn, "UPDATE orders SET status='new' WHERE order_id='O2'"):
                    return False, "new -> new transition was accepted"
                if not must_fail(conn, "UPDATE orders SET quantity=4 WHERE order_id='O2'"):
                    return False, "immutable quantity change was accepted"
                if not must_fail(conn, "UPDATE orders SET created_at='2026-04-01T00:00:00Z' WHERE order_id='O2'"):
                    return False, "immutable created_at change was accepted"
                if not must_fail(conn, "UPDATE orders SET order_id='O2X' WHERE order_id='O2'"):
                    return False, "immutable order_id change was accepted"
                if not must_fail(conn, "UPDATE orders SET sku='SKU-B' WHERE order_id='O4'"):
                    return False, "immutable sku change was accepted"
                if not must_fail(conn, "DELETE FROM orders WHERE order_id='O4'"):
                    return False, "order deletion was accepted"
                if not must_fail(conn, "UPDATE stock_events SET delta=99 WHERE action='created'"):
                    return False, "stock event update was accepted"
                if not must_fail(conn, "DELETE FROM stock_events WHERE action='created'"):
                    return False, "stock event deletion was accepted"
                products = [tuple(row[:1]) + tuple(row[2:4]) for row in conn.execute(
                    "SELECT sku,name,stock,version FROM products ORDER BY sku").fetchall()]
                orders = conn.execute("SELECT order_id,sku,quantity,status FROM orders ORDER BY order_id").fetchall()
                events = conn.execute(
                    "SELECT order_id,action,delta,stock_after FROM stock_events ORDER BY seq").fetchall()
                if products != EXPECTED_PRODUCTS:
                    return False, "final product stock/version state is wrong: " + repr(products)
                if orders != EXPECTED_ORDERS:
                    return False, "final order states are wrong: " + repr(orders)
                if events != EXPECTED_EVENTS:
                    return False, "stock_events audit trail is wrong: " + repr(events)
                return True, ""
    except (sqlite3.Error, OSError, ValueError) as exc:
        return False, type(exc).__name__ + ": " + str(exc)


def evaluate(workspace, task_dir):
    applied_ok, applied_error = scenarios(workspace / "inventory.sqlite")
    replay_ok, replay_error = False, ""
    try:
        sql = (workspace / "inventory.sql").read_text(encoding="utf-8-sig")
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "fresh.sqlite"
            shutil.copyfile(task_dir / "input" / "inventory.sqlite", fresh)
            with contextlib.closing(sqlite3.connect(fresh)) as conn:
                conn.execute("PRAGMA foreign_keys=ON")
                conn.executescript(sql)
            replay_ok, replay_error = scenarios(fresh)
    except (sqlite3.Error, OSError, ValueError) as exc:
        replay_error = type(exc).__name__ + ": " + str(exc)
    return [
        check("applied_database", applied_ok, "工作副本已真实启用触发器并满足履约、守恒与审计场景" +
              ("" if applied_ok else "：" + applied_error)),
        check("script_replay", replay_ok, "inventory.sql 可在原始库新副本上重放并满足全部场景" +
              ("" if replay_ok else "：" + replay_error)),
    ]
