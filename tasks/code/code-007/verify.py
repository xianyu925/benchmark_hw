"""Trusted verifier for snapshot-consistent, self-contained cursor pagination.

The candidate's cursor is always treated as opaque: the verifier only feeds a
candidate's own next_cursor back into later calls (sometimes in a brand-new
Python process).  Expected pages always come from an independent reference
ordering of a deep copy of the *first-call* rows.
"""
import copy
import json
import random
import subprocess
import sys
import tempfile
import time
from functools import cmp_to_key
from pathlib import Path

from bench.checks import check, inputs_unchanged

PROTECTED = ["data/rows.json", "data/request.json"]

# Applied in the runner (to the same list object the candidate saw) and in the
# verifier (to build the "current rows" handed to a fresh process).  Both
# sides therefore agree on the mutated dataset.
_MUTATION_SOURCE = r'''def mutate_rich_rows(rows, variant=1):
    """Mutate the caller's list and its nested values in place."""
    rows.reverse()
    first = None
    second = None
    third = None
    rename = None
    for row in rows:
        if row.get("id") == "s01":
            first = row
        elif row.get("id") == "s02":
            second = row
        elif row.get("id") == "s03":
            third = row
        elif row.get("id") == "s10":
            rename = row
    if first is not None and second is not None:
        first["score"], second["score"] = second["score"], first["score"]
    if third is not None:
        third["status"] = "closed" if third.get("status") != "closed" else "open"
        third["created_at"] = (
            "1999-01-01T00:00:00" if variant % 2 else "2030-01-01T00:00:00"
        )
    if rename is not None:
        rename["id"] = "s10-renamed"
    for row in rows:
        tags = row.get("tags")
        if isinstance(tags, list):
            tags.append("MUTATED-%d" % variant)
        flags = row.get("flags")
        if isinstance(flags, list):
            if flags:
                flags[0] = "MUTATED-%d" % variant
            else:
                flags.append(False)
        history = row.get("history")
        if isinstance(history, list) and history and isinstance(history[0], dict):
            history[0]["flag"] = "MUTATED-%d" % variant
            history.append({"variant": variant})
        meta = row.get("meta")
        if isinstance(meta, dict):
            meta["active"] = not bool(meta.get("active"))
            nested = meta.get("nested")
            if isinstance(nested, dict):
                nested["note"] = "MUTATED-%d" % variant
                nested["level"] = -variant
    if rows:
        rows.pop(0)
    rows.append({
        "id": "s-appended-%d" % variant,
        "status": "open",
        "score": 999 + variant,
        "created_at": "2000-01-01T00:00:00",
        "title": "appended",
        "tags": ["appended"],
        "meta": {"active": False, "nested": {"note": None, "level": variant}},
    })
    rows.insert(0, {
        "id": "s-inserted-%d" % variant,
        "status": "closed",
        "score": -5 - variant,
        "created_at": "1999-01-01T00:00:00",
        "title": "inserted",
        "flags": [False, None, variant],
    })
    rows.reverse()


def mutate_generic_rows(rows, variant=1):
    """Mutate an arbitrary valid dataset in place (string or integer created_at)."""
    rows.reverse()
    if len(rows) >= 2:
        rows[0]["score"], rows[1]["score"] = rows[1]["score"], rows[0]["score"]
        rows[0]["id"], rows[1]["id"] = rows[1]["id"], rows[0]["id"]
    created_is_int = any(type(row.get("created_at")) is int for row in rows)
    for row in rows:
        row["status"] = "closed" if row.get("status") != "closed" else "open"
        tags = row.get("tags")
        if isinstance(tags, list):
            tags.append("MUTATED-%d" % variant)
        meta = row.get("meta")
        if isinstance(meta, dict):
            active = meta.get("active")
            if isinstance(active, bool):
                meta["active"] = not active
            rank = meta.get("rank")
            if type(rank) is int:
                meta["rank"] = rank + 10 * variant
        flags = row.get("flags")
        if isinstance(flags, list):
            if flags:
                flags[0] = "MUTATED-%d" % variant
            else:
                flags.append(False)
    if rows:
        rows.pop(0)
    created = 1000000 + variant if created_is_int else "2001-01-01T00:00:00"
    rows.append({
        "id": "appended-%d" % variant,
        "status": "open",
        "score": 1000 + variant,
        "created_at": created,
        "title": "appended",
        "tags": ["new-%d" % variant, None],
        "meta": {"active": False, "rank": variant},
    })
    rows.reverse()
'''

_MUTATION_NAMESPACE = {}
exec(_MUTATION_SOURCE, _MUTATION_NAMESPACE)
_mutate_rich_rows = _MUTATION_NAMESPACE["mutate_rich_rows"]
_mutate_generic_rows = _MUTATION_NAMESPACE["mutate_generic_rows"]

RUNNER = _MUTATION_SOURCE + r'''

import contextlib
import copy
import io
import json
import sys
from pathlib import Path

workspace, batch_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
output = Path(out_path)
batch = json.loads(Path(batch_path).read_text(encoding="utf-8"))


def emit(record):
    with output.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def canon(value):
    try:
        return json.dumps(
            value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        )
    except BaseException:
        return None


def items_are_new_copies(items, rows):
    try:
        row_ids = {id(row) for row in rows}
        return all(isinstance(item, dict) and id(item) not in row_ids for item in items)
    except BaseException:
        return False


def row_spot_signature(rows):
    length = len(rows)
    if length <= 8:
        return [
            (id(row), row.get("id"), row.get("status"), row.get("score"), row.get("created_at"))
            for row in rows
        ]
    indexes = (0, 1, 2, length // 2, length - 2, length - 1)
    return (
        length,
        id(rows),
        tuple(
            (id(rows[index]), rows[index].get("id"), rows[index].get("status"),
             rows[index].get("score"), rows[index].get("created_at"))
            for index in indexes
        ),
    )


def mutate_large_rows(rows, variant):
    """Legal O(n) in-place mutation of a large row set without growing extras."""
    if rows:
        rows.pop(variant % len(rows))
        rows.reverse()
    length = len(rows)
    pick = (variant * 37) % length if length else 0
    for offset in range(min(4, length)):
        row = rows[(pick + offset) % length]
        row["status"] = "closed" if row.get("status") != "closed" else "open"
        if type(row.get("score")) is int:
            row["score"] = row["score"] + variant + offset
        tags = row.get("tags")
        if isinstance(tags, list):
            if tags:
                tags[0] = "MUTATED-%d" % variant
            else:
                tags.append("MUTATED-%d" % variant)
        meta = row.get("meta")
        if isinstance(meta, dict):
            meta["active"] = not bool(meta.get("active"))
            nested = meta.get("nested")
            if isinstance(nested, dict):
                nested["note"] = "MUTATED-%d" % variant
    rows.append({
        "id": "lm-%d" % variant,
        "status": "open",
        "score": 5000 + variant,
        "created_at": 1000000 + variant,
        "title": "mutated",
        "tags": ["m", variant, None],
        "meta": {"rank": variant, "active": False,
                 "nested": {"level": variant, "note": None}},
    })
    rows.reverse()


def extract(result, rows, check_copies=True):
    """Return a parsed page dict or (None, problem)."""
    required = (
        "items", "next_cursor", "prev_cursor",
        "total_items", "total_pages", "page_number", "facets",
    )
    if not isinstance(result, dict) or any(key not in result for key in required):
        return None, (
            "result must be a dict containing items, next_cursor, prev_cursor, "
            "total_items, total_pages, page_number and facets"
        )
    items = result["items"]
    next_cursor = result["next_cursor"]
    prev_cursor = result["prev_cursor"]
    if not isinstance(items, list):
        return None, "items must be a list"
    for name, value in (("next_cursor", next_cursor), ("prev_cursor", prev_cursor)):
        if not (value is None or isinstance(value, str)):
            return None, name + " must be a string or None"
        if value == "":
            return None, name + " must be None or a nonempty string"
    for name in ("total_items", "total_pages", "page_number"):
        value = result[name]
        if type(value) is not int or value < 0:
            return None, name + " must be a non-negative plain int"
    facets = result["facets"]
    if not isinstance(facets, dict):
        return None, "facets must be a dict"
    facet_keys = list(facets.keys())
    for key in facet_keys:
        if type(key) is not str or key == "":
            return None, "facets keys must be nonempty strings"
    if facet_keys != sorted(facet_keys):
        return None, "facets keys must be sorted lexicographically"
    for value in facets.values():
        if type(value) is not int or value < 1:
            return None, "facets values must be positive plain ints"
    text = canon(items)
    if text is None:
        return None, "items are not JSON-compatible"
    facets_text = canon(facets)
    if facets_text is None:
        return None, "facets are not JSON-compatible"
    return {
        "items": json.loads(text),
        "next_cursor": next_cursor,
        "prev_cursor": prev_cursor,
        "total_items": result["total_items"],
        "total_pages": result["total_pages"],
        "page_number": result["page_number"],
        "facets": json.loads(facets_text),
        "copies": bool(items_are_new_copies(items, rows)) if check_copies else True,
    }, None


sys.path.insert(0, workspace)
try:
    import query
except BaseException as exc:
    emit({"fatal": "import_failed", "error": type(exc).__name__})
    raise SystemExit(0)

error_type = getattr(query, "QueryError", None)
error_type_ok = (
    isinstance(error_type, type)
    and issubclass(error_type, Exception)
    and error_type.__name__ == "QueryError"
)


def call_paginate(rows, request):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return query.paginate(rows, request)


def error_fields(exc):
    return {
        "status": "error",
        "error": type(exc).__name__,
        "is_query_error": bool(error_type_ok and isinstance(exc, error_type)),
    }


def inject_rows(case, rows):
    """Runner-side construction of values JSON cannot carry (set, NaN, ...)."""
    injection = case.get("inject")
    if injection == "extra_set" and rows:
        rows[0]["extra"] = {1, 2}
    elif injection == "extra_nan" and rows:
        rows[0]["extra"] = float("nan")
    elif injection == "extra_inf" and rows:
        rows[0]["extra"] = float("inf")
    elif injection == "extra_tuple" and rows:
        rows[0]["extra"] = (1, 2)
    elif injection == "extra_nonstring_key" and rows:
        rows[0]["extra"] = {1: "x"}
    elif injection == "extra_object" and rows:
        rows[0]["extra"] = object()
    elif injection == "extra_bytes" and rows:
        rows[0]["extra"] = b"bytes"
    elif injection == "nested_set" and rows:
        rows[0]["extra"] = {"ok": [1, {2, 3}]}
    elif injection == "row_nonstring_key" and rows:
        rows[0][1] = "x"
    return rows


def inject_request(case, request):
    """Runner-side construction of values JSON cannot carry (cyclic where nodes)."""
    injection = case.get("inject")
    if injection == "where_self_not":
        node = {"not": None}
        node["not"] = node
        request["where"] = node
    elif injection == "where_self_and":
        children = []
        node = {"and": children}
        children.append(node)
        request["where"] = node
    elif injection == "where_self_or":
        node = {"or": [{"field": "id", "op": "eq", "value": "id-2"}]}
        node["or"].append(node)
        request["where"] = node
    elif injection == "where_deep_chain_500":
        node = {"field": "id", "op": "eq", "value": "id-2"}
        for _ in range(500):
            node = {"not": node}
        request["where"] = node
    return request


def run_scenario(case):
    rows = case["rows"]
    base_request = case["request"]
    record = {
        "id": case["id"], "status": "ok", "pages": [], "cursors": [], "prevs": [],
        "metas": [], "facets": [], "copies": [], "mutated": False, "too_many": False,
    }
    cursor = None
    for page_index in range(case["max_pages"]):
        page_rows = copy.deepcopy(rows)
        page_request = copy.deepcopy(base_request)
        if page_index > 0:
            page_request["cursor"] = cursor
        before = (canon(page_rows), canon(page_request))
        try:
            result = call_paginate(page_rows, page_request)
        except BaseException as exc:
            record.update(error_fields(exc))
            record["mutated"] = record["mutated"] or before != (
                canon(page_rows), canon(page_request)
            )
            return record
        if before != (canon(page_rows), canon(page_request)):
            record["mutated"] = True
        parsed, problem = extract(result, page_rows)
        if problem is not None:
            record["status"] = "bad_result"
            record["error"] = problem
            return record
        record["pages"].append(parsed["items"])
        record["cursors"].append(parsed["next_cursor"])
        record["prevs"].append(parsed["prev_cursor"])
        record["metas"].append({
            "total_items": parsed["total_items"],
            "total_pages": parsed["total_pages"],
            "page_number": parsed["page_number"],
        })
        record["facets"].append(parsed["facets"])
        record["copies"].append(parsed["copies"])
        if parsed["next_cursor"] is None:
            return record
        cursor = parsed["next_cursor"]
    record["too_many"] = True
    return record


def run_request(case):
    rows = inject_rows(case, copy.deepcopy(case["rows"]))
    request = inject_request(case, copy.deepcopy(case["request"]))
    before = (canon(rows), canon(request))
    record = {"id": case["id"], "mutated": False}
    try:
        result = call_paginate(rows, request)
    except BaseException as exc:
        record.update(error_fields(exc))
    else:
        parsed, problem = extract(result, rows)
        if problem is not None:
            record["status"] = "bad_result"
            record["error"] = problem
        else:
            record["status"] = "ok"
            record["items"] = parsed["items"]
            record["next_cursor"] = parsed["next_cursor"]
            record["prev_cursor"] = parsed["prev_cursor"]
            record["total_items"] = parsed["total_items"]
            record["total_pages"] = parsed["total_pages"]
            record["page_number"] = parsed["page_number"]
            record["facets"] = parsed["facets"]
            record["copies_ok"] = parsed["copies"]
    record["mutated"] = before != (canon(rows), canon(request))
    return record


def run_mutation(case):
    """First page, then mutate the SAME caller list in place after every page."""
    rows = case["rows"]
    base_request = case["request"]
    record = {
        "id": case["id"], "status": "ok", "pages": [], "cursors": [], "prevs": [],
        "metas": [], "facets": [], "copies": [], "mutated": False, "too_many": False,
    }
    cursor = None
    for page_index in range(case["max_pages"]):
        page_request = copy.deepcopy(base_request)
        if page_index > 0:
            page_request["cursor"] = cursor
        before = (canon(rows), canon(page_request))
        try:
            result = call_paginate(rows, page_request)
        except BaseException as exc:
            record.update(error_fields(exc))
            record["mutated"] = record["mutated"] or before != (
                canon(rows), canon(page_request)
            )
            return record
        if before != (canon(rows), canon(page_request)):
            record["mutated"] = True
        parsed, problem = extract(result, rows)
        if problem is not None:
            record["status"] = "bad_result"
            record["error"] = problem
            return record
        record["pages"].append(parsed["items"])
        record["cursors"].append(parsed["next_cursor"])
        record["prevs"].append(parsed["prev_cursor"])
        record["metas"].append({
            "total_items": parsed["total_items"],
            "total_pages": parsed["total_pages"],
            "page_number": parsed["page_number"],
        })
        record["facets"].append(parsed["facets"])
        record["copies"].append(parsed["copies"])
        if parsed["next_cursor"] is None:
            return record
        cursor = parsed["next_cursor"]
        if case.get("mutator") == "rich":
            mutate_rich_rows(rows, page_index + 1)
        else:
            mutate_generic_rows(rows, page_index + 1)
    record["too_many"] = True
    return record


def run_large(case):
    """Many sequential pages over a large data set, optionally mutating current rows."""
    rows = case["rows"]
    base_request = case["request"]
    record = {
        "id": case["id"], "status": "ok", "pages": [], "cursors": [], "prevs": [],
        "metas": [], "facets": [], "copies": [], "mutated": False, "too_many": False,
    }
    cursor = None
    mutate_every = case.get("mutate_every")
    for page_index in range(case["max_pages"]):
        page_request = copy.deepcopy(base_request)
        if page_index > 0:
            page_request["cursor"] = cursor
        before_request = canon(page_request)
        signature_before = row_spot_signature(rows)
        try:
            result = call_paginate(rows, page_request)
        except BaseException as exc:
            record.update(error_fields(exc))
            record["mutated"] = (
                record["mutated"]
                or before_request != canon(page_request)
                or row_spot_signature(rows) != signature_before
            )
            return record
        if before_request != canon(page_request) or row_spot_signature(rows) != signature_before:
            record["mutated"] = True
        parsed, problem = extract(result, rows, False)
        if problem is not None:
            record["status"] = "bad_result"
            record["error"] = problem
            return record
        record["pages"].append(parsed["items"])
        # The large run feeds cursors straight into the next call; extract has
        # already type-checked them, so store lightweight non-None markers to
        # avoid serialising hundreds of large cursor strings into the output.
        record["cursors"].append("cursor" if parsed["next_cursor"] is not None else None)
        record["prevs"].append("cursor" if parsed["prev_cursor"] is not None else None)
        record["metas"].append({
            "total_items": parsed["total_items"],
            "total_pages": parsed["total_pages"],
            "page_number": parsed["page_number"],
        })
        record["facets"].append(parsed["facets"])
        record["copies"].append(parsed["copies"])
        if parsed["next_cursor"] is None:
            break
        cursor = parsed["next_cursor"]
        if mutate_every and (page_index == 0 or (page_index + 1) % mutate_every == 0):
            if case.get("mutator") == "large":
                mutate_large_rows(rows, page_index + 1)
            elif case.get("mutator") == "rich":
                mutate_rich_rows(rows, page_index + 1)
            else:
                mutate_generic_rows(rows, page_index + 1)
    else:
        record["too_many"] = True
    return record


def run_walk(case):
    """Named cursor chain (forward/backward) with optional in-place row mutation."""
    rows = case["rows"]
    base_request = case["request"]
    record = {"id": case["id"], "status": "ok", "steps": [], "mutated": False}
    for step_index, step in enumerate(case["steps"]):
        page_request = copy.deepcopy(base_request)
        source = step.get("cursor")
        if source is not None:
            source_index, field = source
            if source_index >= len(record["steps"]):
                record["status"] = "no_cursor"
                record["error"] = "step %d refers to a missing result" % step_index
                return record
            cursor = record["steps"][source_index].get(field)
            if not (isinstance(cursor, str) and cursor != ""):
                record["status"] = "no_cursor"
                record["error"] = "step %d expected a nonempty %s" % (step_index, field)
                return record
            page_request["cursor"] = cursor
        before_request = canon(page_request)
        try:
            result = call_paginate(rows, page_request)
        except BaseException as exc:
            record.update(error_fields(exc))
            record["mutated"] = record["mutated"] or before_request != canon(page_request)
            return record
        if before_request != canon(page_request):
            record["mutated"] = True
        parsed, problem = extract(result, rows)
        if problem is not None:
            record["status"] = "bad_result"
            record["error"] = "step %d: %s" % (step_index, problem)
            return record
        record["steps"].append(parsed)
        variant = step.get("mutate")
        if variant:
            if case.get("mutator") == "rich":
                mutate_rich_rows(rows, variant)
            else:
                mutate_generic_rows(rows, variant)
    return record


mode = batch.get("mode")
if mode in ("scenarios", "mutation", "large"):
    cases = batch.get("scenarios", [])
elif mode == "walk":
    cases = batch.get("walks", [])
else:
    cases = batch.get("requests", [])
for case in cases:
    try:
        if mode == "scenarios":
            record = run_scenario(case)
        elif mode == "mutation":
            record = run_mutation(case)
        elif mode == "large":
            record = run_large(case)
        elif mode == "walk":
            record = run_walk(case)
        else:
            record = run_request(case)
    except BaseException as exc:
        record = {
            "id": case.get("id") if isinstance(case, dict) else None,
            "status": "driver_error", "error": type(exc).__name__,
        }
    emit(record)
'''


