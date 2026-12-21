"""Reference repair for code-006: validate, deduplicate, sort, and replay events."""
import sys
from pathlib import Path

MODELS = r'''SUPPORTED_TYPES = ("credit", "debit", "reversal")


def nonempty_string(value):
    return isinstance(value, str) and value != ""


def plain_integer(value):
    return type(value) is int


def positive_integer(value):
    return type(value) is int and value > 0
'''

LEDGER = r'''from models import SUPPORTED_TYPES, nonempty_string, positive_integer


class LedgerError(Exception):
    """Raised when an event ledger cannot be built."""


def _validate_event(event):
    if not isinstance(event, dict):
        raise LedgerError("each event must be a dict")
    for key in ("event_id", "account", "seq", "type"):
        if key not in event:
            raise LedgerError("missing event field: " + key)
    if not nonempty_string(event["event_id"]):
        raise LedgerError("event_id must be a nonempty string")
    if not nonempty_string(event["account"]):
        raise LedgerError("account must be a nonempty string")
    if not positive_integer(event["seq"]):
        raise LedgerError("seq must be a positive integer")
    kind = event["type"]
    if not isinstance(kind, str) or kind not in SUPPORTED_TYPES:
        raise LedgerError("unsupported event type")
    if kind in ("credit", "debit"):
        if "amount" not in event or not positive_integer(event["amount"]):
            raise LedgerError("credit/debit amount must be a positive integer")
    else:
        if "reverses" not in event or not nonempty_string(event["reverses"]):
            raise LedgerError("reversal must name a nonempty target event_id")


def rebuild(events):
    if not isinstance(events, list):
        raise LedgerError("events must be a list")
    unique = {}
    for event in events:
        _validate_event(event)
        event_id = event["event_id"]
        if event_id in unique:
            if unique[event_id] != event:
                raise LedgerError("conflicting duplicate event_id")
            continue
        unique[event_id] = event

    grouped = {}
    for event in unique.values():
        grouped.setdefault(event["account"], []).append(event)

    balances = {}
    for account, account_events in grouped.items():
        ordered = sorted(account_events, key=lambda item: item["seq"])
        if [item["seq"] for item in ordered] != list(range(1, len(ordered) + 1)):
            raise LedgerError("account sequence must be exactly 1..n")
        by_id = {item["event_id"]: item for item in ordered}
        already_reversed = set()
        balance = 0
        for event in ordered:
            kind = event["type"]
            if kind == "credit":
                balance += event["amount"]
            elif kind == "debit":
                balance -= event["amount"]
            else:
                target = by_id.get(event["reverses"])
                if target is None:
                    raise LedgerError("reversal target is not in this account")
                if target["type"] not in ("credit", "debit"):
                    raise LedgerError("a reversal cannot itself be reversed")
                if target["seq"] >= event["seq"]:
                    raise LedgerError("a reversal must come after its original event")
                if target["event_id"] in already_reversed:
                    raise LedgerError("an original event may be reversed only once")
                already_reversed.add(target["event_id"])
                if target["type"] == "credit":
                    balance -= target["amount"]
                else:
                    balance += target["amount"]
            if balance < 0:
                raise LedgerError("balance would become negative")
        balances[account] = balance
    return balances
'''


def main():
    workspace = Path(sys.argv[1])
    (workspace / "models.py").write_text(MODELS, encoding="utf-8")
    (workspace / "ledger.py").write_text(LEDGER, encoding="utf-8")


if __name__ == "__main__":
    main()
