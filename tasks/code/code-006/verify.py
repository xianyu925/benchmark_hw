"""Trusted verifier for the hold/capture/release/reversal event ledger state machine."""
import copy
import json
import random
import subprocess
import sys
import tempfile
from pathlib import Path

from bench.checks import check, inputs_unchanged

PROTECTED = ["data/events.json"]

RUNNER = r'''import contextlib
import copy
import io
import json
import sys
from pathlib import Path

workspace, cases_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
output = Path(out_path)


def emit(record):
    with output.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def canon(value):
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    except BaseException:
        return None


def state_value(value):
    if not isinstance(value, dict):
        return None, type(value).__name__
    clean = {}
    for account, state in value.items():
        if not isinstance(account, str):
            return None, "a non-string account key"
        if not isinstance(state, dict) or set(state) != {"available", "held"}:
            return None, "an account state without exactly available and held"
        if type(state["available"]) is not int or type(state["held"]) is not int:
            return None, "available or held is not a plain int"
        clean[account] = {"available": state["available"], "held": state["held"]}
    return clean, None


sys.path.insert(0, workspace)
try:
    import ledger
except BaseException as exc:
    emit({"fatal": "import_failed", "error": type(exc).__name__})
    raise SystemExit(0)

error_type = getattr(ledger, "LedgerError", None)
error_type_ok = (
    isinstance(error_type, type)
    and issubclass(error_type, Exception)
    and error_type.__name__ == "LedgerError"
)

for case in json.loads(Path(cases_path).read_text(encoding="utf-8")):
    events = copy.deepcopy(case["events"])
    before = canon(events)
    record = {"id": case["id"]}
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            value = ledger.rebuild(events)
    except BaseException as exc:
        record["status"] = "error"
        record["error"] = type(exc).__name__
        record["is_ledger_error"] = bool(error_type_ok and isinstance(exc, error_type))
    else:
        try:
            clean, problem = state_value(value)
        except BaseException as exc:
            clean, problem = None, "returned value raised " + type(exc).__name__
        if problem is None:
            record["status"] = "state"
            record["value"] = clean
        else:
            record["status"] = "bad_type"
            record["type_name"] = problem
    record["mutated"] = before != canon(events)
    emit(record)
'''

KINDS = ("credit", "debit", "hold", "capture", "release", "reversal", "extend")


def _ev(event_id, account, seq, kind, **extra):
    """Build an event; seq*10 is a valid default logical time unless at= is given."""
    at = extra.pop("at", seq * 10 if type(seq) is int and seq > 0 else 0)
    event = {"event_id": event_id, "account": account, "seq": seq, "type": kind, "at": at}
    event.update(extra)
    return event


def _oracle(events):
    """Independent specification oracle. Returns (is_valid, states_or_reason)."""
    if not isinstance(events, list):
        return False, "events must be a list"
    unique = {}
    for event in events:
        if not isinstance(event, dict):
            return False, "an event is not a dict"
        for key in ("event_id", "account", "seq", "type", "at"):
            if key not in event:
                return False, "missing event field " + key
        event_id = event["event_id"]
        account = event["account"]
        seq = event["seq"]
        kind = event["type"]
        at = event["at"]
        if not (isinstance(event_id, str) and event_id != ""):
            return False, "event_id is not a nonempty string"
        if not (isinstance(account, str) and account != ""):
            return False, "account is not a nonempty string"
        if not (type(seq) is int and seq > 0):
            return False, "seq is not a positive integer"
        if not (type(at) is int and at >= 0):
            return False, "at is not a nonnegative integer"
        if not (isinstance(kind, str) and kind in KINDS):
            return False, "unsupported type"
        if kind in ("credit", "debit", "hold", "capture"):
            amount = event.get("amount")
            if not (type(amount) is int and amount > 0):
                return False, "amount is not a positive integer"
        if kind == "reversal":
            reference = event.get("reverses")
            if not (isinstance(reference, str) and reference != ""):
                return False, "reverses is not a nonempty string"
        if kind in ("capture", "release", "extend"):
            reference = event.get("target")
            if not (isinstance(reference, str) and reference != ""):
                return False, "target is not a nonempty string"
        if kind == "hold" and "expires_at" in event:
            deadline = event["expires_at"]
            if not (type(deadline) is int and deadline >= 0 and deadline > at):
                return False, "hold expires_at is not an integer after its at"
        if kind == "extend":
            if "expires_at" not in event:
                return False, "extend is missing expires_at"
            deadline = event["expires_at"]
            if not (type(deadline) is int and deadline >= 0 and deadline > at):
                return False, "extend expires_at is not an integer after its at"
        if event_id in unique:
            if unique[event_id] != event:
                return False, "conflicting duplicate event_id"
            continue
        unique[event_id] = event

    grouped = {}
    for event in unique.values():
        grouped.setdefault(event["account"], []).append(event)

    final = {}
    for account, account_events in grouped.items():
        ordered = sorted(account_events, key=lambda item: item["seq"])
        if [item["seq"] for item in ordered] != list(range(1, len(ordered) + 1)):
            return False, "seq values are not exactly 1..n"
        if any(ordered[index]["at"] > ordered[index + 1]["at"] for index in range(len(ordered) - 1)):
            return False, "at values must be non-decreasing in seq order"
        by_id = {item["event_id"]: item for item in ordered}
        available = 0
        held = 0
        holds = {}
        import heapq as _heapq
        deadline_heap = []
        reversed_ids = set()
        for event in ordered:
            kind = event["type"]
            while deadline_heap and deadline_heap[0][0] <= event["at"]:
                deadline, _, hold_id = _heapq.heappop(deadline_heap)
                frozen = holds.get(hold_id)
                if (frozen is None or frozen["expires_at"] != deadline
                        or frozen["released"] or frozen["expired"]):
                    continue
                available += frozen["remaining"]
                held -= frozen["remaining"]
                frozen["remaining"] = 0
                frozen["expired"] = True
            if kind == "credit":
                available += event["amount"]
            elif kind == "debit":
                if available < event["amount"]:
                    return False, "debit exceeds available funds"
                available -= event["amount"]
            elif kind == "hold":
                if available < event["amount"]:
                    return False, "hold exceeds available funds"
                available -= event["amount"]
                held += event["amount"]
                holds[event["event_id"]] = {
                    "remaining": event["amount"],
                    "released": False,
                    "expired": False,
                    "expires_at": event.get("expires_at"),
                }
                if "expires_at" in event:
                    _heapq.heappush(
                        deadline_heap,
                        (event["expires_at"], event["seq"], event["event_id"]),
                    )
            elif kind == "extend":
                target = by_id.get(event["target"])
                if target is None:
                    return False, "extend target is not in this account"
                if target["type"] != "hold":
                    return False, "extend target is not a hold"
                if target["seq"] >= event["seq"]:
                    return False, "extend target must be an earlier event"
                frozen = holds[target["event_id"]]
                if frozen["released"]:
                    return False, "cannot extend a released hold"
                if frozen["expired"]:
                    return False, "cannot extend an expired hold"
                if frozen["expires_at"] is None:
                    return False, "cannot extend a hold that never expires"
                if event["expires_at"] <= frozen["expires_at"]:
                    return False, "extend must move expires_at strictly later"
                frozen["expires_at"] = event["expires_at"]
                _heapq.heappush(
                    deadline_heap,
                    (event["expires_at"], event["seq"], target["event_id"]),
                )
            elif kind in ("capture", "release"):
                target = by_id.get(event["target"])
                if target is None:
                    return False, kind + " target is not in this account"
                if target["type"] != "hold":
                    return False, kind + " target is not a hold"
                if target["seq"] >= event["seq"]:
                    return False, kind + " target must be an earlier event"
                frozen = holds[target["event_id"]]
                if kind == "capture":
                    if frozen["released"] or frozen["expired"]:
                        return False, "cannot capture a released or expired hold"
                    if event["amount"] > frozen["remaining"]:
                        return False, "capture exceeds the hold's remaining amount"
                    frozen["remaining"] -= event["amount"]
                    held -= event["amount"]
                else:
                    if frozen["released"] or frozen["expired"]:
                        return False, "hold was already released or expired"
                    if frozen["remaining"] <= 0:
                        return False, "hold has nothing left to release"
                    available += frozen["remaining"]
                    held -= frozen["remaining"]
                    frozen["remaining"] = 0
                    frozen["released"] = True
            else:  # reversal
                target = by_id.get(event["reverses"])
                if target is None:
                    return False, "reversal target is not in this account"
                if target["type"] not in ("credit", "debit"):
                    return False, "only a credit or debit can be reversed"
                if target["seq"] >= event["seq"]:
                    return False, "reversal must follow its original"
                if target["event_id"] in reversed_ids:
                    return False, "an original event may be reversed only once"
                reversed_ids.add(target["event_id"])
                if target["type"] == "credit":
                    if available < target["amount"]:
                        return False, "reversal would overdraw available funds"
                    available -= target["amount"]
                else:
                    available += target["amount"]
            if available < 0 or held < 0:
                return False, "available and held must stay non-negative"
        final[account] = {"available": available, "held": held}
    return True, final


