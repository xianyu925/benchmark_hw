"""Capacity accounting for confirmed bookings."""
from intervals import overlaps


def occupancy(records, resource, start, end):
    total = 0
    for record in records:
        if record.get("resource") != resource or record.get("status") != "confirmed":
            continue
        if overlaps(start, end, record["start"], record["end"]):
            total += 1
    return total


def has_capacity(records, request, capacities):
    return occupancy(
        records, request["resource"], request["start"], request["end"]
    ) < capacities[request["resource"]]
