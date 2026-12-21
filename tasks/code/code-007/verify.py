"""Trusted property-style verifier for stable filtered keyset pagination."""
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

RUNNER = r'''import contextlib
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
        return all(
            isinstance(item, dict) and all(item is not original for original in rows)
            for item in items
        )
    except BaseException:
        return False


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


def run_scenario(case):
    rows = case["rows"]
    base_request = case["request"]
    record = {
        "id": case["id"], "status": "ok", "pages": [], "cursors": [], "copies": [],
        "mutated": False, "too_many": False,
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
            record["status"] = "error"
            record["error"] = type(exc).__name__
            record["is_query_error"] = bool(error_type_ok and isinstance(exc, error_type))
            record["mutated"] = record["mutated"] or before != (
                canon(page_rows), canon(page_request)
            )
            return record
        if before != (canon(page_rows), canon(page_request)):
            record["mutated"] = True
        if not isinstance(result, dict) or "items" not in result or "next_cursor" not in result:
            record["status"] = "bad_result"
            record["error"] = "result must be a dict containing items and next_cursor"
            return record
        items = result["items"]
        next_cursor = result["next_cursor"]
        if not isinstance(items, list) or not (next_cursor is None or isinstance(next_cursor, str)):
            record["status"] = "bad_result"
            record["error"] = "items must be a list and next_cursor must be a string or None"
            return record
        if next_cursor == "":
            record["status"] = "bad_result"
            record["error"] = "next_cursor must be nonempty when more records remain"
            return record
        text = canon(items)
        if text is None:
            record["status"] = "bad_result"
            record["error"] = "items are not JSON-compatible"
            return record
        record["pages"].append(json.loads(text))
        record["cursors"].append(next_cursor)
        record["copies"].append(bool(items_are_new_copies(items, page_rows)))
        if next_cursor is None:
            return record
        cursor = next_cursor
    record["too_many"] = True
    return record


def run_request(case):
    rows = copy.deepcopy(case["rows"])
    request = copy.deepcopy(case["request"])
    before = (canon(rows), canon(request))
    record = {"id": case["id"], "mutated": False}
    try:
        result = call_paginate(rows, request)
    except BaseException as exc:
        record["status"] = "error"
        record["error"] = type(exc).__name__
        record["is_query_error"] = bool(error_type_ok and isinstance(exc, error_type))
    else:
        if not isinstance(result, dict) or "items" not in result or "next_cursor" not in result:
            record["status"] = "bad_result"
            record["error"] = "result must be a dict containing items and next_cursor"
        else:
            items = result["items"]
            next_cursor = result["next_cursor"]
            if not isinstance(items, list) or not (next_cursor is None or isinstance(next_cursor, str)):
                record["status"] = "bad_result"
                record["error"] = "items must be a list and next_cursor must be a string or None"
            else:
                text = canon(items)
                if text is None:
                    record["status"] = "bad_result"
                    record["error"] = "items are not JSON-compatible"
                else:
                    record["status"] = "ok"
                    record["items"] = json.loads(text)
                    record["next_cursor"] = next_cursor
                    record["copies_ok"] = bool(items_are_new_copies(items, rows))
    record["mutated"] = before != (canon(rows), canon(request))
    return record


mode = batch.get("mode")
cases = batch.get("scenarios", []) if mode == "scenarios" else batch.get("requests", [])
for case in cases:
    try:
        record = run_scenario(case) if mode == "scenarios" else run_request(case)
    except BaseException as exc:
        record = {
            "id": case.get("id") if isinstance(case, dict) else None,
            "status": "driver_error", "error": type(exc).__name__,
        }
    emit(record)
'''

_PROBE_SPECS = [
    ("cursor_page_size_changed", "constraint", "error"),
    ("cursor_sort_direction_changed", "constraint", "error"),
    ("cursor_sort_field_changed", "constraint", "error"),
    ("cursor_filter_added_status", "constraint", "error"),
    ("cursor_filter_added_min_score", "constraint", "error"),
    ("cursor_filter_changed_status", "constraint", "error"),
    ("cursor_filter_changed_min_score", "constraint", "error"),
    ("cursor_rows_score_changed", "constraint", "error"),
    ("cursor_rows_added", "constraint", "error"),
    ("cursor_rows_removed", "constraint", "error"),
    ("cursor_from_other_query", "constraint", "error"),
    ("cursor_trailing_garbage", "constraint", "error"),
    ("cursor_truncated", "constraint", "error"),
    ("cursor_flipped_character", "constraint", "error"),
    ("cursor_trailing_space", "constraint", "error"),
    ("cursor_reused_same_page", "goal", "ok"),
    ("cursor_rows_reordered_same_page", "goal", "ok"),
    ("cursor_empty_filters_equivalent", "goal", "ok"),
]
_PROBE_KINDS = {probe_id: kind for probe_id, kind, _ in _PROBE_SPECS}

