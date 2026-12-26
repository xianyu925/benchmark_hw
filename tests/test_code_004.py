"""Regression tests for code-004. All runs happen in isolated temporary copies."""
import contextlib
import importlib.util
import io
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import cli

SOURCE = Path(__file__).resolve().parents[1]
TASK_ID = "code-004"

ALT_WEBHOOKS = '''"""Alternative single-module webhook verifier used only by regression tests."""
import hashlib
import heapq
import hmac
import re

_DIGITS = re.compile(r"[0-9]+")
_SEGMENT = re.compile(r"v1=([0-9a-fA-F]{64})")
_MAX_KEYS = 3
_CACHE_STATES = {}


def _is_time(value):
    return type(value) is not bool and isinstance(value, (int, float))


def _remember(nonces, nonce, now, tolerance):
    key = id(nonces)
    entry = _CACHE_STATES.get(key)
    if entry is None or entry[0] is not nonces or entry[2] != len(nonces):
        heap = [(value, name) for name, value in nonces.items() if _is_time(value)]
        heapq.heapify(heap)
        entry = [nonces, heap, len(nonces)]
        _CACHE_STATES[key] = entry
    heap = entry[1]
    limit = now - 2 * tolerance
    while heap and heap[0][0] < limit:
        stored, name = heapq.heappop(heap)
        if name not in nonces:
            continue
        current = nonces[name]
        if not _is_time(current):
            continue
        if now - current > 2 * tolerance:
            del nonces[name]
        elif current != stored:
            heapq.heappush(heap, (current, name))
    nonces[nonce] = now
    heapq.heappush(heap, (now, nonce))
    entry[2] = len(nonces)


def _lookup(headers, wanted):
    for name, value in headers.items():
        if isinstance(name, str) and name.lower() == wanted:
            return True, value
    return False, None


def _keys(secret):
    if isinstance(secret, (bytes, bytearray)):
        items = [secret]
    elif isinstance(secret, (list, tuple)):
        if not 1 <= len(secret) <= _MAX_KEYS:
            return None
        items = list(secret)
    else:
        return None
    keys = []
    for item in items:
        if not isinstance(item, (bytes, bytearray)) or not item:
            return None
        keys.append(bytes(item))
    return keys


def _segments(text):
    if not isinstance(text, str) or not text:
        return None
    digests = []
    for piece in text.split(","):
        match = _SEGMENT.fullmatch(piece)
        if match is None:
            return None
        digests.append(match.group(1).lower())
    return digests


def verify(headers, raw_body, secret, now, nonces, tolerance=300):
    if not isinstance(headers, dict) or not isinstance(nonces, dict):
        return False
    if type(now) is not int or type(tolerance) is not int or tolerance < 0:
        return False
    keys = _keys(secret)
    if keys is None:
        return False
    if not isinstance(raw_body, (bytes, bytearray)):
        return False
    found_signature, signature = _lookup(headers, "x-signature")
    found_timestamp, stamp_text = _lookup(headers, "x-timestamp")
    found_nonce, nonce = _lookup(headers, "x-nonce")
    if not (found_signature and found_timestamp and found_nonce):
        return False
    if not isinstance(signature, str) or not isinstance(stamp_text, str) or not isinstance(nonce, str):
        return False
    if _DIGITS.fullmatch(stamp_text) is None:
        return False
    segments = _segments(signature)
    if segments is None:
        return False
    try:
        stamp = int(stamp_text)
    except ValueError:
        return False
    if abs(now - stamp) > tolerance:
        return False
    message = stamp_text.encode("ascii") + b"." + bytes(raw_body)
    digests = [hmac.new(key, message, hashlib.sha256).hexdigest() for key in keys]
    if not any(hmac.compare_digest(segment, digest) for segment in segments for digest in digests):
        return False
    if not nonce.strip():
        return False
    if nonce in nonces:
        stored = nonces[nonce]
        if type(stored) is bool or not isinstance(stored, (int, float)) or now - stored <= 2 * tolerance:
            return False
    _remember(nonces, nonce, now, tolerance)
    return True
'''

