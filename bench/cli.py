import argparse
import csv
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATEGORIES = {
    "code": ("A", 7), "environment": ("A", 6),
    "data": ("B", 7), "database": ("B", 6),
    "documents": ("C", 6), "planning": ("C", 6),
    "browser": ("D", 6), "api": ("D", 6),
}
PROFILES = {"filesystem_terminal", "browser_only", "api_only"}


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def now():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def task_dirs():
    return sorted((ROOT / "tasks").glob("*/*/task.json"))


def task_plan():
    path = ROOT / "docs" / "task_plan.csv"
    if not path.is_file():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if not {"task_id", "category", "owner", "status"} <= set(reader.fieldnames or []):
            raise ValueError("task_plan.csv is missing required columns")
        plan = {}
        for row in reader:
            category, task_id = row["category"], row["task_id"]
            if category not in CATEGORIES or not re.fullmatch(re.escape(category) + r"-\d{3}", task_id):
                raise ValueError(f"Invalid planned task: {task_id}")
            if task_id in plan:
                raise ValueError(f"Duplicate planned task: {task_id}")
            if not isinstance(row.get("owner"), str) or not row["owner"].strip():
                raise ValueError(f"Invalid planned assignment: {task_id}")
            plan[task_id] = row
    for category, (_, quota) in CATEGORIES.items():
        if sum(r["category"] == category for r in plan.values()) != quota:
            raise ValueError(f"task_plan.csv: {category} must have {quota} planned tasks")
    return plan


def progress(owner=None):
    plan = task_plan()
    actual = {read_json(p)["id"]: (p.parent, read_json(p)) for p in task_dirs()}
    ids = list(plan) + sorted(set(actual) - set(plan))
    rows = []
    for task_id in ids:
        task, meta = actual.get(task_id, (None, plan[task_id] if task_id in plan else {}))
        if owner is not None and meta["owner"] != owner:
            continue
        status = meta["status"] if task else "planned"
        rows.append({"task_id": task_id, "owner": meta["owner"], "status": status})
    if owner is not None and not rows:
        raise ValueError(f"No tasks assigned to owner {owner}")
    print(f"{'task_id':18} {'owner':18} status")
    for row in rows:
        print(f"{row['task_id']:18} {row['owner']:18} {row['status']}")
    for member in sorted({r["owner"] for r in rows}):
        selected = [r for r in rows if r["owner"] == member]
        print(f"{member}: assigned={len(selected)}, created={sum(r['status'] != 'planned' for r in selected)}, "
              f"ready={sum(r['status'] == 'ready' for r in selected)}")
    print("Task progress only. Baseline coverage is reported separately by bench report.")
    return rows


def find_task(task_id):
    if not re.fullmatch(r"[a-z]+-\d{3}", task_id):
        raise ValueError("Task ID must look like data-001")
    category = task_id.rsplit("-", 1)[0]
    path = ROOT / "tasks" / category / task_id
    if not (path / "task.json").is_file():
        raise ValueError(f"Unknown task: {task_id}")
    return path


def fingerprint(task):
    h = hashlib.sha256()
    for path in sorted(task.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            h.update(path.relative_to(task).as_posix().encode())
            h.update(b"\0")
            h.update(path.read_bytes())
            h.update(b"\0")
    return h.hexdigest()


def harness_fingerprint():
    files = list((ROOT / "bench").glob("*.py")) + list((ROOT / "examples").glob("*.py"))
    for pattern in ("*.mjs", "package*.json"):
        files += list((ROOT / "tools" / "dsh").glob(pattern))
    return digest({p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                   for p in sorted(files)})


def git_commit():
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                                capture_output=True, text=True, timeout=3)
        return result.stdout.strip() if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def run_dir(run_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", run_id):
        raise ValueError("Invalid run ID")
    path = ROOT / "runs" / run_id
    if not (path / "run.json").is_file():
        raise ValueError(f"Unknown run: {run_id}")
    return path


def event(run, kind, **fields):
    with (run / "trace" / "harness.jsonl").open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"time": now(), "source": "harness", "event": kind, **fields}, ensure_ascii=False) + "\n")


