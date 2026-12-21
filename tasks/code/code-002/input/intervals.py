"""Interval helpers for the laboratory booking service."""


def overlaps(a_start, a_end, b_start, b_end):
    """Return True when the two time ranges share a slot."""
    return a_start <= b_end and b_start <= a_end
