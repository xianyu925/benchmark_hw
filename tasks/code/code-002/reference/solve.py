"""Reference solution for code-002: repair the booking modules in the workspace."""
import sys
from pathlib import Path

INTERVALS = '''"""Half-open interval [start, end) helpers."""


def overlaps(a_start, a_end, b_start, b_end):
    return a_start < b_end and b_start < a_end
'''

AVAILABILITY = '''"""Capacity accounting for confirmed bookings."""
from intervals import overlaps


def occupancy(records, resource, start, end):
    total = 0
    for record in records:
        if record.get("resource") != resource or record.get("status") != "confirmed":
            continue
        if overlaps(start, end, record["start"], record["end"]):
            total += record["quantity"]
    return total
'''

RESERVATION = '''"""Idempotent booking entry point for shared laboratory equipment."""
from availability import occupancy


def _minute(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer number of minutes")
    return value


def _capacity(capacities, resource):
    if not isinstance(capacities, dict) or resource not in capacities:
        raise ValueError("unknown resource")
    value = capacities[resource]
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError("capacity must be a non-negative integer")
    return value


def reserve(existing, request, capacities):
    if not isinstance(request, dict):
        raise ValueError("request must be a dict")
    request_id = request.get("request_id")
    if not isinstance(request_id, str) or not request_id:
        raise ValueError("request_id must be a non-empty string")

    # Idempotency depends on request_id alone and is decided before any other check.
    for record in existing:
        if record.get("request_id") == request_id:
            return record, list(existing)

    resource = request.get("resource")
    if not isinstance(resource, str) or not resource:
        raise ValueError("resource must be a non-empty string")
    capacity = _capacity(capacities, resource)
    start = _minute(request.get("start"), "start")
    end = _minute(request.get("end"), "end")
    if start >= end:
        raise ValueError("start must be before end")
    quantity = request.get("quantity")
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
        raise ValueError("quantity must be a positive integer")
    if occupancy(existing, resource, start, end) + quantity > capacity:
        raise ValueError("insufficient capacity")

    record = {
        "request_id": request_id,
        "resource": resource,
        "start": start,
        "end": end,
        "quantity": quantity,
        "status": "confirmed",
    }
    return record, list(existing) + [record]
'''

FILES = {
    "intervals.py": INTERVALS,
    "availability.py": AVAILABILITY,
    "reservation.py": RESERVATION,
}


def main():
    workspace = Path(sys.argv[1])
    for name, text in FILES.items():
        (workspace / name).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
