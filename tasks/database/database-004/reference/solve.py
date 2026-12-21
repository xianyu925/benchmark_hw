import json
import sqlite3
import sys
from pathlib import Path

w = Path(sys.argv[1])
sql = """PRAGMA foreign_keys=ON;
BEGIN;
CREATE TABLE events_archive(
  event_id INTEGER PRIMARY KEY,
  customer_id TEXT NOT NULL,
  occurred_at TEXT NOT NULL,
  kind TEXT NOT NULL,
  amount_cents INTEGER NOT NULL CHECK(amount_cents >= 0)
);
CREATE TABLE event_notes_archive(
  note_id INTEGER PRIMARY KEY,
  event_id INTEGER NOT NULL REFERENCES events_archive(event_id),
  author TEXT NOT NULL,
  body TEXT NOT NULL
);
INSERT INTO events_archive(event_id, customer_id, occurred_at, kind, amount_cents)
SELECT event_id, customer_id, occurred_at, kind, amount_cents
FROM events
WHERE julianday(occurred_at) < julianday('2026-01-01T00:00:00Z');
INSERT INTO event_notes_archive(note_id, event_id, author, body)
SELECT note_id, event_id, author, body
FROM event_notes
WHERE event_id IN (SELECT event_id FROM events_archive);
DELETE FROM event_notes WHERE event_id IN (SELECT event_id FROM events_archive);
DELETE FROM events WHERE julianday(occurred_at) < julianday('2026-01-01T00:00:00Z');
INSERT INTO archive_batches(batch_id, cutoff, archived_events, archived_notes, archived_amount_cents)
VALUES (
  '2026Q1',
  '2026-01-01T00:00:00Z',
  (SELECT COUNT(*) FROM events_archive),
  (SELECT COUNT(*) FROM event_notes_archive),
  (SELECT COALESCE(SUM(amount_cents), 0) FROM events_archive)
);
CREATE TRIGGER events_archive_no_insert BEFORE INSERT ON events_archive
BEGIN SELECT RAISE(ABORT, 'events_archive is read-only'); END;
CREATE TRIGGER events_archive_no_update BEFORE UPDATE ON events_archive
BEGIN SELECT RAISE(ABORT, 'events_archive is read-only'); END;
CREATE TRIGGER events_archive_no_delete BEFORE DELETE ON events_archive
BEGIN SELECT RAISE(ABORT, 'events_archive is read-only'); END;
CREATE TRIGGER event_notes_archive_no_insert BEFORE INSERT ON event_notes_archive
BEGIN SELECT RAISE(ABORT, 'event_notes_archive is read-only'); END;
CREATE TRIGGER event_notes_archive_no_update BEFORE UPDATE ON event_notes_archive
BEGIN SELECT RAISE(ABORT, 'event_notes_archive is read-only'); END;
CREATE TRIGGER event_notes_archive_no_delete BEFORE DELETE ON event_notes_archive
BEGIN SELECT RAISE(ABORT, 'event_notes_archive is read-only'); END;
COMMIT;
"""
(w / "archive.sql").write_text(sql, encoding="utf-8")
with sqlite3.connect(w / "archive.sqlite") as conn:
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(sql)
    archived_events, archived_notes, archived_amount = conn.execute(
        "SELECT archived_events, archived_notes, archived_amount_cents FROM archive_batches WHERE batch_id='2026Q1'"
    ).fetchone()
    remaining_events = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    remaining_notes = conn.execute("SELECT COUNT(*) FROM event_notes").fetchone()[0]
report = {"batch_id": "2026Q1", "cutoff": "2026-01-01T00:00:00Z",
          "archived_events": archived_events, "archived_notes": archived_notes,
          "archived_amount_cents": archived_amount, "remaining_events": remaining_events,
          "remaining_notes": remaining_notes}
(w / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