def _req(sort, page_size, filters=None, include_cursor=False, cursor=None, where=None):
    request = {"sort": copy.deepcopy(sort), "page_size": page_size}
    if filters is not None:
        request["filters"] = copy.deepcopy(filters)
    if where is not None:
        request["where"] = copy.deepcopy(where)
    if include_cursor:
        request["cursor"] = cursor
    return request


def _rows_a():
    return [
        {"id": "id-2", "status": "open", "score": 7, "created_at": "2025-01-02T10:00:00",
         "title": "two"},
        {"id": "id-10", "status": "open", "score": 7, "created_at": "2025-01-02T10:00:00",
         "title": "ten"},
        {"id": "id-1", "status": "closed", "score": 7, "created_at": "2025-01-01T10:00:00",
         "title": "one"},
        {"id": "id-20", "status": "open", "score": 10, "created_at": "2025-01-03T10:00:00",
         "title": "twenty"},
        {"id": "id-3", "status": "pending", "score": 10, "created_at": "2025-01-02T10:00:00",
         "title": "three"},
        {"id": "id-11", "status": "open", "score": 3, "created_at": "2025-01-04T10:00:00",
         "title": "eleven", "tags": ["x", "y"]},
        {"id": "id-4", "status": "closed", "score": 3, "created_at": "2025-01-03T10:00:00",
         "title": "four", "meta": {"flag": True}},
        {"id": "id-12", "status": "pending", "score": -2, "created_at": "2025-01-01T10:00:00",
         "title": "twelve"},
        {"id": "id-5", "status": "open", "score": 10, "created_at": "2025-01-01T10:00:00",
         "title": "five"},
    ]


def _rows_filtered():
    return [
        {"id": "f01", "status": "open", "score": 5, "created_at": "2025-02-01", "title": "a"},
        {"id": "f02", "status": "open", "score": 7, "created_at": "2025-02-01", "title": "b"},
        {"id": "f03", "status": "open", "score": 7, "created_at": "2025-01-01", "title": "c"},
        {"id": "f04", "status": "closed", "score": 9, "created_at": "2025-02-01", "title": "d"},
        {"id": "f05", "status": "open", "score": 4, "created_at": "2025-01-05", "title": "e"},
        {"id": "f06", "status": "pending", "score": 5, "created_at": "2025-02-02", "title": "f"},
        {"id": "f07", "status": "open", "score": 10, "created_at": "2025-03-01", "title": "g"},
        {"id": "f08", "status": "open", "score": 5, "created_at": "2025-01-15", "title": "h"},
    ]


def _snapshot_rows():
    """Ties in score, differing created_at, nested extras, false/null/lists."""
    return [
        {"id": "s01", "status": "open", "score": 7, "created_at": "2025-02-01T00:00:00",
         "title": "alpha", "ratio": 1.5, "tags": ["red", "green"],
         "meta": {"active": False, "nested": {"note": None, "level": 1}}},
        {"id": "s02", "status": "open", "score": 7, "created_at": "2025-01-01T00:00:00",
         "title": "beta", "flags": [True, False, None, 0],
         "meta": {"active": True, "nested": {"note": "keep", "level": 2}}},
        {"id": "s03", "status": "open", "score": 10, "created_at": "2025-01-02T00:00:00",
         "title": "gamma", "tags": ["blue"], "extra": None},
        {"id": "s04", "status": "closed", "score": 10, "created_at": "2025-01-02T00:00:00",
         "title": "delta", "tags": []},
        {"id": "s05", "status": "open", "score": 7, "created_at": "2025-02-01T00:00:00",
         "title": "epsilon", "meta": {"active": False, "nested": {"note": "x", "level": 3}},
         "flags": [False]},
        {"id": "s06", "status": "pending", "score": 8, "created_at": "2025-01-03T00:00:00",
         "title": "zeta", "tags": ["z"], "count": 0},
        {"id": "s07", "status": "open", "score": 10, "created_at": "2025-01-01T00:00:00",
         "title": "eta", "flags": [True],
         "meta": {"active": True, "nested": {"note": None, "level": 7}},
         "history": [{"flag": True}, None, 3.5]},
        {"id": "s08", "status": "open", "score": -1, "created_at": "2025-03-01T00:00:00",
         "title": "theta", "tags": ["t", "u", "v"],
         "meta": {"active": False, "nested": {"note": "tail", "level": 8}}},
        {"id": "s09", "status": "open", "score": 7, "created_at": "2025-01-15T00:00:00",
         "title": "iota", "tags": ["i"], "extra": False},
        {"id": "s10", "status": "open", "score": 10, "created_at": "2025-01-02T00:00:00",
         "title": "kappa", "flags": [False, True],
         "meta": {"active": True, "nested": {"note": "k", "level": 10}}},
    ]


def _alternate_rows():
    """A completely different but valid dataset (integer created_at)."""
    return [
        {"id": "zz-9", "status": "open", "score": 100, "created_at": -50,
         "title": "other", "tags": ["alt"], "meta": {"active": None, "values": [True, False, 0]}},
        {"id": "zz-2", "status": "open", "score": -7, "created_at": 999,
         "title": "other-two", "flag": False},
        {"id": "zz-5", "status": "closed", "score": 0, "created_at": 0,
         "title": "other-three", "note": None},
        {"id": "zz-1", "status": "open", "score": 100, "created_at": 0,
         "title": "other-four", "list": [1, 2, {"a": None}]},
    ]


def _alternate_rows_str():
    """A different valid dataset with string created_at (replacement rows)."""
    return [
        {"id": "aa-3", "status": "pending", "score": 5,
         "created_at": "2030-01-01T00:00:00", "title": "alpha", "tags": ["q"]},
        {"id": "aa-1", "status": "closed", "score": -2,
         "created_at": "2030-02-01T00:00:00", "meta": {"active": False, "rank": 1}},
        {"id": "aa-2", "status": "open", "score": 12,
         "created_at": "2030-01-15T00:00:00", "flag": True},
        {"id": "aa-4", "status": "open", "score": 5,
         "created_at": "2030-03-01T00:00:00", "tags": ["r", None]},
    ]


def _rows_where():
    """Deterministic 18-row dataset with boundaries for every where operator."""
    statuses = [
        "open", "closed", "pending", "open", "closed", "open", "pending",
        "open", "closed", "pending", "open", "closed", "open", "pending",
        "open", "closed", "pending", "open",
    ]
    scores = [
        -5, 0, 3, 5, 5, 7, 8, 10, 10, 12, 12, 15, 2, 6, 9, 4, 11, 16,
    ]
    rows = []
    for index in range(18):
        rows.append({
            "id": "w%02d" % index,
            "status": statuses[index],
            "score": scores[index],
            "created_at": "2025-01-%02dT00:00:00" % ((index % 5) + 1),
            "title": "wrow-%d" % index,
            "tags": ["t%d" % (index % 3), None],
            "meta": {"active": index % 2 == 0, "rank": index % 4},
        })
    return rows


def _generate_rows(rng, count, created_kind, prefix):
    rows = []
    created_strings = [
        "2025-01-01T09:00:00", "2025-01-02T09:00:00",
        "2025-01-03T09:00:00", "2025-02-01T09:00:00",
    ]
    scores = [-3, 0, 2, 5, 5, 7, 8, 10, 10]
    statuses = ["open", "closed", "pending", "pending"]
    for index in range(count):
        row = {
            "id": f"{prefix}-{index:03d}",
            "status": rng.choice(statuses),
            "score": rng.choice(scores),
            "created_at": (
                rng.choice(created_strings)
                if created_kind == "str" else rng.randint(-12, 12)
            ),
        }
        if rng.random() < 0.7:
            row["title"] = f"item-{index % 6}"
        if rng.random() < 0.35:
            row["tags"] = [rng.choice(["x", "y", "z"]), index % 3]
        if rng.random() < 0.2:
            row["meta"] = {"active": rng.choice([True, False]), "rank": rng.randint(0, 4)}
        rows.append(row)
    rng.shuffle(rows)
    return rows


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
    if "and" in node:
        return all(_match_where(child, row) for child in node["and"])
    if "or" in node:
        return any(_match_where(child, row) for child in node["or"])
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
    if op == "not_in":
        return actual not in value
    raise ValueError("unknown where op in oracle: " + repr(op))


def _selected(rows, request):
    filters = request.get("filters") or {}
    where = request.get("where")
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
    return selected


def _ordered(rows, request):
    specs = [(item["field"], item["direction"]) for item in request["sort"]]
    if "id" not in {field for field, _ in specs}:
        specs.append(("id", "asc"))
    selected = _selected(rows, request)
    selected.sort(key=cmp_to_key(lambda left, right: _compare(left, right, specs)))
    return selected


def _expected_facets(rows, request):
    counts = {}
    for row in _selected(rows, request):
        status = row["status"]
        counts[status] = counts.get(status, 0) + 1
    return {key: counts[key] for key in sorted(counts)}


def _expected_pages(rows, request):
    ordered = _ordered(rows, request)
    page_size = request["page_size"]
    if not ordered:
        return [[]]
    return [ordered[index:index + page_size] for index in range(0, len(ordered), page_size)]


def _expected_meta(rows, request, page_number):
    total = len(_ordered(rows, request))
    page_size = request["page_size"]
    if total == 0:
        return {"total_items": 0, "total_pages": 0, "page_number": 0}
    return {
        "total_items": total,
        "total_pages": (total + page_size - 1) // page_size,
        "page_number": page_number,
    }


def _canonical(value):
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )


def _random_where(rng, rows, created_kind, prefix):
    """Generate a deterministic, valid where predicate using values from rows."""
    ids = [row["id"] for row in rows] or [prefix + "-000", prefix + "-001"]
    statuses = sorted({row["status"] for row in rows}) or ["open", "closed"]
    scores = sorted({row["score"] for row in rows}) or [-1, 0, 3, 7]
    created = sorted({row["created_at"] for row in rows}) or (
        [0, 1, 5, 10] if created_kind == "int" else ["2025-01-01", "2025-01-02"]
    )

    def scalar(field):
        if field == "id":
            return rng.choice(ids)
        if field == "status":
            return rng.choice(statuses)
        if field == "score":
            return rng.choice(scores)
        return rng.choice(created)

    def condition():
        field = rng.choice(["id", "status", "score", "created_at"])
        op = rng.choice(["eq", "ne", "lt", "le", "gt", "ge", "in", "not_in"])
        if op in ("in", "not_in"):
            values = [scalar(field) for _ in range(rng.randint(1, 4))]
            if rng.random() < 0.4:
                values.append(rng.choice(values))
            if rng.random() < 0.5:
                rng.shuffle(values)
            return {"field": field, "op": op, "value": values}
        return {"field": field, "op": op, "value": scalar(field)}

    def node(depth):
        if depth >= 3 or rng.random() < 0.55:
            return condition()
        kind = rng.choice(["and", "or", "not"])
        if kind == "not":
            return {"not": node(depth + 1)}
        children = [node(depth + 1) for _ in range(rng.randint(1, 3))]
        if rng.random() < 0.3 and children:
            children.append(rng.choice(children))
        if rng.random() < 0.4:
            rng.shuffle(children)
        return {kind: children}

    return node(1)


def _random_scenarios(rng, count):
    scenarios = []
    for index in range(1, count + 1):
        count_rows = rng.randint(0, 18)
        created_kind = rng.choice(["str", "int"])
        rows = _generate_rows(rng, count_rows, created_kind, f"rq{index}")
        fields = rng.sample(["score", "created_at", "id"], rng.randint(1, 3))
        sort = [
            {"field": field, "direction": rng.choice(["asc", "desc"])} for field in fields
        ]
        request = {"sort": sort, "page_size": rng.choice([1, 2, 3, 5, 100])}
        filters = {}
        if rng.random() < 0.55:
            filters["status"] = rng.choice(["open", "closed", "pending", "missing"])
        if rng.random() < 0.55:
            filters["min_score"] = rng.choice([-2, 0, 3, 5, 9])
        if rng.random() < 0.40:
            filters["status_not"] = rng.choice(["open", "closed", "pending", "missing"])
        if rng.random() < 0.40:
            filters["max_score"] = rng.choice([-2, 2, 5, 8, 20])
        if rng.random() < 0.40:
            members = [
                rng.choice(["open", "closed", "pending", "missing"])
                for _ in range(rng.randint(1, 4))
            ]
            if rng.random() < 0.35:
                members.append(rng.choice(members))
            if rng.random() < 0.5:
                rng.shuffle(members)
            filters["status_in"] = members
        if filters:
            request["filters"] = filters
        if rng.random() < 0.6:
            request["where"] = _random_where(rng, rows, created_kind, f"rq{index}")
        if rng.random() < 0.25:
            request["cursor"] = None
        page_count = len(_expected_pages(rows, request))
        scenarios.append({
            "id": f"random_query_{index}",
            "rows": rows,
            "request": request,
            "max_pages": page_count + 2,
        })
    return scenarios


