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

ALT_QUERY = r'''import base64
import hashlib
import json
import zlib

_SALT = b"alt-code007-stable-pages-v1"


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
    try:
        blob = json.dumps(
            document, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
    except (TypeError, ValueError):
        _fail("rows must be JSON-compatible")
    return hashlib.sha256(blob).hexdigest()


def _encode(query_hash, last_id):
    payload = json.dumps(
        {"h": query_hash, "l": last_id}, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    mac = hashlib.sha256(_SALT + payload).digest()
    token = payload + b"/" + mac
    return base64.urlsafe_b64encode(zlib.compress(token, 9)).decode("ascii").rstrip("=")


def _decode(cursor):
    try:
        encoded = cursor.encode("ascii")
        compressed = base64.b64decode(
            encoded + b"=" * ((-len(encoded)) % 4), altchars=b"-_", validate=True
        )
        if base64.urlsafe_b64encode(compressed).decode("ascii").rstrip("=") != cursor:
            _fail("non-canonical cursor encoding")
        decompressor = zlib.decompressobj()
        token = decompressor.decompress(compressed) + decompressor.flush()
        if not decompressor.eof or decompressor.unused_data or decompressor.unconsumed_tail:
            _fail("trailing data after the compressed cursor")
        if len(token) < 35 or token[-33:-32] != b"/":
            _fail("corrupt cursor envelope")
        payload, mac = token[:-33], token[-32:]
        if hashlib.sha256(_SALT + payload).digest() != mac:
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
    # Stable sorts from the least significant key to the most significant key.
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
        passed, run = self.quietly(cli.execute_run, TASK_ID, "reference")
        self.assertTrue(passed, cli.read_json(run / "result.json"))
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

    def test_01_reference_passes(self):
        run = self.reference_run()
        result = cli.read_json(run / "result.json")
        self.assertEqual(result["checker_status"], "ok")
        self.assertTrue(result["checker_success"])
        self.assertTrue(any(item["kind"] == "goal" for item in result["checks"]))
        self.assertTrue(any(item["kind"] == "constraint" for item in result["checks"]))

    def test_02_independent_stable_sort_and_id_position_solution_passes(self):
        result = self.evaluate_candidate({"query.py": ALT_QUERY})
        self.assertEqual(result["checker_status"], "ok", result)
        self.assertTrue(result["checker_success"], result)

    def test_03_initial_buggy_code_is_rejected(self):
        result = self.assert_rejected(self.evaluate_candidate())
        self.assertFalse(all(item["passed"] for item in result["checks"]
                             if item["kind"] == "goal"))

    def test_04_wrong_and_missing_outputs_are_normal_failures(self):
        for name, source in (
            ("returns_empty", STUB_EMPTY),
            ("returns_wrong_type", STUB_WRONG_TYPE),
            ("raises_runtime_error", STUB_RAISES),
        ):
            with self.subTest(candidate=name):
                self.assert_rejected(self.evaluate_candidate({"query.py": source}))

    def test_05_broken_candidates_do_not_crash_checker(self):
        with self.subTest(candidate="syntax_error"):
            self.assert_rejected(self.evaluate_candidate({"query.py": SYNTAX_ERROR}))
        with self.subTest(candidate="missing_file"):
            self.assert_rejected(self.evaluate_candidate(remove=("query.py",)))
        with self.subTest(candidate="timeout"):
            self.assert_rejected(self.evaluate_candidate({"query.py": HANG}))

    def test_06_protected_sample_data_is_checked_against_trusted_input(self):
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


if __name__ == "__main__":
    unittest.main()
