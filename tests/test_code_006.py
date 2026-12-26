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

# v2 reference-quality implementation without `at` / automatic expiry, kept as a
# regression candidate: treating the new fields as extra keys must now be rejected.
V2_LEDGER = r'''class LedgerError(Exception):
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

# Independent correct v3 implementation: one handler method per event type, a mutable
# account object, and a min-heap of deadlines (the reference scans its hold table).
ALT_LEDGER = r'''import heapq


class LedgerError(Exception):
    pass


AMOUNT_TYPES = ("credit", "debit", "hold")
KINDS = AMOUNT_TYPES + ("capture", "release", "reversal", "extend")


def _text(value):
    return isinstance(value, str) and value != ""


def _require(condition, message):
    if not condition:
        raise LedgerError(message)


def _examined(event):
    _require(isinstance(event, dict), "event must be a dict")
    _require(all(key in event for key in ("event_id", "account", "seq", "type", "at")),
             "missing common field")
    _require(_text(event["event_id"]) and _text(event["account"]), "bad identifier")
    _require(type(event["seq"]) is int and event["seq"] > 0, "bad seq")
    _require(type(event["at"]) is int and event["at"] >= 0, "bad at")
    kind = event["type"]
    _require(isinstance(kind, str) and kind in KINDS, "bad type")
    if kind in AMOUNT_TYPES or kind == "capture":
        _require(type(event.get("amount")) is int and event["amount"] > 0, "bad amount")
    if kind == "reversal":
        _require(_text(event.get("reverses")), "bad reverses")
    if kind in ("capture", "release", "extend"):
        _require(_text(event.get("target")), "bad target")
    if kind == "hold" and "expires_at" in event:
        deadline = event["expires_at"]
        _require(type(deadline) is int and deadline >= 0 and deadline > event["at"],
                 "bad expires_at")
    if kind == "extend":
        deadline = event.get("expires_at")
        _require(type(deadline) is int and deadline >= 0 and deadline > event["at"],
                 "bad expires_at")
    return event


class _LedgerState:
    def __init__(self):
        self.available = 0
        self.held = 0
        self.hold_left = {}
        self.hold_released = set()
        self.hold_expired = set()
        self.hold_deadline = {}
        self.deadlines = []
        self.originals = {}
        self.refunded = set()

    def _reference_hold(self, event):
        target = event["target"]
        _require(target in self.hold_left, "target is not an earlier hold of this account")
        return target

    def _advance_to(self, moment):
        while self.deadlines and self.deadlines[0][0] <= moment:
            deadline, _, target = heapq.heappop(self.deadlines)
            if target in self.hold_released or target in self.hold_expired:
                continue
            if self.hold_deadline.get(target) != deadline:
                continue
            self.hold_expired.add(target)
            self.available += self.hold_left[target]
            self.held -= self.hold_left[target]
            self.hold_left[target] = 0

    def apply(self, event):
        self._advance_to(event["at"])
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
        if "expires_at" in event:
            self.hold_deadline[event["event_id"]] = event["expires_at"]
            heapq.heappush(self.deadlines, (event["expires_at"], event["seq"], event["event_id"]))

    def _apply_extend(self, event):
        target = self._reference_hold(event)
        _require(target not in self.hold_released, "hold was released")
        _require(target not in self.hold_expired, "hold has expired")
        _require(target in self.hold_deadline, "hold never expires")
        _require(event["expires_at"] > self.hold_deadline[target],
                 "extend must move the deadline later")
        self.hold_deadline[target] = event["expires_at"]
        heapq.heappush(self.deadlines, (event["expires_at"], event["seq"], target))

    def _apply_capture(self, event):
        target = self._reference_hold(event)
        _require(target not in self.hold_released, "hold was released")
        _require(target not in self.hold_expired, "hold has expired")
        _require(self.hold_left[target] >= event["amount"], "capture exceeds hold remainder")
        self.hold_left[target] -= event["amount"]
        self.held -= event["amount"]

    def _apply_release(self, event):
        target = self._reference_hold(event)
        _require(target not in self.hold_released, "hold was already released")
        _require(target not in self.hold_expired, "hold has expired")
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
        _require(all(ordered[index]["at"] <= ordered[index + 1]["at"]
                     for index in range(len(ordered) - 1)),
                 "at must be non-decreasing in seq order")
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