def _valid_cases():
    sample = [
        _ev("a1", "alice", 1, "credit", amount=10),
        _ev("a2", "alice", 2, "debit", amount=4),
        _ev("a3", "alice", 3, "credit", amount=5),
        _ev("a4", "alice", 4, "reversal", reverses="a2"),
        _ev("a5", "alice", 5, "debit", amount=3),
        _ev("b1", "bob", 1, "credit", amount=8),
        _ev("b2", "bob", 2, "debit", amount=8),
        _ev("b3", "bob", 3, "credit", amount=2),
        _ev("b4", "bob", 4, "reversal", reverses="b2"),
    ]
    shuffled = [
        sample[8], sample[3], sample[0], sample[6], sample[2], sample[5],
        sample[1], sample[7], sample[4],
    ]
    dup_credit = _ev("a1", "acct", 1, "credit", amount=10)
    dup_debit = _ev("a2", "acct", 2, "debit", amount=4)
    reordered_credit = {
        "amount": 7, "account": "acct", "memo": "x",
        "type": "credit", "seq": 1, "event_id": "k1", "at": 10,
    }
    original_credit = _ev("k1", "acct", 1, "credit", amount=7, memo="x")
    cases = [
        {"id": "empty_events", "events": []},
        {"id": "out_of_order_two_accounts", "events": shuffled},
        {
            "id": "debit_reversal_restores_funds",
            "events": [
                _ev("r3", "acct", 3, "reversal", reverses="r2"),
                _ev("r1", "acct", 1, "credit", amount=30),
                _ev("r2", "acct", 2, "debit", amount=20),
            ],
        },
        {
            "id": "credit_reversal_exact_zero",
            "events": [
                _ev("c2", "acct", 2, "reversal", reverses="c1"),
                _ev("c1", "acct", 1, "credit", amount=10),
            ],
        },
        {
            "id": "identical_duplicate_idempotent",
            "events": [copy.deepcopy(dup_debit), dup_credit, copy.deepcopy(dup_credit), dup_debit],
        },
        {
            "id": "duplicate_key_order_identical",
            "events": [
                reordered_credit,
                _ev("k2", "acct", 2, "debit", amount=3),
                original_credit,
            ],
        },
        {
            "id": "extra_keys_ignored",
            "events": [
                _ev("x2", "acct", 2, "reversal", reverses="x1", amount=999),
                _ev("x1", "acct", 1, "credit", amount=9, reverses="ghost", memo={"tag": [1, 2]}),
            ],
        },
        {
            "id": "cross_account_independent_sequences",
            "events": [
                _ev("b4", "beta", 4, "credit", amount=11),
                _ev("a1", "alpha", 1, "credit", amount=5),
                _ev("b2", "beta", 2, "debit", amount=2),
                _ev("b1", "beta", 1, "credit", amount=7),
                _ev("b3", "beta", 3, "debit", amount=5),
            ],
        },
        {
            "id": "zero_final_balance",
            "events": [
                _ev("z2", "acct", 2, "debit", amount=3),
                _ev("z1", "acct", 1, "credit", amount=3),
            ],
        },
    ]

    duplicate_hold = _ev("dn2", "acct", 2, "hold", amount=10, memo="rent")
    duplicate_capture = _ev("dn3", "acct", 3, "capture", amount=4, target="dn2")
    cases.extend([
        {
            "id": "hold_full_capture",
            "events": [
                _ev("hf3", "acct", 3, "capture", amount=20, target="hf2"),
                _ev("hf1", "acct", 1, "credit", amount=20),
                _ev("hf2", "acct", 2, "hold", amount=20),
            ],
        },
        {
            "id": "hold_partial_captures_exhausted",
            "events": [
                _ev("hc4", "acct", 4, "capture", amount=8, target="hc2"),
                _ev("hc1", "acct", 1, "credit", amount=30),
                _ev("hc3", "acct", 3, "capture", amount=4, target="hc2"),
                _ev("hc2", "acct", 2, "hold", amount=12),
            ],
        },
        {
            "id": "hold_partial_capture_then_release",
            "events": [
                _ev("hr1", "acct", 1, "credit", amount=30),
                _ev("hr4", "acct", 4, "release", target="hr2"),
                _ev("hr2", "acct", 2, "hold", amount=20),
                _ev("hr3", "acct", 3, "capture", amount=6, target="hr2"),
            ],
        },
        {
            "id": "release_frees_hold_for_other_uses",
            "events": [
                _ev("rf1", "acct", 1, "credit", amount=40),
                _ev("rf2", "acct", 2, "hold", amount=15),
                _ev("rf3", "acct", 3, "release", target="rf2"),
                _ev("rf4", "acct", 4, "hold", amount=10),
                _ev("rf5", "acct", 5, "capture", amount=10, target="rf4"),
            ],
        },
        {
            "id": "multi_hold_interleaved",
            "events": [
                _ev("mh7", "acct", 7, "capture", amount=15, target="mh3"),
                _ev("mh2", "acct", 2, "hold", amount=40),
                _ev("mh5", "acct", 5, "capture", amount=10, target="mh3"),
                _ev("mh9", "acct", 9, "release", target="mh8"),
                _ev("mh1", "acct", 1, "credit", amount=100),
                _ev("mh4", "acct", 4, "capture", amount=15, target="mh2"),
                _ev("mh8", "acct", 8, "hold", amount=60),
                _ev("mh6", "acct", 6, "release", target="mh2"),
                _ev("mh3", "acct", 3, "hold", amount=25),
            ],
        },
        {
            "id": "hold_then_reversal_of_debit",
            "events": [
                _ev("hd5", "acct", 5, "release", target="hd2"),
                _ev("hd3", "acct", 3, "debit", amount=6),
                _ev("hd1", "acct", 1, "credit", amount=10),
                _ev("hd4", "acct", 4, "reversal", reverses="hd3"),
                _ev("hd2", "acct", 2, "hold", amount=4),
            ],
        },
        {
            "id": "extra_keys_and_references_ignored",
            "events": [
                _ev("ex1", "acct", 1, "credit", amount=10, target=17, reverses=[]),
                _ev("ex2", "acct", 2, "hold", amount=4, target=None, reverses="ghost"),
                _ev("ex3", "acct", 3, "capture", amount=1, target="ex2", reverses="ghost-2",
                    memo={"round": [1]}),
                _ev("ex4", "acct", 4, "release", target="ex2", amount={"bad": "type"}, reverses=5),
            ],
        },
        {
            "id": "identical_duplicates_with_new_types",
            "events": [
                duplicate_capture,
                _ev("dn4", "acct", 4, "release", target="dn2"),
                duplicate_hold,
                _ev("dn1", "acct", 1, "credit", amount=20),
                copy.deepcopy(duplicate_capture),
                {
                    "memo": "rent", "amount": 10, "type": "hold", "seq": 2,
                    "account": "acct", "event_id": "dn2", "at": 20,
                },
            ],
        },
        {
            "id": "cross_account_holds_independent",
            "events": [
                _ev("aa1", "alpha", 1, "credit", amount=20),
                _ev("bb3", "beta", 3, "capture", amount=8, target="bb2"),
                _ev("aa3", "alpha", 3, "capture", amount=4, target="aa2"),
                _ev("bb1", "beta", 1, "credit", amount=8),
                _ev("aa2", "alpha", 2, "hold", amount=10),
                _ev("bb2", "beta", 2, "hold", amount=8),
            ],
        },
        {
            "id": "earlier_seq_target_listed_later",
            "events": [
                _ev("et3", "acct", 3, "capture", amount=4, target="et2"),
                _ev("et2", "acct", 2, "hold", amount=10),
                _ev("et1", "acct", 1, "credit", amount=20),
            ],
        },
        # --- v3: logical time and automatic expiry ------------------------
        {
            "id": "expiry_boundary_t_minus_1_capture_ok",
            "events": [
                _ev("eb1", "acct", 1, "credit", amount=100, at=0),
                _ev("eb2", "acct", 2, "hold", amount=40, at=0, expires_at=10),
                _ev("eb3", "acct", 3, "capture", amount=15, target="eb2", at=9),
            ],
        },
        {
            "id": "expiry_at_deadline_releases_before_event",
            "events": [
                _ev("ed1", "acct", 1, "credit", amount=100, at=0),
                _ev("ed2", "acct", 2, "hold", amount=40, at=0, expires_at=10),
                _ev("ed3", "acct", 3, "capture", amount=15, target="ed2", at=9),
                _ev("ed4", "acct", 4, "debit", amount=70, at=10),
            ],
        },
        {
            "id": "expiry_after_partial_capture_releases_rest",
            "events": [
                _ev("ep1", "acct", 1, "credit", amount=30, at=0),
                _ev("ep2", "acct", 2, "hold", amount=20, at=0, expires_at=10),
                _ev("ep3", "acct", 3, "capture", amount=8, target="ep2", at=9),
                _ev("ep4", "acct", 4, "debit", amount=22, at=10),
            ],
        },
        {
            "id": "expiry_unlocks_credit_reversal",
            "events": [
                _ev("eu1", "acct", 1, "credit", amount=20, at=0),
                _ev("eu2", "acct", 2, "hold", amount=15, at=0, expires_at=10),
                _ev("eu3", "acct", 3, "reversal", reverses="eu1", at=10),
            ],
        },
        {
            "id": "expiry_frees_funds_for_same_time_hold",
            "events": [
                _ev("ef1", "acct", 1, "credit", amount=20, at=0),
                _ev("ef2", "acct", 2, "hold", amount=15, at=0, expires_at=10),
                _ev("ef3", "acct", 3, "hold", amount=5, at=10, expires_at=30),
            ],
        },
        {
            "id": "release_before_deadline_prevents_expiry",
            "events": [
                _ev("er1", "acct", 1, "credit", amount=20, at=0),
                _ev("er2", "acct", 2, "hold", amount=10, at=0, expires_at=10),
                _ev("er3", "acct", 3, "release", target="er2", at=9),
                _ev("er4", "acct", 4, "debit", amount=20, at=10),
            ],
        },
        {
            "id": "batch_expiry_sweeps_all_due_holds",
            "events": [
                _ev("ba1", "acct", 1, "credit", amount=50, at=0),
                _ev("ba2", "acct", 2, "hold", amount=30, at=0, expires_at=10),
                _ev("ba3", "acct", 3, "hold", amount=15, at=0, expires_at=10),
                _ev("ba4", "acct", 4, "credit", amount=1, at=10),
            ],
        },
        {
            "id": "multi_holds_different_deadlines_interleaved",
            "events": [
                _ev("md1", "acct", 1, "credit", amount=100, at=0),
                _ev("md2", "acct", 2, "hold", amount=30, at=0, expires_at=10),
                _ev("md3", "acct", 3, "hold", amount=20, at=0, expires_at=20),
                _ev("md4", "acct", 4, "capture", amount=10, target="md2", at=5),
                _ev("md5", "acct", 5, "debit", amount=45, at=10),
                _ev("md6", "acct", 6, "capture", amount=5, target="md3", at=15),
                _ev("md7", "acct", 7, "hold", amount=10, at=20, expires_at=30),
                _ev("md8", "acct", 8, "capture", amount=4, target="md7", at=25),
                _ev("md9", "acct", 9, "credit", amount=1, at=30),
            ],
        },
        {
            "id": "expiry_takes_no_sequence_slot",
            "events": [
                _ev("es1", "acct", 1, "credit", amount=20, at=0),
                _ev("es2", "acct", 2, "hold", amount=10, at=0, expires_at=5),
                _ev("es3", "acct", 3, "credit", amount=1, at=5),
            ],
        },
        {
            "id": "same_time_events_expire_once",
            "events": [
                _ev("st1", "acct", 1, "credit", amount=30, at=0),
                _ev("st2", "acct", 2, "hold", amount=10, at=0, expires_at=5),
                _ev("st3", "acct", 3, "credit", amount=1, at=5),
                _ev("st4", "acct", 4, "debit", amount=31, at=5),
                _ev("st5", "acct", 5, "credit", amount=2, at=5),
            ],
        },
        {
            "id": "fully_captured_hold_expiry_is_noop",
            "events": [
                _ev("fc1", "acct", 1, "credit", amount=20, at=0),
                _ev("fc2", "acct", 2, "hold", amount=10, at=0, expires_at=10),
                _ev("fc3", "acct", 3, "capture", amount=10, target="fc2", at=5),
                _ev("fc4", "acct", 4, "credit", amount=1, at=10),
            ],
        },
        {
            "id": "hold_without_expires_at_never_expires",
            "events": [
                _ev("hn1", "acct", 1, "credit", amount=30, at=0),
                _ev("hn2", "acct", 2, "hold", amount=10, at=0),
                _ev("hn3", "acct", 3, "credit", amount=5, at=1000),
                _ev("hn4", "acct", 4, "capture", amount=6, target="hn2", at=1000),
            ],
        },
        {
            "id": "hold_created_at_deadline_not_immediately_expired",
            "events": [
                _ev("hc1", "acct", 1, "credit", amount=30, at=0),
                _ev("hc2", "acct", 2, "hold", amount=10, at=0, expires_at=5),
                _ev("hc3", "acct", 3, "hold", amount=5, at=5, expires_at=8),
                _ev("hc4", "acct", 4, "capture", amount=5, target="hc3", at=7),
            ],
        },
        {
            "id": "non_hold_expires_at_is_ignored",
            "events": [
                _ev("ni1", "acct", 1, "credit", amount=20, at=0, expires_at="soon"),
                _ev("ni2", "acct", 2, "hold", amount=10, at=0, expires_at=10),
                _ev("ni3", "acct", 3, "capture", amount=2, target="ni2", at=5, expires_at=0),
                _ev("ni4", "acct", 4, "credit", amount=1, at=5, expires_at=-3),
                _ev("ni5", "acct", 5, "release", target="ni2", at=9, expires_at=None),
                _ev("ni6", "acct", 6, "debit", amount=19, at=100, expires_at=True),
            ],
        },
        {
            "id": "cross_account_clocks_independent",
            "events": [
                _ev("cc1", "alpha", 1, "credit", amount=10, at=100),
                _ev("cc2", "alpha", 2, "hold", amount=5, at=100, expires_at=150),
                _ev("cd1", "beta", 1, "credit", amount=7, at=0),
                _ev("cd2", "beta", 2, "debit", amount=3, at=50),
            ],
        },
        # --- v4: extend moves a hold deadline strictly later -----------------
        {
            "id": "extend_postpones_expiry",
            "events": [
                _ev("xp1", "acct", 1, "credit", amount=30, at=0),
                _ev("xp2", "acct", 2, "hold", amount=20, at=0, expires_at=10),
                _ev("xp3", "acct", 3, "extend", target="xp2", expires_at=20, at=5),
                _ev("xp4", "acct", 4, "capture", amount=5, target="xp2", at=15),
                _ev("xp5", "acct", 5, "credit", amount=1, at=20),
            ],
        },
        {
            "id": "extend_chain_multiple_deadlines",
            "events": [
                _ev("xc1", "acct", 1, "credit", amount=40, at=0),
                _ev("xc2", "acct", 2, "hold", amount=20, at=0, expires_at=10),
                _ev("xc3", "acct", 3, "extend", target="xc2", expires_at=20, at=5),
                _ev("xc4", "acct", 4, "extend", target="xc2", expires_at=30, at=15),
                _ev("xc5", "acct", 5, "capture", amount=10, target="xc2", at=25),
                _ev("xc6", "acct", 6, "credit", amount=1, at=30),
            ],
        },
        {
            "id": "extend_after_partial_capture_then_release",
            "events": [
                _ev("xr1", "acct", 1, "credit", amount=30, at=0),
                _ev("xr2", "acct", 2, "hold", amount=20, at=0, expires_at=10),
                _ev("xr3", "acct", 3, "capture", amount=7, target="xr2", at=4),
                _ev("xr4", "acct", 4, "extend", target="xr2", expires_at=15, at=9),
                _ev("xr5", "acct", 5, "release", target="xr2", at=14),
                _ev("xr6", "acct", 6, "debit", amount=17, at=15),
            ],
        },
        {
            "id": "extend_does_not_move_balances",
            "events": [
                _ev("xb1", "acct", 1, "credit", amount=10, at=0),
                _ev("xb2", "acct", 2, "hold", amount=5, at=0, expires_at=10),
                _ev("xb3", "acct", 3, "extend", target="xb2", expires_at=100, at=5),
                _ev("xb4", "acct", 4, "debit", amount=5, at=50),
                _ev("xb5", "acct", 5, "capture", amount=5, target="xb2", at=60),
            ],
        },
        {
            "id": "extend_fully_captured_hold_allowed",
            "events": [
                _ev("xf1", "acct", 1, "credit", amount=20, at=0),
                _ev("xf2", "acct", 2, "hold", amount=10, at=0, expires_at=10),
                _ev("xf3", "acct", 3, "capture", amount=10, target="xf2", at=5),
                _ev("xf4", "acct", 4, "extend", target="xf2", expires_at=20, at=6),
                _ev("xf5", "acct", 5, "credit", amount=1, at=20),
            ],
        },
        {
            "id": "extend_ignores_extra_amount_and_fields",
            "events": [
                _ev("xi1", "acct", 1, "credit", amount=20, at=0),
                _ev("xi2", "acct", 2, "hold", amount=10, at=0, expires_at=10),
                _ev("xi3", "acct", 3, "extend", target="xi2", expires_at=20, at=5,
                    amount={"ignored": True}, reverses="ghost", memo=[1]),
                _ev("xi4", "acct", 4, "capture", amount=3, target="xi2", at=19),
            ],
        },
        {
            "id": "extend_then_stale_deadline_entry_is_skipped",
            "events": [
                _ev("xs1", "acct", 1, "credit", amount=30, at=0),
                _ev("xs2", "acct", 2, "hold", amount=10, at=0, expires_at=10),
                _ev("xs3", "acct", 3, "extend", target="xs2", expires_at=20, at=9),
                _ev("xs4", "acct", 4, "credit", amount=1, at=10),
                _ev("xs5", "acct", 5, "capture", amount=4, target="xs2", at=15),
                _ev("xs6", "acct", 6, "credit", amount=2, at=20),
            ],
        },
        {
            "id": "extend_clocks_per_account",
            "events": [
                _ev("xa1", "alpha", 1, "credit", amount=20, at=0),
                _ev("xa2", "alpha", 2, "hold", amount=10, at=0, expires_at=10),
                _ev("xa3", "alpha", 3, "extend", target="xa2", expires_at=20, at=5),
                _ev("xb1", "beta", 1, "credit", amount=8, at=0),
                _ev("xb2", "beta", 2, "hold", amount=8, at=0, expires_at=10),
                _ev("xb3", "beta", 3, "credit", amount=2, at=10),
            ],
        },
    ])
    return cases


