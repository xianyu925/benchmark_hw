import sys
from pathlib import Path

w = Path(sys.argv[1])
source = r'''"""Atomic, idempotent SQLite ledger batch loader."""
import sqlite3
from datetime import datetime, timezone


def normalize(raw):
    if not isinstance(raw, dict):
        raise ValueError("each event must be a dict")
    event_id = raw.get("event_id")
    account_id = raw.get("account_id")
    kind = raw.get("kind")
    amount = raw.get("amount_cents")
    occurred_at = raw.get("occurred_at")
    if not isinstance(event_id, str) or not event_id:
        raise ValueError("event_id must be a nonempty string")
    if not isinstance(account_id, str) or not account_id:
        raise ValueError("account_id must be a nonempty string")
    if kind not in ("credit", "debit"):
        raise ValueError("kind must be credit or debit")
    if type(amount) is not int or amount <= 0:
        raise ValueError("amount_cents must be a positive int")
    if not isinstance(occurred_at, str) or not occurred_at:
        raise ValueError("occurred_at must be a timezone-aware ISO time")
    try:
        parsed = datetime.fromisoformat(occurred_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("occurred_at must be a timezone-aware ISO time") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("occurred_at must include a timezone")
    canonical = parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return (event_id, account_id, kind, amount, canonical)


def apply_batch(db_path, events):
    if not isinstance(events, list):
        raise ValueError("events must be a list")
    normalized = [normalize(raw) for raw in events]
    conn = sqlite3.connect(str(db_path), timeout=30.0, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("BEGIN IMMEDIATE")
        balances = {row[0]: row[1] for row in conn.execute("SELECT account_id, balance_cents FROM accounts")}
        seen = {row[0]: (row[0], row[1], row[2], row[3], row[4])
                for row in conn.execute("SELECT event_id, account_id, kind, amount_cents, occurred_at FROM postings")}
        applied = skipped = 0
        for event in normalized:
            event_id, account_id, kind, amount, occurred_at = event
            if event_id in seen:
                if seen[event_id] != event:
                    raise ValueError("conflicting event_id: " + event_id)
                skipped += 1
                continue
            if account_id not in balances:
                raise ValueError("unknown account: " + account_id)
            if kind == "debit":
                if balances[account_id] < amount:
                    raise ValueError("insufficient funds in account: " + account_id)
                balances[account_id] -= amount
            else:
                balances[account_id] += amount
            conn.execute(
                "INSERT INTO postings(event_id,account_id,kind,amount_cents,occurred_at) VALUES(?,?,?,?,?)",
                event,
            )
            conn.execute("UPDATE accounts SET balance_cents=? WHERE account_id=?",
                         (balances[account_id], account_id))
            seen[event_id] = event
            applied += 1
        conn.execute("COMMIT")
        return {"applied": applied, "skipped": skipped}
    except Exception as exc:
        if conn.in_transaction:
            conn.execute("ROLLBACK")
        if isinstance(exc, ValueError):
            raise
        raise ValueError("ledger transaction failed: " + str(exc)) from exc
    finally:
        conn.close()
'''
(w / "ledger.py").write_text(source, encoding="utf-8")