PREMATURE_TAIL_OLD = (
    "    provided_hexes = signature_segments(signature_value)\n"
    "    if provided_hexes is None:\n"
    "        return False\n"
    "    matched = False\n"
    "    for provided_hex in provided_hexes:\n"
    "        for key in keys:\n"
    "            expected_hex = compute_hex(timestamp_text, raw_body, key)\n"
    "            if hmac.compare_digest(provided_hex, expected_hex):\n"
    "                matched = True\n"
    "    if not matched:\n"
    "        return False\n"
    "    if not isinstance(nonce, str) or not nonce.strip():\n"
    "        return False\n"
    "    if is_active(nonces, nonce, now, tolerance):\n"
    "        return False\n"
    "    remember(nonces, nonce, now, tolerance)\n"
    "    return True"
)
PREMATURE_TAIL_NEW = (
    "    if not isinstance(nonce, str) or not nonce.strip():\n"
    "        return False\n"
    "    if is_active(nonces, nonce, now, tolerance):\n"
    "        return False\n"
    "    remember(nonces, nonce, now, tolerance)\n"
    "    provided_hexes = signature_segments(signature_value)\n"
    "    if provided_hexes is None:\n"
    "        return False\n"
    "    matched = False\n"
    "    for provided_hex in provided_hexes:\n"
    "        for key in keys:\n"
    "            expected_hex = compute_hex(timestamp_text, raw_body, key)\n"
    "            if hmac.compare_digest(provided_hex, expected_hex):\n"
    "                matched = True\n"
    "    if not matched:\n"
    "        return False\n"
    "    return True"
)


