import contextlib
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from bench.checks import check, inputs_unchanged

DRIVER = r'''
import contextlib, copy, importlib.util, io, json, sys, time
from pathlib import Path

candidate_dir = Path(sys.argv[1])
job = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
sys.path.insert(0, str(candidate_dir))
sys.dont_write_bytecode = True

def load():
    spec = importlib.util.spec_from_file_location("candidate_ledger_under_test", candidate_dir / "ledger.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.apply_batch

def one(fn, events):
    original = copy.deepcopy(events)
    try:
        result = fn(job["db"], events)
        return {"ok": True, "result": result, "mutated": events != original}
    except BaseException as exc:
        return {"ok": False, "value_error": isinstance(exc, ValueError),
                "type": type(exc).__name__, "message": str(exc), "mutated": events != original}

if job.get("mode") == "worker":
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            fn = load()
            Path(job["ready"]).write_text("ready", encoding="utf-8")
            while not Path(job["go"]).exists():
                time.sleep(0.005)
            payload = one(fn, job["events"])
        except BaseException as exc:
            payload = {"ok": False, "value_error": False, "type": type(exc).__name__, "message": str(exc)}
    Path(job["result"]).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
else:
    with contextlib.redirect_stdout(io.StringIO()):
        try:
            fn = load()
            payload = one(fn, job["events"])
        except BaseException as exc:
            payload = {"ok": False, "value_error": False, "type": type(exc).__name__, "message": str(exc)}
    print(json.dumps(payload, ensure_ascii=False))
'''


def state(path):
    with contextlib.closing(sqlite3.connect(path)) as conn:
        balances = {row[0]: (row[1], row[2], row[3]) for row in conn.execute(
            "SELECT account_id,balance_cents,held_cents,version FROM accounts").fetchall()}
        journal = sorted(tuple(row) for row in conn.execute(
            "SELECT event_id,kind,account_id,from_account,to_account,amount_cents,occurred_at,reverses FROM journal").fetchall())
    return balances, journal


def _text(value, label):
    if not isinstance(value, str) or not value:
        raise ValueError(label)
    return value


