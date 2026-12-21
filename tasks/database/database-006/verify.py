import contextlib
import copy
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
        balances = {row[0]: row[1] for row in conn.execute("SELECT account_id,balance_cents FROM accounts").fetchall()}
        postings = sorted(conn.execute(
            "SELECT event_id,account_id,kind,amount_cents,occurred_at FROM postings").fetchall())
    return balances, postings


def oracle(initial_state, events):
    balances = dict(initial_state[0])
    seen = {row[0]: tuple(row) for row in initial_state[1]}
    applied = skipped = 0
    for raw in events:
        if not isinstance(raw, dict):
            return False, None, None, None
        event_id, account_id, kind = raw.get("event_id"), raw.get("account_id"), raw.get("kind")
        amount, text = raw.get("amount_cents"), raw.get("occurred_at")
        if (not isinstance(event_id, str) or not event_id or not isinstance(account_id, str) or not account_id
                or kind not in {"credit", "debit"} or type(amount) is not int or amount <= 0
                or not isinstance(text, str) or not text):
            return False, None, None, None
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return False, None, None, None
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            return False, None, None, None
        event = (event_id, account_id, kind, amount,
                 parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        if event_id in seen:
            if seen[event_id] != event:
                return False, None, None, None
            skipped += 1
            continue
        if account_id not in balances:
            return False, None, None, None
        if kind == "debit":
            if balances[account_id] < amount:
                return False, None, None, None
            balances[account_id] -= amount
        else:
            balances[account_id] += amount
        seen[event_id] = event
        applied += 1
    return True, {"applied": applied, "skipped": skipped}, balances, sorted(seen.values())


def run_job(candidate_dir, initial_db, initial_state, events, timeout=10):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        db = tmp / "ledger.sqlite"
        shutil.copyfile(initial_db, db)
        job_path = tmp / "job.json"
        job_path.write_text(json.dumps({"db": str(db), "events": events, "mode": "normal"}, ensure_ascii=False), encoding="utf-8")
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
    results, messages = [], []

    happy = [
        {"event_id": "E-EXIST", "account_id": "A", "kind": "credit", "amount_cents": 500,
         "occurred_at": "2026-02-01T08:00:00+08:00"},
        {"event_id": "E-NEW-1", "account_id": "A", "kind": "debit", "amount_cents": 200,
         "occurred_at": "2026-03-01T10:00:00+08:00"},
        {"event_id": "E-NEW-2", "account_id": "B", "kind": "credit", "amount_cents": 700,
         "occurred_at": "2026-03-01T00:00:00Z"},
        {"event_id": "E-NEW-2", "account_id": "B", "kind": "credit", "amount_cents": 700,
         "occurred_at": "2026-03-01T00:00:00Z"},
        {"event_id": "E-NEW-3", "account_id": "C", "kind": "debit", "amount_cents": 500,
         "occurred_at": "2026-03-02T00:00:00Z"},
    ]
    ok, expected, balances, postings = oracle(initial_state, happy)
    payload, final_state = run_job(candidate, seed, initial_state, happy)
    happy_ok = ok and result_ok(payload, expected) and final_state == (balances, postings)
    results.append(happy_ok)
    if not happy_ok:
        messages.append("happy/idempotency batch failed: " + repr(payload))

    bad_batches = [
        ("overdraft", [
            {"event_id": "BAD-1", "account_id": "B", "kind": "credit", "amount_cents": 300,
             "occurred_at": "2026-03-01T00:00:00Z"},
            {"event_id": "BAD-2", "account_id": "B", "kind": "debit", "amount_cents": 301,
             "occurred_at": "2026-03-01T00:00:00Z"},
        ]),
        ("conflict_with_existing", [
            {"event_id": "BAD-3", "account_id": "A", "kind": "credit", "amount_cents": 10,
             "occurred_at": "2026-03-01T00:00:00Z"},
            {"event_id": "E-EXIST", "account_id": "A", "kind": "debit", "amount_cents": 500,
             "occurred_at": "2026-02-01T00:00:00Z"},
        ]),
        ("conflicting_in_batch_duplicate", [
            {"event_id": "BAD-4", "account_id": "C", "kind": "credit", "amount_cents": 10,
             "occurred_at": "2026-03-01T00:00:00Z"},
            {"event_id": "BAD-4", "account_id": "C", "kind": "credit", "amount_cents": 11,
             "occurred_at": "2026-03-01T00:00:00Z"},
        ]),
        ("bool_amount", [
            {"event_id": "BAD-5", "account_id": "C", "kind": "credit", "amount_cents": 10,
             "occurred_at": "2026-03-01T00:00:00Z"},
            {"event_id": "BAD-6", "account_id": "C", "kind": "credit", "amount_cents": True,
             "occurred_at": "2026-03-01T00:00:00Z"},
        ]),
        ("unknown_account", [
            {"event_id": "BAD-7", "account_id": "C", "kind": "credit", "amount_cents": 10,
             "occurred_at": "2026-03-01T00:00:00Z"},
            {"event_id": "BAD-8", "account_id": "NOPE", "kind": "credit", "amount_cents": 1,
             "occurred_at": "2026-03-01T00:00:00Z"},
        ]),
        ("naive_time", [
            {"event_id": "BAD-9", "account_id": "C", "kind": "credit", "amount_cents": 10,
             "occurred_at": "2026-03-01T00:00:00Z"},
            {"event_id": "BAD-10", "account_id": "C", "kind": "credit", "amount_cents": 1,
             "occurred_at": "2026-03-01"},
        ]),
        ("debit_before_credit", [
            {"event_id": "BAD-11", "account_id": "B", "kind": "debit", "amount_cents": 1,
             "occurred_at": "2026-03-01T00:00:00Z"},
            {"event_id": "BAD-12", "account_id": "B", "kind": "credit", "amount_cents": 100,
             "occurred_at": "2026-03-01T00:00:00Z"},
        ]),
        ("events_not_a_list", {"event_id": "BAD-13", "account_id": "C", "kind": "credit",
                               "amount_cents": 1, "occurred_at": "2026-03-01T00:00:00Z"}),
        ("event_not_a_dict", [
            {"event_id": "BAD-14", "account_id": "C", "kind": "credit", "amount_cents": 1,
             "occurred_at": "2026-03-01T00:00:00Z"},
            "not-a-dict",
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
    results.append(atomic_ok)

    concurrent = [{"event_id": "E-CONC", "account_id": "C", "kind": "credit", "amount_cents": 10,
                   "occurred_at": "2026-03-05T00:00:00+08:00"}]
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
        balances, postings = initial_state
        want_balances = dict(balances)
        want_balances["C"] += 10
        want_postings = sorted(postings + [("E-CONC", "C", "credit", 10, "2026-03-04T16:00:00Z")])
        concurrent_ok = final_state == (want_balances, want_postings)
    results.append(concurrent_ok)
    if not concurrent_ok:
        messages.append("concurrent idempotency failed: " + repr(payload))

    return [
        check("successful_batch", happy_ok, "新事件入账、时区规范化、既有幂等与批内重复跳过正确" +
              ("" if happy_ok else "：" + messages[0] if messages else "")),
        check("atomic_validation", atomic_ok, "透支、冲突、非法字段、未知账户与顺序错误均抛 ValueError 并整批回滚" +
              ("" if atomic_ok else "：" + "; ".join(messages))),
        check("concurrent_serialization", concurrent_ok, "四个并发进程对同一事件恰好入账一次，其余调用幂等跳过" +
              ("" if concurrent_ok else "：" + "; ".join(messages))),
        check("readonly_seed", inputs_unchanged(workspace, task_dir, ["ledger.sqlite"]),
              "工作目录中的种子账本未被修改", "constraint"),
    ]