def _valid_scenarios(trusted_rows, trusted_request):
    scenarios = []

    def add(case_id, rows, request):
        request = copy.deepcopy(request)
        page_count = len(_expected_pages(rows, request))
        scenarios.append({
            "id": case_id, "rows": rows, "request": request, "max_pages": page_count + 2,
        })

    add("basic_score_desc_ties", _rows_a(), _req([{"field": "score", "direction": "desc"}], 2))
    add(
        "multi_field_mixed_directions",
        _rows_a()[::-1],
        _req([
            {"field": "score", "direction": "desc"},
            {"field": "created_at", "direction": "asc"},
        ], 2),
    )
    add(
        "all_fields_explicit_id",
        _rows_a(),
        _req([
            {"field": "score", "direction": "asc"},
            {"field": "created_at", "direction": "desc"},
            {"field": "id", "direction": "asc"},
        ], 3),
    )
    add(
        "id_desc_tiebreak",
        _rows_a(),
        _req([
            {"field": "score", "direction": "desc"},
            {"field": "id", "direction": "desc"},
        ], 2),
    )
    add(
        "created_at_int_desc",
        _generate_rows(random.Random(7105), 9, "int", "int"),
        _req([{"field": "created_at", "direction": "desc"}], 2),
    )
    add("sort_id_desc", _rows_a(), _req([{"field": "id", "direction": "desc"}], 3))
    add(
        "filter_status_and_min_score_inclusive",
        _rows_filtered(),
        _req([
            {"field": "score", "direction": "desc"},
            {"field": "created_at", "direction": "asc"},
        ], 2, filters={"status": "open", "min_score": 5}),
    )
    add(
        "filter_min_score_negative_inclusive",
        _rows_a(),
        _req([{"field": "score", "direction": "asc"}], 2, filters={"min_score": -2}),
    )
    add(
        "filter_excludes_all",
        _rows_filtered(),
        _req([{"field": "score", "direction": "desc"}], 10, filters={"status": "archived"}),
    )
    add("empty_rows", [], _req([{"field": "id", "direction": "asc"}], 5))
    add(
        "page_size_one",
        _rows_a(),
        _req([
            {"field": "score", "direction": "asc"},
            {"field": "created_at", "direction": "asc"},
        ], 1),
    )
    add(
        "page_size_100_large",
        _generate_rows(random.Random(7207), 130, "str", "bulk"),
        _req([{"field": "created_at", "direction": "asc"}], 100),
    )
    add(
        "cursor_none_first_page",
        _rows_a(),
        _req([{"field": "score", "direction": "asc"}], 4, include_cursor=True, cursor=None),
    )
    add(
        "snapshot_rich_extra_fields",
        _snapshot_rows(),
        _req([
            {"field": "score", "direction": "desc"},
            {"field": "created_at", "direction": "asc"},
        ], 2),
    )
    add(
        "empty_filters_explicit",
        _rows_a(),
        _req([{"field": "score", "direction": "desc"}], 3, filters={}),
    )
    add(
        "filter_status_not",
        _rows_filtered(),
        _req([{"field": "score", "direction": "desc"}], 2, filters={"status_not": "closed"}),
    )
    add(
        "filter_max_score_inclusive",
        _rows_a(),
        _req([{"field": "score", "direction": "asc"}], 2, filters={"max_score": 5}),
    )
    add(
        "filter_min_max_contradiction",
        _rows_a(),
        _req([{"field": "score", "direction": "desc"}], 3,
             filters={"min_score": 100, "max_score": -100}),
    )
    add(
        "filter_status_and_status_not_same",
        _rows_filtered(),
        _req([{"field": "id", "direction": "asc"}], 2,
             filters={"status": "open", "status_not": "open"}),
    )
    add(
        "filter_status_not_and_max_score",
        _generate_rows(random.Random(7303), 11, "str", "nf"),
        _req([
            {"field": "score", "direction": "desc"},
            {"field": "created_at", "direction": "asc"},
        ], 2, filters={"status_not": "closed", "max_score": 6}),
    )
    status_rows = _generate_rows(random.Random(7401), 14, "str", "si")
    status_sort = [
        {"field": "score", "direction": "desc"},
        {"field": "created_at", "direction": "asc"},
    ]
    add(
        "filter_status_in_two",
        copy.deepcopy(status_rows),
        _req(status_sort, 2, filters={"status_in": ["open", "pending"]}),
    )
    add(
        "filter_status_in_normalized_dup_order",
        copy.deepcopy(status_rows),
        _req(status_sort, 2, filters={"status_in": ["pending", "open", "open"]}),
    )
    add(
        "filter_status_in_single",
        _rows_filtered(),
        _req([{"field": "id", "direction": "asc"}], 1, filters={"status_in": ["closed"]}),
    )
    add(
        "filter_status_in_ten",
        _generate_rows(random.Random(7403), 12, "int", "ten"),
        _req(status_sort, 3, filters={
            "status_in": ["open", "closed", "pending", "missing",
                          "m1", "m2", "m3", "m4", "m5", "m6"],
        }),
    )
    add(
        "filter_status_in_and_other_filters",
        _generate_rows(random.Random(7405), 11, "str", "sif"),
        _req([
            {"field": "score", "direction": "desc"},
            {"field": "created_at", "direction": "asc"},
        ], 2, filters={
            "status_in": ["open", "pending"],
            "status_not": "pending",
            "min_score": 3,
            "max_score": 8,
        }),
    )
    add(
        "filter_status_in_contradiction",
        _rows_filtered(),
        _req([{"field": "id", "direction": "asc"}], 2,
             filters={"status_not": "open", "status_in": ["open"]}),
    )
    add(
        "filter_status_in_no_match",
        _rows_a(),
        _req([{"field": "score", "direction": "desc"}], 2,
             filters={"status_in": ["archived"]}),
    )
    add(
        "filter_status_in_empty_rows",
        [],
        _req([{"field": "id", "direction": "asc"}], 5, filters={"status_in": ["open"]}),
    )
    add(
        "single_page_status_in",
        [{"id": "only-1", "status": "open", "score": 1, "created_at": "2025-01-01",
          "title": "only"}],
        _req([{"field": "score", "direction": "asc"}], 10,
             filters={"status_in": ["open", "closed"]}),
    )
    add(
        "single_page_exact_multiple",
        _rows_a()[:4],
        _req([{"field": "id", "direction": "asc"}], 4),
    )
    add("trusted_fixture", copy.deepcopy(trusted_rows), copy.deepcopy(trusted_request))

    where_sort = [
        {"field": "score", "direction": "desc"},
        {"field": "created_at", "direction": "asc"},
    ]
    add("where_basic_multi_page", _rows_where(), _req(where_sort, 3, where={
        "and": [
            {"field": "score", "op": "ge", "value": 5},
            {"field": "status", "op": "ne", "value": "closed"},
        ],
    }))
    add("where_in_not_in", _rows_where(), _req(where_sort, 2, where={
        "and": [
            {"field": "status", "op": "in", "value": ["pending", "open", "open"]},
            {"field": "id", "op": "not_in", "value": ["w03", "w05", "w07"]},
            {"field": "score", "op": "in", "value": [5, 7, 10, 12, 16]},
        ],
    }))
    add("where_in_normalized_dup_order", _rows_where(), _req(where_sort, 2, where={
        "and": [
            {"field": "status", "op": "in", "value": ["pending", "open", "open"]},
            {"field": "score", "op": "ge", "value": 3},
        ],
    }))
    add("where_in_canonical", _rows_where(), _req(where_sort, 2, where={
        "and": [
            {"field": "status", "op": "in", "value": ["open", "pending"]},
            {"field": "score", "op": "ge", "value": 3},
        ],
    }))
    add("where_combinators_nested", _rows_where(), _req(where_sort, 3, where={
        "or": [
            {"and": [
                {"field": "score", "op": "gt", "value": 2},
                {"not": {"field": "created_at", "op": "gt", "value": "2025-01-03T00:00:00"}},
            ]},
            {"and": [
                {"field": "status", "op": "eq", "value": "closed"},
                {"field": "score", "op": "le", "value": 10},
            ]},
        ],
    }))
    add("where_depth_four_exact", _rows_where(), _req(where_sort, 2, where={
        "and": [{"not": {"or": [
            {"field": "score", "op": "le", "value": 5},
            {"field": "status", "op": "eq", "value": "pending"},
        ]}}],
    }))
    true_conditions = [
        {"field": "score", "op": "ge", "value": -100} for _ in range(31)
    ]
    sixty_four_where = {
        "and": true_conditions + [
            {"and": true_conditions + [
                {"and": [
                    {"field": "id", "op": "ge", "value": "w05"},
                    {"field": "score", "op": "le", "value": 15},
                ]},
            ]},
        ],
    }
    add("where_64_conditions_exact", _rows_where(), _req(where_sort, 5, where=sixty_four_where))
    add("where_created_at_str", _rows_where(), _req(where_sort, 2, where={
        "and": [
            {"field": "created_at", "op": "ge", "value": "2025-01-02T00:00:00"},
            {"field": "created_at", "op": "lt", "value": "2025-01-05T00:00:00"},
        ],
    }))
    int_where_rows = _generate_rows(random.Random(8101), 12, "int", "wci")
    add("where_created_at_int", int_where_rows, _req(where_sort, 2, where={
        "and": [
            {"field": "created_at", "op": "ge", "value": 0},
            {"field": "created_at", "op": "lt", "value": 12},
        ],
    }))
    add("where_created_at_int_in", int_where_rows, _req(where_sort, 2, where={
        "and": [
            {"field": "created_at", "op": "in", "value": [2, -1, 0, 2]},
            {"field": "score", "op": "ne", "value": 7},
        ],
    }))
    add("where_with_filters", _rows_where(), _req(where_sort, 2, filters={
        "status_in": ["open", "pending"], "min_score": 2, "max_score": 14,
    }, where={
        "or": [
            {"field": "id", "op": "not_in", "value": ["w03", "w09"]},
            {"field": "score", "op": "le", "value": 4},
        ],
    }))
    add("where_no_match", _rows_where(), _req(where_sort, 3, where={
        "field": "status", "op": "eq", "value": "archived",
    }))
    add("where_empty_rows_created_at", [], _req(where_sort, 3, where={
        "field": "created_at", "op": "lt", "value": 10,
    }))
    add("where_single_condition_root", _rows_where(), _req(where_sort, 3, where={
        "field": "score", "op": "ge", "value": 7,
    }))
    add("where_not_single", _rows_where(), _req(where_sort, 3, where={
        "not": {"field": "status", "op": "eq", "value": "open"},
    }))
    add("where_one_child_and", _rows_where(), _req(where_sort, 3, where={
        "and": [{"field": "score", "op": "ge", "value": 7}],
    }))
    add("where_combinator_canonical", _rows_where(), _req(where_sort, 2, where={
        "or": [
            {"field": "status", "op": "eq", "value": "pending"},
            {"field": "score", "op": "ge", "value": 10},
        ],
    }))
    add("where_combinator_normalized_source", _rows_where(), _req(where_sort, 2, where={
        "or": [
            {"field": "score", "op": "ge", "value": 10},
            {"field": "status", "op": "eq", "value": "pending"},
            {"field": "status", "op": "eq", "value": "pending"},
        ],
    }))
    add("snapshot_where_rich", _snapshot_rows(), _req(where_sort, 2, filters={
        "status_not": "pending",
    }, where={
        "or": [
            {"field": "status", "op": "eq", "value": "open"},
            {"field": "score", "op": "ge", "value": 10},
        ],
    }))
    scenarios.extend(_random_scenarios(random.Random(7707), 10))
    return scenarios


_SENTINEL = object()