def prepare(task_id, mode="manual", config=None):
    task = find_task(task_id)
    meta = read_json(task / "task.json")
    run_id = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{task_id}-{uuid.uuid4().hex[:8]}"
    run = ROOT / "runs" / run_id
    (run / "trace").mkdir(parents=True)
    shutil.copytree(task / "input", run / "workspace")
    shutil.copyfile(task / "PROMPT.md", run / "prompt.md")
    public = {k: meta[k] for k in ("id", "title", "category", "tool_profile", "agent_budget_seconds")}
    if config:
        public["agent_budget_seconds"] = config["budget_seconds"]
    write_json(run / "public_task.json", public)
    if config:
        write_json(run / "baseline_config.json", config)
    record = {"schema_version": 1, "run_id": run_id, "task_id": task_id,
              "task_sha256": fingerprint(task), "created_at": now(), "mode": mode,
              "status": "prepared", "config": config,
              "harness_sha256": harness_fingerprint(), "git_commit": git_commit(),
              "environment": {"python": sys.version, "platform": platform.platform()},
              "config_sha256": digest(config) if config else None}
    write_json(run / "run.json", record)
    event(run, "prepared", task_id=task_id, mode=mode)
    return run


def process_options():
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW}
    return {"start_new_session": True}


def stop_process(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           capture_output=True, timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            pass
        # Restricted Windows hosts can deny taskkill; use the owned process handle.
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait(timeout=5)


def execute(command, cwd, run, prefix, timeout, env=None):
    started = time.monotonic()
    with (run / "trace" / f"{prefix}.stdout.log").open("w", encoding="utf-8") as out, \
            (run / "trace" / f"{prefix}.stderr.log").open("w", encoding="utf-8") as err:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=out, stderr=err,
                                   **process_options())
        timed_out = False
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            stop_process(process)
            code = 124
    return {"exit_code": code, "timed_out": timed_out,
            "elapsed_seconds": round(time.monotonic() - started, 3)}


def service_command(run, category, port, port_file=None):
    task = find_task(read_json(run / "run.json")["task_id"])
    custom = task / "service.py"
    command = [sys.executable, "-B", str(custom)] if custom.is_file() else [sys.executable, "-B", "-m", "bench.server", "--mode", category]
    command += ["--workspace", str(run / "workspace"), "--port", str(port)]
    if port_file:
        command += ["--port-file", str(port_file)]
    return command


def start_service(run, category):
    if category not in {"browser", "api"}:
        return None, "", None
    port_file = run / "service.json"
    port_file.unlink(missing_ok=True)
    log = (run / "trace" / "service.log").open("w", encoding="utf-8")
    process = subprocess.Popen(
        service_command(run, category, 0, port_file), cwd=ROOT, stdout=log, stderr=log,
        env=dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8"), **process_options())
    for _ in range(100):
        if port_file.exists():
            base_url = read_json(port_file)["base_url"]
            event(run, "service_started", base_url=base_url)
            return process, base_url, log
        if process.poll() is not None:
            break
        time.sleep(0.1)
    stop_process(process)
    log.close()
    raise RuntimeError(f"Service failed to start; see {run / 'trace' / 'service.log'}")


def check_trace(run):
    path = run / "trace" / "agent.jsonl"
    if not path.is_file() or not path.stat().st_size:
        return "missing"
    try:
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8-sig").splitlines() if line.strip()]
        valid = rows and all(isinstance(row, dict) and isinstance(row.get("event"), str) for row in rows)
        return "present" if valid else "invalid"
    except (ValueError, UnicodeError):
        return "invalid"


def evaluate(run):
    record = read_json(run / "run.json")
    task = find_task(record["task_id"])
    if record["task_sha256"] != fingerprint(task):
        raise ValueError("Task changed since preparation. Prepare a new run; preserve the old evidence.")
    if record.get("harness_sha256") != harness_fingerprint():
        raise ValueError("Evaluation framework changed since preparation. Prepare a new run.")
    try:
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "bench.checker_runner", str(task), str(run / "workspace")],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            env=dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8"))
        (run / "trace" / "checker.stderr.log").write_text(completed.stderr, encoding="utf-8")
        if completed.returncode:
            raise RuntimeError(completed.stderr[-3000:] or "Checker process failed")
        result = json.loads(completed.stdout)
        result["checker_status"] = "ok"
    except (subprocess.TimeoutExpired, RuntimeError, ValueError) as exc:
        result = {"checker_status": "error", "checker_success": False, "checks": [], "error": str(exc)}
    result.update({"run_id": record["run_id"], "task_id": record["task_id"],
                   "task_sha256": record["task_sha256"], "mode": record["mode"],
                   "evaluated_at": now(), "trace_status": check_trace(run)})
    write_json(run / "result.json", result)
    record["status"] = "evaluated"
    write_json(run / "run.json", record)
    event(run, "evaluated", checker_status=result["checker_status"],
          checker_success=result["checker_success"])
    return result


