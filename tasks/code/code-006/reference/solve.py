"""Reference repair for code-006: replay a hold/capture/release/reversal state machine."""
import sys
from pathlib import Path

MODELS = r'''SUPPORTED_TYPES = ("credit", "debit", "hold", "capture", "release", "reversal")


def nonempty_string(value):
    return isinstance(value, str) and value != ""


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
    if kind in ("credit", "debit", "hold", "capture"):
        if "amount" not in event or not positive_integer(event["amount"]):
            raise LedgerError(kind + " amount must be a positive integer")
    if kind in ("reversal", "capture", "release"):
        field = "reverses" if kind == "reversal" else "target"
        if field not in event or not nonempty_string(event[field]):
            raise LedgerError(kind + " must name a nonempty " + field)


def _referenced_hold(event, by_id, holds, kind):
    target = by_id.get(event["target"])
    if target is None:
        raise LedgerError(kind + " target is not an event of this account")
    if target["type"] != "hold":
        raise LedgerError(kind + " target is not a hold")
    if target["seq"] >= event["seq"]:
        raise LedgerError(kind + " target must be an earlier hold")
    return holds[target["event_id"]]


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

    result = {}
    for account, account_events in grouped.items():
        ordered = sorted(account_events, key=lambda item: item["seq"])
        if [item["seq"] for item in ordered] != list(range(1, len(ordered) + 1)):
            raise LedgerError("account sequence must be exactly 1..n")
        by_id = {item["event_id"]: item for item in ordered}
        holds = {}
        reversed_ids = set()
        available = 0
        held = 0
        for event in ordered:
            kind = event["type"]
            if kind == "credit":
                available += event["amount"]
            elif kind == "debit":
                if available < event["amount"]:
                    raise LedgerError("debit exceeds available funds")
                available -= event["amount"]
            elif kind == "hold":
                if available < event["amount"]:
                    raise LedgerError("hold exceeds available funds")
                available -= event["amount"]
                held += event["amount"]
                holds[event["event_id"]] = {"remaining": event["amount"], "released": False}
            elif kind == "capture":
                frozen = _referenced_hold(event, by_id, holds, "capture")
                if frozen["released"]:
                    raise LedgerError("cannot capture a released hold")
                if event["amount"] > frozen["remaining"]:
                    raise LedgerError("capture exceeds the hold's remaining amount")
                frozen["remaining"] -= event["amount"]
                held -= event["amount"]
            elif kind == "release":
                frozen = _referenced_hold(event, by_id, holds, "release")
                if frozen["released"]:
                    raise LedgerError("a hold may be released only once")
                if frozen["remaining"] <= 0:
                    raise LedgerError("a fully captured hold has nothing to release")
                available += frozen["remaining"]
                held -= frozen["remaining"]
                frozen["remaining"] = 0
                frozen["released"] = True
            else:
                target = by_id.get(event["reverses"])
                if target is None:
                    raise LedgerError("reversal target is not an event of this account")
                if target["type"] not in ("credit", "debit"):
                    raise LedgerError("only a credit or debit can be reversed")
                if target["seq"] >= event["seq"]:
                    raise LedgerError("a reversal must follow its original event")
                if target["event_id"] in reversed_ids:
                    raise LedgerError("an original event may be reversed only once")
                reversed_ids.add(target["event_id"])
                if target["type"] == "credit":
                    if available < target["amount"]:
                        raise LedgerError("reversal would overdraw available funds")
                    available -= target["amount"]
                else:
                    available += target["amount"]
            if available < 0 or held < 0:
                raise LedgerError("available and held must stay non-negative")
        result[account] = {"available": available, "held": held}
    return result
'''


def main():
    workspace = Path(sys.argv[1])
    (workspace / "models.py").write_text(MODELS, encoding="utf-8")
    (workspace / "ledger.py").write_text(LEDGER, encoding="utf-8")


if __name__ == "__main__":
    main()
