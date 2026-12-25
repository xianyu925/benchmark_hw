"""Reference repair for code-007: snapshot-consistent self-contained pagination."""
import sys
from pathlib import Path

CURSOR = r'''"""Self-contained, integrity-checked snapshot cursor for code-007."""
import base64
import hashlib
import hmac
import json
import zlib

_SECRET = b"verifyflow-code-007-snapshot-cursor-v2"
_VERSION = 2
_TAG_BYTES = 16


class CursorFormatError(Exception):
    pass


def encode_cursor(document):
    """Encode a versioned cursor document as URL-safe base64 text."""
    raw = json.dumps(
        document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    packed = zlib.compress(raw, 9)
    tag = hmac.new(_SECRET, packed, hashlib.sha256).digest()[:_TAG_BYTES]
    return base64.urlsafe_b64encode(packed + tag).decode("ascii").rstrip("=")


def decode_cursor(cursor):
    if not isinstance(cursor, str) or cursor == "":
        raise CursorFormatError("cursor must be a nonempty string")
    try:
        encoded = cursor.encode("ascii")
    except UnicodeEncodeError as exc:
        raise CursorFormatError("cursor must be ASCII") from exc
    try:
        padded = encoded + b"=" * ((-len(encoded)) % 4)
        token = base64.b64decode(padded, altchars=b"-_", validate=True)
        if base64.urlsafe_b64encode(token).decode("ascii").rstrip("=") != cursor:
            raise CursorFormatError("cursor encoding is not canonical")
    except CursorFormatError:
        raise
    except Exception as exc:
        raise CursorFormatError("cursor is not valid base64") from exc
    if len(token) <= _TAG_BYTES:
        raise CursorFormatError("cursor is too short")
    packed, tag = token[:-_TAG_BYTES], token[-_TAG_BYTES:]
    expected = hmac.new(_SECRET, packed, hashlib.sha256).digest()[:_TAG_BYTES]
    if not hmac.compare_digest(tag, expected):
        raise CursorFormatError("cursor integrity check failed")
    try:
        decompressor = zlib.decompressobj()
        raw = decompressor.decompress(packed) + decompressor.flush()
        if not decompressor.eof or decompressor.unused_data or decompressor.unconsumed_tail:
            raise CursorFormatError("cursor payload has trailing data")
        document = json.loads(raw.decode("utf-8"))
    except CursorFormatError:
        raise
    except Exception as exc:
        raise CursorFormatError("cursor payload is corrupt") from exc
    if not isinstance(document, dict) or document.get("v") != _VERSION:
        raise CursorFormatError("unsupported cursor payload")
    return document
'''