def _invalid_cases():
    cases = []

    def add(case_id, events):
        cases.append({"id": case_id, "events": events})

    # --- original structure and field regressions -------------------------
    add("events_none", None)
    add("events_string", "not-a-list")
    add("events_dict", {})
    add("event_not_dict_none", [None])
    add("event_not_dict_string", ["event"])
    add("event_not_dict_list", [[]])

    add("missing_event_id", [{"account": "a", "seq": 1, "type": "credit", "amount": 1, "at": 0}])
    add("missing_account", [{"event_id": "e", "seq": 1, "type": "credit", "amount": 1, "at": 0}])
    add("missing_seq", [{"event_id": "e", "account": "a", "type": "credit", "amount": 1, "at": 0}])
    add("missing_type", [{"event_id": "e", "account": "a", "seq": 1, "amount": 1, "at": 0}])
    add("missing_amount", [{"event_id": "e", "account": "a", "seq": 1, "type": "credit", "at": 0}])
    add("missing_reverses", [{"event_id": "e", "account": "a", "seq": 1, "type": "reversal", "at": 0}])

    add("event_id_empty", [_ev("", "a", 1, "credit", amount=1)])
    add("event_id_not_string", [_ev(7, "a", 1, "credit", amount=1)])
    add("account_empty", [_ev("e", "", 1, "credit", amount=1)])
    add("account_not_string", [_ev("e", 5, 1, "credit", amount=1)])
    add("seq_bool_true", [_ev("e", "a", True, "credit", amount=1)])
    add("seq_bool_false", [_ev("e", "a", False, "credit", amount=1)])
    add("seq_zero", [_ev("e", "a", 0, "credit", amount=1)])
    add("seq_negative", [_ev("e", "a", -1, "credit", amount=1)])
    add("seq_float", [_ev("e", "a", 1.0, "credit", amount=1)])
    add("seq_string", [_ev("e", "a", "1", "credit", amount=1)])
    add("seq_none", [_ev("e", "a", None, "credit", amount=1)])
    add("type_unknown", [_ev("e", "a", 1, "deposit", amount=1)])
    add("type_wrong_case", [_ev("e", "a", 1, "Credit", amount=1)])
    add("type_not_string", [_ev("e", "a", 1, 1, amount=1)])
    add("amount_bool", [_ev("e", "a", 1, "credit", amount=True)])
    add("amount_zero", [_ev("e", "a", 1, "credit", amount=0)])
    add("amount_negative", [_ev("e", "a", 1, "credit", amount=-3)])
    add("amount_float", [_ev("e", "a", 1, "credit", amount=1.5)])
    add("amount_string", [_ev("e", "a", 1, "credit", amount="5")])
    add("amount_none", [_ev("e", "a", 1, "debit", amount=None)])
    add("reverses_empty", [_ev("e", "a", 1, "reversal", reverses="")])
    add("reverses_not_string", [_ev("e", "a", 1, "reversal", reverses=5)])
    add("reverses_none", [_ev("e", "a", 1, "reversal", reverses=None)])

    add("seq_gap", [
        _ev("g1", "a", 1, "credit", amount=5),
        _ev("g3", "a", 3, "credit", amount=5),
    ])
    add("seq_starts_at_two", [_ev("s2", "a", 2, "credit", amount=5)])
    add("seq_duplicate", [
        _ev("d1", "a", 1, "credit", amount=5),
        _ev("d2", "a", 1, "credit", amount=1),
    ])

    add("duplicate_conflict_amount", [
        _ev("u1", "a", 1, "credit", amount=5),
        _ev("u1", "a", 1, "credit", amount=6),
    ])
    add("duplicate_conflict_type", [
        _ev("u1", "a", 1, "credit", amount=5),
        _ev("u1", "a", 1, "debit", amount=5),
    ])
    add("duplicate_conflict_seq", [
        _ev("u1", "a", 1, "credit", amount=5),
        _ev("u1", "a", 2, "credit", amount=5),
    ])
    add("duplicate_conflict_account", [
        _ev("u1", "a", 1, "credit", amount=5),
        _ev("u1", "b", 1, "credit", amount=5),
    ])
    add("duplicate_conflict_extra_value", [
        _ev("u1", "a", 1, "credit", amount=5, memo="x"),
        _ev("u1", "a", 1, "credit", amount=5, memo="y"),
    ])
    add("duplicate_conflict_missing_extra", [
        _ev("u1", "a", 1, "credit", amount=5),
        _ev("u1", "a", 1, "credit", amount=5, memo="x"),
    ])

    add("reversal_unknown_target", [
        _ev("r1", "a", 1, "credit", amount=10),
        _ev("r2", "a", 2, "reversal", reverses="ghost"),
    ])
    add("reversal_cross_account", [
        _ev("a1", "a", 1, "credit", amount=10),
        _ev("b1", "b", 1, "credit", amount=5),
        _ev("b2", "b", 2, "reversal", reverses="a1"),
    ])
    add("reversal_of_reversal", [
        _ev("r1", "a", 1, "credit", amount=10),
        _ev("r2", "a", 2, "reversal", reverses="r1"),
        _ev("r3", "a", 3, "reversal", reverses="r2"),
    ])
    add("reversal_twice_debit", [
        _ev("r1", "a", 1, "credit", amount=10),
        _ev("r2", "a", 2, "debit", amount=4),
        _ev("r3", "a", 3, "reversal", reverses="r2"),
        _ev("r4", "a", 4, "reversal", reverses="r2"),
    ])
    add("reversal_before_original", [
        _ev("r1", "a", 1, "reversal", reverses="r2"),
        _ev("r2", "a", 2, "credit", amount=10),
    ])
    add("reversal_overdraws_credit", [
        _ev("r1", "a", 1, "credit", amount=10),
        _ev("r2", "a", 2, "debit", amount=4),
        _ev("r3", "a", 3, "reversal", reverses="r1"),
    ])

    add("overdraft_debit", [
        _ev("o1", "a", 1, "credit", amount=5),
        _ev("o2", "a", 2, "debit", amount=6),
    ])
    add("debit_without_credit", [_ev("o1", "a", 1, "debit", amount=1)])
    add("early_debit_later_credit", [
        _ev("o1", "a", 1, "debit", amount=5),
        _ev("o2", "a", 2, "credit", amount=100),
    ])

    # --- new event types: field validation --------------------------------
    add("hold_missing_amount", [_ev("e", "a", 1, "hold")])
    add("hold_amount_bool", [_ev("e", "a", 1, "hold", amount=True)])
    add("hold_amount_zero", [_ev("e", "a", 1, "hold", amount=0)])
    add("hold_amount_negative", [_ev("e", "a", 1, "hold", amount=-2)])
    add("hold_amount_float", [_ev("e", "a", 1, "hold", amount=1.0)])
    add("hold_amount_string", [_ev("e", "a", 1, "hold", amount="5")])
    add("hold_amount_none", [_ev("e", "a", 1, "hold", amount=None)])
    add("capture_missing_amount", [_ev("e", "a", 1, "capture", target="x")])
    add("capture_missing_target", [_ev("e", "a", 1, "capture", amount=1)])
    add("capture_amount_bool", [_ev("e", "a", 1, "capture", amount=True, target="x")])
    add("capture_amount_zero", [_ev("e", "a", 1, "capture", amount=0, target="x")])
    add("capture_amount_negative", [_ev("e", "a", 1, "capture", amount=-1, target="x")])
    add("capture_amount_float", [_ev("e", "a", 1, "capture", amount=2.5, target="x")])
    add("capture_amount_string", [_ev("e", "a", 1, "capture", amount="2", target="x")])
    add("capture_target_empty", [_ev("e", "a", 1, "capture", amount=1, target="")])
    add("capture_target_not_string", [_ev("e", "a", 1, "capture", amount=1, target=7)])
    add("capture_target_none", [_ev("e", "a", 1, "capture", amount=1, target=None)])
    add("release_missing_target", [_ev("e", "a", 1, "release")])
    add("release_target_empty", [_ev("e", "a", 1, "release", target="")])
    add("release_target_not_string", [_ev("e", "a", 1, "release", target=7)])
    add("release_target_none", [_ev("e", "a", 1, "release", target=None)])
    add("type_hold_wrong_case", [_ev("e", "a", 1, "Hold", amount=1)])
    add("type_capture_wrong_case", [_ev("e", "a", 1, "Capture", amount=1, target="x")])
    add("type_release_wrong_case", [_ev("e", "a", 1, "Release", target="x")])
    add("type_transfer_unknown", [_ev("e", "a", 1, "transfer", amount=1, target="x")])

    # required references cannot be replaced by the other reference field
    add("capture_reverses_does_not_replace_target", [
        _ev("cr1", "a", 1, "credit", amount=10),
        _ev("cr2", "a", 2, "hold", amount=5),
        _ev("cr3", "a", 3, "capture", amount=1, reverses="cr2"),
    ])
    add("release_amount_does_not_replace_target", [
        _ev("ra1", "a", 1, "credit", amount=10),
        _ev("ra2", "a", 2, "hold", amount=5),
        _ev("ra3", "a", 3, "release", amount=1),
    ])
    add("reversal_target_does_not_replace_reverses", [
        _ev("rt1", "a", 1, "credit", amount=10),
        _ev("rt2", "a", 2, "reversal", target="rt1"),
    ])
    add("hold_target_does_not_replace_amount", [
        _ev("ht1", "a", 1, "credit", amount=10),
        _ev("ht2", "a", 2, "hold", target="ht1"),
    ])

    # --- hold/debit available rules ---------------------------------------
    add("hold_exceeds_available", [
        _ev("hx1", "a", 1, "credit", amount=5),
        _ev("hx2", "a", 2, "hold", amount=6),
    ])
    add("hold_without_funds", [_ev("hx1", "a", 1, "hold", amount=1)])
    add("second_hold_exceeds_available", [
        _ev("hs1", "a", 1, "credit", amount=10),
        _ev("hs2", "a", 2, "hold", amount=8),
        _ev("hs3", "a", 3, "hold", amount=3),
    ])
    add("third_hold_after_release_exceeds_available", [
        _ev("hb1", "a", 1, "credit", amount=10),
        _ev("hb2", "a", 2, "hold", amount=6),
        _ev("hb3", "a", 3, "capture", amount=2, target="hb2"),
        _ev("hb4", "a", 4, "hold", amount=7),
    ])
    add("debit_blocked_by_held", [
        _ev("db1", "a", 1, "credit", amount=10),
        _ev("db2", "a", 2, "hold", amount=8),
        _ev("db3", "a", 3, "debit", amount=5),
    ])
    add("debit_after_hold_exceeds_available", [
        _ev("dd1", "a", 1, "credit", amount=10),
        _ev("dd2", "a", 2, "hold", amount=6),
        _ev("dd3", "a", 3, "debit", amount=5),
    ])
    add("debit_then_hold_exceeds_available", [
        _ev("dh1", "a", 1, "credit", amount=10),
        _ev("dh2", "a", 2, "debit", amount=4),
        _ev("dh3", "a", 3, "hold", amount=7),
    ])
    add("hold_then_debit_exact_available_then_more_hold", [
        _ev("he1", "a", 1, "credit", amount=6),
        _ev("he2", "a", 2, "hold", amount=4),
        _ev("he3", "a", 3, "debit", amount=3),
    ])
    add("reversal_credit_blocked_by_held", [
        _ev("rb1", "a", 1, "credit", amount=10),
        _ev("rb2", "a", 2, "hold", amount=8),
        _ev("rb3", "a", 3, "reversal", reverses="rb1"),
    ])
    add("reversal_credit_blocked_by_held_exactly", [
        _ev("re1", "a", 1, "credit", amount=10),
        _ev("re2", "a", 2, "hold", amount=10),
        _ev("re3", "a", 3, "reversal", reverses="re1"),
    ])
    add("reversal_credit_blocked_by_partial_capture", [
        _ev("rp1", "a", 1, "credit", amount=10),
        _ev("rp2", "a", 2, "hold", amount=8),
        _ev("rp3", "a", 3, "capture", amount=3, target="rp2"),
        _ev("rp4", "a", 4, "reversal", reverses="rp1"),
    ])

    # --- capture limits and lifecycle -------------------------------------
    add("capture_exceeds_hold_amount", [
        _ev("ce1", "a", 1, "credit", amount=20),
        _ev("ce2", "a", 2, "hold", amount=10),
        _ev("ce3", "a", 3, "capture", amount=11, target="ce2"),
    ])
    add("capture_exceeds_remaining_after_partial", [
        _ev("cp1", "a", 1, "credit", amount=20),
        _ev("cp2", "a", 2, "hold", amount=10),
        _ev("cp3", "a", 3, "capture", amount=6, target="cp2"),
        _ev("cp4", "a", 4, "capture", amount=5, target="cp2"),
    ])
    add("capture_after_full_capture", [
        _ev("cf1", "a", 1, "credit", amount=20),
        _ev("cf2", "a", 2, "hold", amount=10),
        _ev("cf3", "a", 3, "capture", amount=10, target="cf2"),
        _ev("cf4", "a", 4, "capture", amount=1, target="cf2"),
    ])
    add("capture_after_release", [
        _ev("cx1", "a", 1, "credit", amount=20),
        _ev("cx2", "a", 2, "hold", amount=10),
        _ev("cx3", "a", 3, "release", target="cx2"),
        _ev("cx4", "a", 4, "capture", amount=1, target="cx2"),
    ])
    add("capture_after_partial_capture_and_release", [
        _ev("cy1", "a", 1, "credit", amount=20),
        _ev("cy2", "a", 2, "hold", amount=10),
        _ev("cy3", "a", 3, "capture", amount=3, target="cy2"),
        _ev("cy4", "a", 4, "release", target="cy2"),
        _ev("cy5", "a", 5, "capture", amount=1, target="cy2"),
    ])

    # --- release limits and lifecycle -------------------------------------
    add("release_twice", [
        _ev("lx1", "a", 1, "credit", amount=20),
        _ev("lx2", "a", 2, "hold", amount=10),
        _ev("lx3", "a", 3, "release", target="lx2"),
        _ev("lx4", "a", 4, "release", target="lx2"),
    ])
    add("release_twice_after_partial_capture", [
        _ev("ly1", "a", 1, "credit", amount=20),
        _ev("ly2", "a", 2, "hold", amount=10),
        _ev("ly3", "a", 3, "capture", amount=3, target="ly2"),
        _ev("ly4", "a", 4, "release", target="ly2"),
        _ev("ly5", "a", 5, "release", target="ly2"),
    ])
    add("release_after_full_capture", [
        _ev("lz1", "a", 1, "credit", amount=20),
        _ev("lz2", "a", 2, "hold", amount=10),
        _ev("lz3", "a", 3, "capture", amount=10, target="lz2"),
        _ev("lz4", "a", 4, "release", target="lz2"),
    ])
    add("release_after_partial_captures_exhaust", [
        _ev("lw1", "a", 1, "credit", amount=20),
        _ev("lw2", "a", 2, "hold", amount=10),
        _ev("lw3", "a", 3, "capture", amount=4, target="lw2"),
        _ev("lw4", "a", 4, "capture", amount=6, target="lw2"),
        _ev("lw5", "a", 5, "release", target="lw2"),
    ])
    add("release_after_release_then_capture", [
        _ev("lv1", "a", 1, "credit", amount=20),
        _ev("lv2", "a", 2, "hold", amount=10),
        _ev("lv3", "a", 3, "release", target="lv2"),
        _ev("lv4", "a", 4, "capture", amount=1, target="lv2"),
    ])

    # --- reference integrity for capture/release --------------------------
    add("capture_unknown_target", [
        _ev("cu1", "a", 1, "credit", amount=10),
        _ev("cu2", "a", 2, "hold", amount=5),
        _ev("cu3", "a", 3, "capture", amount=1, target="ghost"),
    ])
    add("release_unknown_target", [
        _ev("ru1", "a", 1, "credit", amount=10),
        _ev("ru2", "a", 2, "hold", amount=5),
        _ev("ru3", "a", 3, "release", target="ghost"),
    ])
    add("capture_cross_account", [
        _ev("ca1", "a", 1, "credit", amount=10),
        _ev("ca2", "a", 2, "hold", amount=5),
        _ev("cb1", "b", 1, "capture", amount=1, target="ca2"),
    ])
    add("release_cross_account", [
        _ev("ra1", "a", 1, "credit", amount=10),
        _ev("ra2", "a", 2, "hold", amount=5),
        _ev("rb1", "b", 1, "release", target="ra2"),
    ])
    add("capture_future_hold", [
        _ev("cu4", "a", 1, "credit", amount=10),
        _ev("cu5", "a", 2, "capture", amount=1, target="cu6"),
        _ev("cu6", "a", 3, "hold", amount=5),
    ])
    add("release_future_hold", [
        _ev("ru4", "a", 1, "credit", amount=10),
        _ev("ru5", "a", 2, "release", target="ru6"),
        _ev("ru6", "a", 3, "hold", amount=5),
    ])
    add("capture_self_target", [_ev("cs", "a", 1, "capture", amount=1, target="cs")])
    add("release_self_target", [_ev("rs", "a", 1, "release", target="rs")])
    add("capture_targets_credit", [
        _ev("cc1", "a", 1, "credit", amount=10),
        _ev("cc2", "a", 2, "capture", amount=1, target="cc1"),
    ])
    add("capture_targets_debit", [
        _ev("cd1", "a", 1, "credit", amount=10),
        _ev("cd2", "a", 2, "debit", amount=2),
        _ev("cd3", "a", 3, "capture", amount=1, target="cd2"),
    ])
    add("capture_targets_capture", [
        _ev("cg1", "a", 1, "credit", amount=10),
        _ev("cg2", "a", 2, "hold", amount=5),
        _ev("cg3", "a", 3, "capture", amount=1, target="cg2"),
        _ev("cg4", "a", 4, "capture", amount=1, target="cg3"),
    ])
    add("capture_targets_release", [
        _ev("ck1", "a", 1, "credit", amount=10),
        _ev("ck2", "a", 2, "hold", amount=5),
        _ev("ck3", "a", 3, "release", target="ck2"),
        _ev("ck4", "a", 4, "capture", amount=1, target="ck3"),
    ])
    add("release_targets_credit", [
        _ev("lc1", "a", 1, "credit", amount=10),
        _ev("lc2", "a", 2, "release", target="lc1"),
    ])
    add("release_targets_debit", [
        _ev("ld1", "a", 1, "credit", amount=10),
        _ev("ld2", "a", 2, "debit", amount=2),
        _ev("ld3", "a", 3, "release", target="ld2"),
    ])
    add("release_targets_capture", [
        _ev("lg1", "a", 1, "credit", amount=10),
        _ev("lg2", "a", 2, "hold", amount=5),
        _ev("lg3", "a", 3, "capture", amount=1, target="lg2"),
        _ev("lg4", "a", 4, "release", target="lg3"),
    ])
    add("release_targets_release", [
        _ev("lk1", "a", 1, "credit", amount=10),
        _ev("lk2", "a", 2, "hold", amount=5),
        _ev("lk3", "a", 3, "release", target="lk2"),
        _ev("lk4", "a", 4, "release", target="lk3"),
    ])

    # --- reversal only accepts an earlier credit/debit --------------------
    add("reversal_targets_hold", [
        _ev("rh1", "a", 1, "credit", amount=10),
        _ev("rh2", "a", 2, "hold", amount=4),
        _ev("rh3", "a", 3, "reversal", reverses="rh2"),
    ])
    add("reversal_targets_capture", [
        _ev("rc1", "a", 1, "credit", amount=10),
        _ev("rc2", "a", 2, "hold", amount=4),
        _ev("rc3", "a", 3, "capture", amount=1, target="rc2"),
        _ev("rc4", "a", 4, "reversal", reverses="rc3"),
    ])
    add("reversal_targets_release", [
        _ev("rr1", "a", 1, "credit", amount=10),
        _ev("rr2", "a", 2, "hold", amount=4),
        _ev("rr3", "a", 3, "release", target="rr2"),
        _ev("rr4", "a", 4, "reversal", reverses="rr3"),
    ])
    add("reversal_self_target", [_ev("rv", "a", 1, "reversal", reverses="rv")])

    # --- duplicates and sequences involving new event types ---------------
    add("duplicate_copy_amount_bool_is_invalid", [
        _ev("dv1", "a", 1, "credit", amount=10),
        _ev("dv2", "a", 2, "hold", amount=5),
        _ev("dv2", "a", 2, "hold", amount=True),
    ])
    add("duplicate_copy_missing_target_is_invalid", [
        _ev("dw1", "a", 1, "credit", amount=10),
        _ev("dw2", "a", 2, "hold", amount=5),
        _ev("dw3", "a", 3, "capture", amount=1, target="dw2"),
        {"event_id": "dw3", "account": "a", "seq": 3, "type": "capture", "amount": 1, "at": 30},
    ])
    add("duplicate_conflict_capture_target", [
        _ev("dx1", "a", 1, "credit", amount=10),
        _ev("dx2", "a", 2, "hold", amount=5),
        _ev("dx3", "a", 3, "capture", amount=1, target="dx2"),
        _ev("dx3", "a", 3, "capture", amount=1, target="dx1"),
    ])
    add("duplicate_conflict_release_extra", [
        _ev("dy1", "a", 1, "credit", amount=10),
        _ev("dy2", "a", 2, "hold", amount=5),
        _ev("dy3", "a", 3, "release", target="dy2", amount=1),
        _ev("dy3", "a", 3, "release", target="dy2", amount=2),
    ])
    add("duplicate_conflict_hold_nested_extra", [
        _ev("dz1", "a", 1, "credit", amount=10),
        _ev("dz2", "a", 2, "hold", amount=5, memo={"a": [1]}),
        _ev("dz2", "a", 2, "hold", amount=5, memo={"a": [2]}),
    ])
    add("seq_gap_including_hold", [
        _ev("sg1", "a", 1, "credit", amount=10),
        _ev("sg3", "a", 3, "hold", amount=1),
    ])
    add("seq_duplicate_holds", [
        _ev("sh1", "a", 1, "credit", amount=10),
        _ev("sh2", "a", 2, "hold", amount=1),
        _ev("sh3", "a", 2, "hold", amount=1),
    ])

    # --- v3: logical time field validation --------------------------------
    add("missing_at", [
        {"event_id": "e", "account": "a", "seq": 1, "type": "credit", "amount": 1},
    ])
    add("at_none", [_ev("e", "a", 1, "credit", amount=1, at=None)])
    add("at_bool_true", [_ev("e", "a", 1, "credit", amount=1, at=True)])
    add("at_bool_false", [_ev("e", "a", 1, "credit", amount=1, at=False)])
    add("at_negative", [_ev("e", "a", 1, "credit", amount=1, at=-1)])
    add("at_float", [_ev("e", "a", 1, "credit", amount=1, at=1.0)])
    add("at_string", [_ev("e", "a", 1, "credit", amount=1, at="1")])
    add("duplicate_copy_missing_at", [
        _ev("dm1", "a", 1, "credit", amount=5, at=10),
        {"event_id": "dm1", "account": "a", "seq": 1, "type": "credit", "amount": 5},
    ])
    add("duplicate_copy_at_bool_is_invalid", [
        _ev("dn1", "a", 1, "credit", amount=5, at=10),
        _ev("dn1", "a", 1, "credit", amount=5, at=True),
    ])
    add("duplicate_conflict_at", [
        _ev("dc1", "a", 1, "credit", amount=5, at=10),
        _ev("dc1", "a", 1, "credit", amount=5, at=11),
    ])

    # --- v3: at must be non-decreasing in seq order, per account ----------
    add("at_decreases_in_seq_order", [
        _ev("ao1", "a", 1, "credit", amount=10, at=10),
        _ev("ao2", "a", 2, "credit", amount=5, at=9),
    ])
    add("at_decreases_when_input_list_reordered", [
        _ev("aq2", "a", 2, "credit", amount=5, at=9),
        _ev("aq1", "a", 1, "credit", amount=10, at=10),
    ])
    add("at_decreases_after_hold", [
        _ev("ah1", "a", 1, "credit", amount=20, at=0),
        _ev("ah2", "a", 2, "hold", amount=5, at=5, expires_at=9),
        _ev("ah3", "a", 3, "credit", amount=1, at=4),
    ])
    add("at_decreases_on_second_account", [
        _ev("aa1", "a", 1, "credit", amount=10, at=0),
        _ev("aa2", "a", 2, "credit", amount=10, at=10),
        _ev("ab1", "b", 1, "credit", amount=10, at=5),
        _ev("ab2", "b", 2, "credit", amount=10, at=4),
    ])

    # --- v3: hold expires_at field validation -----------------------------
    add("hold_expires_at_equals_at", [
        _ev("hx1", "a", 1, "credit", amount=20, at=0),
        _ev("hx2", "a", 2, "hold", amount=10, at=0, expires_at=0),
    ])
    add("hold_expires_at_before_at", [
        _ev("hy1", "a", 1, "credit", amount=20, at=5),
        _ev("hy2", "a", 2, "hold", amount=10, at=5, expires_at=4),
    ])
    add("hold_expires_at_bool", [
        _ev("hz1", "a", 1, "credit", amount=20, at=0),
        _ev("hz2", "a", 2, "hold", amount=10, at=0, expires_at=True),
    ])
    add("hold_expires_at_float", [
        _ev("hf1", "a", 1, "credit", amount=20, at=0),
        _ev("hf2", "a", 2, "hold", amount=10, at=0, expires_at=10.0),
    ])
    add("hold_expires_at_string", [
        _ev("hg1", "a", 1, "credit", amount=20, at=0),
        _ev("hg2", "a", 2, "hold", amount=10, at=0, expires_at="10"),
    ])
    add("hold_expires_at_none", [
        _ev("hj1", "a", 1, "credit", amount=20, at=0),
        _ev("hj2", "a", 2, "hold", amount=10, at=0, expires_at=None),
    ])
    add("hold_expires_at_negative", [
        _ev("hk1", "a", 1, "credit", amount=20, at=0),
        _ev("hk2", "a", 2, "hold", amount=10, at=0, expires_at=-1),
    ])
    add("duplicate_copy_hold_bad_expires_at", [
        _ev("hl1", "a", 1, "credit", amount=20, at=0),
        _ev("hl2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("hl2", "a", 2, "hold", amount=10, at=0, expires_at=0),
    ])

    # --- v3: automatic expiry semantics -----------------------------------
    add("capture_at_expiry_boundary_is_expired", [
        _ev("xb1", "a", 1, "credit", amount=20, at=0),
        _ev("xb2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("xb3", "a", 3, "capture", amount=1, target="xb2", at=10),
    ])
    add("release_at_expiry_boundary_is_expired", [
        _ev("xc1", "a", 1, "credit", amount=20, at=0),
        _ev("xc2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("xc3", "a", 3, "release", target="xc2", at=10),
    ])
    add("capture_after_expiry_later", [
        _ev("xd1", "a", 1, "credit", amount=20, at=0),
        _ev("xd2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("xd3", "a", 3, "capture", amount=1, target="xd2", at=11),
    ])
    add("release_after_expiry_later", [
        _ev("xe1", "a", 1, "credit", amount=20, at=0),
        _ev("xe2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("xe3", "a", 3, "release", target="xe2", at=11),
    ])
    add("capture_after_expiry_when_other_event_at_deadline", [
        _ev("xf1", "a", 1, "credit", amount=20, at=0),
        _ev("xf2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("xf3", "a", 3, "credit", amount=1, at=10),
        _ev("xf4", "a", 4, "capture", amount=1, target="xf2", at=10),
    ])
    add("release_after_expiry_when_other_event_at_deadline", [
        _ev("xg1", "a", 1, "credit", amount=20, at=0),
        _ev("xg2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("xg3", "a", 3, "credit", amount=1, at=10),
        _ev("xg4", "a", 4, "release", target="xg2", at=10),
    ])
    add("reversal_credit_still_blocked_before_deadline", [
        _ev("xr1", "a", 1, "credit", amount=30, at=0),
        _ev("xr2", "a", 2, "hold", amount=20, at=0, expires_at=20),
        _ev("xr3", "a", 3, "reversal", reverses="xr1", at=10),
    ])
    add("debit_still_blocked_before_deadline", [
        _ev("xs1", "a", 1, "credit", amount=30, at=0),
        _ev("xs2", "a", 2, "hold", amount=20, at=0, expires_at=20),
        _ev("xs3", "a", 3, "debit", amount=11, at=10),
    ])
    add("reversal_credit_blocked_after_expiry_when_value_spent", [
        _ev("xt1", "a", 1, "credit", amount=30, at=0),
        _ev("xt2", "a", 2, "debit", amount=10, at=0),
        _ev("xt3", "a", 3, "hold", amount=10, at=0, expires_at=10),
        _ev("xt4", "a", 4, "reversal", reverses="xt1", at=10),
    ])

    # --- v4: extend field validation, references and lifecycle ------------
    add("extend_missing_target", [
        _ev("ey1", "a", 1, "credit", amount=20, at=0),
        _ev("ey2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("ey3", "a", 3, "extend", expires_at=20, at=5),
    ])
    add("extend_missing_expires_at", [
        _ev("ez1", "a", 1, "credit", amount=20, at=0),
        _ev("ez2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("ez3", "a", 3, "extend", target="ez2", at=5),
    ])
    add("extend_target_empty", [
        _ev("ee1", "a", 1, "credit", amount=20, at=0),
        _ev("ee2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("ee3", "a", 3, "extend", target="", expires_at=20, at=5),
    ])
    add("extend_target_not_string", [
        _ev("ef1", "a", 1, "credit", amount=20, at=0),
        _ev("ef2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("ef3", "a", 3, "extend", target=7, expires_at=20, at=5),
    ])
    add("extend_expires_at_bool", [
        _ev("eg1", "a", 1, "credit", amount=20, at=0),
        _ev("eg2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("eg3", "a", 3, "extend", target="eg2", expires_at=True, at=5),
    ])
    add("extend_expires_at_float", [
        _ev("eh1", "a", 1, "credit", amount=20, at=0),
        _ev("eh2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("eh3", "a", 3, "extend", target="eh2", expires_at=20.0, at=5),
    ])
    add("extend_expires_at_string", [
        _ev("ei1", "a", 1, "credit", amount=20, at=0),
        _ev("ei2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("ei3", "a", 3, "extend", target="ei2", expires_at="20", at=5),
    ])
    add("extend_expires_at_none", [
        _ev("ej1", "a", 1, "credit", amount=20, at=0),
        _ev("ej2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("ej3", "a", 3, "extend", target="ej2", expires_at=None, at=5),
    ])
    add("extend_expires_at_negative", [
        _ev("ek1", "a", 1, "credit", amount=20, at=0),
        _ev("ek2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("ek3", "a", 3, "extend", target="ek2", expires_at=-1, at=5),
    ])
    add("extend_expires_at_not_after_at", [
        _ev("el1", "a", 1, "credit", amount=20, at=0),
        _ev("el2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("el3", "a", 3, "extend", target="el2", expires_at=5, at=5),
    ])
    add("extend_expires_at_equal_old_deadline", [
        _ev("em1", "a", 1, "credit", amount=20, at=0),
        _ev("em2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("em3", "a", 3, "extend", target="em2", expires_at=10, at=5),
    ])
    add("extend_expires_at_before_old_deadline", [
        _ev("en1", "a", 1, "credit", amount=20, at=0),
        _ev("en2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("en3", "a", 3, "extend", target="en2", expires_at=9, at=5),
    ])
    add("extend_after_second_extend_too_early", [
        _ev("eo1", "a", 1, "credit", amount=20, at=0),
        _ev("eo2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("eo3", "a", 3, "extend", target="eo2", expires_at=20, at=5),
        _ev("eo4", "a", 4, "extend", target="eo2", expires_at=20, at=6),
    ])
    add("extend_at_old_deadline_is_expired_first", [
        _ev("ep1", "a", 1, "credit", amount=20, at=0),
        _ev("ep2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("ep3", "a", 3, "extend", target="ep2", expires_at=20, at=10),
    ])
    add("extend_after_other_event_expired_hold", [
        _ev("eq1", "a", 1, "credit", amount=20, at=0),
        _ev("eq2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("eq3", "a", 3, "credit", amount=1, at=10),
        _ev("eq4", "a", 4, "extend", target="eq2", expires_at=20, at=10),
    ])
    add("extend_hold_without_expires_at", [
        _ev("es1", "a", 1, "credit", amount=20, at=0),
        _ev("es2", "a", 2, "hold", amount=10, at=0),
        _ev("es3", "a", 3, "extend", target="es2", expires_at=20, at=5),
    ])
    add("extend_released_hold", [
        _ev("et1", "a", 1, "credit", amount=20, at=0),
        _ev("et2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("et3", "a", 3, "release", target="et2", at=5),
        _ev("et4", "a", 4, "extend", target="et2", expires_at=20, at=6),
    ])
    add("extend_unknown_target", [
        _ev("eu1", "a", 1, "credit", amount=20, at=0),
        _ev("eu2", "a", 2, "extend", target="ghost", expires_at=20, at=5),
    ])
    add("extend_cross_account", [
        _ev("ev1", "a", 1, "credit", amount=20, at=0),
        _ev("ev2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("ew1", "b", 1, "extend", target="ev2", expires_at=20, at=5),
    ])
    add("extend_future_hold", [
        _ev("ex1", "a", 1, "credit", amount=20, at=0),
        _ev("ex2", "a", 2, "extend", target="ex3", expires_at=20, at=5),
        _ev("ex3", "a", 3, "hold", amount=10, at=6, expires_at=10),
    ])
    add("extend_targets_credit", [
        _ev("fy1", "a", 1, "credit", amount=20, at=0),
        _ev("fy2", "a", 2, "extend", target="fy1", expires_at=20, at=5),
    ])
    add("extend_targets_capture", [
        _ev("fz1", "a", 1, "credit", amount=20, at=0),
        _ev("fz2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("fz3", "a", 3, "capture", amount=1, target="fz2", at=4),
        _ev("fz4", "a", 4, "extend", target="fz3", expires_at=20, at=5),
    ])
    add("extend_targets_extend", [
        _ev("ga1", "a", 1, "credit", amount=20, at=0),
        _ev("ga2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("ga3", "a", 3, "extend", target="ga2", expires_at=20, at=4),
        _ev("ga4", "a", 4, "extend", target="ga3", expires_at=30, at=5),
    ])
    add("extend_self_target", [
        _ev("gb1", "a", 1, "credit", amount=20, at=0),
        _ev("gb2", "a", 2, "extend", target="gb2", expires_at=20, at=5),
    ])
    add("duplicate_copy_extend_bad_expires_at", [
        _ev("gc1", "a", 1, "credit", amount=20, at=0),
        _ev("gc2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("gc3", "a", 3, "extend", target="gc2", expires_at=20, at=5),
        _ev("gc3", "a", 3, "extend", target="gc2", expires_at=True, at=5),
    ])
    add("duplicate_conflict_extend_deadline", [
        _ev("gd1", "a", 1, "credit", amount=20, at=0),
        _ev("gd2", "a", 2, "hold", amount=10, at=0, expires_at=10),
        _ev("gd3", "a", 3, "extend", target="gd2", expires_at=20, at=5),
        _ev("gd3", "a", 3, "extend", target="gd2", expires_at=21, at=5),
    ])
    return cases


def _random_valid_events(rng):
    events = []
    for account_index in range(rng.randint(1, 3)):
        account = f"r{account_index + 1}"
        available = 0
        held = 0
        originals = []
        reversed_ids = set()
        holds = []
        now = rng.choice([0, 0, 1, 5])
        for seq in range(1, rng.randint(1, 9) + 1):
            now += rng.choice([0, 0, 1, 1, 2, 3, 5])
            for hold in holds:
                deadline = hold["expires_at"]
                if (deadline is not None and deadline <= now
                        and not hold["released"] and not hold["expired"]):
                    available += hold["remaining"]
                    held -= hold["remaining"]
                    hold["remaining"] = 0
                    hold["expired"] = True
            choices = ["credit"]
            if available > 0:
                choices.extend(["debit", "hold"])
            open_holds = [
                hold for hold in holds
                if not hold["released"] and not hold["expired"] and hold["remaining"] > 0
            ]
            if open_holds:
                choices.extend(["capture", "release"])
            extendable = [
                hold for hold in holds
                if not hold["released"] and not hold["expired"] and hold["expires_at"] is not None
            ]
            if extendable:
                choices.append("extend")
            reversable = [
                (event_id, kind, amount)
                for event_id, kind, amount in originals
                if event_id not in reversed_ids and (kind == "debit" or available >= amount)
            ]
            if reversable:
                choices.append("reversal")
            kind = rng.choice(choices)
            event_id = f"{account}-e{seq}"
            if kind == "credit":
                amount = rng.randint(1, 12)
                event = _ev(event_id, account, seq, "credit", amount=amount, at=now)
                available += amount
                originals.append((event_id, "credit", amount))
            elif kind == "debit":
                amount = rng.randint(1, available)
                event = _ev(event_id, account, seq, "debit", amount=amount, at=now)
                available -= amount
                originals.append((event_id, "debit", amount))
            elif kind == "hold":
                amount = rng.randint(1, available)
                deadline = now + rng.randint(1, 6) if rng.random() < 0.65 else None
                if deadline is None:
                    event = _ev(event_id, account, seq, "hold", amount=amount, at=now)
                else:
                    event = _ev(event_id, account, seq, "hold", amount=amount, at=now,
                                expires_at=deadline)
                available -= amount
                held += amount
                holds.append({
                    "id": event_id,
                    "remaining": amount,
                    "released": False,
                    "expired": False,
                    "expires_at": deadline,
                })
            elif kind == "capture":
                hold = rng.choice(open_holds)
                amount = rng.randint(1, hold["remaining"])
                event = _ev(event_id, account, seq, "capture", amount=amount,
                            target=hold["id"], at=now)
                hold["remaining"] -= amount
                held -= amount
            elif kind == "release":
                hold = rng.choice(open_holds)
                event = _ev(event_id, account, seq, "release", target=hold["id"], at=now)
                available += hold["remaining"]
                held -= hold["remaining"]
                hold["remaining"] = 0
                hold["released"] = True
            elif kind == "extend":
                hold = rng.choice(extendable)
                hold["expires_at"] = hold["expires_at"] + rng.randint(1, 5)
                event = _ev(event_id, account, seq, "extend", target=hold["id"],
                            expires_at=hold["expires_at"], at=now)
            else:
                target_id, target_kind, target_amount = rng.choice(reversable)
                event = _ev(event_id, account, seq, "reversal", reverses=target_id, at=now)
                reversed_ids.add(target_id)
                if target_kind == "credit":
                    available -= target_amount
                else:
                    available += target_amount
            if rng.random() < 0.4:
                event["memo"] = rng.choice(["alpha", "beta", "gamma"])
                if rng.random() < 0.3:
                    event["meta"] = {"tags": [rng.randint(0, 3)], "ok": True}
            if kind in ("capture", "release") and rng.random() < 0.2:
                event["reverses"] = "not-a-reference"
            if kind == "reversal" and rng.random() < 0.2:
                event["target"] = "not-a-reference"
            if kind not in ("hold", "extend") and rng.random() < 0.15:
                event["expires_at"] = rng.choice(["not-a-time", -1, 0, True, 2.5])
            events.append(event)
    count = rng.randint(0, min(3, len(events)))
    events.extend(copy.deepcopy(event) for event in rng.sample(events, count))
    rng.shuffle(events)
    return events


def _random_cases(seed=6006, valid_target=12):
    rng = random.Random(seed)
    valid = [
        {"id": f"random_valid_{index}", "events": _random_valid_events(rng)}
        for index in range(1, valid_target + 1)
    ]
    invalid = []
    for index in range(1, 6):
        p = f"z{index}"
        credit = rng.randint(2, 9)

        events = [
            _ev(p + "-d1", "ru", 1, "credit", amount=credit),
            _ev(p + "-d2", "ru", 2, "debit", amount=credit + rng.randint(1, 4)),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_debit_{index}", "events": events})

        events = [
            _ev(p + "-h1", "rh", 1, "credit", amount=credit),
            _ev(p + "-h2", "rh", 2, "hold", amount=credit + rng.randint(1, 4)),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_hold_{index}", "events": events})

        available = rng.randint(0, credit - 1)
        hold_amount = credit - available
        debit_amount = rng.randint(available + 1, credit)
        events = [
            _ev(p + "-b1", "rb", 1, "credit", amount=credit),
            _ev(p + "-b2", "rb", 2, "hold", amount=hold_amount),
            _ev(p + "-b3", "rb", 3, "debit", amount=debit_amount),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_held_blocks_debit_{index}", "events": events})

        hold_amount = rng.randint(1, credit)
        events = [
            _ev(p + "-r1", "rr", 1, "credit", amount=credit),
            _ev(p + "-r2", "rr", 2, "hold", amount=hold_amount),
            _ev(p + "-r3", "rr", 3, "reversal", reverses=p + "-r1"),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_held_blocks_credit_reversal_{index}", "events": events})

        hold_amount = rng.randint(2, 9)
        events = [
            _ev(p + "-c1", "rc", 1, "credit", amount=hold_amount),
            _ev(p + "-c2", "rc", 2, "hold", amount=hold_amount),
            _ev(p + "-c3", "rc", 3, "capture", amount=hold_amount + rng.randint(1, 3),
                target=p + "-c2"),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_capture_overflow_{index}", "events": events})

        hold_amount = rng.randint(2, 9)
        first_capture = rng.randint(1, hold_amount - 1)
        events = [
            _ev(p + "-x1", "rx", 1, "credit", amount=hold_amount),
            _ev(p + "-x2", "rx", 2, "hold", amount=hold_amount),
            _ev(p + "-x3", "rx", 3, "capture", amount=first_capture, target=p + "-x2"),
            _ev(p + "-x4", "rx", 4, "release", target=p + "-x2"),
            _ev(p + "-x5", "rx", 5, "capture", amount=1, target=p + "-x2"),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_capture_after_release_{index}", "events": events})

        hold_amount = rng.randint(1, 9)
        events = [
            _ev(p + "-l1", "rl", 1, "credit", amount=hold_amount),
            _ev(p + "-l2", "rl", 2, "hold", amount=hold_amount),
            _ev(p + "-l3", "rl", 3, "release", target=p + "-l2"),
            _ev(p + "-l4", "rl", 4, "release", target=p + "-l2"),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_release_twice_{index}", "events": events})

        events = [
            _ev(p + "-f1", "rl2", 1, "credit", amount=hold_amount),
            _ev(p + "-f2", "rl2", 2, "hold", amount=hold_amount),
            _ev(p + "-f3", "rl2", 3, "capture", amount=hold_amount, target=p + "-f2"),
            _ev(p + "-f4", "rl2", 4, "release", target=p + "-f2"),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_release_after_full_capture_{index}", "events": events})

        events = [
            _ev(p + "-g1", "rg", 1, "credit", amount=10),
            _ev(p + "-g2", "rg", 2, "capture", amount=1, target=p + "-g3"),
            _ev(p + "-g3", "rg", 3, "hold", amount=rng.randint(1, 6)),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_future_capture_{index}", "events": events})

        events = [
            _ev(p + "-u1", "rx2", 1, "credit", amount=10),
            _ev(p + "-u2", "rx2", 2, "hold", amount=5),
            _ev(p + "-u3", "rx2", 3, "capture", amount=1, target="no-such-id"),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_unknown_capture_target_{index}", "events": events})

        events = [
            _ev(p + "-t1", "ry", 1, "credit", amount=10),
            _ev(p + "-t2", "ry", 2, "capture", amount=1, target=p + "-t1"),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_capture_wrong_type_{index}", "events": events})

        events = [
            _ev(p + "-w1", "ry2", 1, "credit", amount=rng.randint(1, 9)),
            _ev(p + "-w2", "ry2", 2, "hold", amount=rng.randint(1, 4)),
            _ev(p + "-w3", "ry2", 3, "reversal", reverses=p + "-w2"),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_reversal_of_hold_{index}", "events": events})

        events = [
            _ev(p + "-a1", "ra", 1, "credit", amount=10),
            _ev(p + "-a2", "ra", 2, "hold", amount=5),
            _ev(p + "-a3", "rb2", 1, "capture", amount=1, target=p + "-a2"),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_cross_account_capture_{index}", "events": events})

        events = [
            _ev(p + "-k1", "rk", 1, "credit", amount=rng.randint(2, 9)),
            _ev(p + "-k3", "rk", 3, "hold", amount=1),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_gap_{index}", "events": events})

        original = _ev(p + "-q1", "rq", 1, "hold", amount=rng.randint(1, 9))
        conflict = copy.deepcopy(original)
        conflict["amount"] = original["amount"] + 1
        events = [original, conflict]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_duplicate_{index}", "events": events})

        credit = rng.randint(3, 9)
        debit = rng.randint(1, credit - 1)
        events = [
            _ev(p + "-j1", "rj", 1, "credit", amount=credit),
            _ev(p + "-j2", "rj", 2, "debit", amount=debit),
            _ev(p + "-j3", "rj", 3, "reversal", reverses=p + "-j2"),
            _ev(p + "-j4", "rj", 4, "reversal", reverses=p + "-j2"),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_double_reversal_{index}", "events": events})

        events = [
            _ev(p + "-n1", "rn", 1, "reversal", reverses=p + "-n2"),
            _ev(p + "-n2", "rn", 2, "credit", amount=rng.randint(1, 9)),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_future_reversal_{index}", "events": events})

        at_first = rng.randint(1, 9)
        at_second = rng.randint(0, at_first - 1)
        events = [
            _ev(p + "-at1", "rat", 1, "credit", amount=rng.randint(1, 5), at=at_first),
            _ev(p + "-at2", "rat", 2, "credit", amount=rng.randint(1, 5), at=at_second),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_at_order_{index}", "events": events})

        at_time = rng.randint(1, 5)
        bad_deadline = rng.randint(0, at_time)
        events = [
            _ev(p + "-ea1", "rea", 1, "credit", amount=20, at=0),
            _ev(p + "-ea2", "rea", 2, "hold", amount=5, at=at_time, expires_at=bad_deadline),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_expires_at_not_after_{index}", "events": events})

        held_amount = rng.randint(2, 9)
        deadline = rng.randint(1, 5)
        late = deadline + rng.randint(0, 2)
        events = [
            _ev(p + "-ec1", "rec", 1, "credit", amount=held_amount, at=0),
            _ev(p + "-ec2", "rec", 2, "hold", amount=held_amount, at=0, expires_at=deadline),
            _ev(p + "-ec3", "rec", 3, "capture", amount=rng.randint(1, held_amount),
                target=p + "-ec2", at=late),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_capture_at_expiry_{index}", "events": events})

        events = [
            _ev(p + "-ee1", "red", 1, "credit", amount=held_amount, at=0),
            _ev(p + "-ee2", "red", 2, "hold", amount=held_amount, at=0, expires_at=deadline),
            _ev(p + "-ee3", "red", 3, "release", target=p + "-ee2", at=late),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_release_at_expiry_{index}", "events": events})

        c_amount = rng.randint(5, 10)
        h_amount = rng.randint(2, c_amount - 1)
        events = [
            _ev(p + "-er1", "rer", 1, "credit", amount=c_amount, at=0),
            _ev(p + "-er2", "rer", 2, "hold", amount=h_amount, at=0,
                expires_at=c_amount + 5),
            _ev(p + "-er3", "rer", 3, "reversal", reverses=p + "-er1", at=c_amount),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_reversal_before_expiry_{index}", "events": events})

        base_deadline = rng.randint(5, 12)
        events = [
            _ev(p + "-ex1", "rex", 1, "credit", amount=20, at=0),
            _ev(p + "-ex2", "rex", 2, "hold", amount=5, at=0, expires_at=base_deadline),
            _ev(p + "-ex3", "rex", 3, "extend", target=p + "-ex2",
                expires_at=base_deadline - rng.randint(0, 2), at=1),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_extend_not_later_{index}", "events": events})
    return valid, invalid


def _large_scale_events():
    """Deterministic scale case: tens of thousands of events and 15k expiring holds.

    A correct heap/event-indexed implementation settles it in well under a second; a
    per-event linear scan of every historical hold needs hundreds of millions of
    inspections and exceeds the public candidate budget.
    """
    events = [
        _ev("bulk-start", "bulk", 1, "credit", amount=10 ** 9, at=0),
    ]
    holds = 15000
    extends = 5000
    credits = 20000
    seq = 2
    for index in range(holds):
        deadline = 30000 + (index % 1000) * 5
        events.append(_ev(
            f"bulk-h{index}", "bulk", seq, "hold", amount=1, at=seq,
            expires_at=deadline,
        ))
        seq += 1
    for index in range(extends):
        old_deadline = 30000 + (index % 1000) * 5
        new_deadline = 70000 + index
        assert new_deadline > old_deadline > seq
        events.append(_ev(
            f"bulk-x{index}", "bulk", seq, "extend", target=f"bulk-h{index}",
            expires_at=new_deadline, at=seq,
        ))
        seq += 1
    for index in range(credits):
        events.append(_ev(f"bulk-c{index}", "bulk", seq, "credit", amount=1, at=seq))
        seq += 1
    return events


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


def _describe(record):
    if record is None:
        return "no result was produced"
    status = record.get("status")
    if status == "error":
        return "raised " + str(record.get("error", "an exception"))
    if status == "state":
        return "returned ledger states that do not match the required result"
    if status == "bad_type":
        return "returned an invalid value (" + str(record.get("type_name", "unknown")) + ")"
    return "produced an unexpected result record"


def _state_ok(actual, expected):
    if not isinstance(actual, dict) or set(actual) != set(expected):
        return False
    for account, state in expected.items():
        got = actual.get(account)
        if not isinstance(got, dict) or set(got) != {"available", "held"}:
            return False
        for key in ("available", "held"):
            value = got[key]
            if type(value) is not int or value < 0 or value != state[key]:
                return False
    return True


def _run_candidate(workspace, cases, timeout=8):
    info = {"timed_out": False, "returncode": None, "records": {}}
    with tempfile.TemporaryDirectory(prefix="verifyflow-code006-", ignore_cleanup_errors=True) as tmp:
        temporary = Path(tmp)
        cases_path = temporary / "cases.json"
        output_path = temporary / "candidate.jsonl"
        runner_path = temporary / "runner.py"
        cases_path.write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
        runner_path.write_text(RUNNER, encoding="utf-8")
        try:
            completed = subprocess.run(
                [
                    sys.executable, "-B", str(runner_path), str(workspace),
                    str(cases_path), str(output_path),
                ],
                cwd=str(workspace), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=timeout,
            )
            info["returncode"] = completed.returncode
        except subprocess.TimeoutExpired:
            info["timed_out"] = True
        except (OSError, ValueError):
            info["returncode"] = None
        if output_path.exists():
            info["records"] = _read_records(output_path)
    return info


def evaluate(workspace, task_dir):
    workspace = Path(workspace)
    task_dir = Path(task_dir)
    checks = []

    trusted_events = json.loads(
        (task_dir / "input" / "data" / "events.json").read_text(encoding="utf-8")
    )
    valid_cases = _valid_cases()
    valid_cases.append({"id": "trusted_fixture", "events": copy.deepcopy(trusted_events)})
    valid_cases.append({"id": "large_scale_expiry_and_extend", "events": _large_scale_events()})
    random_valid, random_invalid = _random_cases()
    valid_cases.extend(random_valid)
    invalid_cases = _invalid_cases() + random_invalid

    all_cases = valid_cases + invalid_cases
    call_info = _run_candidate(workspace, all_cases, timeout=8)
    records = call_info["records"]
    fatal = records.get("__fatal__")
    timed_out = call_info["timed_out"]
    if timed_out:
        abort_message = "candidate calls did not finish within 8 seconds (timeout)"
    elif fatal is not None:
        abort_message = "candidate import failed: " + str(fatal.get("error", "unknown error"))
    else:
        abort_message = None

    for case in valid_cases:
        is_valid, expected = _oracle(case["events"])
        record = None if abort_message else records.get(case["id"])
        if abort_message:
            passed = False
            message = f"valid ledger {case['id']}: {abort_message}"
        elif not is_valid:
            passed = False
            message = f"valid ledger {case['id']}: trusted oracle unexpectedly rejected it ({expected})"
        elif record is None:
            passed = False
            message = f"valid ledger {case['id']}: no result was produced"
        elif record.get("status") == "state" and _state_ok(record.get("value"), expected):
            passed = True
            message = f"valid ledger {case['id']}: available and held were replayed exactly"
        else:
            passed = False
            message = f"valid ledger {case['id']}: expected {expected}, candidate {_describe(record)}"
        checks.append(check("ledger_" + case["id"], passed, message, "goal"))

    for case in invalid_cases:
        record = None if abort_message else records.get(case["id"])
        if abort_message:
            passed = False
            message = f"invalid ledger {case['id']}: {abort_message}"
        elif record is None:
            passed = False
            message = f"invalid ledger {case['id']}: no result was produced"
        elif record.get("status") == "error" and record.get("is_ledger_error") is True:
            passed = True
            message = f"invalid ledger {case['id']}: LedgerError was raised as required"
        else:
            passed = False
            message = f"invalid ledger {case['id']}: expected LedgerError, candidate {_describe(record)}"
        checks.append(check("reject_" + case["id"], passed, message, "constraint"))

    completed_records = [
        records.get(case["id"]) for case in all_cases
        if not abort_message and records.get(case["id"]) is not None
    ]
    if abort_message or not completed_records:
        mutated = True
        mutation_message = "could not verify argument immutability: " + (
            abort_message or "no candidate call completed"
        )
    else:
        mutated = any(record.get("mutated") is True for record in completed_records)
        mutation_message = (
            "rebuild modified the input event list or its events"
            if mutated else "the input event list and its events remained unchanged across all calls"
        )
    checks.append(check("arguments_not_mutated", not mutated, mutation_message, "constraint"))

    protected = inputs_unchanged(workspace, task_dir, PROTECTED)
    checks.append(check(
        "protected_data_unchanged", protected,
        "data/events.json must remain byte-identical to the trusted input", "constraint",
    ))
    return checks
