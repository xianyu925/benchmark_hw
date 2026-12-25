"""Regression tests for code-006: isolated temporary repository copies only."""
import contextlib
import importlib.util
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import cli

SOURCE = cli.ROOT
TASK_ID = "code-006"

# A deliberately different correct implementation: a mutable account object with one
# handler method per event type, instead of the reference's linear replay loop.
ALT_LEDGER = r'''class LedgerError(Exception):
    pass


AMOUNT_TYPES = ("credit", "debit", "hold")
KINDS = AMOUNT_TYPES + ("capture", "release", "reversal")


def _text(value):
    return isinstance(value, str) and value != ""


def _require(condition, message):
    if not condition:
        raise LedgerError(message)


def _examined(event):
    _require(isinstance(event, dict), "event must be a dict")
    _require(all(key in event for key in ("event_id", "account", "seq", "type")),
             "missing common field")
    _require(_text(event["event_id"]) and _text(event["account"]), "bad identifier")
    _require(type(event["seq"]) is int and event["seq"] > 0, "bad seq")
    kind = event["type"]
    _require(isinstance(kind, str) and kind in KINDS, "bad type")
    if kind in AMOUNT_TYPES or kind == "capture":
        _require(type(event.get("amount")) is int and event["amount"] > 0, "bad amount")
    if kind == "reversal":
        _require(_text(event.get("reverses")), "bad reverses")
    if kind in ("capture", "release"):
        _require(_text(event.get("target")), "bad target")
    return event


class _LedgerState:
    def __init__(self):
        self.available = 0
        self.held = 0
        self.hold_left = {}
        self.hold_released = set()
        self.originals = {}
        self.refunded = set()

    def _reference_hold(self, event):
        target = event["target"]
        _require(target in self.hold_left, "target is not an earlier hold of this account")
        return target

    def apply(self, event):
        getattr(self, "_apply_" + event["type"])(event)
        _require(self.available >= 0 and self.held >= 0, "negative ledger state")

    def _apply_credit(self, event):
        self.available += event["amount"]
        self.originals[event["event_id"]] = ("credit", event["amount"])

    def _apply_debit(self, event):
        _require(self.available >= event["amount"], "debit exceeds available")
        self.available -= event["amount"]
        self.originals[event["event_id"]] = ("debit", event["amount"])

    def _apply_hold(self, event):
        _require(self.available >= event["amount"], "hold exceeds available")
        self.available -= event["amount"]
        self.held += event["amount"]
        self.hold_left[event["event_id"]] = event["amount"]

    def _apply_capture(self, event):
        target = self._reference_hold(event)
        _require(target not in self.hold_released, "hold was released")
        _require(self.hold_left[target] >= event["amount"], "capture exceeds hold remainder")
        self.hold_left[target] -= event["amount"]
        self.held -= event["amount"]

    def _apply_release(self, event):
        target = self._reference_hold(event)
        _require(target not in self.hold_released, "hold was already released")
        _require(self.hold_left[target] > 0, "nothing left to release")
        self.available += self.hold_left[target]
        self.held -= self.hold_left[target]
        self.hold_left[target] = 0
        self.hold_released.add(target)

    def _apply_reversal(self, event):
        target = event["reverses"]
        _require(target in self.originals, "reversal target is not an earlier credit or debit")
        _require(target not in self.refunded, "original was already reversed")
        kind, amount = self.originals[target]
        if kind == "credit":
            _require(self.available >= amount, "reversal would overdraw available")
            self.available -= amount
        else:
            self.available += amount
        self.refunded.add(target)


def rebuild(events):
    _require(isinstance(events, list), "events must be a list")
    chosen = {}
    for raw in events:
        event = _examined(raw)
        identity = event["event_id"]
        if identity in chosen:
            _require(chosen[identity] == event, "conflicting duplicate event_id")
        else:
            chosen[identity] = event

    grouped = {}
    for event in chosen.values():
        grouped.setdefault(event["account"], []).append(event)

    final = {}
    for account, rows in grouped.items():
        ordered = sorted(rows, key=lambda row: row["seq"])
        _require([row["seq"] for row in ordered] == list(range(1, len(ordered) + 1)),
                 "seq must be exactly 1..n")
        state = _LedgerState()
        for row in ordered:
            state.apply(row)
        final[account] = {"available": state.available, "held": state.held}
    return final
'''


def _mutated(*replacements):
    """Return ALT_LEDGER with targeted edits, failing loudly if an anchor moved."""
    text = ALT_LEDGER
    for old, new in replacements:
        if old not in text:
            raise AssertionError("mutation anchor missing: " + old[:80])
        text = text.replace(old, new, 1)
    return text


# Near-miss implementation: captures reduce the hold remainder but never leave held.
MUT_IGNORE_CAPTURE_HELD = _mutated((
    '        self.hold_left[target] -= event["amount"]\n'
    '        self.held -= event["amount"]\n',
    '        self.hold_left[target] -= event["amount"]\n',
))