def load_config(path):
    config = read_json(path)
    for key in ("model", "model_version", "provider", "agent_framework", "agent_framework_version"):
        value = config.get(key)
        if not isinstance(value, str) or not value.strip() or "REPLACE" in value or "TODO" in value:
            raise ValueError(f"Set an actual baseline {key} in the configuration")
    for key in ("temperature", "seed", "tool_permissions"):
        if key not in config:
            raise ValueError(f"Missing configuration field: {key}")
    if not isinstance(config["tool_permissions"], dict) or not config["tool_permissions"]:
        raise ValueError("tool_permissions must record the actual permissions")
    if type(config.get("budget_seconds")) is not int or config["budget_seconds"] <= 0:
        raise ValueError("budget_seconds must be a positive integer")
    command = config.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(v, str) for v in command):
        raise ValueError("command must be a nonempty argument array, not a shell string")
    return config


def execute_run(task_id, mode, config=None):
    run = prepare(task_id, mode, config)
    task = find_task(task_id)
    meta = read_json(task / "task.json")
    service, base_url, service_log = start_service(run, meta["category"])
    try:
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1",
                   BENCH_WORKSPACE=str(run / "workspace"), BENCH_PROMPT=str(run / "prompt.md"),
                   BENCH_TRACE=str(run / "trace" / "agent.jsonl"), BENCH_BASE_URL=base_url,
                   BENCH_TASK_ID=task_id, BENCH_TOOL_PROFILE=meta["tool_profile"],
                   BENCH_BASELINE_CONFIG=str(run / "baseline_config.json"),
                   BENCH_PUBLIC_TASK=str(run / "public_task.json"))
        if mode == "reference":
            command = [sys.executable, "-B", str(task / "reference" / "solve.py"), str(run / "workspace")]
            timeout = 60
        else:
            replacements = {"workspace": str(run / "workspace"), "prompt": str(run / "prompt.md"),
                            "trace": str(run / "trace" / "agent.jsonl"), "base_url": base_url,
                            "task_id": task_id, "python": sys.executable, "repo": str(ROOT),
                            "config": str(run / "baseline_config.json")}
            command = []
            for part in config["command"]:
                for key, value in replacements.items():
                    part = part.replace("{" + key + "}", value)
                command.append(part)
            timeout = config["budget_seconds"]
        event(run, "process_started", mode=mode)
        try:
            execution = execute(command, run / "workspace", run, mode, timeout, env)
        except OSError as exc:
            execution = {"exit_code": None, "timed_out": False, "elapsed_seconds": 0, "error": str(exc)}
        record = read_json(run / "run.json")
        record["execution"] = execution
        write_json(run / "run.json", record)
        event(run, "process_finished", **execution)
    finally:
        if service:
            stop_process(service)
            service_log.close()
    result = evaluate(run)
    complete = execution["exit_code"] == 0 and not execution["timed_out"]
    success = complete and result["checker_status"] == "ok" and result["checker_success"]
    print(json.dumps({"run_id": run.name, "mode": mode, "success": success,
                      "trace_status": result["trace_status"]}, ensure_ascii=False))
    return success, run


