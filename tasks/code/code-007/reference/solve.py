"""Reference repair for code-007: validated stable keyset pagination."""
import sys
from pathlib import Path

CURSOR = r'''import base64
import hashlib
import hmac
import json

_SECRET = b"verifyflow-code-007-cursor-v1"


class CursorFormatError(Exception):
    pass


def query_fingerprint(rows, filters, sort, page_size):
    canonical_rows = sorted(rows, key=lambda row: row["id"])
    document = {
        "rows": canonical_rows,
        "filters": filters,
        "sort": sort,
        "page_size": page_size,
    }
    raw = json.dumps(
        document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def encode_cursor(fingerprint, last_id, values):
    payload = {"v": 1, "q": fingerprint, "i": last_id, "k": list(values)}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    tag = hmac.new(_SECRET, raw, hashlib.sha256).digest()[:16]
    token = raw + b"." + tag
    return base64.urlsafe_b64encode(token).decode("ascii").rstrip("=")


def decode_cursor(cursor):
    if not isinstance(cursor, str) or cursor == "":
        raise CursorFormatError("cursor must be a nonempty string")
    try:
        encoded = cursor.encode("ascii")
        padding = b"=" * ((-len(encoded)) % 4)
        token = base64.b64decode(encoded + padding, altchars=b"-_", validate=True)
        if len(token) < 17 or token[-17:-16] != b".":
            raise CursorFormatError("cursor has no signature")
        raw, tag = token[:-17], token[-16:]
        expected = hmac.new(_SECRET, raw, hashlib.sha256).digest()[:16]
        if not hmac.compare_digest(tag, expected):
            raise CursorFormatError("cursor signature mismatch")
        payload = json.loads(raw.decode("utf-8"))
    except CursorFormatError:
        raise
    except Exception as exc:
        raise CursorFormatError("malformed cursor") from exc
    if not isinstance(payload, dict) or payload.get("v") != 1:
        raise CursorFormatError("unsupported cursor payload")
    if (
        not isinstance(payload.get("q"), str)
        or not isinstance(payload.get("i"), str)
        or not isinstance(payload.get("k"), list)
    ):
        raise CursorFormatError("malformed cursor payload")
    return payload
'''