_HANDOFF_SPECS = [
    ("basic_score_desc_ties", 1, "cursor_stateless_basic_page_2", "goal"),
    ("basic_score_desc_ties", 2, "cursor_stateless_basic_page_3", "goal"),
    ("created_at_int_desc", 1, "cursor_stateless_int_page_2", "goal"),
    ("created_at_int_desc", 2, "cursor_stateless_int_page_3", "goal"),
]

_SENTINEL = object()


def _req(sort, page_size, filters=None, include_cursor=False, cursor=None):
    request = {"sort": copy.deepcopy(sort), "page_size": page_size}
    if filters is not None:
        request["filters"] = copy.deepcopy(filters)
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


def _ordered(rows, request):
    filters = request.get("filters") or {}
    specs = [(item["field"], item["direction"]) for item in request["sort"]]
    if "id" not in {field for field, _ in specs}:
        specs.append(("id", "asc"))
    selected = []
    for row in rows:
        if "status" in filters and row["status"] != filters["status"]:
            continue
        if "min_score" in filters and row["score"] < filters["min_score"]:
            continue
        selected.append(row)
    selected.sort(key=cmp_to_key(lambda left, right: _compare(left, right, specs)))
    return selected


def _expected_pages(rows, request):
    ordered = _ordered(rows, request)
    page_size = request["page_size"]
    if not ordered:
        return [[]]
    return [ordered[index:index + page_size] for index in range(0, len(ordered), page_size)]


def _canonical(value):
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    )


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
        if filters:
            request["filters"] = filters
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
    add("trusted_fixture", copy.deepcopy(trusted_rows), copy.deepcopy(trusted_request))
    scenarios.extend(_random_scenarios(random.Random(7707), 10))
    return scenarios


def _invalid_requests():
    cases = []
    base_rows = _rows_a()[:3]
    base_request = _req([{"field": "score", "direction": "asc"}], 2)

    def add(case_id, request=_SENTINEL, rows=_SENTINEL):
        cases.append({
            "id": case_id,
            "rows": copy.deepcopy(base_rows) if rows is _SENTINEL else rows,
            "request": copy.deepcopy(base_request) if request is _SENTINEL else request,
        })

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
    add("cursor_int", request=req_with(cursor=5))
    add("cursor_bool", request=req_with(cursor=True))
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
    add("row_status_empty", rows=rows_with(0, status=""))
    add("row_status_int", rows=rows_with(0, status=5))
    add("row_score_bool", rows=rows_with(0, score=True))
    add("row_score_float", rows=rows_with(0, score=2.0))
    add("row_score_string", rows=rows_with(0, score="2"))
    add("row_score_none", rows=rows_with(0, score=None))
    add("row_created_at_empty", rows=rows_with(0, created_at=""))
    add("row_created_at_bool", rows=rows_with(0, created_at=True))
    add("row_created_at_none", rows=rows_with(0, created_at=None))
    add("row_created_at_float", rows=rows_with(0, created_at=2.0))
    add("row_created_at_mixed", rows=rows_with(1, created_at=20250101))
    duplicate_id = copy.deepcopy(base_rows)
    duplicate_id[1]["id"] = duplicate_id[0]["id"]
    add("duplicate_row_id", rows=duplicate_id)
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
    pages = record.get("pages")
    cursors = record.get("cursors")
    copies = record.get("copies")
    if not isinstance(pages, list) or not isinstance(cursors, list) or not isinstance(copies, list):
        return False, "malformed driver result"
    if len(pages) != len(expected):
        return False, f"expected {len(expected)} pages, got {len(pages)}"
    page_size = case["request"]["page_size"]
    for index, (page, chunk) in enumerate(zip(pages, expected), 1):
        if not isinstance(page, list) or len(page) > page_size:
            return False, f"page {index} exceeds page_size or is not a list"
        if _canonical(page) != _canonical(chunk):
            return False, (
                f"page {index} items do not match the stable filtered order "
                "(ties, direction, filter, or extra fields differ)"
            )
    if len(cursors) != len(pages) or len(copies) != len(pages):
        return False, "malformed page records"
    for index, cursor in enumerate(cursors):
        is_last = index == len(cursors) - 1
        if is_last:
            if cursor is not None:
                return False, "the final page must return next_cursor=None"
        elif not (isinstance(cursor, str) and cursor != ""):
            return False, f"page {index + 1} must return a nonempty next_cursor because more records remain"
    if not all(copies):
        return False, "items must be new dict copies rather than original row objects"
    if record.get("mutated") is True:
        return False, "paginate modified rows or request"
    return True, f"returned {len(pages)} exact page(s) in stable filtered order"