def validate(submission=False):
    errors, warnings, seen = [], [], set()
    try:
        plan = task_plan()
    except (OSError, ValueError) as exc:
        errors.append(str(exc))
        plan = {}
    paths = task_dirs()
    for path in paths:
        task = path.parent
        label = task.relative_to(ROOT).as_posix()
        try:
            meta = read_json(path)
            if not isinstance(meta, dict):
                raise ValueError("Task metadata must be an object")
            task_id, category = meta["id"], meta["category"]
            if task_id in seen:
                raise ValueError("Duplicate task ID")
            seen.add(task_id)
            if category not in CATEGORIES or not re.fullmatch(re.escape(category) + r"-\d{3}", task_id):
                raise ValueError("Category and ID do not match")
            if task.name != task_id or task.parent.name != category:
                raise ValueError("Directory must match category / task ID")
            if meta.get("schema_version") != 1:
                raise ValueError("Unsupported schema_version")
            for key in ("title", "owner"):
                if not isinstance(meta.get(key), str) or not meta[key].strip():
                    raise ValueError(f"Missing {key}")
            if plan:
                if task_id not in plan:
                    raise ValueError("Task is not in task_plan.csv")
                if any(meta[key] != plan[task_id][key] for key in ("category", "owner")):
                    raise ValueError("Task assignment differs from task_plan.csv")
            if meta.get("status") not in {"demo", "draft", "ready"}:
                raise ValueError("Invalid status")
            if meta.get("tool_profile") not in PROFILES:
                raise ValueError("Invalid tool_profile")
            if type(meta.get("agent_budget_seconds")) is not int or meta["agent_budget_seconds"] <= 0:
                raise ValueError("Invalid agent_budget_seconds")
            capabilities = meta.get("capabilities")
            if (not isinstance(capabilities, list) or not capabilities or
                    not all(isinstance(c, str) and c.strip() for c in capabilities) or
                    len(set(capabilities)) != len(capabilities)):
                raise ValueError("capabilities must be a nonempty list of unique strings")
            for name in ("PROMPT.md", "verify.py", "reference/solve.py"):
                if not (task / name).is_file():
                    raise ValueError(f"Missing {name}")
            if not (task / "input").is_dir() or not any((task / "input").iterdir()):
                raise ValueError("Input resources must be present")
            source_files = [task / "verify.py", task / "reference" / "solve.py"]
            for source in source_files:
                compile(source.read_text(encoding="utf-8-sig"), str(source), "exec")
            todo = "TODO" in meta["title"] or "TODO" in (task / "PROMPT.md").read_text(encoding="utf-8") or any(
                "TODO" in p.read_text(encoding="utf-8") for p in source_files)
            if todo:
                if meta["status"] == "ready":
                    raise ValueError("Ready tasks must not contain TODO placeholders")
                warnings.append(f"{task_id}: unfinished template")
            if submission:
                if meta["status"] != "ready":
                    raise ValueError("Submission tasks must have ready status (demos are not final tasks)")
        except (KeyError, ValueError, OSError, SyntaxError) as exc:
            errors.append(f"{label}: {exc}")
    if submission and len(paths) != 50:
        errors.append(f"Submission requires exactly 50 tasks; found {len(paths)}")
    if submission:
        for category, (_, quota) in CATEGORIES.items():
            actual = sum(p.parent.parent.name == category for p in paths)
            if actual != quota:
                errors.append(f"{category}: expected {quota} tasks, found {actual}")
    if not paths:
        errors.append("No tasks found")
    for message in warnings:
        print("WARNING:", message)
    for message in errors:
        print("ERROR:", message)
    print(f"Validated {len(paths)} tasks; {len(errors)} errors; {len(warnings)} warnings.")
    return not errors