QUERY = r'''from functools import cmp_to_key

from cursor import CursorFormatError, decode_cursor, encode_cursor, query_fingerprint

_REQUEST_KEYS = {"filters", "sort", "page_size", "cursor"}
_FILTER_KEYS = {"status", "min_score"}
_SORT_FIELDS = {"score", "created_at", "id"}
_DIRECTIONS = {"asc", "desc"}


class QueryError(Exception):
    """Raised when a query, row set, or cursor is invalid."""


def _is_nonempty_string(value):
    return isinstance(value, str) and value != ""


def _validate_rows(rows):
    if not isinstance(rows, list):
        raise QueryError("rows must be a list")
    seen_ids = set()
    created_kind = None
    for row in rows:
        if not isinstance(row, dict):
            raise QueryError("every row must be a dict")
        for key in ("id", "status", "score", "created_at"):
            if key not in row:
                raise QueryError("missing required row field: " + key)
        row_id = row["id"]
        if not _is_nonempty_string(row_id):
            raise QueryError("id must be a nonempty string")
        if row_id in seen_ids:
            raise QueryError("id must be unique")
        seen_ids.add(row_id)
        if not _is_nonempty_string(row["status"]):
            raise QueryError("status must be a nonempty string")
        if type(row["score"]) is not int:
            raise QueryError("score must be an integer")
        created_at = row["created_at"]
        if type(created_at) is int:
            kind = "int"
        elif _is_nonempty_string(created_at):
            kind = "str"
        else:
            raise QueryError("created_at must be an integer or a nonempty string")
        if created_kind is None:
            created_kind = kind
        elif created_kind != kind:
            raise QueryError("created_at types must be homogeneous")
    return created_kind


def _validate_request(request):
    if not isinstance(request, dict):
        raise QueryError("request must be a dict")
    if set(request) - _REQUEST_KEYS:
        raise QueryError("request has unknown keys")
    if "sort" not in request or "page_size" not in request:
        raise QueryError("sort and page_size are required")
    raw_sort = request["sort"]
    if not isinstance(raw_sort, list) or not raw_sort or len(raw_sort) > 3:
        raise QueryError("sort must be a nonempty list of at most three items")
    pairs = []
    seen_fields = set()
    for item in raw_sort:
        if not isinstance(item, dict) or set(item) != {"field", "direction"}:
            raise QueryError("each sort item must have exactly field and direction")
        field = item["field"]
        direction = item["direction"]
        if not isinstance(field, str) or field not in _SORT_FIELDS:
            raise QueryError("unsupported sort field")
        if not isinstance(direction, str) or direction not in _DIRECTIONS:
            raise QueryError("unsupported sort direction")
        if field in seen_fields:
            raise QueryError("duplicate sort field")
        seen_fields.add(field)
        pairs.append((field, direction))
    page_size = request["page_size"]
    if type(page_size) is not int or not 1 <= page_size <= 100:
        raise QueryError("page_size must be an integer from 1 to 100")
    raw_filters = request.get("filters", {})
    if not isinstance(raw_filters, dict):
        raise QueryError("filters must be a dict")
    if set(raw_filters) - _FILTER_KEYS:
        raise QueryError("filters has unknown keys")
    filters = {}
    if "status" in raw_filters:
        status = raw_filters["status"]
        if not _is_nonempty_string(status):
            raise QueryError("filters.status must be a nonempty string")
        filters["status"] = status
    if "min_score" in raw_filters:
        min_score = raw_filters["min_score"]
        if type(min_score) is not int:
            raise QueryError("filters.min_score must be an integer")
        filters["min_score"] = min_score
    cursor = request.get("cursor")
    if cursor is not None and not _is_nonempty_string(cursor):
        raise QueryError("cursor must be omitted, None, or a nonempty string")
    return filters, pairs, page_size, cursor


def _compare(left, right, specs):
    for field, direction in specs:
        a = left[field]
        b = right[field]
        if a == b:
            continue
        if direction == "asc":
            return -1 if a < b else 1
        return 1 if a < b else -1
    return 0


def _validate_boundary(payload, specs, created_kind):
    values = payload.get("k")
    if not isinstance(values, list) or len(values) != len(specs):
        raise QueryError("cursor boundary has the wrong shape")
    for (field, _), value in zip(specs, values):
        if field == "score":
            if type(value) is not int:
                raise QueryError("cursor score boundary has the wrong type")
        elif field == "created_at":
            if created_kind == "int":
                if type(value) is not int:
                    raise QueryError("cursor created_at boundary has the wrong type")
            elif created_kind == "str":
                if not _is_nonempty_string(value):
                    raise QueryError("cursor created_at boundary has the wrong type")
            else:
                raise QueryError("cursor boundary cannot be checked without rows")
        elif not _is_nonempty_string(value):
            raise QueryError("cursor id boundary has the wrong type")
    boundary = {field: value for (field, _), value in zip(specs, values)}
    if boundary.get("id") != payload.get("i"):
        raise QueryError("cursor boundary is inconsistent")
    return boundary


def paginate(rows, request):
    created_kind = _validate_rows(rows)
    filters, pairs, page_size, cursor = _validate_request(request)
    specs = list(pairs)
    if "id" not in {field for field, _ in pairs}:
        specs.append(("id", "asc"))
    try:
        fingerprint = query_fingerprint(rows, filters, pairs, page_size)
    except (TypeError, ValueError) as exc:
        raise QueryError("rows must contain JSON-compatible values") from exc
    selected = []
    for row in rows:
        if "status" in filters and row["status"] != filters["status"]:
            continue
        if "min_score" in filters and row["score"] < filters["min_score"]:
            continue
        selected.append(row)
    selected.sort(key=cmp_to_key(lambda left, right: _compare(left, right, specs)))
    if cursor is not None:
        try:
            payload = decode_cursor(cursor)
        except CursorFormatError as exc:
            raise QueryError("invalid cursor") from exc
        if payload.get("q") != fingerprint:
            raise QueryError("cursor does not match this query")
        boundary = _validate_boundary(payload, specs, created_kind)
        selected = [row for row in selected if _compare(row, boundary, specs) > 0]
    page = selected[:page_size]
    next_cursor = None
    if len(selected) > page_size:
        last = page[-1]
        next_cursor = encode_cursor(
            fingerprint, last["id"], [last[field] for field, _ in specs]
        )
    return {"items": [dict(row) for row in page], "next_cursor": next_cursor}
'''


def main():
    workspace = Path(sys.argv[1])
    (workspace / "cursor.py").write_text(CURSOR, encoding="utf-8")
    (workspace / "query.py").write_text(QUERY, encoding="utf-8")


if __name__ == "__main__":
    main()