# ---- v2 near-misses (must still be rejected by the extended verifier) --------
MUT_IGNORE_CAPTURE_HELD = _mutated((
    '        self.hold_left[target] -= event["amount"]\n'
    '        self.held -= event["amount"]\n',
    '        self.hold_left[target] -= event["amount"]\n',
))

MUT_CAPTURE_REFUNDS_AVAILABLE = _mutated((
    '        self.hold_left[target] -= event["amount"]\n'
    '        self.held -= event["amount"]\n',
    '        self.hold_left[target] -= event["amount"]\n'
    '        self.held -= event["amount"]\n'
    '        self.available += event["amount"]\n',
))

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

# release pays the remainder out but never clears the hold, so it can repeat.
MUT_REPEATABLE_RELEASE = _mutated((
    '    def _apply_release(self, event):\n'
    '        target = self._reference_hold(event)\n'
    '        _require(target not in self.hold_released, "hold was already released")\n'
    '        _require(target not in self.hold_expired, "hold has expired")\n'
    '        _require(self.hold_left[target] > 0, "nothing left to release")\n'
    '        self.available += self.hold_left[target]\n'
    '        self.held -= self.hold_left[target]\n'
    '        self.hold_left[target] = 0\n'
    '        self.hold_released.add(target)\n',
    '    def _apply_release(self, event):\n'
    '        target = self._reference_hold(event)\n'
    '        _require(target not in self.hold_released, "hold was already released")\n'
    '        _require(target not in self.hold_expired, "hold has expired")\n'
    '        _require(self.hold_left[target] > 0, "nothing left to release")\n'
    '        self.available += self.hold_left[target]\n',
))

# credit events are registered as capturable/releasable targets and the non-negativity
# guard is relaxed so the bogus state is returned instead of being rejected.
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

MUT_REVERSAL_OF_HOLD = _mutated((
    '        self.held += event["amount"]\n'
    '        self.hold_left[event["event_id"]] = event["amount"]\n',
    '        self.held += event["amount"]\n'
    '        self.hold_left[event["event_id"]] = event["amount"]\n'
    '        self.originals[event["event_id"]] = ("hold", event["amount"])\n',
))

# Correct results, but it stamps the caller's first event.
MUT_MUTATES_INPUT = _mutated((
    '        final[account] = {"available": state.available, "held": state.held}\n'
    '    return final\n',
    '        final[account] = {"available": state.available, "held": state.held}\n'
    '    if events and isinstance(events[0], dict):\n'
    '        events[0]["touched"] = True\n'
    '    return final\n',
))

# ---- v3 expiry near-misses ----------------------------------------------------
MUT_EXPIRY_BOUNDARY_STRICT_LT = _mutated((
    '        while self.deadlines and self.deadlines[0][0] <= moment:\n',
    '        while self.deadlines and self.deadlines[0][0] < moment:\n',
))

MUT_EXPIRY_WITHOUT_REFUND = _mutated((
    '            self.hold_expired.add(target)\n'
    '            self.available += self.hold_left[target]\n'
    '            self.held -= self.hold_left[target]\n'
    '            self.hold_left[target] = 0\n',
    '            self.hold_expired.add(target)\n'
    '            self.hold_left[target] = 0\n',
))

MUT_EXPIRED_STILL_CAPTURABLE = _mutated((
    '            self.hold_expired.add(target)\n'
    '            self.available += self.hold_left[target]\n'
    '            self.held -= self.hold_left[target]\n'
    '            self.hold_left[target] = 0\n',
    '            self.hold_expired.add(target)\n'
    '            self.available += self.hold_left[target]\n'
    '            self.held -= self.hold_left[target]\n',
), (
    '        _require(target not in self.hold_released, "hold was released")\n'
    '        _require(target not in self.hold_expired, "hold has expired")\n'
    '        _require(self.hold_left[target] >= event["amount"], "capture exceeds hold remainder")\n',
    '        _require(target not in self.hold_released, "hold was released")\n'
    '        _require(self.hold_left[target] >= event["amount"], "capture exceeds hold remainder")\n',
), (
    '        _require(self.available >= 0 and self.held >= 0, "negative ledger state")\n',
    '        pass\n',
))

MUT_ONLY_ONE_EXPIRY_PER_EVENT = _mutated((
    '        while self.deadlines and self.deadlines[0][0] <= moment:\n',
    '        if self.deadlines and self.deadlines[0][0] <= moment:\n',
))

