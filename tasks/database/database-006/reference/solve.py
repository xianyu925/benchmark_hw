import sys
from pathlib import Path

w = Path(sys.argv[1])
source = r'''"""Atomic multi-account SQLite ledger batch loader with holds and reversals."""
import sqlite3
from datetime import datetime, timezone


def _text(value, label):
    if not isinstance(value, str) or not value:
        raise ValueError(label + " must be a nonempty string")
    return value


def normalize(raw):
    if not isinstance(raw, dict):
        raise ValueError("each event must be a dict")
    event_id = _text(raw.get("event_id"), "event_id")
    kind = raw.get("kind")
    amount = raw.get("amount_cents")
    occurred_at = raw.get("occurred_at")
    if kind not in ("deposit", "withdraw", "transfer", "hold", "release", "capture", "reversal"):
        raise ValueError("unknown event kind")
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

    if kind in ("deposit", "withdraw", "hold"):
        account = _text(raw.get("account_id"), "account_id")
        return (event_id, kind, account, None, None, amount, canonical, None)
    if kind == "transfer":
        source = _text(raw.get("from_account"), "from_account")
        target = _text(raw.get("to_account"), "to_account")
        if source == target:
            raise ValueError("transfer accounts must differ")
        return (event_id, kind, None, source, target, amount, canonical, None)
    if kind == "release":
        account = _text(raw.get("account_id"), "account_id")
        target_id = _text(raw.get("reverses"), "reverses")
        return (event_id, kind, account, None, None, amount, canonical, target_id)
    if kind == "capture":
        account = _text(raw.get("account_id"), "account_id")
        target = _text(raw.get("to_account"), "to_account")
        if target == account:
            raise ValueError("capture accounts must differ")
        target_id = _text(raw.get("reverses"), "reverses")
        return (event_id, kind, account, None, target, amount, canonical, target_id)
    target_id = _text(raw.get("reverses"), "reverses")
    return (event_id, kind, None, None, None, amount, canonical, target_id)


def apply_batch(db_path, events):
    if not isinstance(events, list):
        raise ValueError("events must be a list")
    normalized = [normalize(raw) for raw in events]
    conn = sqlite3.connect(str(db_path), timeout=30.0, isolation_level=None)
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("BEGIN IMMEDIATE")
        balances = {row[0]: [row[1], row[2], row[3]] for row in conn.execute(
            "SELECT account_id,balance_cents,held_cents,version FROM accounts")}
        seen = {row[0]: tuple(row) for row in conn.execute(
            "SELECT event_id,kind,account_id,from_account,to_account,amount_cents,occurred_at,reverses FROM journal")}
        referenced = {row[7] for row in seen.values() if row[7] is not None}
        applied = skipped = 0
        changed = set()

        for event in normalized:
            event_id, kind, account, source, target, amount, when, reverses = event
            if event_id in seen:
                if seen[event_id] != event:
                    raise ValueError("conflicting event_id: " + event_id)
                skipped += 1
                continue

            if kind in ("deposit", "withdraw", "hold"):
                if account not in balances:
                    raise ValueError("unknown account: " + account)
                if kind == "withdraw":
                    if balances[account][0] - balances[account][1] < amount:
                        raise ValueError("insufficient funds in account: " + account)
                    balances[account][0] -= amount
                elif kind == "hold":
                    if balances[account][0] - balances[account][1] < amount:
                        raise ValueError("insufficient funds in account: " + account)
                    balances[account][1] += amount
                else:
                    balances[account][0] += amount
                balances[account][2] += 1
                changed.add(account)

            elif kind == "transfer":
                if source not in balances or target not in balances:
                    raise ValueError("unknown transfer account")
                if balances[source][0] - balances[source][1] < amount:
                    raise ValueError("insufficient funds in account: " + source)
                balances[source][0] -= amount
                balances[target][0] += amount
                balances[source][2] += 1
                balances[target][2] += 1
                changed.update((source, target))

            elif kind == "release":
                original = seen.get(reverses)
                if (original is None or original[1] != "hold" or original[2] != account
                        or original[5] != amount or reverses in referenced):
                    raise ValueError("invalid release target")
                balances[account][1] -= amount
                balances[account][2] += 1
                changed.add(account)
                referenced.add(reverses)

            elif kind == "capture":
                original = seen.get(reverses)
                if (original is None or original[1] != "hold" or original[2] != account
                        or original[5] != amount or reverses in referenced
                        or target not in balances or target == account):
                    raise ValueError("invalid capture target")
                balances[account][1] -= amount
                balances[account][0] -= amount
                balances[account][2] += 1
                balances[target][0] += amount
                balances[target][2] += 1
                changed.update((account, target))
                referenced.add(reverses)

            else:
                original = seen.get(reverses)
                if (original is None or original[1] not in ("deposit", "withdraw", "transfer")
                        or reverses in referenced or original[5] != amount):
                    raise ValueError("invalid reversal target")
                if original[1] == "deposit":
                    account = original[2]
                    if balances[account][0] - balances[account][1] < amount:
                        raise ValueError("insufficient funds in account: " + account)
                    balances[account][0] -= amount
                    balances[account][2] += 1
                    changed.add(account)
                elif original[1] == "withdraw":
                    account = original[2]
                    balances[account][0] += amount
                    balances[account][2] += 1
                    changed.add(account)
                else:
                    source, target = original[4], original[3]
                    if balances[source][0] - balances[source][1] < amount:
                        raise ValueError("insufficient funds in account: " + source)
                    balances[source][0] -= amount
                    balances[target][0] += amount
                    balances[source][2] += 1
                    balances[target][2] += 1
                    changed.update((source, target))
                referenced.add(reverses)

            conn.execute(
                "INSERT INTO journal(event_id,kind,account_id,from_account,to_account,amount_cents,occurred_at,reverses) "
                "VALUES(?,?,?,?,?,?,?,?)", event,
            )
            seen[event_id] = event
            applied += 1

        for account in changed:
            conn.execute("UPDATE accounts SET balance_cents=?, held_cents=?, version=? WHERE account_id=?",
                         (balances[account][0], balances[account][1], balances[account][2], account))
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
