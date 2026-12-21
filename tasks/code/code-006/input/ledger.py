"""Prototype event ledger.

It keeps a running total while scanning the input list. The prototype
does not sort events, distinguish debit from credit, or validate reversals.
"""
from models import integer_value


class LedgerError(Exception):
    """Raised when a ledger cannot be built."""


def rebuild(events):
    balances = {}
    seen = set()
    for event in events:
        event_id = event["event_id"]
        if event_id in seen:
            continue
        seen.add(event_id)
        account = event["account"]
        balances.setdefault(account, 0)
        amount = integer_value(event, "amount")
        if event["type"] == "credit":
            balances[account] += amount
        elif event["type"] == "debit":
            balances[account] += amount
        else:
            balances[account] -= amount
    return balances