# Near-miss implementation: capture credits the money back to available.
MUT_CAPTURE_REFUNDS_AVAILABLE = _mutated((
    '        self.hold_left[target] -= event["amount"]\n'
    '        self.held -= event["amount"]\n',
    '        self.hold_left[target] -= event["amount"]\n'
    '        self.held -= event["amount"]\n'
    '        self.available += event["amount"]\n',
))

# Near-miss implementation: a debit may consume held money once available runs out.
MUT_DEBIT_SPENDS_HELD = _mutated((
    '    def _apply_debit(self, event):\n'
    '        _require(self.available >= event["amount"], "debit exceeds available")\n'
    '        self.available -= event["amount"]\n'
    '        self.originals[event["event_id"]] = ("debit", event["amount"])\n',
    '    def _apply_debit(self, event):\n'
    '        _require(self.available + self.held >= event["amount"], "debit exceeds total")\n'
    '        from_available = min(self.available, event["amount"])\n'
    '        self.available -= from_available\n'
    '        self.held -= event["amount"] - from_available\n'
    '        self.originals[event["event_id"]] = ("debit", event["amount"])\n',
))

# Near-miss implementation: reversing a credit may consume held money.
MUT_REVERSAL_USES_HELD = _mutated((
    '        if kind == "credit":\n'
    '            _require(self.available >= amount, "reversal would overdraw available")\n'
    '            self.available -= amount\n'
    '        else:\n'
    '            self.available += amount\n',
    '        if kind == "credit":\n'
    '            _require(self.available + self.held >= amount, "reversal would overdraw total")\n'
    '            shortfall = max(0, amount - self.available)\n'
    '            self.held -= shortfall\n'
    '            self.available -= amount - shortfall\n'
    '        else:\n'
    '            self.available += amount\n',
))

# Near-miss implementation: release pays out the remainder but never clears the hold.
MUT_REPEATABLE_RELEASE = _mutated((
    '    def _apply_release(self, event):\n'
    '        target = self._reference_hold(event)\n'
    '        _require(target not in self.hold_released, "hold was already released")\n'
    '        _require(self.hold_left[target] > 0, "nothing left to release")\n'
    '        self.available += self.hold_left[target]\n'
    '        self.held -= self.hold_left[target]\n'
    '        self.hold_left[target] = 0\n'
    '        self.hold_released.add(target)\n',
    '    def _apply_release(self, event):\n'
    '        target = self._reference_hold(event)\n'
    '        _require(self.hold_left[target] > 0, "nothing left to release")\n'
    '        self.available += self.hold_left[target]\n',
))

# Near-miss implementation: credit events are also registered as capturable/releasable
# targets, and the non-negativity guard is relaxed so the bogus state is returned.
MUT_NON_HOLD_TARGETS = _mutated((
    '    def _apply_credit(self, event):\n'
    '        self.available += event["amount"]\n'
    '        self.originals[event["event_id"]] = ("credit", event["amount"])\n',
    '    def _apply_credit(self, event):\n'
    '        self.available += event["amount"]\n'
    '        self.hold_left[event["event_id"]] = event["amount"]\n'
    '        self.originals[event["event_id"]] = ("credit", event["amount"])\n',
), (
    '        _require(self.available >= 0 and self.held >= 0, "negative ledger state")\n',
    '        pass\n',
))

# Near-miss implementation: holds are registered as reversible originals too.
MUT_REVERSAL_OF_HOLD = _mutated((
    '        self.held += event["amount"]\n'
    '        self.hold_left[event["event_id"]] = event["amount"]\n',
    '        self.held += event["amount"]\n'
    '        self.hold_left[event["event_id"]] = event["amount"]\n'
    '        self.originals[event["event_id"]] = ("hold", event["amount"])\n',
))

# Near-miss implementation: correct results, but it stamps the caller's first event.
MUT_MUTATES_INPUT = _mutated((
    '        final[account] = {"available": state.available, "held": state.held}\n'
    '    return final\n',
    '        final[account] = {"available": state.available, "held": state.held}\n'
    '    if events and isinstance(events[0], dict):\n'
    '        events[0]["touched"] = True\n'
    '    return final\n',
))