MUT_EXPIRY_AFTER_ACTION = _mutated((
    '    def apply(self, event):\n'
    '        self._advance_to(event["at"])\n'
    '        getattr(self, "_apply_" + event["type"])(event)\n'
    '        _require(self.available >= 0 and self.held >= 0, "negative ledger state")\n',
    '    def apply(self, event):\n'
    '        getattr(self, "_apply_" + event["type"])(event)\n'
    '        self._advance_to(event["at"])\n'
    '        _require(self.available >= 0 and self.held >= 0, "negative ledger state")\n',
))

MUT_NO_AUTO_EXPIRY = _mutated((
    '        while self.deadlines and self.deadlines[0][0] <= moment:\n',
    '        while False and self.deadlines and self.deadlines[0][0] <= moment:\n',
))

MUT_AT_ORDER_UNCHECKED = _mutated((
    '        _require(all(ordered[index]["at"] <= ordered[index + 1]["at"]\n'
    '                     for index in range(len(ordered) - 1)),\n'
    '                 "at must be non-decreasing in seq order")\n',
    '        pass\n',
))

MUT_EXPIRES_AT_UNVALIDATED = _mutated((
    '    if kind == "hold" and "expires_at" in event:\n'
    '        deadline = event["expires_at"]\n'
    '        _require(type(deadline) is int and deadline >= 0 and deadline > event["at"],\n'
    '                 "bad expires_at")\n',
    '    pass\n',
))

# ---- v4 extend and scale near-misses -----------------------------------------
MUT_EXTEND_STALE_DEADLINE_EXPIRES = _mutated((
    '            if self.hold_deadline.get(target) != deadline:\n'
    '                continue\n',
    '',
))

MUT_EXTEND_OLD_DEADLINE_NEVER_EXPIRES = _mutated((
    '        self.hold_deadline[target] = event["expires_at"]\n'
    '        heapq.heappush(self.deadlines, (event["expires_at"], event["seq"], target))\n',
    '        self.hold_deadline[target] = event["expires_at"]\n',
))

MUT_EXTEND_ALLOWS_EQUAL_OR_EARLIER = _mutated((
    '        _require(event["expires_at"] > self.hold_deadline[target],\n'
    '                 "extend must move the deadline later")\n',
    '        _require(event["expires_at"] >= 0, "extend must move the deadline later")\n',
))

MUT_EXTEND_ALLOWS_NEVER_EXPIRING_HOLD = _mutated((
    '        _require(target in self.hold_deadline, "hold never expires")\n'
    '        _require(event["expires_at"] > self.hold_deadline[target],\n'
    '                 "extend must move the deadline later")\n',
    '        _require(event["expires_at"] > self.hold_deadline.get(target, -1),\n'
    '                 "extend must move the deadline later")\n',
))

MUT_EXTEND_ALLOWS_RELEASED_HOLD = _mutated((
    '    def _apply_extend(self, event):\n'
    '        target = self._reference_hold(event)\n'
    '        _require(target not in self.hold_released, "hold was released")\n'
    '        _require(target not in self.hold_expired, "hold has expired")\n',
    '    def _apply_extend(self, event):\n'
    '        target = self._reference_hold(event)\n'
    '        _require(target not in self.hold_expired, "hold has expired")\n',
))