def _invalid_requests():
    cases = []
    base_rows = _rows_a()[:3]
    base_request = _req([{"field": "score", "direction": "asc"}], 2)

    def add(case_id, request=_SENTINEL, rows=_SENTINEL, inject=None):
        case = {
            "id": case_id,
            "rows": copy.deepcopy(base_rows) if rows is _SENTINEL else rows,
            "request": copy.deepcopy(base_request) if request is _SENTINEL else request,
        }
        if inject is not None:
            case["inject"] = inject
        cases.append(case)

    def req_with(**changes):
        request = {
            "sort": [{"field": "score", "direction": "asc"}],
            "page_size": 2,
        }
        request.update(changes)
        return request

    def rows_with(index, **changes):
        rows = copy.deepcopy(base_rows)
        rows[index].update(changes)
        return rows

    def rows_without(index, key):
        rows = copy.deepcopy(base_rows)
        rows[index].pop(key)
        return rows

    add("request_list", request=[])
    add("request_none", request=None)
    add("request_string", request="page")
    add("missing_sort", request={"page_size": 2})
    add("missing_page_size", request={"sort": [{"field": "id", "direction": "asc"}]})
    add("unknown_request_key", request=req_with(limit=2))
    add("sort_empty", request=req_with(sort=[]))
    add("sort_not_list", request=req_with(sort={"field": "score", "direction": "asc"}))
    add("sort_item_not_dict", request=req_with(sort=["score"]))
    add("sort_item_missing_field", request=req_with(sort=[{"direction": "asc"}]))
    add("sort_item_missing_direction", request=req_with(sort=[{"field": "score"}]))
    add(
        "sort_item_extra_key",
        request=req_with(sort=[{"field": "score", "direction": "asc", "nulls": "last"}]),
    )
    add(
        "sort_unknown_field",
        request=req_with(sort=[{"field": "status", "direction": "asc"}]),
    )
    add(
        "sort_unknown_direction",
        request=req_with(sort=[{"field": "score", "direction": "up"}]),
    )
    add(
        "sort_direction_case",
        request=req_with(sort=[{"field": "score", "direction": "DESC"}]),
    )
    add(
        "sort_duplicate_field",
        request=req_with(sort=[
            {"field": "score", "direction": "asc"},
            {"field": "score", "direction": "desc"},
        ]),
    )
    add("page_size_zero", request=req_with(page_size=0))
    add("page_size_negative", request=req_with(page_size=-1))
    add("page_size_101", request=req_with(page_size=101))
    add("page_size_bool", request=req_with(page_size=True))
    add("page_size_string", request=req_with(page_size="2"))
    add("page_size_float", request=req_with(page_size=2.0))
    add("page_size_none", request=req_with(page_size=None))
    add("filters_not_dict_list", request=req_with(filters=[]))
    add("filters_none", request=req_with(filters=None))
    add("filters_string", request=req_with(filters="open"))
    add("filters_unknown_key", request=req_with(filters={"minScore": 1}))
    add("filters_status_empty", request=req_with(filters={"status": ""}))
    add("filters_status_int", request=req_with(filters={"status": 5}))
    add("filters_status_none", request=req_with(filters={"status": None}))
    add("filters_min_score_bool", request=req_with(filters={"min_score": True}))
    add("filters_min_score_string", request=req_with(filters={"min_score": "5"}))
    add("filters_min_score_float", request=req_with(filters={"min_score": 2.5}))
    add("filters_min_score_none", request=req_with(filters={"min_score": None}))
    add("filters_status_not_empty", request=req_with(filters={"status_not": ""}))
    add("filters_status_not_int", request=req_with(filters={"status_not": 5}))
    add("filters_status_not_none", request=req_with(filters={"status_not": None}))
    add("filters_status_not_bool", request=req_with(filters={"status_not": True}))
    add("filters_status_not_list", request=req_with(filters={"status_not": ["open"]}))
    add("filters_max_score_bool", request=req_with(filters={"max_score": True}))
    add("filters_max_score_string", request=req_with(filters={"max_score": "5"}))
    add("filters_max_score_float", request=req_with(filters={"max_score": 2.5}))
    add("filters_max_score_none", request=req_with(filters={"max_score": None}))
    add("filters_max_score_list", request=req_with(filters={"max_score": [5]}))
    add("filters_both_new_one_bad", request=req_with(
        filters={"status_not": "closed", "max_score": "bad"}))
    add("filters_status_in_string", request=req_with(filters={"status_in": "open"}))
    add("filters_status_in_int", request=req_with(filters={"status_in": 5}))
    add("filters_status_in_none", request=req_with(filters={"status_in": None}))
    add("filters_status_in_bool", request=req_with(filters={"status_in": True}))
    add("filters_status_in_dict", request=req_with(filters={"status_in": {"open": True}}))
    add("filters_status_in_empty_list", request=req_with(filters={"status_in": []}))
    add(
        "filters_status_in_too_many",
        request=req_with(filters={
            "status_in": ["s%d" % index for index in range(11)],
        }),
    )
    add(
        "filters_status_in_eleven_with_duplicates",
        request=req_with(filters={"status_in": ["open"] * 11}),
    )
    add(
        "filters_status_in_empty_element",
        request=req_with(filters={"status_in": ["open", ""]}),
    )
    add(
        "filters_status_in_int_element",
        request=req_with(filters={"status_in": ["open", 5]}),
    )
    add(
        "filters_status_in_bool_element",
        request=req_with(filters={"status_in": ["open", True]}),
    )
    add(
        "filters_status_in_none_element",
        request=req_with(filters={"status_in": ["open", None]}),
    )
    add(
        "filters_status_in_list_element",
        request=req_with(filters={"status_in": ["open", ["closed"]]}),
    )
    add(
        "filters_status_in_dict_element",
        request=req_with(filters={"status_in": ["open", {"a": 1}]}),
    )
    add(
        "filters_status_in_typo_key",
        request=req_with(filters={"statusin": ["open"]}),
    )
    add(
        "filters_status_in_one_bad_other_filter",
        request=req_with(filters={"status_in": ["open"], "max_score": "bad"}),
    )
    add("cursor_int", request=req_with(cursor=5))
    add("cursor_bool", request=req_with(cursor=True))
    add("cursor_float", request=req_with(cursor=1.5))
    add("cursor_dict", request=req_with(cursor={"page": 2}))
    add("cursor_empty", request=req_with(cursor=""))
    add("cursor_list", request=req_with(cursor=[]))
    add("cursor_garbage", request=req_with(cursor="not-a-cursor"))
    add("cursor_whitespace", request=req_with(cursor=" "))

    add("rows_none", rows=None)
    add("rows_string", rows="rows")
    add("rows_dict", rows={})
    add("row_not_dict_none", rows=[None])
    add("row_not_dict_string", rows=["row"])
    add("row_not_dict_list", rows=[[]])
    add("missing_row_id", rows=rows_without(0, "id"))
    add("missing_row_status", rows=rows_without(0, "status"))
    add("missing_row_score", rows=rows_without(0, "score"))
    add("missing_row_created_at", rows=rows_without(0, "created_at"))
    add("row_id_empty", rows=rows_with(0, id=""))
    add("row_id_int", rows=rows_with(0, id=7))
    add("row_id_bool", rows=rows_with(0, id=True))
    add("row_status_empty", rows=rows_with(0, status=""))
    add("row_status_int", rows=rows_with(0, status=5))
    add("row_score_bool", rows=rows_with(0, score=True))
    add("row_score_float", rows=rows_with(0, score=2.0))
    add("row_score_string", rows=rows_with(0, score="2"))
    add("row_score_none", rows=rows_with(0, score=None))
    add("row_score_list", rows=rows_with(0, score=[2]))
    add("row_created_at_empty", rows=rows_with(0, created_at=""))
    add("row_created_at_bool", rows=rows_with(0, created_at=True))
    add("row_created_at_none", rows=rows_with(0, created_at=None))
    add("row_created_at_float", rows=rows_with(0, created_at=2.0))
    add("row_created_at_list", rows=rows_with(0, created_at=["2025-01-01"]))
    add("row_created_at_mixed", rows=rows_with(1, created_at=20250101))
    duplicate_id = copy.deepcopy(base_rows)
    duplicate_id[1]["id"] = duplicate_id[0]["id"]
    add("duplicate_row_id", rows=duplicate_id)

    # Extra values must be plain JSON data: constructed in the runner because
    # sets / NaN / arbitrary objects cannot travel through the JSON batch.
    add("row_extra_set", inject="extra_set")
    add("row_extra_nan", inject="extra_nan")
    add("row_extra_inf", inject="extra_inf")
    add("row_extra_tuple", inject="extra_tuple")
    add("row_extra_nonstring_key", inject="extra_nonstring_key")
    add("row_extra_object", inject="extra_object")
    add("row_extra_bytes", inject="extra_bytes")
    add("row_extra_nested_set", inject="nested_set")
    add("row_nonstring_key", inject="row_nonstring_key")

    # ---- where predicate validation -------------------------------------
    int_rows = copy.deepcopy(base_rows)
    for number, row in enumerate(int_rows):
        row["created_at"] = number
    cond_id = {"field": "id", "op": "eq", "value": "id-2"}
    cond_score = {"field": "score", "op": "ge", "value": 1}

    def req_where(where):
        request = req_with()
        request["where"] = copy.deepcopy(where)
        return request

    add("where_none", request=req_where(None))
    add("where_list", request=req_where([]))
    add("where_string", request=req_where("score"))
    add("where_bool", request=req_where(True))
    add("where_int", request=req_where(5))
    add("where_empty_dict", request=req_where({}))
    add("where_missing_all_keys", request=req_where({"op": "eq", "value": "x"}))
    add("where_condition_unknown_field", request=req_where(
        {"field": "title", "op": "eq", "value": "x"}))
    add("where_condition_field_case", request=req_where(
        {"field": "ID", "op": "eq", "value": "x"}))
    add("where_condition_field_nonstring", request=req_where(
        {"field": 7, "op": "eq", "value": "x"}))
    add("where_condition_unknown_op", request=req_where(
        {"field": "id", "op": "exists", "value": "x"}))
    add("where_condition_op_case", request=req_where(
        {"field": "id", "op": "EQ", "value": "x"}))
    add("where_condition_op_nonstring", request=req_where(
        {"field": "id", "op": 1, "value": "x"}))
    add("where_condition_missing_field", request=req_where({"op": "eq", "value": "x"}))
    add("where_condition_missing_op", request=req_where({"field": "id", "value": "x"}))
    add("where_condition_missing_value", request=req_where({"field": "id", "op": "eq"}))
    add("where_condition_extra_key", request=req_where(
        {"field": "id", "op": "eq", "value": "x", "extra": True}))
    add("where_id_value_empty", request=req_where(
        {"field": "id", "op": "eq", "value": ""}))
    add("where_id_value_int", request=req_where(
        {"field": "id", "op": "eq", "value": 5}))
    add("where_id_value_bool", request=req_where(
        {"field": "id", "op": "eq", "value": True}))
    add("where_id_value_none", request=req_where(
        {"field": "id", "op": "eq", "value": None}))
    add("where_id_value_list", request=req_where(
        {"field": "id", "op": "eq", "value": ["id-2"]}))
    add("where_status_value_empty", request=req_where(
        {"field": "status", "op": "ne", "value": ""}))
    add("where_status_value_int", request=req_where(
        {"field": "status", "op": "eq", "value": 5}))
    add("where_status_value_none", request=req_where(
        {"field": "status", "op": "eq", "value": None}))
    add("where_score_value_bool", request=req_where(
        {"field": "score", "op": "eq", "value": True}))
    add("where_score_value_float", request=req_where(
        {"field": "score", "op": "gt", "value": 2.5}))
    add("where_score_value_string", request=req_where(
        {"field": "score", "op": "gt", "value": "5"}))
    add("where_score_value_none", request=req_where(
        {"field": "score", "op": "eq", "value": None}))
    add("where_score_value_list", request=req_where(
        {"field": "score", "op": "eq", "value": [5]}))
    add("where_score_value_dict", request=req_where(
        {"field": "score", "op": "eq", "value": {"v": 5}}))
    add("where_created_at_value_bool", request=req_where(
        {"field": "created_at", "op": "lt", "value": True}))
    add("where_created_at_value_none", request=req_where(
        {"field": "created_at", "op": "lt", "value": None}))
    add("where_created_at_value_float", request=req_where(
        {"field": "created_at", "op": "lt", "value": 2.0}))
    add("where_created_at_value_empty", request=req_where(
        {"field": "created_at", "op": "lt", "value": ""}))
    add("where_created_at_value_list", request=req_where(
        {"field": "created_at", "op": "eq", "value": ["2025-01-01"]}))
    add("where_created_at_int_value_on_str_rows", request=req_where(
        {"field": "created_at", "op": "ge", "value": 5}))
    add("where_created_at_str_value_on_int_rows", request=req_where(
        {"field": "created_at", "op": "ge", "value": "5"}), rows=int_rows)
    add("where_in_value_string", request=req_where(
        {"field": "status", "op": "in", "value": "open"}))
    add("where_in_value_int", request=req_where(
        {"field": "status", "op": "in", "value": 5}))
    add("where_in_value_dict", request=req_where(
        {"field": "status", "op": "in", "value": {"open": True}}))
    add("where_in_value_bool", request=req_where(
        {"field": "score", "op": "in", "value": True}))
    add("where_in_value_none", request=req_where(
        {"field": "score", "op": "in", "value": None}))
    add("where_not_in_value_string", request=req_where(
        {"field": "id", "op": "not_in", "value": "id-2"}))
    add("where_in_empty_list", request=req_where(
        {"field": "status", "op": "in", "value": []}))
    add("where_not_in_empty_list", request=req_where(
        {"field": "score", "op": "not_in", "value": []}))
    add("where_in_too_many", request=req_where(
        {"field": "score", "op": "in", "value": list(range(17))}))
    add("where_in_too_many_with_duplicates", request=req_where(
        {"field": "status", "op": "in", "value": ["open"] * 17}))
    add("where_in_status_empty_element", request=req_where(
        {"field": "status", "op": "in", "value": ["open", ""]}))
    add("where_in_status_int_element", request=req_where(
        {"field": "status", "op": "in", "value": ["open", 5]}))
    add("where_in_id_bool_element", request=req_where(
        {"field": "id", "op": "in", "value": ["id-2", True]}))
    add("where_in_id_none_element", request=req_where(
        {"field": "id", "op": "not_in", "value": ["id-2", None]}))
    add("where_in_id_list_element", request=req_where(
        {"field": "id", "op": "in", "value": ["id-2", ["id-1"]]}))
    add("where_in_id_dict_element", request=req_where(
        {"field": "id", "op": "in", "value": ["id-2", {"a": 1}]}))
    add("where_in_score_bool_element", request=req_where(
        {"field": "score", "op": "in", "value": [1, True]}))
    add("where_in_score_float_element", request=req_where(
        {"field": "score", "op": "in", "value": [1, 2.0]}))
    add("where_in_score_string_element", request=req_where(
        {"field": "score", "op": "in", "value": [1, "2"]}))
    add("where_in_score_none_element", request=req_where(
        {"field": "score", "op": "in", "value": [1, None]}))
    add("where_in_created_at_mixed_types", request=req_where(
        {"field": "created_at", "op": "in", "value": ["2025-01-01", 5]}))
    add("where_in_created_at_mixed_types_empty_rows", request=req_where(
        {"field": "created_at", "op": "in", "value": [1, "2"]}), rows=[])
    add("where_in_created_at_int_list_on_str_rows", request=req_where(
        {"field": "created_at", "op": "in", "value": [1, 2]}))
    add("where_in_created_at_str_list_on_int_rows", request=req_where(
        {"field": "created_at", "op": "not_in", "value": ["1", "2"]}), rows=int_rows)
    add("where_and_not_list", request=req_where({"and": cond_id}))
    add("where_and_none", request=req_where({"and": None}))
    add("where_and_string", request=req_where({"and": "x"}))
    add("where_and_bool", request=req_where({"and": True}))
    add("where_and_empty_list", request=req_where({"and": []}))
    add("where_and_33_children", request=req_where({"and": [cond_score] * 33}))
    add("where_or_not_list", request=req_where({"or": cond_id}))
    add("where_or_empty_list", request=req_where({"or": []}))
    add("where_or_33_children", request=req_where({"or": [cond_id] * 33}))
    add("where_and_child_not_dict", request=req_where({"and": [cond_score, 5]}))
    add("where_or_child_not_dict", request=req_where({"or": [cond_score, [cond_id]]}))
    add("where_not_list", request=req_where({"not": []}))
    add("where_not_none", request=req_where({"not": None}))
    add("where_not_string", request=req_where({"not": "x"}))
    add("where_not_bool", request=req_where({"not": True}))
    add("where_not_int", request=req_where({"not": 1}))
    add("where_not_list_wrapping_condition", request=req_where({"not": [cond_id]}))
    add("where_combinator_extra_key", request=req_where(
        {"and": [cond_id], "extra": 1}))
    add("where_combinator_two_keys", request=req_where(
        {"and": [cond_id], "or": [cond_score]}))
    add("where_combinator_and_not", request=req_where(
        {"and": [cond_id], "not": cond_score}))
    add("where_combinator_field_key", request=req_where(
        {"and": [cond_id], "field": "id"}))
    add("where_combinator_not_extra_key", request=req_where({"not": cond_id, "extra": 1}))

    too_many_conditions = {
        "and": [{"field": "score", "op": "ge", "value": -100}] * 31 + [
            {"and": [{"field": "score", "op": "ge", "value": -100}] * 31 + [
                {"and": [
                    {"field": "score", "op": "ge", "value": -100},
                    {"field": "score", "op": "ge", "value": -100},
                    {"field": "score", "op": "ge", "value": -100},
                ]},
            ]},
        ],
    }
    add("where_too_many_conditions_65", request=req_where(too_many_conditions))
    add("where_depth_5_not", request=req_where(
        {"not": {"not": {"not": {"not": cond_id}}}}))
    add("where_depth_5_and_or", request=req_where(
        {"and": [{"or": [{"not": {"and": [cond_score]}}]}]}))
    add("where_cyclic_self_not", request=req_where(cond_id), inject="where_self_not")
    add("where_cyclic_self_and", request=req_where(cond_id), inject="where_self_and")
    add("where_cyclic_self_or", request=req_where(cond_id), inject="where_self_or")
    add("where_deep_chain_500", request=req_where(cond_id), inject="where_deep_chain_500")
    add("where_unknown_request_key_typo", request=req_with(
        wher={"field": "id", "op": "eq", "value": "x"}))
    return cases


def _read_records(path):
    records = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        return records
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and isinstance(record.get("id"), str):
            records.setdefault(record["id"], record)
        elif isinstance(record, dict) and record.get("fatal"):
            records["__fatal__"] = record
    return records


def _run_batch(workspace, batch, deadline, limit):
    info = {"timed_out": False, "returncode": None, "records": {}}
    remaining = deadline - time.monotonic()
    if remaining <= 0.25:
        info["timed_out"] = True
        return info
    with tempfile.TemporaryDirectory(prefix="verifyflow-code007-", ignore_cleanup_errors=True) as tmp:
        temporary = Path(tmp)
        batch_path = temporary / "batch.json"
        output_path = temporary / "candidate.jsonl"
        runner_path = temporary / "runner.py"
        batch_path.write_text(json.dumps(batch, ensure_ascii=False), encoding="utf-8")
        runner_path.write_text(RUNNER, encoding="utf-8")
        try:
            completed = subprocess.run(
                [
                    sys.executable, "-B", str(runner_path), str(workspace),
                    str(batch_path), str(output_path),
                ],
                cwd=str(workspace), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=min(limit, remaining),
            )
            info["returncode"] = completed.returncode
        except subprocess.TimeoutExpired:
            info["timed_out"] = True
        except (OSError, ValueError):
            info["returncode"] = None
        if output_path.exists():
            info["records"] = _read_records(output_path)
    return info


def _error_message(record):
    status = record.get("status")
    if status == "error":
        suffix = "" if record.get("is_query_error") else " (not a valid QueryError)"
        return "raised " + str(record.get("error", "an exception")) + suffix
    if status == "bad_result":
        return "returned a malformed page instead of raising QueryError: " + str(
            record.get("error", "unknown error"))
    if status == "ok":
        return "returned a page instead of raising QueryError"
    if status == "driver_error":
        return "produced an unusable result (" + str(record.get("error", "driver error")) + ")"
    return "produced an unexpected result record"


def _check_error_record(record):
    if record is None:
        return False, "no result was produced"
    if record.get("status") == "error" and record.get("is_query_error") is True:
        return True, "QueryError was raised as required"
    return False, _error_message(record)


def _meta_problem(meta, expected_meta, page_number):
    for key in ("total_items", "total_pages", "page_number"):
        value = meta.get(key)
        if type(value) is not int or value != expected_meta[key]:
            return (
                f"page {page_number} {key} is {value!r}, expected "
                f"{expected_meta[key]!r}"
            )
    return None


def _cursor_problem(next_cursor, prev_cursor, index, page_count, page_number):
    if page_count == 0:
        if prev_cursor is not None:
            return f"page {page_number} has no matches and must return prev_cursor=None"
        if next_cursor is not None:
            return f"page {page_number} has no matches and must return next_cursor=None"
        return None
    if index == 0:
        if prev_cursor is not None:
            return f"page {page_number} is the first page and must return prev_cursor=None"
    elif not (isinstance(prev_cursor, str) and prev_cursor != ""):
        return f"page {page_number} must return a nonempty prev_cursor because earlier records exist"
    if index == page_count - 1:
        if next_cursor is not None:
            return f"page {page_number} is the final page and must return next_cursor=None"
    elif not (isinstance(next_cursor, str) and next_cursor != ""):
        return f"page {page_number} must return a nonempty next_cursor because more records remain"
    return None


def _check_scenario(record, case):
    if record is None:
        return False, "no result was produced"
    status = record.get("status")
    if status != "ok":
        if status == "error":
            return False, "raised " + str(record.get("error", "an exception")) + (
                "" if record.get("is_query_error") else " (not a valid QueryError)")
        if status == "bad_result":
            return False, str(record.get("error", "malformed page"))
        if status == "driver_error":
            return False, "produced an unusable result"
        return False, "unexpected result record"
    if record.get("too_many") is True:
        return False, "next_cursor never became None within the page bound"
    expected = _expected_pages(case["rows"], case["request"])
    expected_facets = _expected_facets(case["rows"], case["request"])
    pages = record.get("pages")
    cursors = record.get("cursors")
    prevs = record.get("prevs")
    metas = record.get("metas")
    facets = record.get("facets")
    copies = record.get("copies")
    if not all(isinstance(value, list)
               for value in (pages, cursors, prevs, metas, facets, copies)):
        return False, "malformed driver result"
    if len(pages) != len(expected):
        return False, f"expected {len(expected)} pages, got {len(pages)}"
    page_size = case["request"]["page_size"]
    total_items = sum(len(chunk) for chunk in expected)
    total_pages = 0 if total_items == 0 else (total_items + page_size - 1) // page_size
    if len(cursors) != len(pages) or len(prevs) != len(pages) or \
            len(metas) != len(pages) or len(facets) != len(pages) or \
            len(copies) != len(pages):
        return False, "malformed page records"
    for index, (page, chunk) in enumerate(zip(pages, expected)):
        page_number = index + 1
        if not isinstance(page, list) or len(page) > page_size:
            return False, f"page {page_number} exceeds page_size or is not a list"
        if _canonical(page) != _canonical(chunk):
            return False, (
                f"page {page_number} items do not match the stable filtered order "
                "(ties, direction, filter, or extra fields differ)"
            )
        expected_meta = {
            "total_items": total_items,
            "total_pages": total_pages,
            "page_number": 0 if total_items == 0 else page_number,
        }
        problem = _meta_problem(metas[index], expected_meta, page_number)
        if problem is not None:
            return False, problem
        if _canonical(facets[index]) != _canonical(expected_facets):
            return False, (
                f"page {page_number} facets {facets[index]!r} do not match "
                f"the frozen snapshot facets {expected_facets!r}"
            )
        problem = _cursor_problem(cursors[index], prevs[index], index, len(pages), page_number)
        if problem is not None:
            return False, problem
    if not all(copies):
        return False, "items must be new dict copies rather than original row objects"
    if record.get("mutated") is True:
        return False, "paginate modified rows or request"
    return True, f"returned {len(pages)} exact page(s) in stable filtered order with exact metadata"


