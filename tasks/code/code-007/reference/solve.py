"""Reference repair for code-007: snapshot-consistent bidirectional scalable pagination."""
import sys
from pathlib import Path

CURSOR = r'''"""Self-contained, integrity-checked, pre-compressed snapshot cursor for code-007."""
import base64
import hashlib
import hmac
import json
import zlib

_SECRET = b"verifyflow-code-007-snapshot-cursor-v5"
_VERSION = 5
_PREFIX = b"VC5\x00"
_TAG_BYTES = 16


class CursorFormatError(Exception):
    pass


def encode_cursor(header, packed_snapshot):
    """Build a signed cursor from a small header and the already-compressed snapshot."""
    header_bytes = json.dumps(
        header, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")
    body = (
        _PREFIX
        + len(header_bytes).to_bytes(4, "big")
        + header_bytes
        + packed_snapshot
    )
    tag = hmac.new(_SECRET, body, hashlib.sha256).digest()[:_TAG_BYTES]
    return base64.urlsafe_b64encode(body + tag).decode("ascii").rstrip("=")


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
    if len(token) <= _TAG_BYTES + len(_PREFIX) + 4:
        raise CursorFormatError("cursor is too short")
    body, tag = token[:-_TAG_BYTES], token[-_TAG_BYTES:]
    expected = hmac.new(_SECRET, body, hashlib.sha256).digest()[:_TAG_BYTES]
    if not hmac.compare_digest(tag, expected):
        raise CursorFormatError("cursor integrity check failed")
    if not body.startswith(_PREFIX):
        raise CursorFormatError("unsupported cursor version")
    offset = len(_PREFIX)
    header_length = int.from_bytes(body[offset:offset + 4], "big")
    offset += 4
    if header_length <= 0 or offset + header_length > len(body):
        raise CursorFormatError("cursor header length is invalid")
    header_bytes = body[offset:offset + header_length]
    packed_snapshot = body[offset + header_length:]
    try:
        header = json.loads(header_bytes.decode("ascii"))
    except Exception as exc:
        raise CursorFormatError("cursor header is corrupt") from exc
    if not isinstance(header, dict) or header.get("v") != _VERSION:
        raise CursorFormatError("unsupported cursor header")
    return header, packed_snapshot


def pack_rows(rows):
    raw = json.dumps(
        rows, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")
    return zlib.compress(raw, 6)


def unpack_rows(packed_snapshot):
    try:
        decompressor = zlib.decompressobj()
        raw = decompressor.decompress(packed_snapshot) + decompressor.flush()
        if not decompressor.eof or decompressor.unused_data or decompressor.unconsumed_tail:
            raise CursorFormatError("cursor snapshot has trailing data")
        rows = json.loads(raw.decode("ascii"))
    except CursorFormatError:
        raise
    except Exception as exc:
        raise CursorFormatError("cursor snapshot is corrupt") from exc
    if not isinstance(rows, list):
        raise CursorFormatError("cursor snapshot is not a list")
    return rows
'''