def new_task(category, task_id):
    if category not in CATEGORIES or not re.fullmatch(re.escape(category) + r"-\d{3}", task_id):
        raise ValueError("Task ID must match the selected category, e.g. data-002")
    destination = ROOT / "tasks" / category / task_id
    if destination.exists():
        raise ValueError("Task already exists; existing work will not be overwritten")
    plan = task_plan()
    if plan and task_id not in plan:
        raise ValueError("Task is not in task_plan.csv; agree on the task plan first")
    shutil.copytree(ROOT / "templates" / "task", destination)
    meta = read_json(destination / "task.json")
    owner, _ = CATEGORIES[category]
    if task_id in plan:
        owner = plan[task_id]["owner"]
    meta.update(id=task_id, category=category, owner=owner)
    meta["tool_profile"] = {"browser": "browser_only", "api": "api_only"}.get(category, "filesystem_terminal")
    write_json(destination / "task.json", meta)
    print(destination)


def report(config_path, output, mode="baseline"):
    if mode not in {"baseline", "pilot"}:
        raise ValueError("Report mode must be baseline or pilot")
    config = load_config(config_path)
    config_hash = digest(config)
    latest = {}
    records = list((ROOT / "runs").glob("*/run.json")) + list((ROOT / "evidence").glob("*/run.json"))
    for path in sorted(records):
        record = read_json(path)
        if record.get("mode") == mode and record.get("config_sha256") == config_hash:
            if record["task_id"] not in latest or record["created_at"] > latest[record["task_id"]]["created_at"]:
                latest[record["task_id"]] = {**record, "path": path.parent}
    rows = []
    for path in task_dirs():
        meta = read_json(path)
        row = {"task_id": meta["id"], "category": meta["category"], "status": "not_run",
               "checker_success": "", "trace_status": "", "run_id": ""}
        record = latest.get(meta["id"])
        if record:
            run = record["path"]
            row["run_id"] = run.name
            if record["task_sha256"] != fingerprint(path.parent) or record.get("harness_sha256") != harness_fingerprint():
                row["status"] = "stale_task"
            elif not (run / "result.json").exists():
                row["status"] = "incomplete"
            else:
                result = read_json(run / "result.json")
                trace = check_trace(run)
                row.update(checker_success=result["checker_success"], trace_status=trace)
                execution = record.get("execution", {})
                if result["checker_status"] != "ok":
                    row["status"] = "checker_error"
                elif trace != "present":
                    row["status"] = "incomplete_trace"
                elif execution.get("timed_out"):
                    row["status"] = "timed_out"
                elif execution.get("exit_code") != 0:
                    row["status"] = "agent_error"
                else:
                    row["status"] = "passed" if result["checker_success"] else "failed"
        rows.append(row)
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    with (output / "baseline.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]) if rows else ["task_id"])
        writer.writeheader()
        writer.writerows(rows)
    counts = {status: sum(r["status"] == status for r in rows) for status in sorted({r["status"] for r in rows})}
    complete = bool(rows) and all(r["status"] in {"passed", "failed", "timed_out", "agent_error"} for r in rows)
    by_category = {}
    for category in sorted({r["category"] for r in rows}):
        selected = [r for r in rows if r["category"] == category]
        usable = all(r["status"] in {"passed", "failed", "timed_out", "agent_error"} for r in selected)
        by_category[category] = {"task_count": len(selected),
                                 "counts": {s: sum(r["status"] == s for r in selected)
                                            for s in sorted({r["status"] for r in selected})},
                                 "success_rate": sum(r["status"] == "passed" for r in selected) / len(selected) if usable else None}
    summary = {"mode": mode, "config_sha256": config_hash, "task_count": len(rows),
               "counts": counts, "complete": complete,
               "model": config["model"], "model_version": config["model_version"],
               "by_category": by_category,
               "success_rate": sum(r["status"] == "passed" for r in rows) / len(rows) if complete else None,
               "note": "No overall success rate is reported until all tasks have matching runs and usable evidence." +
                       (" Pilot integration results are not formal benchmark baselines." if mode == "pilot" else "")}
    write_json(output / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def main(argv=None):
    parser = argparse.ArgumentParser(description="VerifyFlow benchmark authoring tools")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list")
    p = sub.add_parser("progress", help="Show planned tasks, owners and authoring status")
    p.add_argument("--owner")
    p = sub.add_parser("validate")
    p.add_argument("--submission", action="store_true")
    p = sub.add_parser("new")
    p.add_argument("category", choices=CATEGORIES)
    p.add_argument("task_id")
    p = sub.add_parser("prepare")
    p.add_argument("task_id")
    p = sub.add_parser("evaluate")
    p.add_argument("run_id")
    p = sub.add_parser("archive")
    p.add_argument("run_id")
    p = sub.add_parser("reference")
    choice = p.add_mutually_exclusive_group(required=True)
    choice.add_argument("task_id", nargs="?")
    choice.add_argument("--all", action="store_true")
    p = sub.add_parser("run-agent")
    p.add_argument("task_id")
    p.add_argument("--config", required=True)
    p.add_argument("--pilot", action="store_true", help="Record an integration pilot; exclude from final baseline statistics")
    p = sub.add_parser("report")
    p.add_argument("--config", required=True)
    p.add_argument("--out", default="results/latest")
    p.add_argument("--mode", choices=("baseline", "pilot"), default="baseline")
    p = sub.add_parser("serve")
    p.add_argument("run_id")
    p.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    try:
        if args.action == "list":
            for path in task_dirs():
                m = read_json(path)
                print(f"{m['id']:18} {m['owner']}  {m['status']:8} {m['title']}")
        elif args.action == "progress":
            progress(args.owner)
        elif args.action == "validate":
            return 0 if validate(args.submission) else 1
        elif args.action == "new":
            new_task(args.category, args.task_id)
        elif args.action == "prepare":
            run = prepare(args.task_id)
            print(json.dumps({"run_id": run.name, "workspace": str(run / "workspace"),
                              "prompt": str(run / "prompt.md")}, ensure_ascii=False, indent=2))
        elif args.action == "evaluate":
            result = evaluate(run_dir(args.run_id))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["checker_success"] else 1
        elif args.action == "archive":
            run = run_dir(args.run_id)
            if not (run / "result.json").is_file():
                raise ValueError("Evaluate the run before archiving it")
            destination = ROOT / "evidence" / run.name
            if destination.exists():
                raise ValueError("Archive exists; no files were overwritten")
            shutil.copytree(run, destination, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            hashes = {p.relative_to(destination).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in sorted(destination.rglob("*")) if p.is_file()}
            write_json(destination / "archive_sha256.json", hashes)
            print(destination)
        elif args.action == "reference":
            ids = [read_json(p)["id"] for p in task_dirs()] if args.all else [args.task_id]
            successes = [execute_run(task_id, "reference")[0] for task_id in ids]
            print(f"Reference checks: {sum(successes)}/{len(ids)}. These are NOT model baseline results.")
            return 0 if all(successes) else 1
        elif args.action == "run-agent":
            config = load_config(args.config)
            success, run = execute_run(args.task_id, "pilot" if args.pilot else "baseline", config)
            if check_trace(run) != "present":
                print("INCOMPLETE EVIDENCE: agent must write actual events to BENCH_TRACE.")
                return 2
            return 0 if success else 1
        elif args.action == "report":
            report(args.config, args.out, args.mode)
        elif args.action == "serve":
            run = run_dir(args.run_id)
            category = read_json(find_task(read_json(run / "run.json")["task_id"]) / "task.json")["category"]
            if category not in {"browser", "api"}:
                raise ValueError("serve is only available for browser and api tasks")
            task = find_task(read_json(run / "run.json")["task_id"])
            if (task / "service.py").is_file():
                subprocess.run(service_command(run, category, args.port), cwd=ROOT, check=True)
            else:
                from .server import serve
                serve(run / "workspace", category, args.port)
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0
