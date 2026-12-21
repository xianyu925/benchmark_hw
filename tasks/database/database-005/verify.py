import contextlib
import sqlite3
import tempfile
from pathlib import Path

from bench.checks import check

SCHEMA = """
CREATE TABLE customer_snapshots(
  snapshot_date TEXT NOT NULL,
  customer_id TEXT NOT NULL,
  name TEXT NOT NULL,
  tier TEXT NOT NULL,
  region TEXT NOT NULL,
  PRIMARY KEY(snapshot_date, customer_id)
);
"""
WANTED_COLUMNS = [("customer_id", "TEXT", 1, 1), ("valid_from", "TEXT", 1, 2),
                  ("valid_to", "TEXT", 0, 0), ("name", "TEXT", 1, 0),
                  ("tier", "TEXT", 1, 0), ("region", "TEXT", 1, 0),
                  ("is_current", "INTEGER", 1, 0)]
SNAPSHOT_COLUMNS = [("snapshot_date", "TEXT", 1, 1), ("customer_id", "TEXT", 1, 2),
                    ("name", "TEXT", 1, 0), ("tier", "TEXT", 1, 0), ("region", "TEXT", 1, 0)]


def oracle(snapshots):
    by_customer = {}
    for day, customer, name, tier, region in snapshots:
        by_customer.setdefault(customer, []).append((day, name, tier, region))
    result = []
    for customer in sorted(by_customer):
        rows = sorted(by_customer[customer])
        versions = []
        start, attrs = rows[0][0], rows[0][1:]
        for day, *next_attrs in rows[1:]:
            if tuple(next_attrs) != tuple(attrs):
                versions.append((customer, start, day, *attrs, 0))
                start, attrs = day, next_attrs
        versions.append((customer, start, None, *attrs, 1))
        result.extend(versions)
    return sorted(result, key=lambda row: (row[0], row[1]))


def table_names(conn):
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            if not row[0].startswith("sqlite_")}


def must_fail(conn, sql):
    conn.execute("SAVEPOINT check_constraint")
    try:
        conn.execute(sql)
        return False
    except sqlite3.Error:
        return True
    finally:
        conn.execute("ROLLBACK TO check_constraint")
        conn.execute("RELEASE check_constraint")


def inspect(path, snapshots, expected):
    try:
        with contextlib.closing(sqlite3.connect(path)) as conn:
            if not {"customer_snapshots", "customer_history"} <= table_names(conn):
                return False, False, False
            info = conn.execute("PRAGMA table_info(customer_history)").fetchall()
            columns = [(row[1], (row[2] or "").upper(), row[3], row[5]) for row in info]
            schema_ok = columns == WANTED_COLUMNS
            actual = conn.execute(
                "SELECT customer_id,valid_from,valid_to,name,tier,region,is_current "
                "FROM customer_history ORDER BY customer_id,valid_from"
            ).fetchall()
            rows_ok = actual == expected
            original = conn.execute(
                "SELECT snapshot_date,customer_id,name,tier,region FROM customer_snapshots "
                "ORDER BY snapshot_date,customer_id"
            ).fetchall()
            snapshot_info = conn.execute("PRAGMA table_info(customer_snapshots)").fetchall()
            snapshot_schema = [(row[1], (row[2] or "").upper(), row[3], row[5]) for row in snapshot_info]
            snapshots_ok = original == sorted(snapshots) and snapshot_schema == SNAPSHOT_COLUMNS
            check_ok = must_fail(conn, "INSERT INTO customer_history VALUES('ZZ','2099-01-01',NULL,'x','x','x',2)")
            return schema_ok, rows_ok, snapshots_ok and check_ok
    except (sqlite3.Error, OSError, ValueError):
        return False, False, False


def apply_script(path, sql):
    with contextlib.closing(sqlite3.connect(path)) as conn:
        conn.executescript(sql)


def evaluate(workspace, task_dir):
    with contextlib.closing(sqlite3.connect(f"file:{task_dir / 'input' / 'snapshots.sqlite'}?mode=ro", uri=True)) as conn:
        visible = conn.execute("SELECT snapshot_date,customer_id,name,tier,region FROM customer_snapshots").fetchall()
    expected = oracle(visible)
    schema_ok, rows_ok, integrity_ok = inspect(workspace / "snapshots.sqlite", visible, expected)
    try:
        sql = (workspace / "history.sql").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        sql = ""
    replay_ok = hidden_ok = False
    message = ""
    try:
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "visible.sqlite"
            with contextlib.closing(sqlite3.connect(fresh)) as conn:
                conn.executescript(SCHEMA)
                conn.executemany("INSERT INTO customer_snapshots VALUES(?,?,?,?,?)", visible)
                conn.commit()
            apply_script(fresh, sql)
            s, r, i = inspect(fresh, visible, expected)
            replay_ok = s and r and i

            fixtures = [
                [
                    ("2026-01-01", "K1", "Alpha", "basic", "north"),
                    ("2026-02-01", "K1", "Beta", "basic", "north"),
                    ("2026-03-01", "K1", "Alpha", "basic", "north"),
                    ("2026-01-01", "K2", "Gamma", "basic", "south"),
                    ("2026-02-01", "K2", "Gamma", "pro", "south"),
                ],
                [
                    ("2026-05-01", "Z1", "Same", "gold", "west"),
                    ("2026-01-10", "Z1", "Same", "gold", "west"),
                    ("2026-03-20", "Z1", "Same", "gold", "east"),
                    ("2026-03-20", "A1", "Only", "free", "central"),
                ],
                [
                    ("2025-12-31", "Q1", "One", "t1", "r1"),
                    ("2026-01-01", "Q1", "One", "t1", "r2"),
                    ("2026-01-02", "Q1", "One", "t1", "r1"),
                    ("2026-01-03", "Q1", "One", "t1", "r1"),
                ],
            ]
            hidden_ok = True
            for index, fixture in enumerate(fixtures):
                try:
                    path = Path(tmp) / ("hidden-%d.sqlite" % index)
                    with contextlib.closing(sqlite3.connect(path)) as conn:
                        conn.executescript(SCHEMA)
                        conn.executemany("INSERT INTO customer_snapshots VALUES(?,?,?,?,?)", fixture)
                        conn.commit()
                    apply_script(path, sql)
                    s, r, i = inspect(path, fixture, oracle(fixture))
                except (sqlite3.Error, OSError, ValueError) as exc:
                    hidden_ok = False
                    message = "hidden fixture %d raised %s: %s" % (index + 1, type(exc).__name__, exc)
                    break
                if not (s and r and i):
                    hidden_ok = False
                    message = "hidden fixture %d failed (schema=%s rows=%s integrity=%s)" % (index + 1, s, r, i)
                    break
    except (sqlite3.Error, OSError, ValueError) as exc:
        message = type(exc).__name__ + ": " + str(exc)
    return [
        check("history_schema", schema_ok, "customer_history 列、类型、非空、复合主键与 CHECK 约束正确"),
        check("workspace_history", rows_ok and integrity_ok, "工作副本中的版本分段、区间、当前标志与快照完整"),
        check("script_replay", replay_ok, "history.sql 可在原始快照库的新副本上独立重建"),
        check("hidden_snapshots", hidden_ok, "脚本在改回旧值、乱序插入与仅地区变化等隐藏夹具上正确" + ("：" + message if message else "")),
    ]
