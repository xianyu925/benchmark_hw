import contextlib
import json
import shutil
import sqlite3
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from bench.checks import check, output_json

CUTOFF_TEXT = "2026-01-01T00:00:00Z"
TABLES = {"events", "event_notes", "archive_batches", "events_archive", "event_notes_archive"}
REPORT_FIELDS = {"batch_id", "cutoff", "archived_events", "archived_notes",
                 "archived_amount_cents", "remaining_events", "remaining_notes"}


def cutoff():
    return datetime.fromisoformat(CUTOFF_TEXT.replace("Z", "+00:00")).astimezone(timezone.utc)


def oracle(task_dir):
    with contextlib.closing(sqlite3.connect(f"file:{task_dir / 'input' / 'archive.sqlite'}?mode=ro", uri=True)) as conn:
        events = conn.execute("SELECT event_id,customer_id,occurred_at,kind,amount_cents FROM events ORDER BY event_id").fetchall()
        notes = conn.execute("SELECT note_id,event_id,author,body FROM event_notes ORDER BY note_id").fetchall()
    point = cutoff()
    cold_ids = {row[0] for row in events if datetime.fromisoformat(row[2].replace("Z", "+00:00")).astimezone(timezone.utc) < point}
    archived_events = [row for row in events if row[0] in cold_ids]
    live_events = [row for row in events if row[0] not in cold_ids]
    archived_notes = [row for row in notes if row[1] in cold_ids]
    live_notes = [row for row in notes if row[1] not in cold_ids]
    report = {"batch_id": "2026Q1", "cutoff": CUTOFF_TEXT, "archived_events": len(archived_events),
              "archived_notes": len(archived_notes), "archived_amount_cents": sum(row[4] for row in archived_events),
              "remaining_events": len(live_events), "remaining_notes": len(live_notes)}
    return (archived_events, archived_notes, live_events, live_notes), report


def table_names(conn):
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            if not row[0].startswith("sqlite_")}


def actual_data(conn):
    return (
        conn.execute("SELECT event_id,customer_id,occurred_at,kind,amount_cents FROM events_archive ORDER BY event_id").fetchall(),
        conn.execute("SELECT note_id,event_id,author,body FROM event_notes_archive ORDER BY note_id").fetchall(),
        conn.execute("SELECT event_id,customer_id,occurred_at,kind,amount_cents FROM events ORDER BY event_id").fetchall(),
        conn.execute("SELECT note_id,event_id,author,body FROM event_notes ORDER BY note_id").fetchall(),
    )


def must_fail(conn, sql):
    conn.execute("SAVEPOINT archive_readonly")
    try:
        conn.execute(sql)
        return False
    except sqlite3.Error:
        return True
    finally:
        conn.execute("ROLLBACK TO archive_readonly")
        conn.execute("RELEASE archive_readonly")


def archive_read_only(conn):
    return all([
        must_fail(conn, "INSERT INTO events_archive VALUES(9999,'X','2025-01-01T00:00:00Z','x',0)"),
        must_fail(conn, "UPDATE events_archive SET amount_cents=0"),
        must_fail(conn, "UPDATE events_archive SET customer_id='X'"),
        must_fail(conn, "UPDATE events_archive SET event_id=event_id+1000"),
        must_fail(conn, "DELETE FROM events_archive"),
        must_fail(conn, "INSERT INTO event_notes_archive VALUES(9999,1,'X','x')"),
        must_fail(conn, "UPDATE event_notes_archive SET author='X'"),
        must_fail(conn, "UPDATE event_notes_archive SET body='X'"),
        must_fail(conn, "DELETE FROM event_notes_archive"),
    ])