STUB_EMPTY = "class LedgerError(Exception):\n    pass\n\ndef rebuild(events):\n    return {}\n"
STUB_WRONG_TYPE = "class LedgerError(Exception):\n    pass\n\ndef rebuild(events):\n    return []\n"
STUB_NESTED_WRONG_TYPE = (
    "class LedgerError(Exception):\n    pass\n\n"
    "def rebuild(events):\n    return {'a': {'available': 1, 'held': True}}\n"
)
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

    def assert_rejected_with(self, result, failing_ids):
        self.assert_rejected(result)
        failed = {item["id"] for item in result["checks"] if not item["passed"]}
        for check_id in failing_ids:
            self.assertIn(check_id, failed, (check_id, sorted(failed)[:20]))

    def load_verifier(self):
        path = self.root / "tasks" / "code" / TASK_ID / "verify.py"
        spec = importlib.util.spec_from_file_location("code006_verifier_in_test", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_00_generated_cases_agree_with_the_independent_oracle(self):
        verifier = self.load_verifier()
        fixed_valid = verifier._valid_cases()
        fixed_invalid = verifier._invalid_cases()
        random_valid, random_invalid = verifier._random_cases()
        trusted = json.loads(
            (self.root / "tasks" / "code" / TASK_ID / "input" / "data" / "events.json")
            .read_text(encoding="utf-8")
        )
        all_ids = [
            case["id"] for case in fixed_valid + fixed_invalid + random_valid + random_invalid
        ] + ["trusted_fixture"]
        self.assertEqual(len(all_ids), len(set(all_ids)))
        for case in fixed_valid + random_valid + [{"id": "trusted_fixture", "events": trusted}]:
            is_valid, detail = verifier._oracle(case["events"])
            self.assertTrue(is_valid, (case["id"], detail))
        for case in fixed_invalid + random_invalid:
            is_valid, detail = verifier._oracle(case["events"])
            self.assertFalse(is_valid, (case["id"], detail))
        valid_ids = {case["id"] for case in fixed_valid}
        invalid_ids = {case["id"] for case in fixed_invalid}
        for required in (
            "empty_events",
            "hold_full_capture",
            "hold_partial_captures_exhausted",
            "hold_partial_capture_then_release",
            "multi_hold_interleaved",
            "extra_keys_and_references_ignored",
        ):
            self.assertIn(required, valid_ids)
        for required in (
            "hold_exceeds_available",
            "debit_blocked_by_held",
            "reversal_credit_blocked_by_held",
            "capture_exceeds_remaining_after_partial",
            "capture_after_release",
            "release_twice",
            "release_after_full_capture",
            "capture_future_hold",
            "release_future_hold",
            "capture_cross_account",
            "release_cross_account",
            "reversal_targets_hold",
            "reversal_targets_capture",
            "capture_targets_credit",
            "release_targets_credit",
        ):
            self.assertIn(required, invalid_ids)

    def test_01_reference_passes(self):
        run = self.reference_run()
        result = cli.read_json(run / "result.json")
        self.assertEqual(result["checker_status"], "ok")
        self.assertTrue(result["checker_success"])
        self.assertTrue(any(item["kind"] == "goal" for item in result["checks"]))
        self.assertTrue(any(item["kind"] == "constraint" for item in result["checks"]))

    def test_02_independent_handler_object_solution_passes(self):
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
            ("returns_bool_in_state", STUB_NESTED_WRONG_TYPE),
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

    def test_07_capture_and_release_value_transfers_are_checked(self):
        cases = (
            (
                "capture_leaves_held_untouched",
                MUT_IGNORE_CAPTURE_HELD,
                ("ledger_hold_full_capture", "ledger_hold_partial_captures_exhausted",
                 "ledger_multi_hold_interleaved"),
            ),
            (
                "capture_refunds_available",
                MUT_CAPTURE_REFUNDS_AVAILABLE,
                ("ledger_hold_full_capture", "ledger_hold_partial_capture_then_release"),
            ),
            (
                "release_is_repeatable",
                MUT_REPEATABLE_RELEASE,
                ("ledger_hold_partial_capture_then_release", "reject_release_twice",
                 "reject_release_twice_after_partial_capture"),
            ),
        )
        for name, source, failing_ids in cases:
            with self.subTest(mutant=name):
                self.assert_rejected_with(self.evaluate_candidate({"ledger.py": source}),
                                          failing_ids)

    def test_08_held_money_is_not_available_money(self):
        cases = (
            (
                "debit_spends_held",
                MUT_DEBIT_SPENDS_HELD,
                ("reject_debit_blocked_by_held", "reject_debit_after_hold_exceeds_available"),
            ),
            (
                "credit_reversal_spends_held",
                MUT_REVERSAL_USES_HELD,
                ("reject_reversal_credit_blocked_by_held",
                 "reject_reversal_credit_blocked_by_held_exactly"),
            ),
        )
        for name, source, failing_ids in cases:
            with self.subTest(mutant=name):
                self.assert_rejected_with(self.evaluate_candidate({"ledger.py": source}),
                                          failing_ids)

    def test_09_reference_target_type_mutants_are_rejected(self):
        cases = (
            (
                "credits_treated_as_capturable_holds",
                MUT_NON_HOLD_TARGETS,
                ("reject_capture_targets_credit", "reject_release_targets_credit"),
            ),
            (
                "hold_can_be_reversed",
                MUT_REVERSAL_OF_HOLD,
                ("reject_reversal_targets_hold",),
            ),
        )
        for name, source, failing_ids in cases:
            with self.subTest(mutant=name):
                self.assert_rejected_with(self.evaluate_candidate({"ledger.py": source}),
                                          failing_ids)

    def test_10_input_mutation_is_rejected(self):
        self.assert_rejected_with(
            self.evaluate_candidate({"ledger.py": MUT_MUTATES_INPUT}),
            ("arguments_not_mutated",),
        )


if __name__ == "__main__":
    unittest.main()
