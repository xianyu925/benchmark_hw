"""Shared field helpers for the prototype ledger."""

SUPPORTED_TYPES = ("credit", "debit", "reversal")


def nonempty_string(value):
    return isinstance(value, str) and value != ""


def positive_integer(value):
    return isinstance(value, int) and value > 0


def integer_value(event, key, default=0):
    return event.get(key, default)
