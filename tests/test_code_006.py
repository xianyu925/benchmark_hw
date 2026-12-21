"""Regression tests for code-006: isolated temporary repository copies only."""
import contextlib
import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import cli

SOURCE = cli.ROOT
TASK_ID = "code-006"

ALT_LEDGER = r'''class LedgerError(Exception):
    pass


def _bad(message):
    raise LedgerError(message)


def _checked_event(event):
    if not isinstance(event, dict):
        _bad("an event must be a dict")
    for key in ("event_id", "account", "seq", "type"):
        if key not in event:
            _bad("missing event field: " + key)
    event_id = event["event_id"]
    account = event["account"]
    seq = event["seq"]
    kind = event["type"]
    if not isinstance(event_id, str) or not event_id:
        _bad("bad event_id")
    if not isinstance(account, str) or not account:
        _bad("bad account")
    if type(seq) is not int or seq < 1:
        _bad("bad seq")
    if kind not in ("credit", "debit", "reversal"):
        _bad("bad type")
    if kind == "reversal":
        target = event.get("reverses")
        if not isinstance(target, str) or not target:
            _bad("bad reverses")
    else:
        amount = event.get("amount")
        if type(amount) is not int or amount <= 0:
            _bad("bad amount")
    return event


def rebuild(events):
    if not isinstance(events, list):
        _bad("events must be a list")
    by_id = {}
    for raw in events:
        event = _checked_event(raw)
        event_id = event["event_id"]
        if event_id in by_id and by_id[event_id] != event:
            _bad("conflicting duplicate event_id")
        by_id.setdefault(event_id, event)

    accounts = {}
    for event in by_id.values():
        accounts.setdefault(event["account"], []).append(event)

    result = {}
    for account, items in accounts.items():
        seqs = {item["seq"] for item in items}
        if seqs != set(range(1, len(items) + 1)):
            _bad("sequence is not exactly 1..n")
        ordered = sorted(items, key=lambda item: item["seq"])
        original_by_id = {item["event_id"]: item for item in ordered}
        reversed_ids = set()
        balance = 0
        for event in ordered:
            kind = event["type"]
            if kind in ("credit", "debit"):
                delta = event["amount"] if kind == "credit" else -event["amount"]
            else:
                original = original_by_id.get(event["reverses"])
                if original is None or original["type"] == "reversal":
                    _bad("reversal target is missing, cross-account, or not a payment")
                if original["seq"] >= event["seq"]:
                    _bad("reversal does not follow its original")
                if original["event_id"] in reversed_ids:
                    _bad("original event is reversed twice")
                reversed_ids.add(original["event_id"])
                delta = (
                    original["amount"] if original["type"] == "debit" else -original["amount"]
                )
            balance += delta
            if balance < 0:
                _bad("balance would become negative")
        result[account] = balance
    return result
'''

STUB_EMPTY = "class LedgerError(Exception):\n    pass\n\ndef rebuild(events):\n    return {}\n"
STUB_WRONG_TYPE = "class LedgerError(Exception):\n    pass\n\ndef rebuild(events):\n    return []\n"
STUB_RAISES = (
    "class LedgerError(Exception):\n    pass\n\n"
    "def rebuild(events):\n    raise RuntimeError('boom')\n"
)
SYNTAX_ERROR = "class LedgerError(Exception):\n    pass\n\ndef rebuild(events)\n    return {}\n"
HANG = (
    "class LedgerError(Exception):\n    pass\n\n"
    "import time\n\ndef rebuild(events):\n    while True:\n        time.sleep(0.1)\n"
)


class Code006Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="verifyflow-code006-")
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

    def test_02_independent_validation_replay_solution_passes(self):
        result = self.evaluate_candidate({"ledger.py": ALT_LEDGER})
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
                self.assert_rejected(self.evaluate_candidate({"ledger.py": source}))

    def test_05_broken_candidates_do_not_crash_checker(self):
        with self.subTest(candidate="syntax_error"):
            self.assert_rejected(self.evaluate_candidate({"ledger.py": SYNTAX_ERROR}))
        with self.subTest(candidate="missing_file"):
            self.assert_rejected(self.evaluate_candidate(remove=("ledger.py",)))
        with self.subTest(candidate="timeout"):
            self.assert_rejected(self.evaluate_candidate({"ledger.py": HANG}))

    def test_06_protected_sample_data_is_checked_against_trusted_input(self):
        run = self.reference_run()
        path = run / "workspace" / "data" / "events.json"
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