def _quiet(function, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return function(*args, **kwargs)


def _load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Code004Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="verifyflow-code004-")
        cls.root = Path(cls.temporary.name)
        shutil.copytree(SOURCE / "bench", cls.root / "bench",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copytree(SOURCE / "tasks" / "code" / TASK_ID, cls.root / "tasks" / "code" / TASK_ID,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        cls.root_patch = patch.object(cli, "ROOT", cls.root)
        cls.root_patch.start()
        success, cls.reference_run = _quiet(cli.execute_run, TASK_ID, "reference")
        cls.reference_success = success

    @classmethod
    def tearDownClass(cls):
        cls.root_patch.stop()
        cls.temporary.cleanup()

    # ------------------------------------------------------------------ helpers
    def task_dir(self):
        return self.root / "tasks" / "code" / TASK_ID

    def fresh_reference(self):
        run = cli.prepare(TASK_ID)
        shutil.rmtree(run / "workspace")
        shutil.copytree(self.reference_run / "workspace", run / "workspace")
        return run

    def write_source(self, run, name, text):
        (run / "workspace" / name).write_text(text, encoding="utf-8")

    def patch_source(self, run, name, old, new):
        path = run / "workspace" / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text, f"fixture text not found in {name}")
        path.write_text(text.replace(old, new), encoding="utf-8")

    def evaluate(self, run):
        return _quiet(cli.evaluate, run)

    def assert_rejected(self, result):
        self.assertEqual(result["checker_status"], "ok", result.get("error"))
        self.assertFalse(result["checker_success"], "counterexample was accepted")
        self.assertTrue(result["checks"])
        self.assertTrue(any(c["kind"] == "goal" for c in result["checks"]))
        for item in result["checks"]:
            self.assertIn(item["kind"], ("goal", "constraint"))
            self.assertIsInstance(item["passed"], bool)

    def check_by_id(self, result, check_id):
        return next(c for c in result["checks"] if c["id"] == check_id)

    # -------------------------------------------------------------------- tests
    def test_01_metadata_validate_and_reference(self):
        meta = cli.read_json(self.task_dir() / "task.json")
        self.assertEqual(meta["schema_version"], 1)
        self.assertEqual(meta["id"], TASK_ID)
        self.assertEqual(meta["category"], "code")
        self.assertEqual(meta["owner"], "A")
        self.assertEqual(meta["status"], "ready")
        self.assertEqual(meta["tool_profile"], "filesystem_terminal")
        self.assertEqual(meta["agent_budget_seconds"], 600)
        self.assertTrue(meta["title"].strip())
        self.assertNotIn("TODO", meta["title"])
        self.assertIsInstance(meta["capabilities"], list)
        self.assertTrue(meta["capabilities"])
        self.assertEqual(len(meta["capabilities"]), len(set(meta["capabilities"])))
        self.assertTrue(all(isinstance(c, str) and c.strip() for c in meta["capabilities"]))
        self.assertTrue(_quiet(cli.validate))
        self.assertTrue(self.reference_success, "reference solve failed")
        result = cli.read_json(self.reference_run / "result.json")
        self.assertEqual(result["checker_status"], "ok")
        self.assertTrue(result["checker_success"])
        self.assertTrue(any(c["kind"] == "goal" for c in result["checks"]))
        self.assertTrue(any(c["kind"] == "constraint" for c in result["checks"]))
        self.assertTrue(self.check_by_id(result, "protected_input")["passed"])
        self.assertTrue(self.check_by_id(result, "constant_time_source")["passed"])

    def test_02_alternative_monolithic_solution_is_accepted(self):
        run = cli.prepare(TASK_ID)
        self.write_source(run, "webhooks.py", ALT_WEBHOOKS)
        result = self.evaluate(run)
        self.assertEqual(result["checker_status"], "ok", result.get("error"))
        self.assertTrue(result["checker_success"],
                        [c for c in result["checks"] if not c["passed"]])

    def test_03_counterexample_signature_bypass_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "webhooks.py",
            "            if hmac.compare_digest(provided_hex, expected_hex):\n"
            "                matched = True\n",
            "            if True:\n"
            "                matched = True\n",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "signature_forgery")["passed"])

    def test_04_counterexample_exclusive_window_boundary_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "replay.py",
            "return abs(now - timestamp) <= tolerance",
            "return abs(now - timestamp) < tolerance",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "timestamp_window")["passed"])
        self.assertFalse(self.check_by_id(result, "valid_signatures")["passed"])

    def test_05_counterexample_replay_not_blocked_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "webhooks.py",
            "    if is_active(nonces, nonce, now, tolerance):\n        return False",
            "    if False:\n        return False",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "nonce_replay")["passed"])
        self.assertFalse(self.check_by_id(result, "state_transitions")["passed"])

    def test_06_counterexample_premature_nonce_recording_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(run, "webhooks.py", PREMATURE_TAIL_OLD, PREMATURE_TAIL_NEW)
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "state_transitions")["passed"])
        self.assertFalse(self.check_by_id(result, "nonce_replay")["passed"])

    def test_07_counterexample_non_constant_time_comparison_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "webhooks.py",
            "if hmac.compare_digest(provided_hex, expected_hex):",
            "if provided_hex == expected_hex:",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        failing = [c["id"] for c in result["checks"] if not c["passed"]]
        self.assertEqual(failing, ["constant_time_source"])
        self.assertFalse(self.check_by_id(result, "constant_time_source")["passed"])

    def test_08_missing_or_broken_candidate_is_a_normal_failure(self):
        variants = {
            "untouched_input": None,
            "missing_webhooks": "__missing__",
            "syntax_error": "def verify(headers, raw_body, secret, now, nonces, tolerance=300)\n    return True\n",
            "import_raises": "raise RuntimeError('broken import')\n",
            "verify_raises": "def verify(*arguments, **keywords):\n    raise ValueError('broken verify')\n",
            "returns_none": "def verify(*arguments, **keywords):\n    return None\n",
            "always_true": "def verify(*arguments, **keywords):\n    return True\n",
        }
        for name, source in variants.items():
            with self.subTest(variant=name):
                run = cli.prepare(TASK_ID) if source is None else self.fresh_reference()
                if source == "__missing__":
                    (run / "workspace" / "webhooks.py").unlink()
                elif source is not None:
                    self.write_source(run, "webhooks.py", source)
                result = self.evaluate(run)
                self.assert_rejected(result)
                self.assertFalse(any(c["passed"] for c in result["checks"] if c["kind"] == "goal"))

    def test_09_nonterminating_candidate_times_out_without_checker_crash(self):
        module = _load_module(self.task_dir() / "verify.py", "verify_code004_timeout")
        with tempfile.TemporaryDirectory(prefix="verifyflow-code004-timeout-") as tmp:
            workspace = Path(tmp) / "workspace"
            shutil.copytree(self.reference_run / "workspace", workspace)
            (workspace / "webhooks.py").write_text("while True:\n    pass\n", encoding="utf-8")
            previous = module.TIMEOUT_SECONDS
            module.TIMEOUT_SECONDS = 1
            started = time.monotonic()
            try:
                checks = module.evaluate(workspace, self.task_dir())
            finally:
                module.TIMEOUT_SECONDS = previous
            elapsed = time.monotonic() - started
        self.assertTrue(checks)
        goals = [c for c in checks if c["kind"] == "goal"]
        self.assertTrue(goals)
        self.assertTrue(all(not c["passed"] for c in goals))
        self.assertTrue(any("未在" in c["message"] for c in goals))
        self.assertLess(elapsed, 8.0)

    def test_10_protected_public_samples_tampering_is_rejected(self):
        run = self.fresh_reference()
        path = run / "workspace" / "sample_webhooks.json"
        path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "protected_input")["passed"])
        self.assertTrue(self.check_by_id(result, "valid_signatures")["passed"])

    def test_11_only_first_signature_segment_checked_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "webhooks.py",
            "    for provided_hex in provided_hexes:\n",
            "    for provided_hex in provided_hexes[:1]:\n",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "valid_signatures")["passed"])
        self.assertTrue(self.check_by_id(result, "signature_forgery")["passed"])

    def test_12_secret_rotation_list_ignored_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "signing.py",
            "    elif isinstance(secret, (list, tuple)):\n"
            "        if not 1 <= len(secret) <= MAX_SECRET_KEYS:\n"
            "            return None\n"
            "        candidates = list(secret)\n",
            "    elif isinstance(secret, (list, tuple)):\n"
            "        return None\n",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "valid_signatures")["passed"])
        self.assertTrue(self.check_by_id(result, "types_and_errors")["passed"])

    def test_13_whitespace_around_segments_allowed_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "signing.py",
            "        candidate = part[len(PREFIX):]\n",
            "        candidate = part[len(PREFIX):].strip()\n",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "signature_forgery")["passed"])
        self.assertTrue(self.check_by_id(result, "valid_signatures")["passed"])

    def test_14_empty_key_in_rotation_list_accepted_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "signing.py",
            "        if not isinstance(candidate, (bytes, bytearray)) or len(candidate) == 0:\n",
            "        if not isinstance(candidate, (bytes, bytearray)):\n",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "types_and_errors")["passed"])
        self.assertTrue(self.check_by_id(result, "valid_signatures")["passed"])

    def test_15_more_than_three_keys_accepted_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "signing.py",
            "        if not 1 <= len(secret) <= MAX_SECRET_KEYS:\n",
            "        if not 1 <= len(secret):\n",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "types_and_errors")["passed"])
        self.assertTrue(self.check_by_id(result, "valid_signatures")["passed"])

    def test_16_invalid_segment_skipped_instead_of_rejecting_is_rejected(self):
        run = self.fresh_reference()
        self.patch_source(
            run, "signing.py",
            "    for part in parts:\n"
            "        if not part.startswith(PREFIX):\n"
            "            return None\n"
            "        candidate = part[len(PREFIX):]\n"
            "        if len(candidate) != 64:\n"
            "            return None\n"
            "        if any(character not in HEX_DIGITS for character in candidate):\n"
            "            return None\n"
            "        digests.append(candidate.lower())\n",
            "    for part in parts:\n"
            "        if not part.startswith(PREFIX):\n"
            "            continue\n"
            "        candidate = part[len(PREFIX):]\n"
            "        if len(candidate) != 64:\n"
            "            continue\n"
            "        if any(character not in HEX_DIGITS for character in candidate):\n"
            "            continue\n"
            "        digests.append(candidate.lower())\n",
        )
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "signature_forgery")["passed"])
        self.assertTrue(self.check_by_id(result, "valid_signatures")["passed"])


    def test_17_linear_nonce_cleanup_fails_scale_reuse(self):
        run = self.fresh_reference()
        path = run / "workspace" / "replay.py"
        text = path.read_text(encoding="utf-8")
        marker = 'def remember(nonces, nonce, now, tolerance):'
        assert marker in text
        head = text[:text.index(marker)]
        naive = (
            "def remember(nonces, nonce, now, tolerance):\n"
            "    for key in list(nonces):\n"
            "        accepted_at = nonces[key]\n"
            "        if type(accepted_at) is bool or not isinstance(accepted_at, (int, float)):\n"
            "            continue\n"
            "        if now - accepted_at > 2 * tolerance:\n"
            "            del nonces[key]\n"
            "    nonces[nonce] = now\n"
        )
        path.write_text(head + naive, encoding="utf-8")
        result = self.evaluate(run)
        self.assert_rejected(result)
        self.assertFalse(self.check_by_id(result, "nonce_cleanup_scale")["passed"])


if __name__ == "__main__":
    unittest.main()