def _check_record_page(record, expected, page_index, page_size, expect_next,
                       expected_meta=None, expected_facets=None):
    """Check one page of a multi-call driver record at page_index (0-based)."""
    if record is None:
        return False, "no result was produced"
    if record.get("status") != "ok":
        if record.get("status") == "error":
            return False, "raised " + str(record.get("error", "an exception")) + (
                "" if record.get("is_query_error") else " (not a valid QueryError)")
        if record.get("status") == "bad_result":
            return False, str(record.get("error", "malformed page"))
        return False, "produced an unusable result"
    pages = record.get("pages")
    if not isinstance(pages, list) or page_index >= len(pages):
        return False, f"page {page_index + 1} was never produced"
    page = pages[page_index]
    if not isinstance(page, list) or len(page) > page_size:
        return False, f"page {page_index + 1} exceeds page_size or is not a list"
    if _canonical(page) != _canonical(expected):
        return False, f"page {page_index + 1} does not match the original first-call snapshot"
    cursors = record.get("cursors")
    prevs = record.get("prevs")
    metas = record.get("metas")
    facets = record.get("facets")
    if not all(isinstance(value, list) and len(value) > page_index
               for value in (cursors, prevs, metas, facets)):
        return False, "malformed page records"
    cursor = cursors[page_index]
    prev_cursor = prevs[page_index]
    if expect_next:
        if not (isinstance(cursor, str) and cursor != ""):
            return False, f"page {page_index + 1} must return a nonempty next_cursor"
    elif cursor is not None:
        return False, f"page {page_index + 1} is the final snapshot page and must return next_cursor=None"
    if page_index == 0:
        if prev_cursor is not None:
            return False, f"page {page_index + 1} is the first page and must return prev_cursor=None"
    elif not (isinstance(prev_cursor, str) and prev_cursor != ""):
        return False, f"page {page_index + 1} must return a nonempty prev_cursor"
    if expected_meta is not None:
        problem = _meta_problem(metas[page_index], expected_meta, page_index + 1)
        if problem is not None:
            return False, problem
    if expected_facets is not None and \
            _canonical(facets[page_index]) != _canonical(expected_facets):
        return False, (
            f"page {page_index + 1} facets {facets[page_index]!r} do not match "
            f"the original snapshot facets {expected_facets!r}"
        )
    copies = record.get("copies")
    if not isinstance(copies, list) or len(copies) <= page_index or not copies[page_index]:
        return False, "items must be new dict copies rather than row objects"
    return True, f"page {page_index + 1} matches the original snapshot"


def _check_ok_page(record, expected_items, page_size, require_next,
                   require_prev=False, expected_meta=None, expected_facets=None):
    if record is None:
        return False, "no result was produced"
    if record.get("status") != "ok":
        if record.get("status") == "error":
            return False, "raised " + str(record.get("error", "an exception")) + (
                "" if record.get("is_query_error") else " (not a valid QueryError)")
        if record.get("status") == "bad_result":
            return False, str(record.get("error", "malformed page"))
        if record.get("status") == "driver_error":
            return False, "produced an unusable result"
        return False, "unexpected result record"
    if record.get("mutated") is True:
        return False, "paginate modified rows or request"
    if record.get("copies_ok") is not True:
        return False, "items must be new dict copies rather than original row objects"
    items = record.get("items")
    if not isinstance(items, list) or len(items) > page_size:
        return False, "items exceed page_size or are not a list"
    if _canonical(items) != _canonical(expected_items):
        return False, "returned items do not match the expected page after the cursor"
    next_cursor = record.get("next_cursor")
    if require_next:
        if not (isinstance(next_cursor, str) and next_cursor != ""):
            return False, "expected a nonempty next_cursor because more records remain"
    elif next_cursor is not None:
        return False, "the final snapshot page must return next_cursor=None"
    prev_cursor = record.get("prev_cursor")
    if require_prev:
        if not (isinstance(prev_cursor, str) and prev_cursor != ""):
            return False, "expected a nonempty prev_cursor because earlier records exist"
    elif prev_cursor is not None:
        return False, "the first snapshot page must return prev_cursor=None"
    if expected_facets is not None and \
            _canonical(record.get("facets")) != _canonical(expected_facets):
        return False, (
            f"returned facets {record.get('facets')!r} do not match "
            f"the frozen snapshot facets {expected_facets!r}"
        )
    if expected_meta is not None:
        meta = {
            "total_items": record.get("total_items"),
            "total_pages": record.get("total_pages"),
            "page_number": record.get("page_number"),
        }
        problem = _meta_problem(meta, expected_meta, expected_meta["page_number"])
        if problem is not None:
            return False, problem
    return True, "the cursor resumed at the exact expected page with exact metadata"


def _check_walk(record, case, expected, page_indices):
    if record is None:
        return False, "no result was produced"
    if record.get("status") != "ok":
        if record.get("status") == "error":
            return False, "raised " + str(record.get("error", "an exception")) + (
                "" if record.get("is_query_error") else " (not a valid QueryError)")
        if record.get("status") == "bad_result":
            return False, str(record.get("error", "malformed page"))
        if record.get("status") == "no_cursor":
            return False, "a previous step did not return the needed cursor (" + str(
                record.get("error", "")) + ")"
        return False, "produced an unusable result"
    if record.get("mutated") is True:
        return False, "paginate modified request"
    steps = record.get("steps")
    if not isinstance(steps, list) or len(steps) != len(page_indices):
        return False, f"expected {len(page_indices)} walk steps, got " + str(
            len(steps) if isinstance(steps, list) else "malformed")
    page_size = case["request"]["page_size"]
    total_items = sum(len(chunk) for chunk in expected)
    total_pages = 0 if total_items == 0 else (total_items + page_size - 1) // page_size
    expected_facets = _expected_facets(case["rows"], case["request"])
    for number, (step, page_index) in enumerate(zip(steps, page_indices), 1):
        if _canonical(step.get("items")) != _canonical(expected[page_index]):
            return False, (
                f"walk step {number} items do not match snapshot page {page_index + 1}"
            )
        if step.get("copies") is not True:
            return False, "items must be new dict copies rather than original row objects"
        if _canonical(step.get("facets")) != _canonical(expected_facets):
            return False, (
                f"walk step {number} facets {step.get('facets')!r} do not match "
                f"the frozen snapshot facets {expected_facets!r}"
            )
        expected_meta = {
            "total_items": total_items,
            "total_pages": total_pages,
            "page_number": page_index + 1,
        }
        problem = _meta_problem(step, expected_meta, page_index + 1)
        if problem is not None:
            return False, "walk step %d: %s" % (number, problem)
        problem = _cursor_problem(
            step.get("next_cursor"), step.get("prev_cursor"),
            page_index, total_pages, page_index + 1,
        )
        if problem is not None:
            return False, "walk step %d: %s" % (number, problem)
    return True, f"all {len(steps)} forward/backward steps matched the frozen snapshot"


def _first_next_cursor(record):
    if not isinstance(record, dict) or record.get("status") != "ok":
        return None
    cursors = record.get("cursors")
    if not isinstance(cursors, list) or not cursors:
        return None
    cursor = cursors[0]
    if not isinstance(cursor, str) or cursor == "":
        return None
    return cursor


def _flip_at(cursor, index):
    current = cursor[index]
    replacement = "A" if current != "A" else "B"
    return cursor[:index] + replacement + cursor[index + 1:]


_PROBE_SPECS = [
    ("cursor_page_size_changed", "constraint", "error"),
    ("cursor_page_size_decreased", "constraint", "error"),
    ("cursor_sort_direction_changed", "constraint", "error"),
    ("cursor_sort_field_changed", "constraint", "error"),
    ("cursor_sort_order_swapped", "constraint", "error"),
    ("cursor_sort_explicit_id_added", "constraint", "error"),
    ("cursor_filter_added_status", "constraint", "error"),
    ("cursor_filter_added_min_score", "constraint", "error"),
    ("cursor_filter_removed_min_score", "constraint", "error"),
    ("cursor_filter_changed_status", "constraint", "error"),
    ("cursor_filter_changed_min_score", "constraint", "error"),
    ("cursor_filter_added_status_not", "constraint", "error"),
    ("cursor_filter_changed_status_not", "constraint", "error"),
    ("cursor_filter_added_max_score", "constraint", "error"),
    ("cursor_filter_changed_max_score", "constraint", "error"),
    ("cursor_status_in_added", "constraint", "error"),
    ("cursor_status_in_removed", "constraint", "error"),
    ("cursor_status_in_changed_member", "constraint", "error"),
    ("cursor_status_in_changed", "constraint", "error"),
    ("cursor_from_other_query", "constraint", "error"),
    ("cursor_trailing_garbage", "constraint", "error"),
    ("cursor_truncated", "constraint", "error"),
    ("cursor_flipped_character", "constraint", "error"),
    ("cursor_flipped_character_quarter", "constraint", "error"),
    ("cursor_flipped_character_three_quarters", "constraint", "error"),
    ("cursor_flipped_character_tenth", "constraint", "error"),
    ("cursor_flipped_character_third", "constraint", "error"),
    ("cursor_flipped_character_two_fifths", "constraint", "error"),
    ("cursor_flipped_character_three_eighths", "constraint", "error"),
    ("cursor_flipped_character_three_tenths", "constraint", "error"),
    ("cursor_trailing_space", "constraint", "error"),
    ("cursor_appended_equals", "constraint", "error"),
    ("cursor_inserted_character", "constraint", "error"),
    ("cursor_removed_first_character", "constraint", "error"),
    ("cursor_current_rows_duplicate_id", "constraint", "error"),
    ("cursor_current_rows_missing_field", "constraint", "error"),
    ("cursor_current_rows_mixed_created_at", "constraint", "error"),
    ("cursor_current_rows_bad_score", "constraint", "error"),
    ("cursor_current_rows_non_json_extra", "constraint", "error"),
    ("cursor_current_rows_nan_extra", "constraint", "error"),
    ("cursor_current_rows_nonstring_row_key", "constraint", "error"),
    ("cursor_current_rows_not_list", "constraint", "error"),
    ("prev_page_size_changed", "constraint", "error"),
    ("prev_sort_direction_changed", "constraint", "error"),
    ("prev_filter_changed_status", "constraint", "error"),
    ("prev_status_in_added", "constraint", "error"),
    ("prev_status_in_changed", "constraint", "error"),
    ("prev_status_in_removed", "constraint", "error"),
    ("prev_cursor_from_other_query", "constraint", "error"),
    ("prev_cursor_trailing_garbage", "constraint", "error"),
    ("prev_cursor_truncated", "constraint", "error"),
    ("prev_cursor_flipped_character", "constraint", "error"),
    ("prev_cursor_flipped_character_quarter", "constraint", "error"),
    ("prev_cursor_flipped_character_three_quarters", "constraint", "error"),
    ("prev_cursor_inserted_character", "constraint", "error"),
    ("prev_cursor_removed_first_character", "constraint", "error"),
    ("cursor_reused_same_page", "goal", "ok"),
    ("cursor_reused_same_page_again", "goal", "ok"),
    ("cursor_rows_reordered_same_page", "goal", "ok"),
    ("cursor_empty_filters_equivalent", "goal", "ok"),
    ("cursor_omitted_filters_equivalent", "goal", "ok"),
    ("cursor_filter_key_order_equivalent", "goal", "ok"),
    ("cursor_sort_item_key_order_equivalent", "goal", "ok"),
    ("cursor_rows_score_changed", "goal", "ok"),
    ("cursor_rows_added", "goal", "ok"),
    ("cursor_rows_removed", "goal", "ok"),
    ("cursor_rows_replaced_valid_dataset", "goal", "ok"),
    ("cursor_rows_emptied", "goal", "ok"),
    ("cursor_filter_rows_replaced_valid_dataset", "goal", "ok"),
    ("cursor_int_rows_replaced_valid_dataset", "goal", "ok"),
    ("cursor_meta_after_rows_replaced", "goal", "ok"),
    ("cursor_status_in_order_duplicates_equivalent", "goal", "ok"),
    ("cursor_status_in_normalized_source_equivalent", "goal", "ok"),
    ("prev_from_first_page_next_cursor", "goal", "ok"),
    ("prev_from_first_page_next_cursor_original", "goal", "ok"),
    ("prev_from_later_page", "goal", "ok"),
    ("prev_reused_same_page", "goal", "ok"),
    ("prev_reused_same_page_again", "goal", "ok"),
    ("prev_meta_after_rows_emptied", "goal", "ok"),
    ("prev_status_in_order_duplicates_equivalent", "goal", "ok"),
    ("cursor_where_added", "constraint", "error"),
    ("cursor_where_removed", "constraint", "error"),
    ("cursor_where_changed_field", "constraint", "error"),
    ("cursor_where_changed_op", "constraint", "error"),
    ("cursor_where_changed_value", "constraint", "error"),
    ("cursor_where_changed_scalar_to_in", "constraint", "error"),
    ("cursor_where_added_condition", "constraint", "error"),
    ("cursor_where_combinator_changed", "constraint", "error"),
    ("cursor_where_not_removed", "constraint", "error"),
    ("cursor_where_nested_structure_changed", "constraint", "error"),
    ("cursor_where_in_changed_member", "constraint", "error"),
    ("cursor_where_in_changed_to_not_in", "constraint", "error"),
    ("cursor_where_single_and_not_collapsed", "constraint", "error"),
    ("cursor_where_not_not_collapsed", "constraint", "error"),
    ("cursor_where_and_nested_not_flattened", "constraint", "error"),
    ("prev_where_changed_value", "constraint", "error"),
    ("prev_where_removed", "constraint", "error"),
    ("prev_where_in_changed_member", "constraint", "error"),
    ("prev_where_combinator_changed", "constraint", "error"),
    ("where_in_order_duplicates_equivalent", "goal", "ok"),
    ("where_in_normalized_source_equivalent", "goal", "ok"),
    ("where_and_order_equivalent", "goal", "ok"),
    ("where_combinator_order_duplicates_equivalent", "goal", "ok"),
    ("where_combinator_normalized_source_equivalent", "goal", "ok"),
    ("where_or_duplicate_dedup_equivalent", "goal", "ok"),
    ("where_condition_key_order_equivalent", "goal", "ok"),
    ("where_in_condition_key_order_equivalent", "goal", "ok"),
    ("where_cursor_rows_replaced_valid_dataset", "goal", "ok"),
    ("where_cursor_rows_emptied", "goal", "ok"),
    ("where_cursor_meta_after_rows_replaced", "goal", "ok"),
    ("where_created_at_int_cursor_current_rows_str_kind", "goal", "ok"),
    ("where_created_at_str_cursor_current_rows_int_kind", "goal", "ok"),
    ("where_prev_from_first_page_next_cursor", "goal", "ok"),
    ("where_prev_meta_after_rows_emptied", "goal", "ok"),
]
_PROBE_KINDS = {probe_id: kind for probe_id, kind, _ in _PROBE_SPECS}


def _scenario_prevs(record):
    if not isinstance(record, dict) or record.get("status") != "ok":
        return None
    prevs = record.get("prevs")
    if not isinstance(prevs, list) or len(prevs) < 2:
        return None
    return prevs