QUERY = r'''"""Snapshot-consistent filtered pagination with bidirectional scalable cursors.

The first call validates every input, freezes the ordered matching rows and
packs them once.  Later calls validate the current rows argument completely,
then answer purely from the pre-compressed snapshot carried in the cursor.
A cursor encodes the 0-based start position of one page; the same format is
used for both next_cursor and prev_cursor, so either can navigate to its page.
The cursor header also binds the normalised query parameters (filters, sort,
page_size and where) and carries the frozen facets histogram.
"""
import copy
import hashlib
import json
import math
from functools import cmp_to_key

from cursor import CursorFormatError, decode_cursor, encode_cursor, pack_rows, unpack_rows

_REQUEST_KEYS = {"filters", "sort", "page_size", "cursor", "where"}
_FILTER_KEYS = {"status", "status_not", "status_in", "min_score", "max_score"}
_SORT_FIELDS = {"score", "created_at", "id"}
_DIRECTIONS = {"asc", "desc"}
_WHERE_FIELDS = {"id", "status", "score", "created_at"}
_WHERE_OPS = {"eq", "ne", "lt", "le", "gt", "ge", "in", "not_in"}
_WHERE_MAX_DEPTH = 4
_WHERE_MAX_CONDITIONS = 64
_WHERE_MAX_CHILDREN = 32
_WHERE_MAX_IN_ITEMS = 16
_MISSING = object()
# Content-addressed cache of already-decoded snapshot pages.  This is only a
# speed optimisation: every cursor is still fully self-contained and decoding
# works without it (e.g. in a brand-new process).  Cached snapshots always
# come from cursor bytes, never from caller-owned rows.
_ORDERED_CACHE = {}
_ORDERED_CACHE_LIMIT = 4


class QueryError(Exception):
    """Raised when a query, row set, or cursor is invalid."""


def _is_nonempty_string(value):
    return type(value) is str and value != ""


def _ordered_from_cursor(packed):
    key = hashlib.blake2b(packed, digest_size=16).digest()
    cached = _ORDERED_CACHE.get(key)
    if cached is not None:
        return cached
    ordered = unpack_rows(packed)
    if len(_ORDERED_CACHE) >= _ORDERED_CACHE_LIMIT:
        _ORDERED_CACHE.pop(next(iter(_ORDERED_CACHE)))
    _ORDERED_CACHE[key] = ordered
    return ordered


def _validate_json_container(value, active):
    """Reject anything that is not a finite, acyclic, plain JSON value."""
    kind = type(value)
    marker = id(value)
    if marker in active:
        raise QueryError("rows must not contain cyclic values")
    active.add(marker)
    if kind is list:
        for item in value:
            item_kind = type(item)
            if item_kind is str or item_kind is int or item_kind is bool or item is None:
                continue
            if item_kind is float:
                if not math.isfinite(item):
                    raise QueryError("rows must contain only finite JSON numbers")
                continue
            if item_kind is dict or item_kind is list:
                _validate_json_container(item, active)
                continue
            raise QueryError("rows must contain only JSON-compatible values")
    else:
        for key, item in value.items():
            if type(key) is not str:
                raise QueryError("JSON object keys must be strings")
            item_kind = type(item)
            if item_kind is str or item_kind is int or item_kind is bool or item is None:
                continue
            if item_kind is float:
                if not math.isfinite(item):
                    raise QueryError("rows must contain only finite JSON numbers")
                continue
            if item_kind is dict or item_kind is list:
                _validate_json_container(item, active)
                continue
            raise QueryError("rows must contain only JSON-compatible values")
    active.discard(marker)


_REQUIRED_ROW_KEYS = {"id", "status", "score", "created_at"}

def _validate_rows(rows):
    if type(rows) is not list:
        raise QueryError("rows must be a list")
    seen_ids = set()
    created_kind = None
    isfinite = math.isfinite
    for row in rows:
        if type(row) is not dict:
            raise QueryError("every row must be a dict")
        try:
            row_id = row["id"]
            status = row["status"]
            score = row["score"]
            created_at = row["created_at"]
        except KeyError as exc:
            raise QueryError("missing required row field") from exc
        if type(row_id) is not str or row_id == "":
            raise QueryError("id must be a nonempty string")
        if row_id in seen_ids:
            raise QueryError("id must be unique")
        seen_ids.add(row_id)
        if type(status) is not str or status == "":
            raise QueryError("status must be a nonempty string")
        if type(score) is not int:
            raise QueryError("score must be an integer")
        if type(created_at) is int:
            kind = "int"
        elif type(created_at) is str and created_at != "":
            kind = "str"
        else:
            raise QueryError("created_at must be an integer or a nonempty string")
        if created_kind is None:
            created_kind = kind
        elif created_kind != kind:
            raise QueryError("created_at types must be homogeneous")
    active = set()
    required = _REQUIRED_ROW_KEYS
    for row in rows:
        for key, item in row.items():
            if type(key) is not str:
                raise QueryError("JSON object keys must be strings")
            if key in required:
                continue
            item_kind = type(item)
            if item_kind is str or item_kind is int or item_kind is bool or item is None:
                continue
            if item_kind is float:
                if not isfinite(item):
                    raise QueryError("rows must contain only finite JSON numbers")
                continue
            if item_kind is list:
                marker = id(item)
                if marker in active:
                    raise QueryError("rows must not contain cyclic values")
                active.add(marker)
                for entry in item:
                    entry_kind = type(entry)
                    if entry_kind is str or entry_kind is int \
                            or entry_kind is bool or entry is None:
                        continue
                    if entry_kind is list or entry_kind is dict:
                        try:
                            _validate_json_container(entry, active)
                        except RecursionError as exc:
                            raise QueryError("rows are nested too deeply") from exc
                    elif entry_kind is float:
                        if not isfinite(entry):
                            raise QueryError("rows must contain only finite JSON numbers")
                    else:
                        raise QueryError("rows must contain only JSON-compatible values")
                active.discard(marker)
                continue
            if item_kind is dict:
                marker = id(item)
                if marker in active:
                    raise QueryError("rows must not contain cyclic values")
                active.add(marker)
                for inner_key, entry in item.items():
                    if type(inner_key) is not str:
                        raise QueryError("JSON object keys must be strings")
                    entry_kind = type(entry)
                    if entry_kind is str or entry_kind is int \
                            or entry_kind is bool or entry is None:
                        continue
                    if entry_kind is list or entry_kind is dict:
                        try:
                            _validate_json_container(entry, active)
                        except RecursionError as exc:
                            raise QueryError("rows are nested too deeply") from exc
                    elif entry_kind is float:
                        if not isfinite(entry):
                            raise QueryError("rows must contain only finite JSON numbers")
                    else:
                        raise QueryError("rows must contain only JSON-compatible values")
                active.discard(marker)
                continue
            raise QueryError("rows must contain only JSON-compatible values")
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
    if "status_not" in raw_filters:
        status_not = raw_filters["status_not"]
        if not _is_nonempty_string(status_not):
            raise QueryError("filters.status_not must be a nonempty string")
        filters["status_not"] = status_not
    if "status_in" in raw_filters:
        values = raw_filters["status_in"]
        if not isinstance(values, list) or not 1 <= len(values) <= 10:
            raise QueryError("filters.status_in must be a list of 1 to 10 nonempty strings")
        for value in values:
            if not _is_nonempty_string(value):
                raise QueryError("filters.status_in entries must be nonempty strings")
        # Order and duplicates are normalised away for cursor binding.
        filters["status_in"] = sorted(set(values))
    for key in ("min_score", "max_score"):
        if key in raw_filters:
            bound = raw_filters[key]
            if type(bound) is not int:
                raise QueryError("filters." + key + " must be an integer")
            filters[key] = bound
    return filters


def _where_value_kind(field, value, kinds):
    if field == "id" or field == "status":
        if type(value) is not str or value == "":
            raise QueryError("where value for " + field + " must be a nonempty string")
        return None
    if field == "score":
        if type(value) is not int:
            raise QueryError("where value for score must be an integer")
        return None
    if type(value) is int:
        kinds.add("int")
        return "int"
    if type(value) is str and value != "":
        kinds.add("str")
        return "str"
    raise QueryError("where value for created_at must be an integer or a nonempty string")


def _where_canonical(node):
    return json.dumps(
        node, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def _normalise_where_node(node, depth, counter, kinds):
    if depth > _WHERE_MAX_DEPTH:
        raise QueryError("where nesting depth exceeds " + str(_WHERE_MAX_DEPTH))
    if type(node) is not dict:
        raise QueryError("where node must be a dict")
    if len(node) == 1:
        key = next(iter(node))
        if key == "and" or key == "or":
            children = node[key]
            if type(children) is not list or not 1 <= len(children) <= _WHERE_MAX_CHILDREN:
                raise QueryError(
                    "where " + key + " must be a non-empty list of 1 to "
                    + str(_WHERE_MAX_CHILDREN) + " nodes"
                )
            unique = {}
            for child in children:
                normalised_child = _normalise_where_node(child, depth + 1, counter, kinds)
                unique[_where_canonical(normalised_child)] = normalised_child
            return {key: [unique[key] for key in sorted(unique)]}
        if key == "not":
            return {"not": _normalise_where_node(node[key], depth + 1, counter, kinds)}
    if len(node) != 3 or set(node) != {"field", "op", "value"}:
        raise QueryError("where condition must have exactly field, op and value")
    field = node["field"]
    op = node["op"]
    value = node["value"]
    if type(field) is not str or field not in _WHERE_FIELDS:
        raise QueryError("unsupported where field")
    if type(op) is not str or op not in _WHERE_OPS:
        raise QueryError("unsupported where op")
    counter[0] += 1
    if counter[0] > _WHERE_MAX_CONDITIONS:
        raise QueryError("where has too many condition nodes")
    if op == "in" or op == "not_in":
        if type(value) is not list or not 1 <= len(value) <= _WHERE_MAX_IN_ITEMS:
            raise QueryError(
                "where " + op + " value must be a list of 1 to "
                + str(_WHERE_MAX_IN_ITEMS) + " entries"
            )
        entry_kinds = set()
        entries = []
        for entry in value:
            entry_kind = _where_value_kind(field, entry, kinds)
            if entry_kind is not None:
                entry_kinds.add(entry_kind)
            entries.append(entry)
        if len(entry_kinds) > 1:
            raise QueryError("where created_at list entries must have one type")
        unique = {}
        for entry in entries:
            entry_key = (0, entry) if type(entry) is int else (1, entry)
            unique.setdefault(entry_key, entry)
        normalised_value = [unique[key] for key in sorted(unique)]
    else:
        _where_value_kind(field, value, kinds)
        normalised_value = value
    return {"field": field, "op": op, "value": normalised_value}


def _normalise_where(raw):
    if type(raw) is not dict:
        raise QueryError("where must be a node dict")
    kinds = set()
    normalised = _normalise_where_node(raw, 1, [0], kinds)
    return normalised, frozenset(kinds)


def _check_where_created_kind(kinds, snapshot_kind):
    if not kinds or snapshot_kind is None:
        return
    if kinds - {snapshot_kind}:
        raise QueryError("where created_at value type does not match the rows")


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
    where_norm = None
    where_kinds = frozenset()
    if "where" in request:
        where_norm, where_kinds = _normalise_where(request["where"])
    cursor = request.get("cursor")
    if cursor is not None and not _is_nonempty_string(cursor):
        raise QueryError("cursor must be omitted, None, or a nonempty string")
    return filters, pairs, page_size, cursor, where_norm, where_kinds


def _match_where(node, row):
    if "and" in node:
        for child in node["and"]:
            if not _match_where(child, row):
                return False
        return True
    if "or" in node:
        for child in node["or"]:
            if _match_where(child, row):
                return True
        return False
    if "not" in node:
        return not _match_where(node["not"], row)
    field = node["field"]
    op = node["op"]
    value = node["value"]
    actual = row[field]
    if op == "eq":
        return actual == value
    if op == "ne":
        return actual != value
    if op == "lt":
        return actual < value
    if op == "le":
        return actual <= value
    if op == "gt":
        return actual > value
    if op == "ge":
        return actual >= value
    if op == "in":
        return actual in value
    return actual not in value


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


def _ordered(snapshot, filters, where_norm, specs):
    status = filters.get("status")
    status_not = filters.get("status_not")
    status_in = filters.get("status_in")
    min_score = filters.get("min_score")
    max_score = filters.get("max_score")
    selected = []
    for row in snapshot:
        if status is not None and row["status"] != status:
            continue
        if status_not is not None and row["status"] == status_not:
            continue
        if status_in is not None and row["status"] not in status_in:
            continue
        if min_score is not None and row["score"] < min_score:
            continue
        if max_score is not None and row["score"] > max_score:
            continue
        if where_norm is not None and not _match_where(where_norm, row):
            continue
        selected.append(row)
    selected.sort(key=cmp_to_key(lambda left, right: _compare(left, right, specs)))
    return selected


def _compute_facets(ordered):
    counts = {}
    for row in ordered:
        status = row["status"]
        counts[status] = counts.get(status, 0) + 1
    return {key: counts[key] for key in sorted(counts)}


def _decode_header_facets(raw):
    if type(raw) is not dict:
        raise QueryError("cursor facets are malformed")
    facets = {}
    for key, value in raw.items():
        if type(key) is not str or key == "":
            raise QueryError("cursor facet keys are malformed")
        if type(value) is not int or value < 1:
            raise QueryError("cursor facet counts are malformed")
        facets[key] = value
    if list(facets) != sorted(facets):
        raise QueryError("cursor facet keys are not sorted")
    return facets


def _cursor_header(filters, pairs, page_size, position, where_norm, facets):
    return {
        "v": 5,
        "filters": filters,
        "sort": [[field, direction] for field, direction in pairs],
        "page_size": page_size,
        "where": where_norm,
        "facets": facets,
        "position": position,
    }


def paginate(rows, request):
    row_created_kind = _validate_rows(rows)
    filters, pairs, page_size, cursor, where_norm, where_kinds = _validate_request(request)
    specs = list(pairs)
    if "id" not in {field for field, _ in pairs}:
        specs.append(("id", "asc"))

    if cursor is None:
        _check_where_created_kind(where_kinds, row_created_kind)
        ordered = _ordered(rows, filters, where_norm, specs)
        packed = pack_rows(ordered)
        facets = _compute_facets(ordered)
        position = 0
    else:
        try:
            header, packed = decode_cursor(cursor)
        except CursorFormatError as exc:
            raise QueryError("invalid cursor") from exc
        if header.get("filters") != filters:
            raise QueryError("cursor filters do not match this query")
        expected_sort = [[field, direction] for field, direction in pairs]
        if header.get("sort") != expected_sort:
            raise QueryError("cursor sort does not match this query")
        if type(header.get("page_size")) is not int or header.get("page_size") != page_size:
            raise QueryError("cursor page_size does not match this query")
        if header.get("where", _MISSING) != where_norm:
            raise QueryError("cursor where does not match this query")
        position = header.get("position")
        if type(position) is not int or position < 0 or position % page_size != 0:
            raise QueryError("cursor position is malformed")
        try:
            ordered = _ordered_from_cursor(packed)
        except CursorFormatError as exc:
            raise QueryError("invalid cursor snapshot") from exc
        if position >= len(ordered):
            raise QueryError("cursor position is out of range")
        snapshot_kind = "int" if type(ordered[0]["created_at"]) is int else "str"
        _check_where_created_kind(where_kinds, snapshot_kind)
        facets = _decode_header_facets(header.get("facets"))

    total = len(ordered)
    if total == 0:
        return {
            "items": [],
            "next_cursor": None,
            "prev_cursor": None,
            "total_items": 0,
            "total_pages": 0,
            "page_number": 0,
            "facets": {},
        }

    total_pages = (total + page_size - 1) // page_size
    page_number = position // page_size + 1
    page = ordered[position:position + page_size]
    following = position + page_size
    next_cursor = None
    if following < total:
        next_cursor = encode_cursor(
            _cursor_header(filters, pairs, page_size, following, where_norm, facets), packed
        )
    prev_cursor = None
    if position > 0:
        prev_cursor = encode_cursor(
            _cursor_header(filters, pairs, page_size, position - page_size, where_norm, facets),
            packed,
        )
    items = [copy.deepcopy(row) for row in page]
    return {
        "items": items,
        "next_cursor": next_cursor,
        "prev_cursor": prev_cursor,
        "total_items": total,
        "total_pages": total_pages,
        "page_number": page_number,
        "facets": facets,
    }
'''


def main():
    workspace = Path(sys.argv[1])
    (workspace / "cursor.py").write_text(CURSOR, encoding="utf-8")
    (workspace / "query.py").write_text(QUERY, encoding="utf-8")


if __name__ == "__main__":
    main()
