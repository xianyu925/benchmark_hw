"""Regression tests for code-007: isolated temporary repository copies only."""
import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import cli

SOURCE = cli.ROOT
TASK_ID = "code-007"

# An independent correct solution with a different cursor envelope and a
# different snapshotting strategy: standard base64 of zlib-compressed JSON whose
# SHA-256 checksum is delimited by a newline.  Cursors carry the already
# filtered/ordered snapshot plus the target page's 0-based start index, so the
# same cursor format serves both next_cursor and prev_cursor.  The flags let
# the tests derive deliberately broken candidates from the same source.
ALT_QUERY = r"""import base64
import copy
import hashlib
import json
import math
import zlib
from functools import cmp_to_key

_SALT = b"verifyflow-code-007-alternate-snapshot-envelope-v5"
_SNAPSHOT_IN_CURSOR = True
_CHECKSUM = True
_COMPRESS = True
_NORMALIZE_STATUS_IN = True
_IGNORE_STATUS_IN_BINDING = False
_TOTALS_FROM_CURRENT = False
_PAGE_NUMBER_ZERO_BASED = False
_FLOOR_TOTAL_PAGES = False
_WHERE_SORT_IN = True
_WHERE_DEDUP_IN = True
_WHERE_SORT_COMBINATORS = True
_WHERE_DEDUP_COMBINATORS = True
_WHERE_BIND = True
_WHERE_IGNORE = False
_WHERE_AND_AS_OR = False
_WHERE_NOT_IGNORED = False
_WHERE_LE_AS_LT = False
_WHERE_GE_AS_GT = False
_WHERE_NOT_IN_AS_IN = False
_ALLOW_BOOL_AS_INT = False
_WHERE_ALLOW_CREATED_MISMATCH = False
_WHERE_DEPTH_LIMIT = 4
_FACETS_FROM_CURRENT = False
_FACETS_UNFILTERED = False
_FACETS_UNSORTED = False
_FACETS_WRONG_TYPE = False
_FACETS_INCLUDE_ZERO = False


class QueryError(Exception):
    pass


def _fail(message):
    raise QueryError(message)


def _json_ok(value, active):
    kind = type(value)
    if kind is dict:
        marker = id(value)
        if marker in active:
            _fail("rows must not contain cycles")
        active.add(marker)
        try:
            for key, item in value.items():
                if type(key) is not str:
                    _fail("JSON object keys must be strings")
                item_kind = type(item)
                if item_kind is int or item_kind is str or item is None or item_kind is bool:
                    continue
                if item_kind is float:
                    if not math.isfinite(item):
                        _fail("rows must contain only finite JSON numbers")
                    continue
                if item_kind is dict or item_kind is list:
                    _json_ok(item, active)
                    continue
                _fail("rows must contain only JSON-compatible values")
        finally:
            active.discard(marker)
        return
    if kind is list:
        marker = id(value)
        if marker in active:
            _fail("rows must not contain cycles")
        active.add(marker)
        try:
            for item in value:
                item_kind = type(item)
                if item_kind is int or item_kind is str or item is None or item_kind is bool:
                    continue
                if item_kind is float:
                    if not math.isfinite(item):
                        _fail("rows must contain only finite JSON numbers")
                    continue
                if item_kind is dict or item_kind is list:
                    _json_ok(item, active)
                    continue
                _fail("rows must contain only JSON-compatible values")
        finally:
            active.discard(marker)
        return
    _fail("rows must contain only JSON-compatible values")


def _check_rows(rows):
    if not isinstance(rows, list):
        _fail("rows must be a list")
    ids = set()
    created_kind = None
    for row in rows:
        if not isinstance(row, dict):
            _fail("every row must be a dict")
        for field in ("id", "status", "score", "created_at"):
            if field not in row:
                _fail("missing row field")
        row_id = row["id"]
        if not isinstance(row_id, str) or not row_id:
            _fail("bad id")
        if row_id in ids:
            _fail("duplicate id")
        ids.add(row_id)
        if not isinstance(row["status"], str) or not row["status"]:
            _fail("bad status")
        if type(row["score"]) is not int:
            _fail("bad score")
        created_at = row["created_at"]
        if type(created_at) is int:
            here = "int"
        elif isinstance(created_at, str) and created_at:
            here = "str"
        else:
            _fail("bad created_at")
        if created_kind is None:
            created_kind = here
        elif created_kind != here:
            _fail("created_at types are mixed")
        for key, item in row.items():
            if type(key) is not str:
                _fail("JSON object keys must be strings")
            item_kind = type(item)
            if item_kind is int or item_kind is str or item is None or item_kind is bool:
                continue
            if item_kind is float:
                if not math.isfinite(item):
                    _fail("rows must contain only finite JSON numbers")
                continue
            if item_kind is dict or item_kind is list:
                try:
                    _json_ok(item, set())
                except RecursionError:
                    _fail("rows are nested too deeply")
                continue
            _fail("rows must contain only JSON-compatible values")
    return created_kind


def _where_is_int(value):
    if _ALLOW_BOOL_AS_INT:
        return isinstance(value, int)
    return type(value) is int


def _where_scalar(field, value, kinds):
    if field in ("id", "status"):
        if not isinstance(value, str) or not value:
            _fail("where value must be a nonempty string")
        return None
    if field == "score":
        if not _where_is_int(value):
            _fail("where score value must be an integer")
        return None
    if _where_is_int(value):
        kinds.add("int")
        return "int"
    if isinstance(value, str) and value:
        kinds.add("str")
        return "str"
    _fail("where created_at value must match the rows type")


def _where_key(value):
    if type(value) is int:
        return (0, value)
    return (1, value)


def _where_canon(node):
    return json.dumps(
        node, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def _parse_where_node(node, depth, stats, kinds):
    if _WHERE_DEPTH_LIMIT >= 0 and depth > _WHERE_DEPTH_LIMIT:
        _fail("where nesting is too deep")
    if not isinstance(node, dict):
        _fail("where node must be a dict")
    if len(node) == 1:
        name = next(iter(node))
        if name == "and" or name == "or":
            children = node[name]
            if not isinstance(children, list) or not 1 <= len(children) <= 32:
                _fail("where list must hold 1 to 32 nodes")
            normalised = []
            for child in children:
                normalised.append(_parse_where_node(child, depth + 1, stats, kinds))
            if _WHERE_DEDUP_COMBINATORS:
                unique = {}
                for child in normalised:
                    unique.setdefault(_where_canon(child), child)
                normalised = list(unique.values())
            if _WHERE_SORT_COMBINATORS:
                normalised.sort(key=_where_canon)
            return {name: normalised}
        if name == "not":
            return {"not": _parse_where_node(node[name], depth + 1, stats, kinds)}
    if set(node) != {"field", "op", "value"}:
        _fail("where condition must have exactly field, op, value")
    field = node["field"]
    op = node["op"]
    value = node["value"]
    if not isinstance(field, str) or field not in ("id", "status", "score", "created_at"):
        _fail("bad where field")
    if not isinstance(op, str) or op not in (
            "eq", "ne", "lt", "le", "gt", "ge", "in", "not_in"):
        _fail("bad where op")
    stats[0] += 1
    if stats[0] > 64:
        _fail("too many where conditions")
    if op in ("in", "not_in"):
        if not isinstance(value, list) or not 1 <= len(value) <= 16:
            _fail("where in list must hold 1 to 16 entries")
        list_kinds = set()
        entries = []
        for entry in value:
            kind = _where_scalar(field, entry, kinds)
            if kind is not None:
                list_kinds.add(kind)
            entries.append(entry)
        if len(list_kinds) > 1:
            _fail("where created_at list must be homogeneous")
        if _WHERE_DEDUP_IN:
            unique = {}
            for entry in entries:
                unique.setdefault(_where_key(entry), entry)
            entries = list(unique.values())
        if _WHERE_SORT_IN:
            entries.sort(key=_where_key)
        value = entries
    else:
        _where_scalar(field, value, kinds)
    return {"field": field, "op": op, "value": value}


def _parse_where(raw):
    if not isinstance(raw, dict):
        _fail("where must be a node dict")
    kinds = set()
    normalised = _parse_where_node(raw, 1, [0], kinds)
    return normalised, frozenset(kinds)


def _check_where_kinds(kinds, snapshot_kind):
    if _WHERE_ALLOW_CREATED_MISMATCH:
        return
    if not kinds or snapshot_kind is None:
        return
    for kind in kinds:
        if kind != snapshot_kind:
            _fail("where created_at value type does not match the rows")


def _parse_request(request):
    if not isinstance(request, dict):
        _fail("request must be a dict")
    if any(key not in {"filters", "sort", "page_size", "cursor", "where"}
           for key in request):
        _fail("unknown request key")
    if "sort" not in request or "page_size" not in request:
        _fail("sort and page_size are required")
    raw_sort = request["sort"]
    if not isinstance(raw_sort, list) or not 1 <= len(raw_sort) <= 3:
        _fail("sort must be a nonempty list of at most three items")
    sort = []
    used = set()
    for item in raw_sort:
        if not isinstance(item, dict) or set(item) != {"field", "direction"}:
            _fail("sort items need exactly field and direction")
        field = item["field"]
        direction = item["direction"]
        if field not in ("score", "created_at", "id"):
            _fail("unknown sort field")
        if direction not in ("asc", "desc"):
            _fail("unknown direction")
        if field in used:
            _fail("duplicate sort field")
        used.add(field)
        sort.append((field, direction))
    page_size = request["page_size"]
    if type(page_size) is not int or not 1 <= page_size <= 100:
        _fail("page_size must be an int from 1 to 100")
    raw_filters = request.get("filters", {})
    if not isinstance(raw_filters, dict):
        _fail("filters must be a dict")
    if any(key not in ("status", "status_not", "status_in", "min_score", "max_score")
           for key in raw_filters):
        _fail("unknown filter key")
    filters = {}
    for key in ("status", "status_not"):
        if key in raw_filters:
            value = raw_filters[key]
            if not isinstance(value, str) or not value:
                _fail("bad " + key)
            filters[key] = value
    if "status_in" in raw_filters:
        values = raw_filters["status_in"]
        if not isinstance(values, list) or not 1 <= len(values) <= 10:
            _fail("bad status_in")
        for entry in values:
            if type(entry) is not str or not entry:
                _fail("bad status_in entry")
        if _NORMALIZE_STATUS_IN:
            filters["status_in"] = sorted(set(values))
        else:
            filters["status_in"] = list(values)
    for key in ("min_score", "max_score"):
        if key in raw_filters:
            value = raw_filters[key]
            if type(value) is not int:
                _fail("bad " + key)
            filters[key] = value
    where = None
    where_kinds = frozenset()
    if "where" in request:
        where, where_kinds = _parse_where(request["where"])
    cursor = request.get("cursor")
    if cursor is not None and not (isinstance(cursor, str) and cursor):
        _fail("bad cursor type")
    return filters, sort, page_size, cursor, where, where_kinds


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


def _match_where(node, row):
    if _WHERE_IGNORE:
        return True
    if "and" in node:
        if _WHERE_AND_AS_OR:
            return any(_match_where(child, row) for child in node["and"])
        return all(_match_where(child, row) for child in node["and"])
    if "or" in node:
        return any(_match_where(child, row) for child in node["or"])
    if "not" in node:
        inner = _match_where(node["not"], row)
        return inner if _WHERE_NOT_IGNORED else not inner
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
        return actual < value if _WHERE_LE_AS_LT else actual <= value
    if op == "gt":
        return actual > value
    if op == "ge":
        return actual > value if _WHERE_GE_AS_GT else actual >= value
    if op == "in":
        return actual in value
    if op == "not_in":
        if _WHERE_NOT_IN_AS_IN:
            return actual in value
        return actual not in value
    _fail("bad where op")


def _ordered(rows, filters, sort, where):
    specs = list(sort)
    if all(field != "id" for field, _ in specs):
        specs.append(("id", "asc"))
    selected = []
    for row in rows:
        if "status" in filters and row["status"] != filters["status"]:
            continue
        if "status_not" in filters and row["status"] == filters["status_not"]:
            continue
        if "status_in" in filters and row["status"] not in filters["status_in"]:
            continue
        if "min_score" in filters and row["score"] < filters["min_score"]:
            continue
        if "max_score" in filters and row["score"] > filters["max_score"]:
            continue
        if where is not None and not _match_where(where, row):
            continue
        selected.append(row)
    selected.sort(key=cmp_to_key(lambda left, right: _compare(left, right, specs)))
    return selected


def _facets_from(ordered):
    counts = {}
    for row in ordered:
        status = row["status"]
        counts[status] = counts.get(status, 0) + 1
    if _FACETS_INCLUDE_ZERO:
        counts["zero-status"] = 0
    keys = sorted(counts)
    if _FACETS_UNSORTED:
        keys = list(reversed(keys))
    facets = {}
    for key in keys:
        if _FACETS_WRONG_TYPE:
            facets[key] = str(counts[key])
        else:
            facets[key] = counts[key]
    return facets


def _params(filters, sort, page_size, where):
    return {
        "filters": filters,
        "sort": [[field, direction] for field, direction in sort],
        "page_size": page_size,
        "where": where,
    }


def _pack(ordered):
    raw = json.dumps(
        ordered, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    ).encode("ascii")
    return zlib.compress(raw, 6) if _COMPRESS else raw


def _unpack(packed):
    try:
        raw = zlib.decompress(packed) if _COMPRESS else packed
        ordered = json.loads(raw.decode("ascii"))
    except Exception:
        _fail("malformed cursor snapshot")
    if not isinstance(ordered, list):
        _fail("bad cursor snapshot")
    return ordered


_SNAPSHOT_CACHE = {}


def _snapshot_from_cursor(packed):
    key = hashlib.sha256(packed).digest()
    cached = _SNAPSHOT_CACHE.get(key)
    if cached is not None:
        return cached
    ordered = _unpack(packed)
    if len(_SNAPSHOT_CACHE) >= 4:
        _SNAPSHOT_CACHE.clear()
    _SNAPSHOT_CACHE[key] = ordered
    return ordered


def _encode(params, index, packed):
    header = json.dumps(
        {"kind": "alt-snapshot-v5", "params": params, "index": index},
        ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("ascii")
    body = len(header).to_bytes(4, "big") + header
    if _SNAPSHOT_IN_CURSOR:
        body += packed
    if _CHECKSUM:
        body = hashlib.sha256(_SALT + body).hexdigest().encode("ascii") + b"\n" + body
    return base64.b64encode(body).decode("ascii")


def _decode(cursor):
    if not isinstance(cursor, str) or cursor == "":
        _fail("empty cursor")
    try:
        token = base64.b64decode(cursor.encode("ascii"), validate=True)
        if base64.b64encode(token).decode("ascii") != cursor:
            _fail("non-canonical cursor")
        if _CHECKSUM:
            if len(token) < 66 or token[64:65] != b"\n":
                _fail("bad cursor envelope")
            digest, raw = token[:64], token[65:]
            if hashlib.sha256(_SALT + raw).hexdigest().encode("ascii") != digest:
                _fail("cursor checksum mismatch")
        else:
            raw = token
        if len(raw) < 4:
            _fail("cursor header is missing")
        length = int.from_bytes(raw[:4], "big")
        if length <= 0 or 4 + length > len(raw):
            _fail("bad cursor header length")
        payload = json.loads(raw[4:4 + length].decode("ascii"))
        payload["packed"] = raw[4 + length:]
    except QueryError:
        raise
    except Exception:
        _fail("malformed cursor")
    if not isinstance(payload, dict) or payload.get("kind") != "alt-snapshot-v5":
        _fail("bad cursor payload")
    if not isinstance(payload.get("params"), dict) or type(payload.get("index")) is not int:
        _fail("bad cursor payload")
    return payload


def _slice_page(ordered, index, page_size):
    page = ordered[index:index + page_size]
    return page


def paginate(rows, request):
    rows_kind = _check_rows(rows)
    filters, sort, page_size, cursor, where, where_kinds = _parse_request(request)
    params = _params(filters, sort, page_size, where)
    if cursor is None:
        _check_where_kinds(where_kinds, rows_kind)
        ordered = _ordered(copy.deepcopy(rows), filters, sort, where)
        packed = _pack(ordered)
        index = 0
        if _FACETS_UNFILTERED:
            facets = _facets_from(copy.deepcopy(rows))
        else:
            facets = _facets_from(ordered)
    else:
        payload = _decode(cursor)
        params_ok = payload["params"] == params
        if not _WHERE_BIND:
            left = dict(payload["params"])
            right = dict(params)
            left.pop("where", None)
            right.pop("where", None)
            params_ok = left == right
        if _IGNORE_STATUS_IN_BINDING:
            left = dict(payload["params"])
            right = dict(params)
            left_filters = dict(left.get("filters") or {})
            right_filters = dict(right.get("filters") or {})
            left_filters.pop("status_in", None)
            right_filters.pop("status_in", None)
            left["filters"] = left_filters
            right["filters"] = right_filters
            params_ok = left == right
        if not params_ok:
            _fail("cursor does not belong to this query")
        if _SNAPSHOT_IN_CURSOR:
            ordered = _snapshot_from_cursor(payload["packed"])
            packed = payload["packed"]
        else:
            ordered = _ordered(copy.deepcopy(rows), filters, sort, where)
            packed = _pack(ordered)
        index = payload["index"]
        if not 0 <= index < len(ordered) or index % page_size != 0:
            _fail("cursor position is invalid")
        snapshot_kind = "int" if type(ordered[0]["created_at"]) is int else "str"
        _check_where_kinds(where_kinds, snapshot_kind)
        if _FACETS_FROM_CURRENT:
            facets = _facets_from(
                _ordered(copy.deepcopy(rows), filters, sort, where))
        elif _FACETS_UNFILTERED:
            facets = _facets_from(copy.deepcopy(rows))
        else:
            facets = _facets_from(ordered)
    total = len(ordered)
    if total == 0:
        return {"items": [], "next_cursor": None, "prev_cursor": None,
                "total_items": 0, "total_pages": 0, "page_number": 0,
                "facets": facets if isinstance(facets, dict) else {}}
    reported_total = (
        len(_ordered(copy.deepcopy(rows), filters, sort, where))
        if _TOTALS_FROM_CURRENT else total
    )
    if _FLOOR_TOTAL_PAGES:
        total_pages = reported_total // page_size
    else:
        total_pages = (reported_total + page_size - 1) // page_size if reported_total else 0
    page_number = index // page_size + (0 if _PAGE_NUMBER_ZERO_BASED else 1)
    page = _slice_page(ordered, index, page_size)
    prev_cursor = None
    if index > 0:
        prev_cursor = _encode(params, index - page_size, packed)
    next_cursor = None
    if index + page_size < total:
        next_cursor = _encode(params, index + page_size, packed)
    return {"items": copy.deepcopy(page), "next_cursor": next_cursor,
            "prev_cursor": prev_cursor, "total_items": reported_total,
            "total_pages": total_pages, "page_number": page_number,
            "facets": facets}
"""
# Deliberately broken variants of the independent solution above.
ALT_CURRENT_ROWS_QUERY = ALT_QUERY.replace(
    "_SNAPSHOT_IN_CURSOR = True", "_SNAPSHOT_IN_CURSOR = False"
)
ALT_LOOSE_PARAMS_QUERY = ALT_QUERY.replace(
    '        if not params_ok:\n'
    '            _fail("cursor does not belong to this query")',
    '        if False:\n'
    '            _fail("cursor does not belong to this query")',
).replace(
    "        if not 0 <= index < len(ordered) or index % page_size != 0:",
    "        if not 0 <= index < len(ordered):",
)
ALT_UNCHECKED_QUERY = ALT_QUERY.replace(
    "_CHECKSUM = True", "_CHECKSUM = False"
).replace("_COMPRESS = True", "_COMPRESS = False")
ALT_MISSING_QUERY = ALT_QUERY.replace(
    "    page = ordered[index:index + page_size]\n"
    "    return page",
    "    page = ordered[index:index + page_size - 1]\n"
    "    return page",
)
ALT_DUPLICATE_QUERY = ALT_QUERY.replace(
    "    page = ordered[index:index + page_size]\n"
    "    return page",
    "    page = ordered[index:index + page_size - 1] + ordered[index:index + 1]\n"
    "    return page",
)
ALT_IGNORE_NEW_FILTERS_QUERY = ALT_QUERY.replace(
    'if "status_not" in filters and row["status"] == filters["status_not"]:',
    'if False:',
).replace(
    'if "max_score" in filters and row["score"] > filters["max_score"]:',
    'if False:',
).replace(
    'if "status_in" in filters and row["status"] not in filters["status_in"]:',
    'if False:',
)
ALT_WRONG_PREV_QUERY = ALT_QUERY.replace(
    "    if index > 0:\n"
    "        prev_cursor = _encode(params, index - page_size, packed)",
    "    if index > 0:\n"
    "        prev_cursor = _encode(params, index, packed)",
)
ALT_STATUS_IN_UNNORMALIZED_QUERY = ALT_QUERY.replace(
    "_NORMALIZE_STATUS_IN = True", "_NORMALIZE_STATUS_IN = False"
)
ALT_ACCEPT_CHANGED_STATUS_IN_QUERY = ALT_QUERY.replace(
    "_IGNORE_STATUS_IN_BINDING = False", "_IGNORE_STATUS_IN_BINDING = True"
)
ALT_RECOMPUTE_TOTALS_QUERY = ALT_QUERY.replace(
    "_TOTALS_FROM_CURRENT = False", "_TOTALS_FROM_CURRENT = True"
)
ALT_ZERO_BASED_PAGE_NUMBER_QUERY = ALT_QUERY.replace(
    "_PAGE_NUMBER_ZERO_BASED = False", "_PAGE_NUMBER_ZERO_BASED = True"
)
ALT_FLOOR_TOTAL_PAGES_QUERY = ALT_QUERY.replace(
    "_FLOOR_TOTAL_PAGES = False", "_FLOOR_TOTAL_PAGES = True"
)
ALT_WHERE_IGNORED_QUERY = ALT_QUERY.replace(
    "_WHERE_IGNORE = False", "_WHERE_IGNORE = True"
)
ALT_WHERE_LE_AS_LT_QUERY = ALT_QUERY.replace(
    "_WHERE_LE_AS_LT = False", "_WHERE_LE_AS_LT = True"
)
ALT_WHERE_GE_AS_GT_QUERY = ALT_QUERY.replace(
    "_WHERE_GE_AS_GT = False", "_WHERE_GE_AS_GT = True"
)
ALT_WHERE_AND_AS_OR_QUERY = ALT_QUERY.replace(
    "_WHERE_AND_AS_OR = False", "_WHERE_AND_AS_OR = True"
)
ALT_WHERE_NOT_IGNORED_QUERY = ALT_QUERY.replace(
    "_WHERE_NOT_IGNORED = False", "_WHERE_NOT_IGNORED = True"
)
ALT_WHERE_NOT_IN_AS_IN_QUERY = ALT_QUERY.replace(
    "_WHERE_NOT_IN_AS_IN = False", "_WHERE_NOT_IN_AS_IN = True"
)
ALT_WHERE_IN_UNNORMALIZED_QUERY = ALT_QUERY.replace(
    "_WHERE_SORT_IN = True", "_WHERE_SORT_IN = False"
).replace("_WHERE_DEDUP_IN = True", "_WHERE_DEDUP_IN = False")
ALT_WHERE_IN_NO_DEDUP_QUERY = ALT_QUERY.replace(
    "_WHERE_DEDUP_IN = True", "_WHERE_DEDUP_IN = False"
)
ALT_WHERE_COMBINATORS_UNNORMALIZED_QUERY = ALT_QUERY.replace(
    "_WHERE_SORT_COMBINATORS = True", "_WHERE_SORT_COMBINATORS = False"
).replace(
    "_WHERE_DEDUP_COMBINATORS = True", "_WHERE_DEDUP_COMBINATORS = False"
)
ALT_WHERE_COMBINATORS_NO_DEDUP_QUERY = ALT_QUERY.replace(
    "_WHERE_DEDUP_COMBINATORS = True", "_WHERE_DEDUP_COMBINATORS = False"
)
ALT_WHERE_UNBOUND_QUERY = ALT_QUERY.replace(
    "_WHERE_BIND = True", "_WHERE_BIND = False"
)
ALT_FACETS_FROM_CURRENT_QUERY = ALT_QUERY.replace(
    "_FACETS_FROM_CURRENT = False", "_FACETS_FROM_CURRENT = True"
)
ALT_FACETS_UNFILTERED_QUERY = ALT_QUERY.replace(
    "_FACETS_UNFILTERED = False", "_FACETS_UNFILTERED = True"
)
ALT_FACETS_UNSORTED_QUERY = ALT_QUERY.replace(
    "_FACETS_UNSORTED = False", "_FACETS_UNSORTED = True"
)
ALT_FACETS_WRONG_TYPE_QUERY = ALT_QUERY.replace(
    "_FACETS_WRONG_TYPE = False", "_FACETS_WRONG_TYPE = True"
)
ALT_ALLOW_BOOL_AS_INT_QUERY = ALT_QUERY.replace(
    "_ALLOW_BOOL_AS_INT = False", "_ALLOW_BOOL_AS_INT = True"
)
ALT_WHERE_CREATED_MISMATCH_QUERY = ALT_QUERY.replace(
    "_WHERE_ALLOW_CREATED_MISMATCH = False", "_WHERE_ALLOW_CREATED_MISMATCH = True"
)
ALT_WHERE_NO_DEPTH_LIMIT_QUERY = ALT_QUERY.replace(
    "_WHERE_DEPTH_LIMIT = 4", "_WHERE_DEPTH_LIMIT = -1"
)