def amount_check_enforced(conn):
    names = [row[0] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name='events_archive'").fetchall()]
    conn.execute("SAVEPOINT amount_check_probe")
    try:
        for name in names:
            conn.execute('DROP TRIGGER "' + name.replace('"', '""') + '"')
        try:
            conn.execute("INSERT INTO events_archive(event_id,customer_id,occurred_at,kind,amount_cents) "
                         "VALUES(9998,'X','2026-02-01T00:00:00Z','test',-1)")
            return False
        except sqlite3.IntegrityError:
            return True
        except sqlite3.Error:
            return False
    except sqlite3.Error:
        return False
    finally:
        conn.execute("ROLLBACK TO amount_check_probe")
        conn.execute("RELEASE amount_check_probe")


def live_tables_writable(conn):
    conn.execute("SAVEPOINT live_tables_write")
    try:
        conn.execute("INSERT INTO events VALUES(9999,'TMP','2026-02-01T00:00:00Z','test',0)")
        conn.execute("INSERT INTO event_notes VALUES(9999,9999,'tester','writable check')")
        return True
    except sqlite3.Error:
        return False
    finally:
        conn.execute("ROLLBACK TO live_tables_write")
        conn.execute("RELEASE live_tables_write")


def inspect(path, expected_data, expected_report):
    try:
        with contextlib.closing(sqlite3.connect(path)) as conn:
            if table_names(conn) != TABLES:
                return {"tables": False}, False, False, False
            data_ok = actual_data(conn) == expected_data
            batch = conn.execute(
                "SELECT batch_id,cutoff,archived_events,archived_notes,archived_amount_cents FROM archive_batches"
            ).fetchall()
            batch_ok = batch == [("2026Q1", CUTOFF_TEXT, expected_report["archived_events"],
                                  expected_report["archived_notes"], expected_report["archived_amount_cents"])]
            ecols = [(r[1], (r[2] or "").upper(), r[3], r[5]) for r in conn.execute("PRAGMA table_info(events_archive)").fetchall()]
            ncols = [(r[1], (r[2] or "").upper(), r[3], r[5]) for r in conn.execute("PRAGMA table_info(event_notes_archive)").fetchall()]
            wanted_e = [("event_id", "INTEGER", 0, 1), ("customer_id", "TEXT", 1, 0), ("occurred_at", "TEXT", 1, 0),
                        ("kind", "TEXT", 1, 0), ("amount_cents", "INTEGER", 1, 0)]
            wanted_n = [("note_id", "INTEGER", 0, 1), ("event_id", "INTEGER", 1, 0), ("author", "TEXT", 1, 0), ("body", "TEXT", 1, 0)]
            archive_fk = conn.execute("PRAGMA foreign_key_list(event_notes_archive)").fetchall()
            fk_ok = any(row[2] == "events_archive" and row[3] == "event_id" and row[4] == "event_id" for row in archive_fk)
            schema_ok = ecols == wanted_e and ncols == wanted_n and fk_ok and amount_check_enforced(conn)
            readonly_ok = archive_read_only(conn) and live_tables_writable(conn)
            return {"tables": True, "schema": schema_ok}, data_ok, batch_ok, readonly_ok
    except (sqlite3.Error, OSError, ValueError):
        return {}, False, False, False


def run_all(path, expected_data, expected_report):
    schema, data_ok, batch_ok, readonly_ok = inspect(path, expected_data, expected_report)
    return all(schema.values()), data_ok, batch_ok, readonly_ok


def evaluate(workspace, task_dir):
    expected_data, expected_report = oracle(task_dir)
    final = run_all(workspace / "archive.sqlite", expected_data, expected_report)
    replay = (False, False, False, False)
    replay_error = ""
    try:
        sql = (workspace / "archive.sql").read_text(encoding="utf-8-sig")
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp) / "archive.sqlite"
            shutil.copyfile(task_dir / "input" / "archive.sqlite", fresh)
            with contextlib.closing(sqlite3.connect(fresh)) as conn:
                conn.execute("PRAGMA foreign_keys=ON")
                conn.executescript(sql)
            replay = run_all(fresh, expected_data, expected_report)
    except (sqlite3.Error, OSError, ValueError) as exc:
        replay_error = str(exc)
    report = output_json(workspace / "report.json")
    report_ok = (isinstance(report, dict) and set(report) == REPORT_FIELDS and report == expected_report)
    final_ok = all(final)
    replay_ok = all(replay)
    return [
        check("applied_archive", final_ok, "工作副本已完成冷热搬迁、批次记录、目标结构与只读保全"),
        check("script_replay", replay_ok, "archive.sql 可在原始库新副本上完整重放" + ("：" + replay_error if replay_error else "")),
        check("report", report_ok, "report.json 的批次数值与迁移后的数据库一致"),
    ]
