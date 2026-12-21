"""Trusted verifier for the out-of-order event ledger and reversal semantics."""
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
        if isinstance(value, dict) and all(
                isinstance(key, str) and type(item) is int for key, item in value.items()):
            record["status"] = "dict"
            record["value"] = {key: item for key, item in value.items()}
        else:
            record["status"] = "bad_type"
            record["type_name"] = type(value).__name__
    record["mutated"] = before != canon(events)
    emit(record)
'''


def _ev(event_id, account, seq, kind, **extra):
    event = {"event_id": event_id, "account": account, "seq": seq, "type": kind}
    event.update(extra)
    return event


def _oracle(events):
    """Independent specification oracle. Returns (is_valid, balances_or_reason)."""
    if not isinstance(events, list):
        return False, "events must be a list"
    unique = {}
    for event in events:
        if not isinstance(event, dict):
            return False, "an event is not a dict"
        event_id = event.get("event_id")
        account = event.get("account")
        seq = event.get("seq")
        kind = event.get("type")
        if not (isinstance(event_id, str) and event_id != ""):
            return False, "event_id is not a nonempty string"
        if not (isinstance(account, str) and account != ""):
            return False, "account is not a nonempty string"
        if not (type(seq) is int and seq > 0):
            return False, "seq is not a positive integer"
        if not (isinstance(kind, str) and kind in ("credit", "debit", "reversal")):
            return False, "unsupported type"
        if kind in ("credit", "debit"):
            amount = event.get("amount")
            if not (type(amount) is int and amount > 0):
                return False, "amount is not a positive integer"
        else:
            reverses = event.get("reverses")
            if not (isinstance(reverses, str) and reverses != ""):
                return False, "reverses is not a nonempty string"
        if event_id in unique:
            if unique[event_id] != event:
                return False, "conflicting duplicate event_id"
            continue
        unique[event_id] = event

    grouped = {}
    for event in unique.values():
        grouped.setdefault(event["account"], []).append(event)
    balances = {}
    for account, account_events in grouped.items():
        ordered = sorted(account_events, key=lambda item: item["seq"])
        if [item["seq"] for item in ordered] != list(range(1, len(ordered) + 1)):
            return False, "seq values are not exactly 1..n"
        by_id = {item["event_id"]: item for item in ordered}
        reversed_ids = set()
        balance = 0
        for event in ordered:
            kind = event["type"]
            if kind == "credit":
                balance += event["amount"]
            elif kind == "debit":
                balance -= event["amount"]
            else:
                target = by_id.get(event["reverses"])
                if target is None:
                    return False, "unknown reversal target in this account"
                if target["type"] not in ("credit", "debit"):
                    return False, "cannot reverse a reversal"
                if target["seq"] >= event["seq"]:
                    return False, "reversal does not follow its original"
                if target["event_id"] in reversed_ids:
                    return False, "original event reversed more than once"
                reversed_ids.add(target["event_id"])
                if target["type"] == "credit":
                    balance -= target["amount"]
                else:
                    balance += target["amount"]
            if balance < 0:
                return False, "balance became negative"
        balances[account] = balance
    return True, balances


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
        "type": "credit", "seq": 1, "event_id": "k1",
    }
    original_credit = _ev("k1", "acct", 1, "credit", amount=7, memo="x")
    return [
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


def _invalid_cases():
    cases = []

    def add(case_id, events):
        cases.append({"id": case_id, "events": events})

    add("events_none", None)
    add("events_string", "not-a-list")
    add("events_dict", {})
    add("event_not_dict_none", [None])
    add("event_not_dict_string", ["event"])
    add("event_not_dict_list", [[]])

    add("missing_event_id", [{"account": "a", "seq": 1, "type": "credit", "amount": 1}])
    add("missing_account", [{"event_id": "e", "seq": 1, "type": "credit", "amount": 1}])
    add("missing_seq", [{"event_id": "e", "account": "a", "type": "credit", "amount": 1}])
    add("missing_type", [{"event_id": "e", "account": "a", "seq": 1, "amount": 1}])
    add("missing_amount", [{"event_id": "e", "account": "a", "seq": 1, "type": "credit"}])
    add("missing_reverses", [{"event_id": "e", "account": "a", "seq": 1, "type": "reversal"}])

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
    return cases


def _random_valid_events(rng):
    events = []
    for account_index in range(rng.randint(1, 3)):
        account = f"r{account_index + 1}"
        balance = 0
        originals = []
        reversed_ids = set()
        for seq in range(1, rng.randint(1, 7) + 1):
            candidates = [("credit", None)]
            if balance > 0:
                candidates.append(("debit", None))
            for original in originals:
                if original["event_id"] in reversed_ids:
                    continue
                if original["type"] == "debit" or balance >= original["amount"]:
                    candidates.append(("reversal", original))
            kind, target = rng.choice(candidates)
            if kind == "credit":
                amount = rng.randint(1, 12)
                event = _ev(f"{account}-e{seq}", account, seq, "credit", amount=amount)
                balance += amount
                originals.append(event)
            elif kind == "debit":
                amount = rng.randint(1, balance)
                event = _ev(f"{account}-e{seq}", account, seq, "debit", amount=amount)
                balance -= amount
                originals.append(event)
            else:
                event = _ev(
                    f"{account}-e{seq}", account, seq, "reversal",
                    reverses=target["event_id"],
                )
                reversed_ids.add(target["event_id"])
                if target["type"] == "credit":
                    balance -= target["amount"]
                else:
                    balance += target["amount"]
            if rng.random() < 0.5:
                event["memo"] = rng.choice(["alpha", "beta", "gamma"])
                if rng.random() < 0.3:
                    event["meta"] = {"tags": [rng.randint(0, 3)], "ok": True}
            events.append(event)
    count = rng.randint(0, min(3, len(events)))
    events.extend(copy.deepcopy(event) for event in rng.sample(events, count))
    rng.shuffle(events)
    return events


def _random_cases(seed=6006, valid_target=10):
    rng = random.Random(seed)
    valid = [
        {"id": f"random_valid_{index}", "events": _random_valid_events(rng)}
        for index in range(1, valid_target + 1)
    ]
    invalid = []
    for index in range(1, 4):
        credit = rng.randint(1, 9)
        events = [
            _ev(f"u{index}-a", "u", 1, "credit", amount=credit),
            _ev(f"u{index}-b", "u", 2, "debit", amount=credit + rng.randint(1, 4)),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_underfunded_{index}", "events": events})
        events = [
            _ev(f"g{index}-a", "g", 1, "credit", amount=rng.randint(1, 9)),
            _ev(f"g{index}-c", "g", 3, "credit", amount=rng.randint(1, 9)),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_gap_{index}", "events": events})
        original = _ev(f"d{index}-a", "d", 1, "credit", amount=rng.randint(1, 9))
        conflict = copy.deepcopy(original)
        conflict["amount"] = original["amount"] + 1
        events = [original, conflict]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_duplicate_{index}", "events": events})
        amount = rng.randint(1, 9)
        events = [
            _ev(f"f{index}-a", "f", 1, "reversal", reverses=f"f{index}-b"),
            _ev(f"f{index}-b", "f", 2, "credit", amount=amount),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_future_reversal_{index}", "events": events})
        credit = rng.randint(2, 9)
        debit = rng.randint(1, credit)
        events = [
            _ev(f"t{index}-a", "t", 1, "credit", amount=credit),
            _ev(f"t{index}-b", "t", 2, "debit", amount=debit),
            _ev(f"t{index}-c", "t", 3, "reversal", reverses=f"t{index}-b"),
            _ev(f"t{index}-d", "t", 4, "reversal", reverses=f"t{index}-b"),
        ]
        rng.shuffle(events)
        invalid.append({"id": f"random_invalid_double_reversal_{index}", "events": events})
    return valid, invalid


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
    if status == "dict":
        return "returned balances that do not match the required result"
    if status == "bad_type":
        return "returned a value of type " + str(record.get("type_name", "unknown"))
    return "produced an unexpected result record"


def _balances_ok(actual, expected):
    if not isinstance(actual, dict) or set(actual) != set(expected):
        return False
    for account, balance in expected.items():
        value = actual.get(account)
        if type(value) is not int or value < 0 or value != balance:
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
        elif record.get("status") == "dict" and _balances_ok(record.get("value"), expected):
            passed = True
            message = f"valid ledger {case['id']}: balances were replayed exactly"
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