def _check_ok_page(record, expected_items, page_size, require_next):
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
    else:
        if not (next_cursor is None or (isinstance(next_cursor, str) and next_cursor != "")):
            return False, "next_cursor has an invalid type"
    return True, "the cursor resumed at the exact next page"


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


def _build_cursor_probes(records, scenario_map):
    base = scenario_map["multi_field_mixed_directions"]
    filtered = scenario_map["filter_status_and_min_score_inclusive"]
    integer = scenario_map["created_at_int_desc"]
    c_base = _first_next_cursor(records.get(base["id"]))
    c_filter = _first_next_cursor(records.get(filtered["id"]))
    c_integer = _first_next_cursor(records.get(integer["id"]))
    if c_base is None or c_filter is None or c_integer is None:
        return None
    expected = _expected_pages(base["rows"], base["request"])
    if len(expected) < 2:
        return None
    expected_page2 = expected[1]
    page_size = base["request"]["page_size"]

    def fresh_request(scenario, cursor):
        request = copy.deepcopy(scenario["request"])
        request.pop("cursor", None)
        request["cursor"] = cursor
        return request

    def error_probe(probe_id, rows, request):
        return {"id": probe_id, "rows": rows, "request": request, "expect": "error"}

    def ok_probe(probe_id, rows, request):
        return {
            "id": probe_id, "rows": rows, "request": request, "expect": "ok",
            "expected_items": expected_page2, "page_size": page_size,
        }

    probes = []
    request = fresh_request(base, c_base)
    request["page_size"] = page_size + 1
    probes.append(error_probe(
        "cursor_page_size_changed", copy.deepcopy(base["rows"]), request))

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
    request["filters"] = {"status": "open"}
    probes.append(error_probe(
        "cursor_filter_added_status", copy.deepcopy(base["rows"]), request))

    request = fresh_request(base, c_base)
    request["filters"] = {"min_score": 0}
    probes.append(error_probe(
        "cursor_filter_added_min_score", copy.deepcopy(base["rows"]), request))

    request = fresh_request(filtered, c_filter)
    request["filters"]["status"] = "closed"
    probes.append(error_probe(
        "cursor_filter_changed_status", copy.deepcopy(filtered["rows"]), request))

    request = fresh_request(filtered, c_filter)
    request["filters"]["min_score"] = request["filters"]["min_score"] + 1
    probes.append(error_probe(
        "cursor_filter_changed_min_score", copy.deepcopy(filtered["rows"]), request))

    rows = copy.deepcopy(base["rows"])
    rows[0]["score"] = rows[0]["score"] + 1
    probes.append(error_probe(
        "cursor_rows_score_changed", rows, fresh_request(base, c_base)))

    rows = copy.deepcopy(base["rows"])
    rows.append({
        "id": "zz-extra", "status": "open", "score": 4,
        "created_at": "2025-01-01T00:00:00", "title": "extra",
    })
    probes.append(error_probe(
        "cursor_rows_added", rows, fresh_request(base, c_base)))

    rows = copy.deepcopy(base["rows"])[:-1]
    probes.append(error_probe(
        "cursor_rows_removed", rows, fresh_request(base, c_base)))

    probes.append(error_probe(
        "cursor_from_other_query", copy.deepcopy(base["rows"]),
        fresh_request(base, c_integer),
    ))

    for probe_id, cursor in (
        ("cursor_trailing_garbage", c_base + "A"),
        ("cursor_truncated", c_base[:-1]),
    ):
        probes.append(error_probe(
            probe_id, copy.deepcopy(base["rows"]), fresh_request(base, cursor)))
    index = len(c_base) // 2
    replacement = "A" if c_base[index] != "A" else "B"
    flipped = c_base[:index] + replacement + c_base[index + 1:]
    probes.append(error_probe(
        "cursor_flipped_character", copy.deepcopy(base["rows"]),
        fresh_request(base, flipped),
    ))
    probes.append(error_probe(
        "cursor_trailing_space", copy.deepcopy(base["rows"]),
        fresh_request(base, c_base + " "),
    ))

    probes.append(ok_probe(
        "cursor_reused_same_page", copy.deepcopy(base["rows"]),
        fresh_request(base, c_base),
    ))
    probes.append(ok_probe(
        "cursor_rows_reordered_same_page", list(reversed(copy.deepcopy(base["rows"]))),
        fresh_request(base, c_base),
    ))
    request = fresh_request(base, c_base)
    request["filters"] = {}
    probes.append(ok_probe(
        "cursor_empty_filters_equivalent", copy.deepcopy(base["rows"]), request))
    return probes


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
        workspace, {"mode": "scenarios", "scenarios": scenarios}, deadline, 8.0)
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
                    {"id": probe["id"], "rows": probe["rows"], "request": probe["request"]}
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
                            record, probe["expected_items"], probe["page_size"], True)
                    message = f"cursor probe {probe['id']}: {message}"
                checks.append(check(probe["id"], passed, message, kind))
    else:
        for probe_id, kind, _ in _PROBE_SPECS:
            checks.append(check(probe_id, False, f"cursor probe {probe_id}: {abort}", kind))

    steps_by_scenario = {}
    for scenario_id, page_index, check_id, kind in _HANDOFF_SPECS:
        steps_by_scenario.setdefault(scenario_id, []).append((page_index, check_id, kind))
    handoff_results = {}
    for scenario_id, steps in steps_by_scenario.items():
        case = scenario_map.get(scenario_id)
        cursor = _first_next_cursor(records_a.get(scenario_id)) if case is not None else None
        expected = _expected_pages(case["rows"], case["request"]) if case is not None else []
        highest = max(step[0] for step in steps)
        if abort is not None or case is None or cursor is None or highest >= len(expected):
            reason = abort or "no valid first-page next_cursor is available for the stateless handoff"
            for _, check_id, _ in steps:
                handoff_results[check_id] = (False, reason)
            continue
        failed_step = False
        for page_index, check_id, _ in steps:
            if failed_step:
                handoff_results[check_id] = (
                    False, "previous continuation page failed, so no valid next cursor is available")
                continue
            if abort is not None:
                handoff_results[check_id] = (False, abort)
                failed_step = True
                continue
            request = copy.deepcopy(case["request"])
            request.pop("cursor", None)
            request["cursor"] = cursor
            info_h = _run_batch(
                workspace,
                {"mode": "requests", "requests": [{
                    "id": check_id, "rows": copy.deepcopy(case["rows"]), "request": request,
                }]},
                deadline, 3.0,
            )
            records_h = info_h["records"]
            remember(records_h)
            if info_h["timed_out"]:
                abort = "candidate stateless-handoff calls timed out or exceeded the 15 second candidate budget"
                handoff_results[check_id] = (False, abort)
                failed_step = True
                continue
            if records_h.get("__fatal__") is not None:
                abort = "candidate import failed in stateless-handoff batch: " + str(
                    records_h["__fatal__"].get("error", "unknown error"))
                handoff_results[check_id] = (False, abort)
                failed_step = True
                continue
            record = records_h.get(check_id)
            passed, message = _check_ok_page(
                record, expected[page_index], case["request"]["page_size"], True)
            handoff_results[check_id] = (passed, message)
            if not passed:
                failed_step = True
                continue
            cursor = record.get("next_cursor")
            if not (isinstance(cursor, str) and cursor != ""):
                handoff_results[check_id] = (False, "expected a nonempty next_cursor")
                failed_step = True

    for _, _, check_id, kind in _HANDOFF_SPECS:
        passed, message = handoff_results.get(
            check_id, (False, "stateless continuation was not evaluated"))
        checks.append(check(check_id, passed, f"stateless handoff {check_id}: {message}", kind))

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