# Correct for the OLD "data fingerprint" contract, therefore wrong now: it
# rejects a cursor as soon as the caller's rows data changes.
OLD_FINGERPRINT_QUERY = r'''import base64
import hashlib
import json


class QueryError(Exception):
    pass


def _fail(message):
    raise QueryError(message)


def _check_rows(rows):
    if not isinstance(rows, list):
        _fail("rows must be a list")
    ids = set()
    created_kind = None
    for row in rows:
        if not isinstance(row, dict):
            _fail("every row must be a dict")
        for field in ("id", "status", "score", "created_at"):
            if field not in row:
                _fail("missing row field")
        row_id = row["id"]
        if not isinstance(row_id, str) or not row_id:
            _fail("bad id")
        if row_id in ids:
            _fail("duplicate id")
        ids.add(row_id)
        if not isinstance(row["status"], str) or not row["status"]:
            _fail("bad status")
        if type(row["score"]) is not int:
            _fail("bad score")
        created_at = row["created_at"]
        if type(created_at) is int:
            here = "int"
        elif isinstance(created_at, str) and created_at:
            here = "str"
        else:
            _fail("bad created_at")
        if created_kind is None:
            created_kind = here
        elif created_kind != here:
            _fail("created_at types are mixed")
    return created_kind


def _parse_request(request):
    if not isinstance(request, dict):
        _fail("request must be a dict")
    if any(key not in {"filters", "sort", "page_size", "cursor"} for key in request):
        _fail("unknown request key")
    if "sort" not in request or "page_size" not in request:
        _fail("sort and page_size are required")
    raw_sort = request["sort"]
    if not isinstance(raw_sort, list) or not 1 <= len(raw_sort) <= 3:
        _fail("sort must be a nonempty list")
    sort = []
    used = set()
    for item in raw_sort:
        if not isinstance(item, dict) or set(item) != {"field", "direction"}:
            _fail("sort items need exactly field and direction")
        field = item["field"]
        direction = item["direction"]
        if field not in ("score", "created_at", "id"):
            _fail("unknown sort field")
        if direction not in ("asc", "desc"):
            _fail("unknown direction")
        if field in used:
            _fail("duplicate sort field")
        used.add(field)
        sort.append((field, direction))
    page_size = request["page_size"]
    if type(page_size) is not int or not 1 <= page_size <= 100:
        _fail("page_size must be an int from 1 to 100")
    raw_filters = request.get("filters", {})
    if not isinstance(raw_filters, dict):
        _fail("filters must be a dict")
    if any(key not in ("status", "min_score") for key in raw_filters):
        _fail("unknown filter key")
    filters = {}
    if "status" in raw_filters:
        status = raw_filters["status"]
        if not isinstance(status, str) or not status:
            _fail("bad status filter")
        filters["status"] = status
    if "min_score" in raw_filters:
        min_score = raw_filters["min_score"]
        if type(min_score) is not int:
            _fail("bad min_score")
        filters["min_score"] = min_score
    cursor = request.get("cursor")
    if cursor is not None and not (isinstance(cursor, str) and cursor):
        _fail("bad cursor type")
    return filters, sort, page_size, cursor


def _fingerprint(rows, filters, sort, page_size):
    document = {
        "filters": filters,
        "page_size": page_size,
        "rows": sorted(rows, key=lambda row: row["id"]),
        "sort": [[field, direction] for field, direction in sort],
    }
    blob = json.dumps(
        document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def _encode(query_hash, last_id):
    payload = json.dumps(
        {"h": query_hash, "l": last_id}, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    mac = hashlib.sha256(b"old-code007-fingerprint-v1" + payload).digest()
    token = payload + b"/" + mac
    return base64.urlsafe_b64encode(token).decode("ascii").rstrip("=")


def _decode(cursor):
    try:
        encoded = cursor.encode("ascii")
        token = base64.b64decode(
            encoded + b"=" * ((-len(encoded)) % 4), altchars=b"-_", validate=True
        )
        if len(token) < 35 or token[-33:-32] != b"/":
            _fail("corrupt cursor envelope")
        payload, mac = token[:-33], token[-32:]
        if hashlib.sha256(b"old-code007-fingerprint-v1" + payload).digest() != mac:
            _fail("corrupt cursor checksum")
        value = json.loads(payload.decode("utf-8"))
    except QueryError:
        raise
    except Exception:
        _fail("malformed cursor")
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("h"), str)
        or not isinstance(value.get("l"), str)
    ):
        _fail("malformed cursor payload")
    return value["h"], value["l"]


def paginate(rows, request):
    _check_rows(rows)
    filters, sort, page_size, cursor = _parse_request(request)
    specs = list(sort)
    if all(field != "id" for field, _ in specs):
        specs.append(("id", "asc"))
    fingerprint = _fingerprint(rows, filters, sort, page_size)
    selected = [
        row for row in rows
        if ("status" not in filters or row["status"] == filters["status"])
        and ("min_score" not in filters or row["score"] >= filters["min_score"])
    ]
    for field, direction in reversed(specs):
        selected.sort(key=lambda row: row[field], reverse=(direction == "desc"))
    if cursor is not None:
        cursor_hash, last_id = _decode(cursor)
        if cursor_hash != fingerprint:
            _fail("cursor does not belong to this query")
        position = None
        for index, row in enumerate(selected):
            if row["id"] == last_id:
                position = index
                break
        if position is None:
            _fail("cursor position is not in this query")
        selected = selected[position + 1:]
    page = selected[:page_size]
    next_cursor = _encode(fingerprint, page[-1]["id"]) if len(selected) > page_size else None
    return {"items": [dict(row) for row in page], "next_cursor": next_cursor}
'''