QUERY = r'''"""Snapshot-consistent filtered pagination.

The first call (no cursor) freezes a deep copy of the validated rows and
embeds that whole snapshot in the cursor.  Later calls still validate the
current rows argument, but every page and every ordering decision comes from
the snapshot inside the cursor.
"""
import copy
import json
import math
from functools import cmp_to_key

from cursor import CursorFormatError, decode_cursor, encode_cursor

_REQUEST_KEYS = {"filters", "sort", "page_size", "cursor"}
_FILTER_KEYS = {"status", "min_score"}
_SORT_FIELDS = {"score", "created_at", "id"}
_DIRECTIONS = {"asc", "desc"}
_REQUIRED_ROW_FIELDS = ("id", "status", "score", "created_at")


class QueryError(Exception):
    """Raised when a query, row set, or cursor is invalid."""


def _is_nonempty_string(value):
    return isinstance(value, str) and value != ""


def _check_json_value(value, seen):
    """Reject anything that is not a finite, acyclic, plain JSON value."""
    kind = type(value)
    if value is None or kind is str or kind is bool or kind is int:
        return
    if kind is float:
        if not math.isfinite(value):
            raise QueryError("rows must contain only finite JSON numbers")
        return
    if kind is list:
        marker = id(value)
        if marker in seen:
            raise QueryError("rows must not contain cyclic values")
        seen.add(marker)
        try:
            for item in value:
                _check_json_value(item, seen)
        finally:
            seen.discard(marker)
        return
    if kind is dict:
        marker = id(value)
        if marker in seen:
            raise QueryError("rows must not contain cyclic values")
        seen.add(marker)
        try:
            for key, item in value.items():
                if type(key) is not str:
                    raise QueryError("JSON object keys must be strings")
                _check_json_value(item, seen)
        finally:
            seen.discard(marker)
        return
    raise QueryError("rows must contain only JSON-compatible values")


def _validate_rows(rows):
    if not isinstance(rows, list):
        raise QueryError("rows must be a list")
    seen_ids = set()
    created_kind = None
    for row in rows:
        if not isinstance(row, dict):
            raise QueryError("every row must be a dict")
        for key in _REQUIRED_ROW_FIELDS:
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
        try:
            _check_json_value(row, set())
        except RecursionError as exc:
            raise QueryError("rows are nested too deeply") from exc
    return created_kind


def _normalise_filters(raw_filters):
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
    return filters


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
    filters = _normalise_filters(request.get("filters", {}))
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


def _ordered(snapshot, filters, specs):
    selected = []
    for row in snapshot:
        if "status" in filters and row["status"] != filters["status"]:
            continue
        if "min_score" in filters and row["score"] < filters["min_score"]:
            continue
        selected.append(row)
    selected.sort(key=cmp_to_key(lambda left, right: _compare(left, right, specs)))
    return selected


def _cursor_payload(filters, pairs, page_size, position, snapshot):
    return {
        "v": 2,
        "filters": filters,
        "sort": [[field, direction] for field, direction in pairs],
        "page_size": page_size,
        "position": position,
        "rows": snapshot,
    }


def paginate(rows, request):
    _validate_rows(rows)
    filters, pairs, page_size, cursor = _validate_request(request)
    specs = list(pairs)
    if "id" not in {field for field, _ in pairs}:
        specs.append(("id", "asc"))

    if cursor is None:
        # The snapshot is a full deep copy, so later in-place edits of the
        # caller's list, records, or nested values cannot reach it.
        snapshot = copy.deepcopy(rows)
        position = 0
    else:
        try:
            payload = decode_cursor(cursor)
        except CursorFormatError as exc:
            raise QueryError("invalid cursor") from exc
        if not isinstance(payload, dict) or payload.get("v") != 2:
            raise QueryError("invalid cursor payload")
        if payload.get("filters") != filters:
            raise QueryError("cursor filters do not match this query")
        expected_sort = [[field, direction] for field, direction in pairs]
        if payload.get("sort") != expected_sort:
            raise QueryError("cursor sort does not match this query")
        if type(payload.get("page_size")) is not int or payload.get("page_size") != page_size:
            raise QueryError("cursor page_size does not match this query")
        position = payload.get("position")
        if type(position) is not int:
            raise QueryError("cursor position is malformed")
        snapshot = payload.get("rows")
        try:
            _validate_rows(snapshot)
        except QueryError as exc:
            raise QueryError("cursor snapshot is invalid") from exc

    ordered = _ordered(snapshot, filters, specs)
    if cursor is not None and not 0 <= position < len(ordered):
        raise QueryError("cursor position is invalid")

    page = ordered[position:position + page_size]
    next_cursor = None
    following = position + page_size
    if following < len(ordered):
        next_cursor = encode_cursor(
            _cursor_payload(filters, pairs, page_size, following, snapshot)
        )
    return {"items": [copy.deepcopy(row) for row in page], "next_cursor": next_cursor}
'''


def main():
    workspace = Path(sys.argv[1])
    (workspace / "cursor.py").write_text(CURSOR, encoding="utf-8")
    (workspace / "query.py").write_text(QUERY, encoding="utf-8")


if __name__ == "__main__":
    main()