# Correct semantics but linear per-event scan of every history hold: times out on scale.
MUT_NAIVE_EXPIRY_SCAN = _mutated((
    '    def _advance_to(self, moment):\n'
    '        while self.deadlines and self.deadlines[0][0] <= moment:\n'
    '            deadline, _, target = heapq.heappop(self.deadlines)\n'
    '            if target in self.hold_released or target in self.hold_expired:\n'
    '                continue\n'
    '            if self.hold_deadline.get(target) != deadline:\n'
    '                continue\n'
    '            self.hold_expired.add(target)\n'
    '            self.available += self.hold_left[target]\n'
    '            self.held -= self.hold_left[target]\n'
    '            self.hold_left[target] = 0\n',
    '    def _advance_to(self, moment):\n'
    '        for target, deadline in list(self.hold_deadline.items()):\n'
    '            if deadline <= moment and target not in self.hold_released and target not in self.hold_expired:\n'
    '                self.hold_expired.add(target)\n'
    '                self.available += self.hold_left[target]\n'
    '                self.held -= self.hold_left[target]\n'
    '                self.hold_left[target] = 0\n',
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
            "expiry_boundary_t_minus_1_capture_ok",
            "expiry_at_deadline_releases_before_event",
            "expiry_after_partial_capture_releases_rest",
            "expiry_unlocks_credit_reversal",
            "release_before_deadline_prevents_expiry",
            "batch_expiry_sweeps_all_due_holds",
            "multi_holds_different_deadlines_interleaved",
            "expiry_takes_no_sequence_slot",
            "same_time_events_expire_once",
            "fully_captured_hold_expiry_is_noop",
            "hold_without_expires_at_never_expires",
            "hold_created_at_deadline_not_immediately_expired",
            "non_hold_expires_at_is_ignored",
            "cross_account_clocks_independent",
            "extend_postpones_expiry",
            "extend_chain_multiple_deadlines",
            "extend_after_partial_capture_then_release",
            "extend_does_not_move_balances",
            "extend_fully_captured_hold_allowed",
            "extend_ignores_extra_amount_and_fields",
            "extend_then_stale_deadline_entry_is_skipped",
            "extend_clocks_per_account",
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
            "missing_at",
            "at_bool_true",
            "at_float",
            "at_negative",
            "duplicate_copy_missing_at",
            "duplicate_conflict_at",
            "at_decreases_in_seq_order",
            "at_decreases_when_input_list_reordered",
            "hold_expires_at_equals_at",
            "hold_expires_at_before_at",
            "hold_expires_at_bool",
            "hold_expires_at_float",
            "capture_at_expiry_boundary_is_expired",
            "release_at_expiry_boundary_is_expired",
            "capture_after_expiry_later",
            "release_after_expiry_later",
            "capture_after_expiry_when_other_event_at_deadline",
            "reversal_credit_still_blocked_before_deadline",
            "debit_still_blocked_before_deadline",
            "reversal_credit_blocked_after_expiry_when_value_spent",
            "extend_missing_target",
            "extend_missing_expires_at",
            "extend_expires_at_not_after_at",
            "extend_expires_at_equal_old_deadline",
            "extend_expires_at_before_old_deadline",
            "extend_at_old_deadline_is_expired_first",
            "extend_hold_without_expires_at",
            "extend_released_hold",
            "extend_unknown_target",
            "extend_cross_account",
            "extend_future_hold",
            "extend_targets_credit",
            "extend_targets_capture",
            "extend_targets_extend",
            "extend_self_target",
            "duplicate_copy_extend_bad_expires_at",
            "duplicate_conflict_extend_deadline",
        ):
            self.assertIn(required, invalid_ids)
        random_invalid_ids = {case["id"] for case in random_invalid}
        for required in (
            "random_invalid_extend_not_later_1",
            "random_invalid_extend_not_later_5",
        ):
            self.assertIn(required, random_invalid_ids)
        large = {"id": "large_scale_expiry_and_extend",
                 "events": verifier._large_scale_events()}
        self.assertEqual(len(large["events"]), 40001)
        is_valid, detail = verifier._oracle(large["events"])
        self.assertTrue(is_valid, detail)
        self.assertEqual(detail, {"bulk": {"available": 1000015000, "held": 5000}})

    def test_01_reference_passes(self):
        run = self.reference_run()
        result = cli.read_json(run / "result.json")
        self.assertEqual(result["checker_status"], "ok")
        self.assertTrue(result["checker_success"])
        self.assertTrue(any(item["kind"] == "goal" for item in result["checks"]))
        self.assertTrue(any(item["kind"] == "constraint" for item in result["checks"]))

    def test_02_independent_handler_heap_solution_passes(self):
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

    def test_07_v2_capture_and_release_mutants_are_still_rejected(self):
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

    def test_08_v2_held_money_is_not_available_money(self):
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

    def test_09_v2_reference_target_type_mutants_are_rejected(self):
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

    def test_11_v2_solution_without_time_and_expiry_fails(self):
        result = self.evaluate_candidate({"ledger.py": V2_LEDGER})
        self.assert_rejected_with(
            result,
            ("ledger_expiry_unlocks_credit_reversal", "reject_missing_at",
             "reject_hold_expires_at_equals_at", "reject_capture_at_expiry_boundary_is_expired"),
        )

    def test_12_expiry_boundary_refund_and_sweep_mutants_are_rejected(self):
        cases = (
            (
                "boundary_uses_strict_less_than",
                MUT_EXPIRY_BOUNDARY_STRICT_LT,
                ("ledger_expiry_unlocks_credit_reversal",
                 "reject_capture_at_expiry_boundary_is_expired"),
            ),
            (
                "expiry_does_not_return_funds",
                MUT_EXPIRY_WITHOUT_REFUND,
                ("ledger_expiry_at_deadline_releases_before_event",
                 "ledger_expiry_unlocks_credit_reversal"),
            ),
            (
                "expired_hold_is_still_capturable",
                MUT_EXPIRED_STILL_CAPTURABLE,
                ("reject_capture_at_expiry_boundary_is_expired",
                 "reject_capture_after_expiry_later"),
            ),
            (
                "only_one_due_hold_is_expired_per_event",
                MUT_ONLY_ONE_EXPIRY_PER_EVENT,
                ("ledger_batch_expiry_sweeps_all_due_holds",),
            ),
            (
                "expiry_happens_after_the_event_action",
                MUT_EXPIRY_AFTER_ACTION,
                ("ledger_expiry_at_deadline_releases_before_event",
                 "reject_capture_at_expiry_boundary_is_expired"),
            ),
            (
                "automatic_expiry_is_missing",
                MUT_NO_AUTO_EXPIRY,
                ("ledger_expiry_at_deadline_releases_before_event",
                 "reject_capture_at_expiry_boundary_is_expired"),
            ),
        )
        for name, source, failing_ids in cases:
            with self.subTest(mutant=name):
                self.assert_rejected_with(self.evaluate_candidate({"ledger.py": source}),
                                          failing_ids)

    def test_13_at_and_expires_at_validation_mutants_are_rejected(self):
        cases = (
            (
                "at_order_is_not_checked",
                MUT_AT_ORDER_UNCHECKED,
                ("reject_at_decreases_in_seq_order",
                 "reject_at_decreases_when_input_list_reordered",
                 "reject_at_decreases_after_hold"),
            ),
            (
                "hold_expires_at_is_not_validated",
                MUT_EXPIRES_AT_UNVALIDATED,
                ("reject_hold_expires_at_equals_at", "reject_hold_expires_at_float",
                 "reject_hold_expires_at_bool"),
            ),
        )
        for name, source, failing_ids in cases:
            with self.subTest(mutant=name):
                self.assert_rejected_with(self.evaluate_candidate({"ledger.py": source}),
                                          failing_ids)


    def test_14_extend_mutants_are_rejected(self):
        cases = (
            (
                "stale_old_deadline_still_expires",
                MUT_EXTEND_STALE_DEADLINE_EXPIRES,
                ("ledger_extend_postpones_expiry",
                 "ledger_extend_then_stale_deadline_entry_is_skipped"),
            ),
            (
                "extended_deadline_never_pushed",
                MUT_EXTEND_OLD_DEADLINE_NEVER_EXPIRES,
                ("ledger_extend_postpones_expiry",
                 "ledger_extend_chain_multiple_deadlines"),
            ),
            (
                "extend_accepts_equal_or_earlier_deadline",
                MUT_EXTEND_ALLOWS_EQUAL_OR_EARLIER,
                ("reject_extend_expires_at_equal_old_deadline",
                 "reject_extend_expires_at_before_old_deadline",
                 "reject_extend_after_second_extend_too_early"),
            ),
            (
                "extend_accepts_never_expiring_hold",
                MUT_EXTEND_ALLOWS_NEVER_EXPIRING_HOLD,
                ("reject_extend_hold_without_expires_at",),
            ),
            (
                "extend_accepts_released_hold",
                MUT_EXTEND_ALLOWS_RELEASED_HOLD,
                ("reject_extend_released_hold",),
            ),
        )
        for name, source, failing_ids in cases:
            with self.subTest(mutant=name):
                self.assert_rejected_with(self.evaluate_candidate({"ledger.py": source}),
                                          failing_ids)

    def test_15_linear_expiry_scan_times_out_on_scale_case(self):
        result = self.evaluate_candidate({"ledger.py": MUT_NAIVE_EXPIRY_SCAN})
        self.assert_rejected_with(result, ("ledger_large_scale_expiry_and_extend",))


if __name__ == "__main__":
    unittest.main()
