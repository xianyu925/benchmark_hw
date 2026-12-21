"""Idempotent booking entry point."""
from availability import has_capacity


def reserve(existing, request, capacities):
    """Return (new_record, new_state) for a booking request."""
    request_id = request["request_id"]
    resource = request["resource"]
    if resource not in capacities:
        raise ValueError("unknown resource")
    start, end, quantity = request["start"], request["end"], request["quantity"]
    if start >= end:
        raise ValueError("start must be before end")
    if quantity <= 0:
        raise ValueError("quantity must be positive")
    if not has_capacity(existing, request, capacities):
        raise ValueError("insufficient capacity")
    for record in existing:
        if record.get("request_id") == request_id:
            return record, list(existing)
    record = {
        "request_id": request_id,
        "resource": resource,
        "start": start,
        "end": end,
        "quantity": quantity,
        "status": "confirmed",
    }
    return record, list(existing) + [record]