STUB_EMPTY = (
    "class QueryError(Exception):\n    pass\n\n"
    "def paginate(rows, request):\n    return {'items': [], 'next_cursor': None}\n"
)
STUB_WRONG_TYPE = (
    "class QueryError(Exception):\n    pass\n\n"
    "def paginate(rows, request):\n    return []\n"
)
STUB_RAISES = (
    "class QueryError(Exception):\n    pass\n\n"
    "def paginate(rows, request):\n    raise RuntimeError('boom')\n"
)
SYNTAX_ERROR = "class QueryError(Exception):\n    pass\n\ndef paginate(rows, request)\n    return {}\n"
HANG = (
    "class QueryError(Exception):\n    pass\n\n"
    "import time\n\ndef paginate(rows, request):\n    while True:\n        time.sleep(0.1)\n"
)


class Code007Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="verifyflow-code007-")
        cls.root = Path(cls.temporary.name)
        ignore = shutil.ignore_patterns("__pycache__", "*.pyc")
        shutil.copytree(SOURCE / "bench", cls.root / "bench", ignore=ignore)
        shutil.copytree(
            SOURCE / "tasks" / "code" / TASK_ID,
            cls.root / "tasks" / "code" / TASK_ID,
            ignore=ignore,
        )
        cls.root_patch = patch.object(cli, "ROOT", cls.root)
        cls.root_patch.start()

    @classmethod
    def tearDownClass(cls):
        cls.root_patch.stop()
        cls.temporary.cleanup()

    def quietly(self, function, *args, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return function(*args, **kwargs)

    def reference_run(self):
        cached = getattr(type(self), "cached_reference_run", None)
        if cached is not None and cached.exists():
            return cached
        passed, run = self.quietly(cli.execute_run, TASK_ID, "reference")
        self.assertTrue(passed, cli.read_json(run / "result.json"))
        type(self).cached_reference_run = run
        return run

    def evaluate_candidate(self, files=None, remove=()):
        run = cli.prepare(TASK_ID)
        workspace = run / "workspace"
        for name, text in (files or {}).items():
            (workspace / name).write_text(text, encoding="utf-8")
        for name in remove:
            (workspace / name).unlink(missing_ok=True)
        return cli.evaluate(run)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"], result)
        self.assertTrue(result["checks"])
        self.assertTrue(any(item["kind"] == "goal" for item in result["checks"]))
        self.assertTrue(any(item["kind"] == "constraint" for item in result["checks"]))
        return result

    def check_map(self, result):
        return {item["id"]: item for item in result["checks"]}

    def test_01_reference_passes(self):
        run = self.reference_run()
        result = cli.read_json(run / "result.json")
        self.assertEqual(result["checker_status"], "ok")
        self.assertTrue(result["checker_success"])
        self.assertTrue(any(item["kind"] == "goal" for item in result["checks"]))
        self.assertTrue(any(item["kind"] == "constraint" for item in result["checks"]))
        by_id = self.check_map(result)
        for check_id in (
            "snapshot_inprocess_rich_chain",
            "snapshot_cross_process_page_2_after_inplace_mutation",
            "snapshot_cross_process_page_4_with_replaced_valid_rows",
            "snapshot_cross_process_backward_page_3_with_mutation",
            "snapshot_cross_process_backward_page_2_with_mutation",
            "snapshot_cross_process_backward_page_1_with_replaced_rows",
            "snapshot_cross_process_forward_page_2_with_empty_rows",
            "cursor_rows_score_changed",
            "cursor_rows_replaced_valid_dataset",
            "cursor_meta_after_rows_replaced",
            "cursor_omitted_filters_equivalent",
            "cursor_filter_key_order_equivalent",
            "cursor_status_in_order_duplicates_equivalent",
            "cursor_status_in_normalized_source_equivalent",
            "prev_from_first_page_next_cursor",
            "prev_from_first_page_next_cursor_original",
            "prev_from_later_page",
            "prev_reused_same_page",
            "prev_reused_same_page_again",
            "prev_meta_after_rows_emptied",
            "prev_status_in_order_duplicates_equivalent",
            "roundtrip_rich_snapshot_mutation",
            "roundtrip_base_three_pages_mutation",
            "roundtrip_two_page_last_boundary",
            "page_filter_status_not",
            "page_filter_max_score_inclusive",
            "page_filter_min_max_contradiction",
            "page_filter_status_and_status_not_same",
            "page_filter_status_not_and_max_score",
            "page_filter_status_in_two",
            "page_filter_status_in_normalized_dup_order",
            "page_filter_status_in_single",
            "page_filter_status_in_ten",
            "page_filter_status_in_and_other_filters",
            "page_filter_status_in_contradiction",
            "page_filter_status_in_no_match",
            "page_filter_status_in_empty_rows",
            "page_single_page_status_in",
            "page_single_page_exact_multiple",
            "page_empty_rows",
            "page_filter_excludes_all",
            "page_trusted_fixture",
            "cursor_filter_added_status_not",
            "cursor_filter_changed_max_score",
            "reject_filters_status_in_empty_list",
            "reject_filters_status_in_too_many",
            "reject_filters_status_in_empty_element",
            "reject_filters_status_in_int_element",
            "reject_filters_status_in_bool_element",
            "reject_filters_status_in_dict_element",
            "reject_filters_status_in_typo_key",
            "prev_cursor_flipped_character",
            "prev_cursor_trailing_garbage",
            "prev_cursor_truncated",
            "prev_page_size_changed",
            "prev_status_in_changed",
            "prev_cursor_from_other_query",
            "page_large_scale_snapshot",
            "page_where_basic_multi_page",
            "page_where_in_not_in",
            "page_where_in_normalized_dup_order",
            "page_where_in_canonical",
            "page_where_combinators_nested",
            "page_where_depth_four_exact",
            "page_where_64_conditions_exact",
            "page_where_created_at_str",
            "page_where_created_at_int",
            "page_where_created_at_int_in",
            "page_where_with_filters",
            "page_where_no_match",
            "page_where_empty_rows_created_at",
            "page_where_single_condition_root",
            "page_where_not_single",
            "page_where_one_child_and",
            "page_where_combinator_canonical",
            "page_where_combinator_normalized_source",
            "page_snapshot_where_rich",
            "snapshot_inprocess_where_chain",
            "snapshot_immediate_page_2_snapshot_inprocess_where_chain",
            "snapshot_where_cross_process_page_2_after_mutation",
            "snapshot_where_cross_process_page_3_after_mutation",
            "snapshot_where_cross_process_page_4_with_replaced_rows",
            "snapshot_where_cross_process_page_5_with_empty_rows",
            "roundtrip_where_snapshot_mutation",
            "cursor_where_added",
            "cursor_where_removed",
            "cursor_where_changed_field",
            "cursor_where_changed_op",
            "cursor_where_changed_value",
            "cursor_where_changed_scalar_to_in",
            "cursor_where_added_condition",
            "cursor_where_combinator_changed",
            "cursor_where_not_removed",
            "cursor_where_nested_structure_changed",
            "cursor_where_in_changed_member",
            "cursor_where_in_changed_to_not_in",
            "cursor_where_single_and_not_collapsed",
            "cursor_where_not_not_collapsed",
            "cursor_where_and_nested_not_flattened",
            "prev_where_changed_value",
            "prev_where_removed",
            "prev_where_in_changed_member",
            "prev_where_combinator_changed",
            "where_in_order_duplicates_equivalent",
            "where_in_normalized_source_equivalent",
            "where_and_order_equivalent",
            "where_combinator_order_duplicates_equivalent",
            "where_combinator_normalized_source_equivalent",
            "where_or_duplicate_dedup_equivalent",
            "where_condition_key_order_equivalent",
            "where_in_condition_key_order_equivalent",
            "where_cursor_rows_replaced_valid_dataset",
            "where_cursor_rows_emptied",
            "where_cursor_meta_after_rows_replaced",
            "where_created_at_int_cursor_current_rows_str_kind",
            "where_created_at_str_cursor_current_rows_int_kind",
            "where_prev_from_first_page_next_cursor",
            "where_prev_meta_after_rows_emptied",
        ):
            self.assertIn(check_id, by_id)
            self.assertTrue(by_id[check_id]["passed"], by_id[check_id])
        where_rejects = [check_id for check_id in by_id
                         if check_id.startswith("reject_where_")]
        self.assertGreaterEqual(len(where_rejects), 90)
        for check_id in where_rejects:
            self.assertTrue(by_id[check_id]["passed"], by_id[check_id])

    def test_02_independent_snapshot_solution_passes(self):
        self.assertNotEqual(ALT_QUERY, OLD_FINGERPRINT_QUERY)
        result = self.evaluate_candidate({"query.py": ALT_QUERY})
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def test_03_old_data_fingerprint_solution_is_rejected(self):
        result = self.assert_rejected(self.evaluate_candidate({"query.py": OLD_FINGERPRINT_QUERY}))
        by_id = self.check_map(result)
        for check_id in (
            "cursor_rows_score_changed",
            "cursor_rows_replaced_valid_dataset",
            "cursor_rows_emptied",
            "snapshot_cross_process_page_2_after_inplace_mutation",
            "snapshot_inprocess_rich_chain",
        ):
            self.assertFalse(by_id[check_id]["passed"], by_id[check_id])

    def test_04_recomputing_from_current_rows_is_rejected(self):
        self.assertNotEqual(ALT_CURRENT_ROWS_QUERY, ALT_QUERY)
        result = self.assert_rejected(
            self.evaluate_candidate({"query.py": ALT_CURRENT_ROWS_QUERY})
        )
        by_id = self.check_map(result)
        for check_id in (
            "snapshot_inprocess_rich_chain",
            "snapshot_cross_process_page_2_after_inplace_mutation",
            "snapshot_cross_process_page_4_with_replaced_valid_rows",
            "cursor_rows_emptied",
        ):
            self.assertFalse(by_id[check_id]["passed"], by_id[check_id])

    def test_05_loose_parameter_binding_is_rejected(self):
        self.assertNotEqual(ALT_LOOSE_PARAMS_QUERY, ALT_QUERY)
        result = self.assert_rejected(
            self.evaluate_candidate({"query.py": ALT_LOOSE_PARAMS_QUERY})
        )
        by_id = self.check_map(result)
        for check_id in (
            "cursor_page_size_changed",
            "cursor_sort_direction_changed",
            "cursor_filter_added_status",
            "cursor_filter_removed_min_score",
            "cursor_sort_explicit_id_added",
        ):
            self.assertFalse(by_id[check_id]["passed"], by_id[check_id])

    def test_06_unchecked_cursor_integrity_is_rejected(self):
        self.assertNotEqual(ALT_UNCHECKED_QUERY, ALT_QUERY)
        result = self.assert_rejected(
            self.evaluate_candidate({"query.py": ALT_UNCHECKED_QUERY})
        )
        by_id = self.check_map(result)
        tamper_ids = [
            check_id for check_id in by_id
            if check_id.startswith("cursor_flipped_character")
            or check_id.startswith("prev_cursor_flipped_character")
            or check_id in ("cursor_trailing_garbage", "cursor_truncated",
                            "cursor_inserted_character", "cursor_appended_equals",
                            "prev_cursor_trailing_garbage", "prev_cursor_truncated",
                            "prev_cursor_inserted_character",
                            "prev_cursor_removed_first_character")
        ]
        self.assertTrue(tamper_ids)
        self.assertTrue(
            any(not by_id[check_id]["passed"] for check_id in tamper_ids),
            [by_id[check_id] for check_id in tamper_ids],
        )

    def test_12_new_range_and_negated_filters_are_enforced(self):
        self.assertNotEqual(ALT_IGNORE_NEW_FILTERS_QUERY, ALT_QUERY)
        result = self.assert_rejected(
            self.evaluate_candidate({"query.py": ALT_IGNORE_NEW_FILTERS_QUERY}))
        by_id = self.check_map(result)
        for check_id in (
            "page_filter_status_not",
            "page_filter_max_score_inclusive",
            "page_filter_status_not_and_max_score",
            "page_filter_status_in_two",
            "page_filter_status_in_and_other_filters",
            "page_filter_status_in_contradiction",
            "cursor_status_in_order_duplicates_equivalent",
        ):
            self.assertIn(check_id, by_id)
            self.assertFalse(by_id[check_id]["passed"], by_id[check_id])

    def test_07_missing_and_duplicate_items_are_rejected(self):
        for name, source, expected_failure in (
            ("missing_items", ALT_MISSING_QUERY, "page_basic_score_desc_ties"),
            ("duplicate_items", ALT_DUPLICATE_QUERY, "page_basic_score_desc_ties"),
        ):
            with self.subTest(candidate=name):
                self.assertNotEqual(source, ALT_QUERY)
                result = self.assert_rejected(self.evaluate_candidate({"query.py": source}))
                by_id = self.check_map(result)
                self.assertFalse(
                    by_id[expected_failure]["passed"], by_id[expected_failure]
                )

    def test_13_bidirectional_prev_cursors_are_enforced(self):
        self.assertNotEqual(ALT_WRONG_PREV_QUERY, ALT_QUERY)
        result = self.assert_rejected(
            self.evaluate_candidate({"query.py": ALT_WRONG_PREV_QUERY}))
        by_id = self.check_map(result)
        for check_id in (
            "prev_from_first_page_next_cursor",
            "prev_from_first_page_next_cursor_original",
            "prev_from_later_page",
            "prev_reused_same_page",
            "roundtrip_rich_snapshot_mutation",
            "roundtrip_base_three_pages_mutation",
            "roundtrip_two_page_last_boundary",
            "snapshot_cross_process_backward_page_3_with_mutation",
            "snapshot_cross_process_backward_page_2_with_mutation",
        ):
            self.assertIn(check_id, by_id)
            self.assertFalse(by_id[check_id]["passed"], by_id[check_id])

    def test_14_page_metadata_is_enforced(self):
        for name, source, expected_failures in (
            (
                "zero_based_page_number",
                ALT_ZERO_BASED_PAGE_NUMBER_QUERY,
                ("page_basic_score_desc_ties", "page_single_page_status_in",
                 "cursor_reused_same_page"),
            ),
            (
                "floor_total_pages",
                ALT_FLOOR_TOTAL_PAGES_QUERY,
                ("page_basic_score_desc_ties", "page_filter_status_in_two",
                 "page_trusted_fixture", "cursor_reused_same_page"),
            ),
        ):
            with self.subTest(candidate=name):
                self.assertNotEqual(source, ALT_QUERY)
                result = self.assert_rejected(
                    self.evaluate_candidate({"query.py": source}))
                by_id = self.check_map(result)
                for check_id in expected_failures:
                    self.assertIn(check_id, by_id)
                    self.assertFalse(by_id[check_id]["passed"], by_id[check_id])

    def test_15_status_in_validation_and_binding_are_enforced(self):
        for name, source, expected_failures in (
            (
                "unnormalized_status_in",
                ALT_STATUS_IN_UNNORMALIZED_QUERY,
                ("cursor_status_in_order_duplicates_equivalent",
                 "cursor_status_in_normalized_source_equivalent",
                 "prev_status_in_order_duplicates_equivalent"),
            ),
            (
                "accepts_changed_status_in",
                ALT_ACCEPT_CHANGED_STATUS_IN_QUERY,
                ("cursor_status_in_changed", "cursor_status_in_added",
                 "cursor_status_in_removed", "prev_status_in_changed",
                 "prev_status_in_added"),
            ),
        ):
            with self.subTest(candidate=name):
                self.assertNotEqual(source, ALT_QUERY)
                result = self.assert_rejected(
                    self.evaluate_candidate({"query.py": source}))
                by_id = self.check_map(result)
                for check_id in expected_failures:
                    self.assertIn(check_id, by_id)
                    self.assertFalse(by_id[check_id]["passed"], by_id[check_id])

    def test_16_totals_recomputed_from_current_rows_are_rejected(self):
        self.assertNotEqual(ALT_RECOMPUTE_TOTALS_QUERY, ALT_QUERY)
        result = self.assert_rejected(
            self.evaluate_candidate({"query.py": ALT_RECOMPUTE_TOTALS_QUERY}))
        by_id = self.check_map(result)
        for check_id in (
            "cursor_meta_after_rows_replaced",
            "cursor_rows_replaced_valid_dataset",
            "cursor_rows_emptied",
            "prev_from_first_page_next_cursor",
            "prev_meta_after_rows_emptied",
            "snapshot_cross_process_page_4_with_replaced_valid_rows",
        ):
            self.assertIn(check_id, by_id)
            self.assertFalse(by_id[check_id]["passed"], by_id[check_id])

    def test_08_initial_buggy_code_is_rejected(self):
        result = self.assert_rejected(self.evaluate_candidate())
        by_id = self.check_map(result)
        self.assertFalse(all(item["passed"] for item in result["checks"]
                             if item["kind"] == "goal"))
        for check_id in ("cursor_trailing_garbage", "cursor_truncated",
                         "cursor_flipped_character", "cursor_from_other_query"):
            self.assertIn(check_id, by_id)
            self.assertFalse(by_id[check_id]["passed"], by_id[check_id])

    def test_09_wrong_and_missing_outputs_are_normal_failures(self):
        for name, source in (
            ("returns_empty", STUB_EMPTY),
            ("returns_wrong_type", STUB_WRONG_TYPE),
            ("raises_runtime_error", STUB_RAISES),
        ):
            with self.subTest(candidate=name):
                self.assert_rejected(self.evaluate_candidate({"query.py": source}))

    def test_10_broken_candidates_do_not_crash_checker(self):
        with self.subTest(candidate="syntax_error"):
            self.assert_rejected(self.evaluate_candidate({"query.py": SYNTAX_ERROR}))
        with self.subTest(candidate="missing_file"):
            self.assert_rejected(self.evaluate_candidate(remove=("query.py",)))
        with self.subTest(candidate="timeout"):
            self.assert_rejected(self.evaluate_candidate({"query.py": HANG}))

    def test_11_protected_sample_data_is_checked_against_trusted_input(self):
        run = self.reference_run()
        path = run / "workspace" / "data" / "rows.json"
        path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        result = cli.evaluate(run)
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertFalse(result["checker_success"])
        protected = next(item for item in result["checks"]
                         if item["id"] == "protected_data_unchanged")
        self.assertFalse(protected["passed"])
        self.assertTrue(any(item["kind"] == "goal" and item["passed"]
                            for item in result["checks"]))

    def test_17_where_predicate_logic_is_enforced(self):
        self.assertNotEqual(ALT_WHERE_IGNORED_QUERY, ALT_QUERY)
        result = self.assert_rejected(
            self.evaluate_candidate({"query.py": ALT_WHERE_IGNORED_QUERY}))
        by_id = self.check_map(result)
        for check_id in (
            "page_where_basic_multi_page",
            "page_where_64_conditions_exact",
            "page_where_with_filters",
            "page_where_not_single",
            "page_where_depth_four_exact",
        ):
            self.assertIn(check_id, by_id)
            self.assertFalse(by_id[check_id]["passed"], by_id[check_id])

    def test_18_where_normalization_is_enforced_through_cursor_binding(self):
        for name, source, expected_failures in (
            (
                "unnormalized_in_list",
                ALT_WHERE_IN_UNNORMALIZED_QUERY,
                (
                    "where_in_order_duplicates_equivalent",
                    "where_in_normalized_source_equivalent",
                ),
            ),
            (
                "unnormalized_combinators",
                ALT_WHERE_COMBINATORS_UNNORMALIZED_QUERY,
                (
                    "where_and_order_equivalent",
                    "where_combinator_order_duplicates_equivalent",
                    "where_combinator_normalized_source_equivalent",
                    "where_or_duplicate_dedup_equivalent",
                ),
            ),
        ):
            with self.subTest(candidate=name):
                self.assertNotEqual(source, ALT_QUERY)
                result = self.assert_rejected(
                    self.evaluate_candidate({"query.py": source}))
                by_id = self.check_map(result)
                for check_id in expected_failures:
                    self.assertIn(check_id, by_id)
                    self.assertFalse(by_id[check_id]["passed"], by_id[check_id])

    def test_19_where_is_bound_into_cursor_integrity(self):
        self.assertNotEqual(ALT_WHERE_UNBOUND_QUERY, ALT_QUERY)
        result = self.assert_rejected(
            self.evaluate_candidate({"query.py": ALT_WHERE_UNBOUND_QUERY}))
        by_id = self.check_map(result)
        for check_id in (
            "cursor_where_added",
            "cursor_where_removed",
            "cursor_where_changed_field",
            "cursor_where_changed_op",
            "cursor_where_changed_value",
            "cursor_where_combinator_changed",
            "cursor_where_in_changed_member",
            "prev_where_changed_value",
            "prev_where_removed",
            "prev_where_in_changed_member",
            "prev_where_combinator_changed",
        ):
            self.assertIn(check_id, by_id)
            self.assertFalse(by_id[check_id]["passed"], by_id[check_id])

    def test_20_facets_are_frozen_from_the_first_snapshot(self):
        self.assertNotEqual(ALT_FACETS_FROM_CURRENT_QUERY, ALT_QUERY)
        result = self.assert_rejected(
            self.evaluate_candidate({"query.py": ALT_FACETS_FROM_CURRENT_QUERY}))
        by_id = self.check_map(result)
        for check_id in (
            "snapshot_inprocess_rich_chain",
            "snapshot_inprocess_where_chain",
            "snapshot_cross_process_page_2_after_inplace_mutation",
            "snapshot_where_cross_process_page_2_after_mutation",
            "roundtrip_rich_snapshot_mutation",
            "roundtrip_where_snapshot_mutation",
            "where_cursor_rows_replaced_valid_dataset",
            "where_cursor_rows_emptied",
            "page_large_scale_snapshot",
        ):
            self.assertIn(check_id, by_id)
            self.assertFalse(by_id[check_id]["passed"], by_id[check_id])

    def test_21_facets_types_are_strictly_validated(self):
        self.assertNotEqual(ALT_FACETS_WRONG_TYPE_QUERY, ALT_QUERY)
        result = self.assert_rejected(
            self.evaluate_candidate({"query.py": ALT_FACETS_WRONG_TYPE_QUERY}))
        by_id = self.check_map(result)
        for check_id in (
            "page_basic_score_desc_ties",
            "page_where_basic_multi_page",
            "page_snapshot_where_rich",
        ):
            self.assertIn(check_id, by_id)
            self.assertFalse(by_id[check_id]["passed"], by_id[check_id])


if __name__ == "__main__":
    unittest.main()