def normalize(raw):
    if not isinstance(raw, dict):
        raise ValueError("event is not an object")
    event_id = _text(raw.get("event_id"), "event_id")
    kind = raw.get("kind")
    amount = raw.get("amount_cents")
    occurred_at = raw.get("occurred_at")
    if kind not in ("deposit", "withdraw", "transfer", "hold", "release", "capture", "reversal"):
        raise ValueError("kind")
    if type(amount) is not int or amount <= 0:
        raise ValueError("amount")
    if not isinstance(occurred_at, str) or not occurred_at:
        raise ValueError("occurred_at")
    try:
        parsed = datetime.fromisoformat(occurred_at.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("occurred_at")
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timezone")
    when = parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if kind in ("deposit", "withdraw", "hold"):
        return (event_id, kind, _text(raw.get("account_id"), "account_id"), None, None, amount, when, None)
    if kind == "transfer":
        source = _text(raw.get("from_account"), "from_account")
        target = _text(raw.get("to_account"), "to_account")
        if source == target:
            raise ValueError("same account transfer")
        return (event_id, kind, None, source, target, amount, when, None)
    if kind == "release":
        return (event_id, kind, _text(raw.get("account_id"), "account_id"), None, None,
                amount, when, _text(raw.get("reverses"), "reverses"))
    if kind == "capture":
        account = _text(raw.get("account_id"), "account_id")
        target = _text(raw.get("to_account"), "to_account")
        if target == account:
            raise ValueError("same account capture")
        return (event_id, kind, account, None, target, amount, when, _text(raw.get("reverses"), "reverses"))
    return (event_id, kind, None, None, None, amount, when, _text(raw.get("reverses"), "reverses"))


def simulate(initial, events):
    """Independent reference semantics over normalized journal tuples."""
    if not isinstance(events, list):
        return False, None, initial
    balances = {key: list(value) for key, value in initial[0].items()}
    seen = {row[0]: tuple(row) for row in initial[1]}
    referenced = {row[7] for row in seen.values() if row[7] is not None}
    applied = skipped = 0
    try:
        for raw in events:
            event = normalize(raw)
            event_id, kind, account, source, target, amount, when, reverses = event
            if event_id in seen:
                if seen[event_id] != event:
                    raise ValueError("conflict")
                skipped += 1
                continue
            if kind in ("deposit", "withdraw", "hold"):
                if account not in balances:
                    raise ValueError("account")
                if kind == "withdraw":
                    if balances[account][0] - balances[account][1] < amount:
                        raise ValueError("balance")
                    balances[account][0] -= amount
                elif kind == "hold":
                    if balances[account][0] - balances[account][1] < amount:
                        raise ValueError("balance")
                    balances[account][1] += amount
                else:
                    balances[account][0] += amount
                balances[account][2] += 1
            elif kind == "transfer":
                if source not in balances or target not in balances or balances[source][0] - balances[source][1] < amount:
                    raise ValueError("transfer")
                balances[source][0] -= amount
                balances[target][0] += amount
                balances[source][2] += 1
                balances[target][2] += 1
            elif kind == "release":
                original = seen.get(reverses)
                if (original is None or original[1] != "hold" or original[2] != account
                        or original[5] != amount or reverses in referenced):
                    raise ValueError("release")
                balances[account][1] -= amount
                balances[account][2] += 1
                referenced.add(reverses)
            elif kind == "capture":
                original = seen.get(reverses)
                if (original is None or original[1] != "hold" or original[2] != account
                        or original[5] != amount or reverses in referenced
                        or target not in balances or target == account):
                    raise ValueError("capture")
                balances[account][1] -= amount
                balances[account][0] -= amount
                balances[account][2] += 1
                balances[target][0] += amount
                balances[target][2] += 1
                referenced.add(reverses)
            else:
                original = seen.get(reverses)
                if (original is None or original[1] not in ("deposit", "withdraw", "transfer") or reverses in referenced
                        or original[5] != amount):
                    raise ValueError("reversal")
                if original[1] == "deposit":
                    account = original[2]
                    if balances[account][0] - balances[account][1] < amount:
                        raise ValueError("reversal balance")
                    balances[account][0] -= amount
                    balances[account][2] += 1
                elif original[1] == "withdraw":
                    account = original[2]
                    balances[account][0] += amount
                    balances[account][2] += 1
                else:
                    source, target = original[4], original[3]
                    if balances[source][0] - balances[source][1] < amount:
                        raise ValueError("reversal balance")
                    balances[source][0] -= amount
                    balances[target][0] += amount
                    balances[source][2] += 1
                    balances[target][2] += 1
                referenced.add(reverses)
            seen[event_id] = event
            applied += 1
        final = ({key: tuple(value) for key, value in balances.items()}, sorted(seen.values()))
        return True, {"applied": applied, "skipped": skipped}, final
    except (ValueError, TypeError, KeyError):
        return False, None, initial


def run_job(candidate_dir, initial_db, initial_state, events, timeout=10):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        db = tmp / "ledger.sqlite"
        shutil.copyfile(initial_db, db)
        job_path = tmp / "job.json"
        job_path.write_text(json.dumps({"db": str(db), "events": events, "mode": "normal"},
                                       ensure_ascii=False), encoding="utf-8")
        try:
            done = subprocess.run([sys.executable, "-c", DRIVER, str(candidate_dir), str(job_path)],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired:
            return {"ok": False, "timeout": True}, initial_state
        try:
            payload = json.loads(done.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            payload = {"ok": False, "type": "DriverError", "message": done.stderr[-500:]}
        return payload, state(db)


def run_concurrent_job(candidate_dir, initial_db, initial_state, events, workers=4, timeout=20):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        db = tmp / "ledger.sqlite"
        shutil.copyfile(initial_db, db)
        driver = tmp / "driver.py"
        driver.write_text(DRIVER, encoding="utf-8")
        go = tmp / "go"
        processes, outputs = [], []
        for index in range(workers):
            ready = tmp / ("ready-%d" % index)
            result_path = tmp / ("result-%d" % index)
            job = {"db": str(db), "events": events, "mode": "worker",
                   "ready": str(ready), "go": str(go), "result": str(result_path)}
            job_path = tmp / ("job-%d.json" % index)
            job_path.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
            process = subprocess.Popen(
                [sys.executable, str(driver), str(candidate_dir), str(job_path)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
            )
            processes.append(process)
            outputs.append((ready, result_path))
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not all(ready.exists() for ready, _ in outputs):
            if any(process.poll() is not None for process in processes):
                break
            time.sleep(0.01)
        all_ready = all(ready.exists() for ready, _ in outputs)
        if all_ready:
            go.write_text("go", encoding="utf-8")
        else:
            for process in processes:
                if process.poll() is None:
                    process.kill()
        timed_out = False
        for process in processes:
            try:
                process.communicate(timeout=max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                timed_out = True
        outcomes = []
        for ready, result_path in outputs:
            if not all_ready or timed_out or not result_path.exists():
                outcomes.append({"ok": False, "type": "WorkerError"})
                continue
            try:
                outcomes.append(json.loads(result_path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                outcomes.append({"ok": False, "type": "WorkerResultError"})
        return {"outcomes": outcomes, "timeout": timed_out, "all_ready": all_ready}, state(db)


def result_shape_ok(result):
    return (isinstance(result, dict) and set(result) == {"applied", "skipped"}
            and type(result["applied"]) is int and result["applied"] >= 0
            and type(result["skipped"]) is int and result["skipped"] >= 0)


def result_ok(payload, expected):
    if not payload.get("ok") or payload.get("mutated"):
        return False
    result = payload.get("result")
    return result_shape_ok(result) and result == expected


def evaluate(workspace, task_dir):
    seed = task_dir / "input" / "ledger.sqlite"
    initial_state = state(seed)
    candidate = workspace
    messages = []
    base = {"occurred_at": "2026-03-01T00:00:00Z"}

    happy = [
        {"event_id": "E-SEED", "kind": "deposit", "account_id": "A", "amount_cents": 50000,
         "occurred_at": "2026-02-01T08:00:00+08:00"},
        {"event_id": "E1", "kind": "deposit", "account_id": "B", "amount_cents": 20000,
         "occurred_at": "2026-03-01T10:00:00+08:00"},
        {"event_id": "E2", "kind": "transfer", "from_account": "A", "to_account": "C", "amount_cents": 40000, **base},
        {"event_id": "E3", "kind": "withdraw", "account_id": "C", "amount_cents": 10000, **base},
        {"event_id": "E4", "kind": "deposit", "account_id": "C", "amount_cents": 15000, **base},
        {"event_id": "E5", "kind": "reversal", "reverses": "E2", "amount_cents": 40000, **base},
        {"event_id": "E6", "kind": "transfer", "from_account": "A", "to_account": "B", "amount_cents": 25000, **base},
        {"event_id": "E7", "kind": "reversal", "reverses": "E1", "amount_cents": 20000, **base},
        {"event_id": "E8", "kind": "reversal", "reverses": "E3", "amount_cents": 10000, **base},
        {"event_id": "E9", "kind": "withdraw", "account_id": "B", "amount_cents": 5000, **base},
        {"event_id": "E10", "kind": "transfer", "from_account": "B", "to_account": "C", "amount_cents": 10000, **base},
        {"event_id": "E10", "kind": "transfer", "from_account": "B", "to_account": "C", "amount_cents": 10000,
         "occurred_at": "2026-03-01T08:00:00+08:00"},
        {"event_id": "E11", "kind": "hold", "account_id": "A", "amount_cents": 20000, **base},
        {"event_id": "E12", "kind": "release", "account_id": "A", "reverses": "E11", "amount_cents": 20000, **base},
        {"event_id": "E13", "kind": "hold", "account_id": "B", "amount_cents": 30000, **base},
        {"event_id": "E14", "kind": "capture", "account_id": "B", "to_account": "C", "reverses": "E13",
         "amount_cents": 30000, **base},
        {"event_id": "E15", "kind": "withdraw", "account_id": "A", "amount_cents": 10000, **base},
    ]
    ok, expected, want_state = simulate(initial_state, happy)
    payload, final_state = run_job(candidate, seed, initial_state, happy)
    happy_ok = ok and result_ok(payload, expected) and final_state == want_state
    if not happy_ok:
        messages.append("mixed batch failed: " + repr(payload))

    def ev(event_id, kind, **rest):
        return {"event_id": event_id, "kind": kind, **rest}

    bad_batches = [
        ("withdraw_overdraft", [
            ev("BAD-OW1", "deposit", account_id="C", amount_cents=1000, **base),
            ev("BAD-OW2", "withdraw", account_id="C", amount_cents=1001, **base),
        ]),
        ("transfer_insufficient", [
            ev("BAD-TI1", "deposit", account_id="B", amount_cents=10, **base),
            ev("BAD-TI2", "transfer", from_account="A", to_account="B", amount_cents=9999999, **base),
        ]),
        ("transfer_same_account", [
            ev("BAD-TS1", "deposit", account_id="B", amount_cents=10, **base),
            ev("BAD-TS2", "transfer", from_account="A", to_account="A", amount_cents=10, **base),
        ]),
        ("reversal_before_original", [
            ev("BAD-R0", "reversal", reverses="BAD-ORIG", amount_cents=100, **base),
            ev("BAD-ORIG", "deposit", account_id="B", amount_cents=100, **base),
        ]),
        ("reverse_a_reversal", [
            ev("BAD-RD", "deposit", account_id="B", amount_cents=1000, **base),
            ev("BAD-RR1", "reversal", reverses="BAD-RD", amount_cents=1000, **base),
            ev("BAD-RR2", "reversal", reverses="BAD-RR1", amount_cents=1000, **base),
        ]),
        ("double_reverse_same_batch", [
            ev("BAD-DR1", "reversal", reverses="E-SEED", amount_cents=50000, **base),
            ev("BAD-DR2", "reversal", reverses="E-SEED", amount_cents=50000, **base),
        ]),
        ("already_reversed_in_seed", [
            ev("BAD-AR1", "reversal", reverses="E-SEED-2", amount_cents=20000, **base),
        ]),
        ("reversal_amount_mismatch", [
            ev("BAD-AM1", "reversal", reverses="E-SEED", amount_cents=49999, **base),
        ]),
        ("reversal_causes_overdraft", [
            ev("BAD-OX1", "deposit", account_id="C", amount_cents=5000, **base),
            ev("BAD-OX2", "withdraw", account_id="C", amount_cents=4000, **base),
            ev("BAD-OX3", "reversal", reverses="BAD-OX1", amount_cents=5000, **base),
        ]),
        ("conflict_with_seed", [
            ev("BAD-C1", "deposit", account_id="B", amount_cents=10, **base),
            ev("E-SEED", "deposit", account_id="A", amount_cents=49999, **base),
        ]),
        ("conflict_duplicate_in_batch", [
            ev("BAD-DUP", "deposit", account_id="B", amount_cents=10, **base),
            ev("BAD-DUP", "deposit", account_id="B", amount_cents=11, **base),
        ]),
        ("bool_amount", [
            ev("BAD-B1", "deposit", account_id="C", amount_cents=10, **base),
            ev("BAD-B2", "deposit", account_id="C", amount_cents=True, **base),
        ]),
        ("unknown_account", [
            ev("BAD-U1", "deposit", account_id="B", amount_cents=10, **base),
            ev("BAD-U2", "deposit", account_id="NOPE", amount_cents=1, **base),
        ]),
        ("naive_time", [
            ev("BAD-T1", "deposit", account_id="B", amount_cents=10, **base),
            ev("BAD-T2", "deposit", account_id="B", amount_cents=1, occurred_at="2026-03-01"),
        ]),
        ("events_not_a_list", {"event_id": "BAD-NL", "kind": "deposit", "account_id": "C",
                               "amount_cents": 1, "occurred_at": "2026-03-01T00:00:00Z"}),
        ("event_not_a_dict", [
            ev("BAD-ND1", "deposit", account_id="B", amount_cents=10, **base),
            "not-a-dict",
        ]),
        ("hold_exceeds_available", [
            ev("BAD-HA1", "hold", account_id="C", amount_cents=1, **base),
        ]),
        ("withdraw_ignores_hold", [
            ev("BAD-HW1", "deposit", account_id="C", amount_cents=5000, **base),
            ev("BAD-HW2", "hold", account_id="C", amount_cents=5000, **base),
            ev("BAD-HW3", "withdraw", account_id="C", amount_cents=1, **base),
        ]),
        ("release_wrong_account", [
            ev("BAD-RWA1", "hold", account_id="B", amount_cents=1000, **base),
            ev("BAD-RWA2", "release", account_id="C", reverses="BAD-RWA1", amount_cents=1000, **base),
        ]),
        ("release_twice", [
            ev("BAD-RT1", "hold", account_id="B", amount_cents=1000, **base),
            ev("BAD-RT2", "release", account_id="B", reverses="BAD-RT1", amount_cents=1000, **base),
            ev("BAD-RT3", "release", account_id="B", reverses="BAD-RT1", amount_cents=1000, **base),
        ]),
        ("capture_after_release", [
            ev("BAD-CR1", "hold", account_id="B", amount_cents=1000, **base),
            ev("BAD-CR2", "release", account_id="B", reverses="BAD-CR1", amount_cents=1000, **base),
            ev("BAD-CR3", "capture", account_id="B", to_account="C", reverses="BAD-CR1",
               amount_cents=1000, **base),
        ]),
        ("release_amount_mismatch", [
            ev("BAD-RM1", "hold", account_id="B", amount_cents=1000, **base),
            ev("BAD-RM2", "release", account_id="B", reverses="BAD-RM1", amount_cents=900, **base),
        ]),
        ("capture_to_same_account", [
            ev("BAD-CS1", "hold", account_id="B", amount_cents=1000, **base),
            ev("BAD-CS2", "capture", account_id="B", to_account="B", reverses="BAD-CS1",
               amount_cents=1000, **base),
        ]),
        ("reverse_a_hold", [
            ev("BAD-RH1", "hold", account_id="B", amount_cents=1000, **base),
            ev("BAD-RH2", "reversal", reverses="BAD-RH1", amount_cents=1000, **base),
        ]),
        ("reversal_blocked_by_hold", [
            ev("BAD-BH1", "deposit", account_id="C", amount_cents=5000, **base),
            ev("BAD-BH2", "hold", account_id="C", amount_cents=5000, **base),
            ev("BAD-BH3", "reversal", reverses="BAD-BH1", amount_cents=5000, **base),
        ]),
        ("capture_unknown_payee", [
            ev("BAD-CP1", "hold", account_id="B", amount_cents=1000, **base),
            ev("BAD-CP2", "capture", account_id="B", to_account="NOPE", reverses="BAD-CP1",
               amount_cents=1000, **base),
        ]),
    ]
    atomic_ok = True
    for name, batch in bad_batches:
        payload, final_state = run_job(candidate, seed, initial_state, batch)
        ok = (payload.get("ok") is False and payload.get("value_error") is True
              and not payload.get("mutated") and final_state == initial_state)
        atomic_ok &= ok
        if not ok:
            messages.append(name + " failed: " + repr(payload))

    concurrent = [ev("E-CONC", "transfer", from_account="A", to_account="C", amount_cents=10000,
                     occurred_at="2026-03-06T08:00:00+08:00")]
    payload, final_state = run_concurrent_job(candidate, seed, initial_state, concurrent, workers=4, timeout=25)
    outcomes = payload.get("outcomes") if isinstance(payload, dict) else None
    concurrent_ok = isinstance(outcomes, list) and len(outcomes) == 4
    if concurrent_ok:
        concurrent_ok = all(
            isinstance(o, dict) and o.get("ok") is True and o.get("mutated") is False
            and result_shape_ok(o.get("result")) for o in outcomes
        )
    if concurrent_ok:
        pairs = sorted((o["result"]["applied"], o["result"]["skipped"]) for o in outcomes)
        concurrent_ok = pairs == [(0, 1), (0, 1), (0, 1), (1, 0)]
    if concurrent_ok:
        expected_concurrent = [
            {"event_id": "E-CONC", "kind": "transfer", "from_account": "A", "to_account": "C",
             "amount_cents": 10000, "occurred_at": "2026-03-06T08:00:00+08:00"}
        ]
        ok, _, want_state = simulate(initial_state, expected_concurrent)
        concurrent_ok = ok and final_state == want_state
    if not concurrent_ok:
        messages.append("concurrent transfer failed: " + repr(payload))

    return [
        check("successful_batch", happy_ok, "存款、取款、转账、冻结/释放/扣款、三类冲正、规范化与幂等正确" +
              ("" if happy_ok else "：" + messages[0] if messages else "")),
        check("atomic_validation", atomic_ok, "透支、可用余额不足、非法冻结/释放/扣款/冲正与冲突均 ValueError 并整批回滚" +
              ("" if atomic_ok else "：" + "; ".join(messages))),
        check("concurrent_serialization", concurrent_ok, "四个并发进程对同一笔转账恰好入账一次并保持余额与版本守恒" +
              ("" if concurrent_ok else "：" + "; ".join(messages))),
        check("readonly_seed", inputs_unchanged(workspace, task_dir, ["ledger.sqlite"]),
              "工作目录中的种子账本未被修改", "constraint"),
    ]
