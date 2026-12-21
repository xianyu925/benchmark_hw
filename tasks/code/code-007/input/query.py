"""Prototype filtered pagination.

The prototype uses an offset cursor, sorts by the first requested field only,
and treats min_score as an exclusive lower bound.
"""
from cursor import decode_offset, encode_offset


class QueryError(ValueError):
    """Raised when a query or cursor is invalid."""


def paginate(rows, request):
    filters = request.get("filters", {})
    sort = request.get("sort", [])
    page_size = request["page_size"]
    cursor = request.get("cursor")
    offset = decode_offset(cursor) if cursor else 0

    selected = []
    for row in rows:
        if "status" in filters and row["status"] != filters["status"]:
            continue
        if "min_score" in filters and row["score"] <= filters["min_score"]:
            continue
        selected.append(row)

    if sort:
        field = sort[0]["field"]
        reverse = sort[0].get("direction", "asc") == "desc"
        selected.sort(key=lambda row: row[field], reverse=reverse)

    page = selected[offset:offset + page_size]
    next_offset = offset + page_size
    next_cursor = encode_offset(next_offset) if next_offset < len(selected) else None
    return {"items": [dict(row) for row in page], "next_cursor": next_cursor}