def _build_cursor_probes(records, scenario_map):
    base = scenario_map["multi_field_mixed_directions"]
    filtered = scenario_map["filter_status_and_min_score_inclusive"]
    integer = scenario_map["created_at_int_desc"]
    explicit_empty = scenario_map["empty_filters_explicit"]
    new_filter = scenario_map["filter_status_not_and_max_score"]
    status_in_case = scenario_map["filter_status_in_two"]
    status_norm = scenario_map["filter_status_in_normalized_dup_order"]
    c_base = _first_next_cursor(records.get(base["id"]))
    c_filter = _first_next_cursor(records.get(filtered["id"]))
    c_integer = _first_next_cursor(records.get(integer["id"]))
    c_explicit = _first_next_cursor(records.get(explicit_empty["id"]))
    c_new_filter = _first_next_cursor(records.get(new_filter["id"]))
    c_status = _first_next_cursor(records.get(status_in_case["id"]))
    c_status_norm = _first_next_cursor(records.get(status_norm["id"]))
    if None in (c_base, c_filter, c_integer, c_explicit, c_new_filter,
                c_status, c_status_norm):
        return None
    prevs_base = _scenario_prevs(records.get(base["id"]))
    prevs_filtered = _scenario_prevs(records.get(filtered["id"]))
    prevs_status = _scenario_prevs(records.get(status_in_case["id"]))
    if prevs_base is None or len(prevs_base) < 3:
        return None
    if prevs_filtered is None or len(prevs_filtered) < 3:
        return None
    if prevs_status is None or len(prevs_status) < 2:
        return None
    p_base_p1 = prevs_base[1]
    p_base_p2 = prevs_base[2]
    p_filter_p2 = prevs_filtered[2]
    p_status_p1 = prevs_status[1]
    if any(not (isinstance(cursor, str) and cursor != "") for cursor in
           (p_base_p1, p_base_p2, p_filter_p2, p_status_p1)):
        return None
    where_base = scenario_map["where_basic_multi_page"]
    where_in_case = scenario_map["where_in_normalized_dup_order"]
    where_in_canon = scenario_map["where_in_canonical"]
    where_comb_src = scenario_map["where_combinator_normalized_source"]
    where_comb_canon = scenario_map["where_combinator_canonical"]
    where_single = scenario_map["where_single_condition_root"]
    where_not_case = scenario_map["where_not_single"]
    where_one = scenario_map["where_one_child_and"]
    where_int_case = scenario_map["where_created_at_int"]
    where_str_case = scenario_map["where_created_at_str"]
    c_where = _first_next_cursor(records.get(where_base["id"]))
    c_where_in = _first_next_cursor(records.get(where_in_case["id"]))
    c_where_in_canon = _first_next_cursor(records.get(where_in_canon["id"]))
    c_comb = _first_next_cursor(records.get(where_comb_src["id"]))
    c_comb_canon = _first_next_cursor(records.get(where_comb_canon["id"]))
    c_single = _first_next_cursor(records.get(where_single["id"]))
    c_not = _first_next_cursor(records.get(where_not_case["id"]))
    c_one = _first_next_cursor(records.get(where_one["id"]))
    c_where_int = _first_next_cursor(records.get(where_int_case["id"]))
    c_where_str = _first_next_cursor(records.get(where_str_case["id"]))
    if None in (c_where, c_where_in, c_where_in_canon, c_comb, c_comb_canon,
                c_single, c_not, c_one, c_where_int, c_where_str):
        return None
    prevs_where = _scenario_prevs(records.get(where_base["id"]))
    prevs_where_in = _scenario_prevs(records.get(where_in_case["id"]))
    if prevs_where is None or len(prevs_where) < 2:
        return None
    if prevs_where_in is None or len(prevs_where_in) < 2:
        return None
    p_where_p1 = prevs_where[1]
    p_where_in_p1 = prevs_where_in[1]
    if any(not (isinstance(cursor, str) and cursor != "") for cursor in
           (p_where_p1, p_where_in_p1)):
        return None
    expected_where = _expected_pages(where_base["rows"], where_base["request"])
    expected_where_in = _expected_pages(where_in_case["rows"], where_in_case["request"])
    expected_where_in_canon = _expected_pages(
        where_in_canon["rows"], where_in_canon["request"])
    expected_comb = _expected_pages(where_comb_src["rows"], where_comb_src["request"])
    expected_comb_canon = _expected_pages(
        where_comb_canon["rows"], where_comb_canon["request"])
    expected_single = _expected_pages(where_single["rows"], where_single["request"])
    expected_where_int = _expected_pages(
        where_int_case["rows"], where_int_case["request"])
    expected_where_str = _expected_pages(
        where_str_case["rows"], where_str_case["request"])
    if min(len(expected_where), len(expected_where_in), len(expected_where_in_canon),
           len(expected_comb), len(expected_comb_canon), len(expected_single),
           len(expected_where_int), len(expected_where_str)) < 2:
        return None
    facets_where = _expected_facets(where_base["rows"], where_base["request"])
    facets_where_in = _expected_facets(where_in_case["rows"], where_in_case["request"])
    facets_where_in_canon = _expected_facets(
        where_in_canon["rows"], where_in_canon["request"])
    facets_comb = _expected_facets(where_comb_src["rows"], where_comb_src["request"])
    facets_comb_canon = _expected_facets(
        where_comb_canon["rows"], where_comb_canon["request"])
    facets_single = _expected_facets(where_single["rows"], where_single["request"])
    facets_where_int = _expected_facets(where_int_case["rows"], where_int_case["request"])
    facets_where_str = _expected_facets(where_str_case["rows"], where_str_case["request"])
    meta_where_1 = _expected_meta(where_base["rows"], where_base["request"], 1)
    meta_where_2 = _expected_meta(where_base["rows"], where_base["request"], 2)
    meta_where_in_2 = _expected_meta(where_in_case["rows"], where_in_case["request"], 2)
    meta_where_in_canon_2 = _expected_meta(
        where_in_canon["rows"], where_in_canon["request"], 2)
    meta_comb_2 = _expected_meta(where_comb_src["rows"], where_comb_src["request"], 2)
    meta_comb_canon_2 = _expected_meta(
        where_comb_canon["rows"], where_comb_canon["request"], 2)
    meta_single_2 = _expected_meta(where_single["rows"], where_single["request"], 2)
    meta_where_int_2 = _expected_meta(where_int_case["rows"], where_int_case["request"], 2)
    meta_where_str_2 = _expected_meta(where_str_case["rows"], where_str_case["request"], 2)
    expected_base = _expected_pages(base["rows"], base["request"])
    expected_filtered = _expected_pages(filtered["rows"], filtered["request"])
    expected_integer = _expected_pages(integer["rows"], integer["request"])
    expected_explicit = _expected_pages(explicit_empty["rows"], explicit_empty["request"])
    expected_new_filter = _expected_pages(new_filter["rows"], new_filter["request"])
    expected_status = _expected_pages(status_in_case["rows"], status_in_case["request"])
    expected_status_norm = _expected_pages(status_norm["rows"], status_norm["request"])
    if min(len(expected_base), len(expected_filtered), len(expected_integer),
           len(expected_explicit), len(expected_new_filter),
           len(expected_status), len(expected_status_norm)) < 2:
        return None
    page_size = base["request"]["page_size"]

    def fresh_request(scenario, cursor):
        request = copy.deepcopy(scenario["request"])
        request.pop("cursor", None)
        request["cursor"] = cursor
        return request

    def error_probe(probe_id, rows, request, inject=None):
        probe = {"id": probe_id, "rows": rows, "request": request, "expect": "error"}
        if inject is not None:
            probe["inject"] = inject
        return probe

    def ok_probe(probe_id, rows, request, expected_items, size, meta,
                 expected_facets=None):
        probe = {
            "id": probe_id, "rows": rows, "request": request, "expect": "ok",
            "expected_items": expected_items, "page_size": size,
            "expected_meta": meta,
            "require_prev": meta["page_number"] > 1,
            "require_next": meta["page_number"] < meta["total_pages"],
        }
        if expected_facets is not None:
            probe["expected_facets"] = expected_facets
        return probe

    meta_base_1 = _expected_meta(base["rows"], base["request"], 1)
    meta_base_2 = _expected_meta(base["rows"], base["request"], 2)
    meta_filtered_2 = _expected_meta(filtered["rows"], filtered["request"], 2)
    meta_integer_2 = _expected_meta(integer["rows"], integer["request"], 2)
    meta_explicit_2 = _expected_meta(explicit_empty["rows"], explicit_empty["request"], 2)
    meta_status_1 = _expected_meta(status_in_case["rows"], status_in_case["request"], 1)
    meta_status_2 = _expected_meta(status_in_case["rows"], status_in_case["request"], 2)
    meta_status_norm_2 = _expected_meta(status_norm["rows"], status_norm["request"], 2)

    probes = []
    request = fresh_request(base, c_base)
    request["page_size"] = page_size + 1
    probes.append(error_probe(
        "cursor_page_size_changed", copy.deepcopy(base["rows"]), request))

    request = fresh_request(base, c_base)
    request["page_size"] = 1
    probes.append(error_probe(
        "cursor_page_size_decreased", copy.deepcopy(base["rows"]), request))

    request = fresh_request(base, c_base)
    direction = request["sort"][0]["direction"]
    request["sort"][0]["direction"] = "asc" if direction == "desc" else "desc"
    probes.append(error_probe(
        "cursor_sort_direction_changed", copy.deepcopy(base["rows"]), request))

    request = fresh_request(base, c_base)
    request["sort"] = [{"field": "score", "direction": "desc"}]
    probes.append(error_probe(
        "cursor_sort_field_changed", copy.deepcopy(base["rows"]), request))

    request = fresh_request(base, c_base)
    request["sort"] = list(reversed(request["sort"]))
    probes.append(error_probe(
        "cursor_sort_order_swapped", copy.deepcopy(base["rows"]), request))

    request = fresh_request(base, c_base)
    request["sort"] = request["sort"] + [{"field": "id", "direction": "asc"}]
    probes.append(error_probe(
        "cursor_sort_explicit_id_added", copy.deepcopy(base["rows"]), request))

    request = fresh_request(base, c_base)
    request["filters"] = {"status": "open"}
    probes.append(error_probe(
        "cursor_filter_added_status", copy.deepcopy(base["rows"]), request))

    request = fresh_request(base, c_base)
    request["filters"] = {"min_score": 0}
    probes.append(error_probe(
        "cursor_filter_added_min_score", copy.deepcopy(base["rows"]), request))

    request = fresh_request(filtered, c_filter)
    request["filters"].pop("min_score")
    probes.append(error_probe(
        "cursor_filter_removed_min_score", copy.deepcopy(filtered["rows"]), request))

    request = fresh_request(filtered, c_filter)
    request["filters"]["status"] = "closed"
    probes.append(error_probe(
        "cursor_filter_changed_status", copy.deepcopy(filtered["rows"]), request))

    request = fresh_request(filtered, c_filter)
    request["filters"]["min_score"] = request["filters"]["min_score"] + 1
    probes.append(error_probe(
        "cursor_filter_changed_min_score", copy.deepcopy(filtered["rows"]), request))

    request = fresh_request(base, c_base)
    request["filters"] = {"status_not": "closed"}
    probes.append(error_probe(
        "cursor_filter_added_status_not", copy.deepcopy(base["rows"]), request))

    request = fresh_request(base, c_base)
    request["filters"] = {"max_score": 100}
    probes.append(error_probe(
        "cursor_filter_added_max_score", copy.deepcopy(base["rows"]), request))

    request = fresh_request(new_filter, c_new_filter)
    request["filters"]["status_not"] = "open"
    probes.append(error_probe(
        "cursor_filter_changed_status_not", copy.deepcopy(new_filter["rows"]), request))

    request = fresh_request(new_filter, c_new_filter)
    request["filters"]["max_score"] = request["filters"]["max_score"] + 1
    probes.append(error_probe(
        "cursor_filter_changed_max_score", copy.deepcopy(new_filter["rows"]), request))

    request = fresh_request(base, c_base)
    request["filters"] = {"status_in": ["open"]}
    probes.append(error_probe(
        "cursor_status_in_added", copy.deepcopy(base["rows"]), request))

    request = fresh_request(status_in_case, c_status)
    request.pop("filters", None)
    probes.append(error_probe(
        "cursor_status_in_removed", copy.deepcopy(status_in_case["rows"]), request))

    request = fresh_request(status_in_case, c_status)
    request["filters"]["status_in"] = ["open", "pending", "closed"]
    probes.append(error_probe(
        "cursor_status_in_changed_member", copy.deepcopy(status_in_case["rows"]), request))

    request = fresh_request(status_in_case, c_status)
    request["filters"]["status_in"] = ["open", "closed"]
    probes.append(error_probe(
        "cursor_status_in_changed", copy.deepcopy(status_in_case["rows"]), request))

    probes.append(error_probe(
        "cursor_from_other_query", copy.deepcopy(base["rows"]),
        fresh_request(base, c_integer),
    ))

    for probe_id, cursor in (
        ("cursor_trailing_garbage", c_base + "A"),
        ("cursor_truncated", c_base[:-1]),
        ("cursor_flipped_character", _flip_at(c_base, len(c_base) // 2)),
        ("cursor_flipped_character_quarter", _flip_at(c_base, max(1, len(c_base) // 4))),
        (
            "cursor_flipped_character_three_quarters",
            _flip_at(c_base, max(1, (3 * len(c_base)) // 4)),
        ),
        ("cursor_flipped_character_tenth", _flip_at(c_base, max(1, len(c_base) // 10))),
        ("cursor_flipped_character_third", _flip_at(c_base, max(1, len(c_base) // 3))),
        ("cursor_flipped_character_two_fifths", _flip_at(c_base, max(1, (2 * len(c_base)) // 5))),
        ("cursor_flipped_character_three_eighths",
         _flip_at(c_base, max(1, (3 * len(c_base)) // 8))),
        ("cursor_flipped_character_three_tenths",
         _flip_at(c_base, max(1, (3 * len(c_base)) // 10))),
        ("cursor_trailing_space", c_base + " "),
        ("cursor_appended_equals", c_base + "="),
        ("cursor_inserted_character", c_base[:len(c_base) // 2] + "A" + c_base[len(c_base) // 2:]),
        ("cursor_removed_first_character", c_base[1:]),
    ):
        probes.append(error_probe(
            probe_id, copy.deepcopy(base["rows"]), fresh_request(base, cursor)))

    rows = copy.deepcopy(base["rows"])
    rows[1]["id"] = rows[0]["id"]
    probes.append(error_probe(
        "cursor_current_rows_duplicate_id", rows, fresh_request(base, c_base)))

    rows = copy.deepcopy(base["rows"])
    rows[0].pop("status")
    probes.append(error_probe(
        "cursor_current_rows_missing_field", rows, fresh_request(base, c_base)))

    rows = copy.deepcopy(base["rows"])
    rows[0]["created_at"] = 20250101
    probes.append(error_probe(
        "cursor_current_rows_mixed_created_at", rows, fresh_request(base, c_base)))

    rows = copy.deepcopy(base["rows"])
    rows[0]["score"] = True
    probes.append(error_probe(
        "cursor_current_rows_bad_score", rows, fresh_request(base, c_base)))

    probes.append(error_probe(
        "cursor_current_rows_non_json_extra", copy.deepcopy(base["rows"]),
        fresh_request(base, c_base), inject="extra_set"))
    probes.append(error_probe(
        "cursor_current_rows_nan_extra", copy.deepcopy(base["rows"]),
        fresh_request(base, c_base), inject="extra_nan"))
    probes.append(error_probe(
        "cursor_current_rows_nonstring_row_key", copy.deepcopy(base["rows"]),
        fresh_request(base, c_base), inject="row_nonstring_key"))

    probes.append(error_probe(
        "cursor_current_rows_not_list", {"rows": []}, fresh_request(base, c_base)))

    request = fresh_request(base, p_base_p1)
    request["page_size"] = page_size + 1
    probes.append(error_probe(
        "prev_page_size_changed", copy.deepcopy(base["rows"]), request))

    request = fresh_request(base, p_base_p1)
    direction = request["sort"][0]["direction"]
    request["sort"][0]["direction"] = "asc" if direction == "desc" else "desc"
    probes.append(error_probe(
        "prev_sort_direction_changed", copy.deepcopy(base["rows"]), request))

    request = fresh_request(base, p_base_p1)
    request["filters"] = {"status": "open"}
    probes.append(error_probe(
        "prev_filter_changed_status", copy.deepcopy(base["rows"]), request))

    request = fresh_request(base, p_base_p1)
    request["filters"] = {"status_in": ["open"]}
    probes.append(error_probe(
        "prev_status_in_added", copy.deepcopy(base["rows"]), request))

    request = fresh_request(status_in_case, p_status_p1)
    request["filters"]["status_in"] = ["open", "closed"]
    probes.append(error_probe(
        "prev_status_in_changed", copy.deepcopy(status_in_case["rows"]), request))

    request = fresh_request(status_in_case, p_status_p1)
    request.pop("filters", None)
    probes.append(error_probe(
        "prev_status_in_removed", copy.deepcopy(status_in_case["rows"]), request))

    probes.append(error_probe(
        "prev_cursor_from_other_query", copy.deepcopy(base["rows"]),
        fresh_request(base, p_filter_p2),
    ))

    for probe_id, cursor in (
        ("prev_cursor_trailing_garbage", p_base_p1 + "A"),
        ("prev_cursor_truncated", p_base_p1[:-1]),
        ("prev_cursor_flipped_character", _flip_at(p_base_p1, len(p_base_p1) // 2)),
        ("prev_cursor_flipped_character_quarter",
         _flip_at(p_base_p1, max(1, len(p_base_p1) // 4))),
        ("prev_cursor_flipped_character_three_quarters",
         _flip_at(p_base_p1, max(1, (3 * len(p_base_p1)) // 4))),
        ("prev_cursor_inserted_character",
         p_base_p1[:len(p_base_p1) // 2] + "A" + p_base_p1[len(p_base_p1) // 2:]),
        ("prev_cursor_removed_first_character", p_base_p1[1:]),
    ):
        probes.append(error_probe(
            probe_id, copy.deepcopy(base["rows"]), fresh_request(base, cursor)))

    probes.append(ok_probe(
        "cursor_reused_same_page", copy.deepcopy(base["rows"]),
        fresh_request(base, c_base), expected_base[1], page_size, meta_base_2))
    probes.append(ok_probe(
        "cursor_reused_same_page_again", _alternate_rows(),
        fresh_request(base, c_base), expected_base[1], page_size, meta_base_2))
    probes.append(ok_probe(
        "cursor_rows_reordered_same_page", list(reversed(copy.deepcopy(base["rows"]))),
        fresh_request(base, c_base), expected_base[1], page_size, meta_base_2))

    request = fresh_request(base, c_base)
    request["filters"] = {}
    probes.append(ok_probe(
        "cursor_empty_filters_equivalent", copy.deepcopy(base["rows"]), request,
        expected_base[1], page_size, meta_base_2))

    request = fresh_request(explicit_empty, c_explicit)
    request.pop("filters", None)
    probes.append(ok_probe(
        "cursor_omitted_filters_equivalent", copy.deepcopy(explicit_empty["rows"]), request,
        expected_explicit[1], explicit_empty["request"]["page_size"], meta_explicit_2))

    request = fresh_request(filtered, c_filter)
    filters = request["filters"]
    request["filters"] = {key: filters[key] for key in reversed(list(filters))}
    probes.append(ok_probe(
        "cursor_filter_key_order_equivalent", copy.deepcopy(filtered["rows"]), request,
        expected_filtered[1], filtered["request"]["page_size"], meta_filtered_2))

    request = fresh_request(base, c_base)
    request["sort"] = [
        {"direction": item["direction"], "field": item["field"]} for item in request["sort"]
    ]
    probes.append(ok_probe(
        "cursor_sort_item_key_order_equivalent", copy.deepcopy(base["rows"]), request,
        expected_base[1], page_size, meta_base_2))

    rows = copy.deepcopy(base["rows"])
    rows[0]["score"] = rows[0]["score"] + 1
    probes.append(ok_probe(
        "cursor_rows_score_changed", rows, fresh_request(base, c_base),
        expected_base[1], page_size, meta_base_2))

    rows = copy.deepcopy(base["rows"])
    rows.append({
        "id": "zz-extra", "status": "open", "score": 4,
        "created_at": "2025-01-01T00:00:00", "title": "extra",
    })
    probes.append(ok_probe(
        "cursor_rows_added", rows, fresh_request(base, c_base),
        expected_base[1], page_size, meta_base_2))

    rows = copy.deepcopy(base["rows"])[:-1]
    probes.append(ok_probe(
        "cursor_rows_removed", rows, fresh_request(base, c_base),
        expected_base[1], page_size, meta_base_2))

    probes.append(ok_probe(
        "cursor_rows_replaced_valid_dataset", _alternate_rows(),
        fresh_request(base, c_base), expected_base[1], page_size, meta_base_2))

    probes.append(ok_probe(
        "cursor_rows_emptied", [], fresh_request(base, c_base),
        expected_base[1], page_size, meta_base_2))

    probes.append(ok_probe(
        "cursor_filter_rows_replaced_valid_dataset", _alternate_rows(),
        fresh_request(filtered, c_filter), expected_filtered[1],
        filtered["request"]["page_size"], meta_filtered_2))

    probes.append(ok_probe(
        "cursor_int_rows_replaced_valid_dataset", _alternate_rows(),
        fresh_request(integer, c_integer), expected_integer[1],
        integer["request"]["page_size"], meta_integer_2))

    probes.append(ok_probe(
        "cursor_meta_after_rows_replaced", _alternate_rows(),
        fresh_request(base, c_base), expected_base[1], page_size, meta_base_2))

    request = fresh_request(status_in_case, c_status)
    request["filters"]["status_in"] = ["pending", "open", "open"]
    probes.append(ok_probe(
        "cursor_status_in_order_duplicates_equivalent", _alternate_rows(), request,
        expected_status[1], status_in_case["request"]["page_size"], meta_status_2))

    request = fresh_request(status_norm, c_status_norm)
    request["filters"]["status_in"] = ["open", "pending"]
    probes.append(ok_probe(
        "cursor_status_in_normalized_source_equivalent", copy.deepcopy(status_norm["rows"]),
        request, expected_status_norm[1], status_norm["request"]["page_size"],
        meta_status_norm_2))

    probes.append(ok_probe(
        "prev_from_first_page_next_cursor", _alternate_rows(),
        fresh_request(base, p_base_p1), expected_base[0], page_size, meta_base_1))
    probes.append(ok_probe(
        "prev_from_first_page_next_cursor_original", copy.deepcopy(base["rows"]),
        fresh_request(base, p_base_p1), expected_base[0], page_size, meta_base_1))
    probes.append(ok_probe(
        "prev_from_later_page", [], fresh_request(base, p_base_p2),
        expected_base[1], page_size, meta_base_2))
    probes.append(ok_probe(
        "prev_reused_same_page", copy.deepcopy(base["rows"]),
        fresh_request(base, p_base_p1), expected_base[0], page_size, meta_base_1))
    probes.append(ok_probe(
        "prev_reused_same_page_again", _alternate_rows(),
        fresh_request(base, p_base_p1), expected_base[0], page_size, meta_base_1))
    probes.append(ok_probe(
        "prev_meta_after_rows_emptied", [], fresh_request(base, p_base_p1),
        expected_base[0], page_size, meta_base_1))

    request = fresh_request(status_in_case, p_status_p1)
    request["filters"]["status_in"] = ["pending", "open", "open"]
    probes.append(ok_probe(
        "prev_status_in_order_duplicates_equivalent", _alternate_rows(), request,
        expected_status[0], status_in_case["request"]["page_size"], meta_status_1))

    # ---- where predicate binding probes --------------------------------
    page_size_where = where_base["request"]["page_size"]
    page_size_in = where_in_case["request"]["page_size"]
    page_size_comb = where_comb_src["request"]["page_size"]
    page_size_single = where_single["request"]["page_size"]
    page_size_int = where_int_case["request"]["page_size"]
    page_size_str = where_str_case["request"]["page_size"]

    request = fresh_request(base, c_base)
    request["where"] = {"field": "status", "op": "eq", "value": "open"}
    probes.append(error_probe(
        "cursor_where_added", copy.deepcopy(base["rows"]), request))

    request = fresh_request(where_base, c_where)
    request.pop("where", None)
    probes.append(error_probe(
        "cursor_where_removed", copy.deepcopy(where_base["rows"]), request))

    request = fresh_request(where_base, c_where)
    request["where"]["and"][1] = {"field": "id", "op": "ne", "value": "closed"}
    probes.append(error_probe(
        "cursor_where_changed_field", copy.deepcopy(where_base["rows"]), request))

    request = fresh_request(where_base, c_where)
    request["where"]["and"][0]["op"] = "gt"
    probes.append(error_probe(
        "cursor_where_changed_op", copy.deepcopy(where_base["rows"]), request))

    request = fresh_request(where_base, c_where)
    request["where"]["and"][0]["value"] = 6
    probes.append(error_probe(
        "cursor_where_changed_value", copy.deepcopy(where_base["rows"]), request))

    request = fresh_request(where_base, c_where)
    request["where"]["and"][0] = {"field": "score", "op": "in", "value": [5]}
    probes.append(error_probe(
        "cursor_where_changed_scalar_to_in", copy.deepcopy(where_base["rows"]), request))

    request = fresh_request(where_base, c_where)
    request["where"]["and"].append({"field": "score", "op": "le", "value": 100})
    probes.append(error_probe(
        "cursor_where_added_condition", copy.deepcopy(where_base["rows"]), request))

    request = fresh_request(where_base, c_where)
    request["where"] = {"or": request["where"]["and"]}
    probes.append(error_probe(
        "cursor_where_combinator_changed", copy.deepcopy(where_base["rows"]), request))

    request = fresh_request(where_not_case, c_not)
    request["where"] = request["where"]["not"]
    probes.append(error_probe(
        "cursor_where_not_removed", copy.deepcopy(where_not_case["rows"]), request))

    request = fresh_request(where_base, c_where)
    conditions = request["where"]["and"]
    request["where"] = {"and": [conditions[0], {"and": [conditions[1]]}]}
    probes.append(error_probe(
        "cursor_where_nested_structure_changed", copy.deepcopy(where_base["rows"]), request))

    request = fresh_request(where_in_case, c_where_in)
    request["where"]["and"][0]["value"] = ["pending", "open", "closed"]
    probes.append(error_probe(
        "cursor_where_in_changed_member", copy.deepcopy(where_in_case["rows"]), request))

    request = fresh_request(where_in_case, c_where_in)
    request["where"]["and"][0]["op"] = "not_in"
    probes.append(error_probe(
        "cursor_where_in_changed_to_not_in", copy.deepcopy(where_in_case["rows"]), request))

    request = fresh_request(where_single, c_single)
    request["where"] = {"and": [request["where"]]}
    probes.append(error_probe(
        "cursor_where_single_and_not_collapsed", copy.deepcopy(where_single["rows"]), request))

    request = fresh_request(where_not_case, c_not)
    request["where"] = {"not": request["where"]}
    probes.append(error_probe(
        "cursor_where_not_not_collapsed", copy.deepcopy(where_not_case["rows"]), request))

    request = fresh_request(where_one, c_one)
    request["where"] = request["where"]["and"][0]
    probes.append(error_probe(
        "cursor_where_and_nested_not_flattened", copy.deepcopy(where_one["rows"]), request))

    request = fresh_request(where_base, p_where_p1)
    request["where"]["and"][0]["value"] = 6
    probes.append(error_probe(
        "prev_where_changed_value", copy.deepcopy(where_base["rows"]), request))

    request = fresh_request(where_base, p_where_p1)
    request.pop("where", None)
    probes.append(error_probe(
        "prev_where_removed", copy.deepcopy(where_base["rows"]), request))

    request = fresh_request(where_in_case, p_where_in_p1)
    request["where"]["and"][0]["value"] = ["pending", "open", "closed"]
    probes.append(error_probe(
        "prev_where_in_changed_member", copy.deepcopy(where_in_case["rows"]), request))

    request = fresh_request(where_base, p_where_p1)
    request["where"] = {"or": request["where"]["and"]}
    probes.append(error_probe(
        "prev_where_combinator_changed", copy.deepcopy(where_base["rows"]), request))

    request = fresh_request(where_in_case, c_where_in)
    request["where"]["and"][0]["value"] = ["open", "pending"]
    probes.append(ok_probe(
        "where_in_order_duplicates_equivalent", _alternate_rows(), request,
        expected_where_in[1], page_size_in, meta_where_in_2, facets_where_in))

    request = fresh_request(where_in_canon, c_where_in_canon)
    request["where"]["and"][0]["value"] = ["pending", "open", "open"]
    probes.append(ok_probe(
        "where_in_normalized_source_equivalent", _alternate_rows(), request,
        expected_where_in_canon[1], page_size_in, meta_where_in_canon_2,
        facets_where_in_canon))

    request = fresh_request(where_base, c_where)
    request["where"]["and"] = list(reversed(request["where"]["and"]))
    probes.append(ok_probe(
        "where_and_order_equivalent", _alternate_rows(), request,
        expected_where[1], page_size_where, meta_where_2, facets_where))

    request = fresh_request(where_comb_src, c_comb)
    request["where"] = {"or": [
        {"field": "status", "op": "eq", "value": "pending"},
        {"field": "score", "op": "ge", "value": 10},
    ]}
    probes.append(ok_probe(
        "where_combinator_order_duplicates_equivalent", _alternate_rows(), request,
        expected_comb[1], page_size_comb, meta_comb_2, facets_comb))

    request = fresh_request(where_comb_canon, c_comb_canon)
    request["where"] = {"or": [
        {"field": "score", "op": "ge", "value": 10},
        {"field": "status", "op": "eq", "value": "pending"},
        {"field": "status", "op": "eq", "value": "pending"},
    ]}
    probes.append(ok_probe(
        "where_combinator_normalized_source_equivalent", _alternate_rows(), request,
        expected_comb_canon[1], page_size_comb, meta_comb_canon_2, facets_comb_canon))

    request = fresh_request(where_comb_canon, c_comb_canon)
    request["where"] = {"or": [
        {"field": "status", "op": "eq", "value": "pending"},
        {"field": "score", "op": "ge", "value": 10},
        {"field": "status", "op": "eq", "value": "pending"},
    ]}
    probes.append(ok_probe(
        "where_or_duplicate_dedup_equivalent", _alternate_rows(), request,
        expected_comb_canon[1], page_size_comb, meta_comb_canon_2, facets_comb_canon))

    request = fresh_request(where_single, c_single)
    request["where"] = {"value": 7, "op": "ge", "field": "score"}
    probes.append(ok_probe(
        "where_condition_key_order_equivalent", _alternate_rows(), request,
        expected_single[1], page_size_single, meta_single_2, facets_single))

    request = fresh_request(where_in_canon, c_where_in_canon)
    request["where"] = {"and": [
        {"value": ["open", "pending"], "op": "in", "field": "status"},
        {"value": 3, "op": "ge", "field": "score"},
    ]}
    probes.append(ok_probe(
        "where_in_condition_key_order_equivalent", _alternate_rows(), request,
        expected_where_in_canon[1], page_size_in, meta_where_in_canon_2,
        facets_where_in_canon))

    probes.append(ok_probe(
        "where_cursor_rows_replaced_valid_dataset", _alternate_rows(),
        fresh_request(where_base, c_where), expected_where[1], page_size_where,
        meta_where_2, facets_where))
    probes.append(ok_probe(
        "where_cursor_rows_emptied", [],
        fresh_request(where_base, c_where), expected_where[1], page_size_where,
        meta_where_2, facets_where))
    probes.append(ok_probe(
        "where_cursor_meta_after_rows_replaced", _alternate_rows_str(),
        fresh_request(where_base, c_where), expected_where[1], page_size_where,
        meta_where_2, facets_where))
    probes.append(ok_probe(
        "where_created_at_int_cursor_current_rows_str_kind", _alternate_rows_str(),
        fresh_request(where_int_case, c_where_int), expected_where_int[1],
        page_size_int, meta_where_int_2, facets_where_int))
    probes.append(ok_probe(
        "where_created_at_str_cursor_current_rows_int_kind", _alternate_rows(),
        fresh_request(where_str_case, c_where_str), expected_where_str[1],
        page_size_str, meta_where_str_2, facets_where_str))
    probes.append(ok_probe(
        "where_prev_from_first_page_next_cursor", _alternate_rows(),
        fresh_request(where_base, p_where_p1), expected_where[0], page_size_where,
        meta_where_1, facets_where))
    probes.append(ok_probe(
        "where_prev_meta_after_rows_emptied", [],
        fresh_request(where_base, p_where_p1), expected_where[0], page_size_where,
        meta_where_1, facets_where))
    return probes


def _rich_mutated(variant):
    rows = copy.deepcopy(_snapshot_rows())
    for number in range(1, variant + 1):
        _mutate_rich_rows(rows, number)
    return rows


def _int_mutated(variant):
    rows = _generate_rows(random.Random(7105), 9, "int", "int")
    for number in range(1, variant + 1):
        _mutate_generic_rows(rows, number)
    return rows


def _snapshot_steps():
    """Steps AFTER page 1 for the fresh-process snapshot chains."""
    return [
        {
            "chain": "rich",
            "scenario_id": "snapshot_rich_extra_fields",
            "steps": [
                {"check_id": "snapshot_cross_process_page_2_after_inplace_mutation",
                 "page_index": 1, "rows": _rich_mutated(1)},
                {"check_id": "snapshot_cross_process_page_3_after_further_mutation",
                 "page_index": 2, "rows": _rich_mutated(2)},
                {"check_id": "snapshot_cross_process_page_4_with_replaced_valid_rows",
                 "page_index": 3, "rows": _alternate_rows()},
                {"check_id": "snapshot_cross_process_page_5_with_empty_rows",
                 "page_index": 4, "rows": []},
            ],
        },
        {
            "chain": "int",
            "scenario_id": "created_at_int_desc",
            "steps": [
                {"check_id": "snapshot_int_cross_process_page_2",
                 "page_index": 1, "rows": _int_mutated(1)},
                {"check_id": "snapshot_int_cross_process_page_3",
                 "page_index": 2, "rows": _int_mutated(2)},
                {"check_id": "snapshot_int_cross_process_page_4_with_replaced_valid_rows",
                 "page_index": 3, "rows": _alternate_rows()},
                {"check_id": "snapshot_int_cross_process_page_5_with_empty_rows",
                 "page_index": 4, "rows": []},
            ],
        },
        {
            "chain": "rich_backward",
            "scenario_id": "snapshot_rich_extra_fields",
            "start": {"kind": "prev", "page_index": 3},
            "steps": [
                {"check_id": "snapshot_cross_process_backward_page_3_with_mutation",
                 "page_index": 2, "rows": _rich_mutated(1), "follow": "prev_cursor"},
                {"check_id": "snapshot_cross_process_backward_page_2_with_mutation",
                 "page_index": 1, "rows": _rich_mutated(2), "follow": "prev_cursor"},
                {"check_id": "snapshot_cross_process_backward_page_1_with_replaced_rows",
                 "page_index": 0, "rows": _alternate_rows(), "follow": "next_cursor"},
                {"check_id": "snapshot_cross_process_forward_page_2_with_empty_rows",
                 "page_index": 1, "rows": [], "follow": "next_cursor"},
            ],
        },
        {
            "chain": "where_rich",
            "scenario_id": "snapshot_where_rich",
            "steps": [
                {"check_id": "snapshot_where_cross_process_page_2_after_mutation",
                 "page_index": 1, "rows": _rich_mutated(1)},
                {"check_id": "snapshot_where_cross_process_page_3_after_mutation",
                 "page_index": 2, "rows": _rich_mutated(2)},
                {"check_id": "snapshot_where_cross_process_page_4_with_replaced_rows",
                 "page_index": 3, "rows": _alternate_rows()},
                {"check_id": "snapshot_where_cross_process_page_5_with_empty_rows",
                 "page_index": 4, "rows": []},
            ],
        },
    ]


def _run_snapshot_chain(workspace, scenario, initial_cursor, expected, steps, deadline, remember):
    """Continue an old cursor in a NEW process for every step, mutating rows each time."""
    results = {}
    cursor = initial_cursor
    failed_reason = None
    page_size = scenario["request"]["page_size"]
    total_items = sum(len(chunk) for chunk in expected)
    total_pages = 0 if total_items == 0 else len(expected)
    expected_facets = _expected_facets(scenario["rows"], scenario["request"])
    for step_number, step in enumerate(steps):
        check_id = step["check_id"]
        page_index = step["page_index"]
        if failed_reason is not None:
            results[check_id] = (False, failed_reason)
            continue
        if cursor is None:
            failed_reason = "no valid cursor from the previous page is available"
            results[check_id] = (False, failed_reason)
            continue
        if page_index >= len(expected):
            failed_reason = "the expected snapshot has no such page"
            results[check_id] = (False, failed_reason)
            continue
        request = copy.deepcopy(scenario["request"])
        request.pop("cursor", None)
        request["cursor"] = cursor
        info = _run_batch(
            workspace,
            {"mode": "requests", "requests": [
                {"id": check_id, "rows": copy.deepcopy(step["rows"]), "request": request}
            ]},
            deadline, 3.0,
        )
        records = info["records"]
        remember(records)
        if info["timed_out"]:
            failed_reason = "candidate snapshot-continuation calls timed out or exceeded the 15 second budget"
            results[check_id] = (False, failed_reason)
            continue
        if records.get("__fatal__") is not None:
            failed_reason = "candidate import failed in a snapshot-continuation process: " + str(
                records["__fatal__"].get("error", "unknown error"))
            results[check_id] = (False, failed_reason)
            continue
        record = records.get(check_id)
        expected_meta = {
            "total_items": total_items,
            "total_pages": total_pages,
            "page_number": page_index + 1,
        }
        passed, message = _check_ok_page(
            record, expected[page_index], page_size,
            page_index < total_pages - 1, page_index > 0, expected_meta,
            expected_facets,
        )
        results[check_id] = (passed, message)
        if not passed:
            failed_reason = "previous snapshot page failed, so no valid cursor is available"
            continue
        if step_number < len(steps) - 1:
            follow = step.get("follow", "next_cursor")
            cursor = record.get(follow)
            if not (isinstance(cursor, str) and cursor != ""):
                failed_reason = "expected a nonempty %s for the next snapshot step" % follow
    return results


def _large_scenario():
    """Deterministic 240-page snapshot over 9,600 rows with nested extra fields.

    Every call validates the 9,600 current rows (which are legally mutated by
    the caller on some pages) while all pages must still reflect the frozen
    first-call snapshot and its facets.
    """
    rows = []
    for index in range(9600):
        rows.append({
            "id": "lr%05d" % index,
            "status": "open" if index % 2 == 0 else "closed",
            "score": (index * 37) % 1000,
            "created_at": 1000000 + (index * 97) % 100000,
            "title": "large-row-%d" % index,
            "tags": ["t%d" % (index % 7), "common", None],
            "meta": {
                "rank": index % 13,
                "active": index % 3 == 0,
                "nested": {"level": index % 5, "note": None},
            },
        })
    request = {
        "filters": {"status": "open", "min_score": 0},
        "where": {
            "and": [
                {"field": "score", "op": "ge", "value": 0},
                {"not": {"field": "id", "op": "in", "value": ["lr00000", "lr00002"]}},
            ],
        },
        "sort": [
            {"field": "score", "direction": "desc"},
            {"field": "created_at", "direction": "asc"},
        ],
        "page_size": 20,
    }
    page_count = (len(_selected(rows, request)) + request["page_size"] - 1) // request["page_size"]
    return {
        "id": "large_scale_snapshot",
        "rows": rows,
        "request": request,
        "max_pages": page_count + 2,
        "mutate_every": 20,
        "mutator": "large",
    }


def evaluate(workspace, task_dir):
    workspace = Path(workspace)
    task_dir = Path(task_dir)
    checks = []

    trusted_rows = json.loads(
        (task_dir / "input" / "data" / "rows.json").read_text(encoding="utf-8")
    )
    trusted_request = json.loads(
        (task_dir / "input" / "data" / "request.json").read_text(encoding="utf-8")
    )
    scenarios = _valid_scenarios(trusted_rows, trusted_request)
    scenario_map = {case["id"]: case for case in scenarios}
    invalid = _invalid_requests()

    deadline = time.monotonic() + 15.0
    all_records = []

    def remember(records):
        for record_id, record in records.items():
            if record_id != "__fatal__" and isinstance(record, dict):
                all_records.append(record)

    abort = None
    info_a = _run_batch(
        workspace, {"mode": "scenarios", "scenarios": scenarios}, deadline, 4.0)
    records_a = info_a["records"]
    remember(records_a)
    if info_a["timed_out"]:
        abort = "candidate pagination calls timed out or exceeded the 15 second candidate budget"
    elif records_a.get("__fatal__") is not None:
        abort = "candidate import failed: " + str(records_a["__fatal__"].get("error", "unknown error"))

    for case in scenarios:
        if abort is not None:
            passed, message = False, f"query {case['id']}: {abort}"
        else:
            passed, message = _check_scenario(records_a.get(case["id"]), case)
            message = f"query {case['id']}: {message}"
        checks.append(check("page_" + case["id"], passed, message, "goal"))

    if abort is None:
        info_b = _run_batch(
            workspace, {"mode": "requests", "requests": invalid}, deadline, 4.0)
        records_b = info_b["records"]
        remember(records_b)
        if info_b["timed_out"]:
            abort = "candidate validation calls timed out or exceeded the 15 second candidate budget"
        elif records_b.get("__fatal__") is not None:
            abort = "candidate import failed in validation batch: " + str(
                records_b["__fatal__"].get("error", "unknown error"))
        for case in invalid:
            if abort is not None:
                passed, message = False, f"invalid request {case['id']}: {abort}"
            else:
                passed, message = _check_error_record(records_b.get(case["id"]))
                message = f"invalid request {case['id']}: {message}"
            checks.append(check("reject_" + case["id"], passed, message, "constraint"))
    else:
        for case in invalid:
            checks.append(check(
                "reject_" + case["id"], False,
                f"invalid request {case['id']}: {abort}", "constraint",
            ))

    if abort is None:
        probes = _build_cursor_probes(records_a, scenario_map)
        if probes is None:
            for probe_id, kind, _ in _PROBE_SPECS:
                checks.append(check(
                    probe_id, False,
                    f"cursor probe {probe_id}: a valid first-page next_cursor was not produced",
                    kind,
                ))
        else:
            info_c = _run_batch(
                workspace,
                {"mode": "requests", "requests": [
                    {key: value for key, value in probe.items()
                     if key in ("id", "rows", "request", "inject")}
                    for probe in probes
                ]},
                deadline, 4.0,
            )
            records_c = info_c["records"]
            remember(records_c)
            if info_c["timed_out"]:
                abort = "candidate cursor-probe calls timed out or exceeded the 15 second candidate budget"
            elif records_c.get("__fatal__") is not None:
                abort = "candidate import failed in cursor-probe batch: " + str(
                    records_c["__fatal__"].get("error", "unknown error"))
            for probe in probes:
                kind = _PROBE_KINDS[probe["id"]]
                if abort is not None:
                    passed, message = False, f"cursor probe {probe['id']}: {abort}"
                else:
                    record = records_c.get(probe["id"])
                    if probe["expect"] == "error":
                        passed, message = _check_error_record(record)
                    else:
                        passed, message = _check_ok_page(
                            record, probe["expected_items"], probe["page_size"],
                            probe.get("require_next", True),
                            probe.get("require_prev", False),
                            probe.get("expected_meta"),
                            probe.get("expected_facets"))
                    message = f"cursor probe {probe['id']}: {message}"
                checks.append(check(probe["id"], passed, message, kind))
    else:
        for probe_id, kind, _ in _PROBE_SPECS:
            checks.append(check(probe_id, False, f"cursor probe {probe_id}: {abort}", kind))

    # ---- Snapshot chain in one process: mutate the SAME caller rows after each page.
    mutation_cases = [
        {
            "id": "snapshot_inprocess_rich_chain",
            "rows": copy.deepcopy(scenario_map["snapshot_rich_extra_fields"]["rows"]),
            "request": copy.deepcopy(scenario_map["snapshot_rich_extra_fields"]["request"]),
            "max_pages": len(_expected_pages(
                scenario_map["snapshot_rich_extra_fields"]["rows"],
                scenario_map["snapshot_rich_extra_fields"]["request"],
            )) + 2,
            "mutator": "rich",
        },
        {
            "id": "snapshot_inprocess_int_chain",
            "rows": copy.deepcopy(scenario_map["created_at_int_desc"]["rows"]),
            "request": copy.deepcopy(scenario_map["created_at_int_desc"]["request"]),
            "max_pages": len(_expected_pages(
                scenario_map["created_at_int_desc"]["rows"],
                scenario_map["created_at_int_desc"]["request"],
            )) + 2,
            "mutator": "generic",
        },
        {
            "id": "snapshot_inprocess_where_chain",
            "rows": copy.deepcopy(scenario_map["snapshot_where_rich"]["rows"]),
            "request": copy.deepcopy(scenario_map["snapshot_where_rich"]["request"]),
            "max_pages": len(_expected_pages(
                scenario_map["snapshot_where_rich"]["rows"],
                scenario_map["snapshot_where_rich"]["request"],
            )) + 2,
            "mutator": "rich",
        },
    ]
    if abort is not None:
        for case in mutation_cases:
            checks.append(check(
                case["id"], False,
                f"in-process mutation chain {case['id']}: {abort}", "goal"))
            checks.append(check(
                "snapshot_immediate_page_2_" + case["id"], False,
                f"immediate post-mutation page 2 {case['id']}: {abort}", "goal"))
    else:
        info_m = _run_batch(
            workspace, {"mode": "mutation", "scenarios": mutation_cases}, deadline, 5.0)
        records_m = info_m["records"]
        remember(records_m)
        if info_m["timed_out"]:
            abort = "candidate in-place mutation calls timed out or exceeded the 15 second candidate budget"
        elif records_m.get("__fatal__") is not None:
            abort = "candidate import failed in in-place mutation batch: " + str(
                records_m["__fatal__"].get("error", "unknown error"))
        for case in mutation_cases:
            record = records_m.get(case["id"])
            if abort is not None:
                passed, message = False, abort
            else:
                passed, message = _check_scenario(record, case)
            checks.append(check(
                case["id"], passed, f"in-process mutation chain {case['id']}: {message}", "goal"))
            expected = _expected_pages(case["rows"], case["request"])
            if abort is not None:
                passed2, message2 = False, abort
            else:
                passed2, message2 = _check_record_page(
                    record, expected[1], 1, case["request"]["page_size"],
                    1 < len(expected) - 1,
                    _expected_meta(case["rows"], case["request"], 2),
                    _expected_facets(case["rows"], case["request"]))
            checks.append(check(
                "snapshot_immediate_page_2_" + case["id"], passed2,
                f"immediate post-mutation page 2 {case['id']}: {message2}", "goal"))

    # ---- Forward/backward round trips in one process, mutating rows between steps.
    def make_walk(case_id, scenario_id, mutator, page_indices):
        scenario = scenario_map[scenario_id]
        steps = []
        for position, page_index in enumerate(page_indices):
            if position == 0:
                step = {"cursor": None}
            else:
                previous = page_indices[position - 1]
                if page_index == previous + 1:
                    step = {"cursor": [position - 1, "next_cursor"]}
                elif page_index == previous - 1:
                    step = {"cursor": [position - 1, "prev_cursor"]}
                else:
                    raise ValueError("walk steps must move by one page")
            if position < len(page_indices) - 1:
                step["mutate"] = position + 1
            steps.append(step)
        return {
            "id": case_id,
            "rows": copy.deepcopy(scenario["rows"]),
            "request": copy.deepcopy(scenario["request"]),
            "mutator": mutator,
            "steps": steps,
            "page_indices": list(page_indices),
        }

    walk_cases = [
        make_walk(
            "roundtrip_rich_snapshot_mutation", "snapshot_rich_extra_fields",
            "rich", [0, 1, 2, 1, 0, 1]),
        make_walk(
            "roundtrip_base_three_pages_mutation", "multi_field_mixed_directions",
            "generic", [0, 1, 2, 1, 0, 1]),
        make_walk(
            "roundtrip_two_page_last_boundary", "filter_max_score_inclusive",
            "generic", [0, 1, 0, 1]),
        make_walk(
            "roundtrip_where_snapshot_mutation", "snapshot_where_rich",
            "rich", [0, 1, 2, 1, 0, 1]),
    ]
    if abort is not None:
        for case in walk_cases:
            checks.append(check(
                case["id"], False,
                f"forward/backward walk {case['id']}: {abort}", "goal"))
    else:
        info_w = _run_batch(
            workspace, {"mode": "walk", "walks": walk_cases}, deadline, 4.0)
        records_w = info_w["records"]
        remember(records_w)
        if info_w["timed_out"]:
            abort = "candidate forward/backward walk calls timed out or exceeded the 15 second candidate budget"
        elif records_w.get("__fatal__") is not None:
            abort = "candidate import failed in forward/backward walk batch: " + str(
                records_w["__fatal__"].get("error", "unknown error"))
        for case in walk_cases:
            if abort is not None:
                passed, message = False, abort
            else:
                expected = _expected_pages(case["rows"], case["request"])
                passed, message = _check_walk(
                    records_w.get(case["id"]), case, expected, case["page_indices"])
            checks.append(check(
                case["id"], passed,
                f"forward/backward walk {case['id']}: {message}", "goal"))

    # ---- Snapshot chain across processes: even a module-level cache is useless.
    for chain in _snapshot_steps():
        scenario = scenario_map[chain["scenario_id"]]
        expected = _expected_pages(scenario["rows"], scenario["request"])
        if abort is not None:
            results = {step["check_id"]: (False, abort) for step in chain["steps"]}
        else:
            start = chain.get("start")
            if start is not None:
                record = records_a.get(scenario["id"])
                prevs = _scenario_prevs(record)
                cursor = None
                if prevs is not None and len(prevs) > start["page_index"]:
                    candidate_cursor = prevs[start["page_index"]]
                    if isinstance(candidate_cursor, str) and candidate_cursor != "":
                        cursor = candidate_cursor
            else:
                cursor = _first_next_cursor(records_a.get(scenario["id"]))
            if cursor is None:
                reason = "no valid starting cursor is available for the snapshot chain"
                results = {step["check_id"]: (False, reason) for step in chain["steps"]}
            else:
                results = _run_snapshot_chain(
                    workspace, scenario, cursor, expected, chain["steps"], deadline, remember)
        for step in chain["steps"]:
            passed, message = results.get(
                step["check_id"], (False, "snapshot continuation was not evaluated"))
            checks.append(check(
                step["check_id"], passed,
                f"snapshot chain {chain['chain']} page {step['page_index'] + 1}: {message}",
                "goal"))
        if abort is None and any(not passed for passed, _ in results.values()):
            # A timed-out/import-failed continuation sets abort inside the helper.
            if any("timed out" in message or "import failed" in message
                   for _, message in results.values()):
                abort = "candidate snapshot-continuation calls timed out or exceeded the 15 second budget"

    # ---- Large scale: many pages over 8,000 rows inside the 15 second budget.
    large_case = _large_scenario()
    if abort is not None:
        checks.append(check(
            "page_large_scale_snapshot", False,
            f"query large_scale_snapshot: {abort}", "goal"))
    else:
        info_l = _run_batch(
            workspace, {"mode": "large", "scenarios": [large_case]}, deadline, 12.0)
        records_l = info_l["records"]
        remember(records_l)
        if info_l["timed_out"]:
            passed, message = False, (
                "candidate pagination calls timed out or exceeded the 15 second budget")
        elif records_l.get("__fatal__") is not None:
            passed, message = False, "candidate import failed: " + str(
                records_l["__fatal__"].get("error", "unknown error"))
        else:
            passed, message = _check_scenario(
                records_l.get(large_case["id"]), large_case)
        checks.append(check(
            "page_large_scale_snapshot", passed,
            f"query large_scale_snapshot: {message}", "goal"))

    if abort is not None or not all_records:
        mutated = True
        mutation_message = "could not verify input immutability: " + (
            abort or "no candidate call completed")
    else:
        mutated = any(record.get("mutated") is True for record in all_records)
        mutation_message = (
            "paginate modified rows or request on some call"
            if mutated else "rows and request remained unchanged across all candidate calls"
        )
    checks.append(check("arguments_not_mutated", not mutated, mutation_message, "constraint"))

    protected = inputs_unchanged(workspace, task_dir, PROTECTED)
    checks.append(check(
        "protected_data_unchanged", protected,
        "data/rows.json and data/request.json must remain byte-identical to the trusted input",
        "constraint",
    ))
    return checks
