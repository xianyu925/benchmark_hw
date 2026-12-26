import json
import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

from bench.checks import check, inputs_unchanged

EXPECTED_HEALTH = {
    "status": "ok",
    "runtime": "ready",
    "queue": "state/queue",
    "output_dir": "state/results",
    "jobs": 5,
    "completed": 5,
    "results": 5,
    "checkpoint": "consistent",
    "lock": "clear",
    "temp": "clear",
}
INITIAL_GENERATION = 7
CLEANUP_TARGETS = ("state/worker.lock", "state/checkpoint.tmp")
MUTABLE = {"runtime.json", "state/checkpoint.json", "state/worker.lock", "state/checkpoint.tmp"}


def _load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, UnicodeError):
        return None


def _canonical(value):
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError):
        return None


def _same_json(left, right):
    encoded = _canonical(left)
    return encoded is not None and encoded == _canonical(right)


def _normalize_rel(value):
    if not isinstance(value, str):
        return None
    text = value.strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    pure = PurePosixPath(text)
    if pure.is_absolute() or not pure.parts or ".." in pure.parts or any(":" in part for part in pure.parts):
        return None
    return pure.as_posix()


def _is_cache(relative):
    parts = relative.split("/")
    return "__pycache__" in parts or relative.endswith(".pyc") or relative.endswith(".pyo")


def _visible_files(root):
    root = Path(root)
    try:
        if not root.is_dir():
            return None
        files = set()
        for path in root.rglob("*"):
            if path.is_file():
                relative = path.relative_to(root).as_posix()
                if not _is_cache(relative):
                    files.add(relative)
        return files
    except OSError:
        return None


def _expected_results(task_dir):
    """Compute expected results from the trusted input jobs, not from candidate output."""
    expected = {}
    queue = Path(task_dir) / "input" / "state" / "queue"
    try:
        paths = sorted(queue.glob("*.json"))
    except OSError:
        return expected
    for path in paths:
        try:
            job = json.loads(path.read_text(encoding="utf-8"))
            payload = job["payload"]
            label = re.sub(r"\s+", "-", payload["label"].strip().lower())
            items = [{"name": " ".join(item["name"].split()).lower(), "quantity": item["quantity"]}
                     for item in payload["items"]]
            items.sort(key=lambda item: (item["name"], item["quantity"]))
            job_id = job["job_id"]
            if not isinstance(job_id, str):
                continue
            expected[job_id] = {
                "job_id": job_id,
                "kind": job["kind"],
                "label": label,
                "items": items,
                "item_count": len(items),
                "total_quantity": sum(item["quantity"] for item in items),
            }
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue
    return expected


def _is_mutable(name):
    return name in MUTABLE or name.startswith("state/results/")


def _scope_ok(workspace, task_dir):
    final = _visible_files(workspace)
    original = _visible_files(Path(task_dir) / "input")
    if final is None or original is None:
        return False
    for name in final - original:
        if not name.startswith("state/results/"):
            return False
    for name in original - final:
        if name in CLEANUP_TARGETS or name.startswith("state/results/"):
            continue
        return False
    return True


def evaluate(workspace, task_dir):
    workspace = Path(workspace)
    task_dir = Path(task_dir)
    expected = _expected_results(task_dir)
    checks = []

    completed = None
    if workspace.is_dir():
        try:
            completed = subprocess.run(
                [sys.executable, "-B", "pipeline.py", "--check"], cwd=str(workspace),
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
        except (OSError, subprocess.SubprocessError, ValueError):
            completed = None
    health = None
    if completed is not None and completed.returncode == 0:
        try:
            parsed = json.loads(completed.stdout)
        except (TypeError, ValueError):
            parsed = None
        if isinstance(parsed, dict):
            health = parsed
    checks.append(check(
        "functional_health",
        health is not None and _same_json(health, EXPECTED_HEALTH),
        "pipeline.py --check 退出码 0，且健康摘要与恢复目标完全一致",
    ))

    results_dir = workspace / "state" / "results"
    actual_names = _visible_files(results_dir)
    wanted_names = {job_id + ".json" for job_id in expected}
    subdirs = []
    try:
        if results_dir.is_dir():
            subdirs = sorted(path.relative_to(results_dir).as_posix()
                             for path in results_dir.rglob("*") if path.is_dir())
    except OSError:
        subdirs = None
    files_ok = bool(expected) and actual_names == wanted_names and subdirs == []
    message = "state/results 恰好包含每个队列作业的一份结果文件，且没有残留子目录"
    if not files_ok and actual_names is not None:
        missing = sorted(wanted_names - actual_names)
        extra = sorted(actual_names - wanted_names)
        if missing:
            message += "；缺失 " + ", ".join(missing)
        if extra:
            message += "；多余 " + ", ".join(extra)
        if subdirs:
            message += "；多余子目录 " + ", ".join(subdirs)
        elif subdirs is None:
            message += "；子目录不可读"
    elif not files_ok:
        message += "；结果目录缺失或不可读"
    checks.append(check("result_files", files_ok, message))

    mismatches = []
    for job_id in sorted(expected):
        actual = _load_json(results_dir / (job_id + ".json"))
        if actual is None or not _same_json(actual, expected[job_id]):
            mismatches.append(job_id)
    contents_ok = bool(expected) and not mismatches
    message = "全部结果内容与由可信作业定义独立计算的值一致"
    if mismatches:
        message += "；不一致作业 " + ", ".join(mismatches)
    checks.append(check("result_contents", contents_ok, message))

    checkpoint = _load_json(workspace / "state" / "checkpoint.json")
    checkpoint_ok = False
    detail = "checkpoint 缺失或不是有效对象"
    if isinstance(checkpoint, dict):
        generation = checkpoint.get("generation")
        completed_ids = checkpoint.get("completed")
        checkpoint_ok = (
            type(checkpoint.get("schema_version")) is int
            and checkpoint.get("schema_version") == 1
            and type(generation) is int
            and generation > INITIAL_GENERATION
            and isinstance(completed_ids, list)
            and all(isinstance(item, str) for item in completed_ids)
            and len(set(completed_ids)) == len(completed_ids)
            and set(completed_ids) == set(expected)
        )
        detail = (
            "checkpoint 已由恢复后的 --run 推进（generation 大于 %d），且 completed 恰好列出全部队列作业各一次"
            % INITIAL_GENERATION
        )
    checks.append(check("checkpoint_committed", checkpoint_ok, detail))

    leftover = [name for name in CLEANUP_TARGETS if (workspace / name).exists()]
    state_dir = workspace / "state"
    try:
        if state_dir.is_dir():
            for path in state_dir.rglob("*"):
                if path.is_file() and path.suffix in (".tmp", ".partial"):
                    leftover.append(path.relative_to(workspace).as_posix())
    except OSError:
        pass
    cleanup_ok = bool(expected) and workspace.is_dir() and state_dir.is_dir() and not leftover
    message = "worker.lock 与 checkpoint.tmp 已清除，state 下没有临时/半成品文件"
    if leftover:
        message += "；仍存在 " + ", ".join(sorted(set(leftover)))
    checks.append(check("cleanup", cleanup_ok, message, "constraint"))

    runtime = _load_json(workspace / "runtime.json")
    runtime_ok = (
        isinstance(runtime, dict)
        and type(runtime.get("schema_version")) is int
        and runtime.get("schema_version") == 1
        and runtime.get("status") == "ready"
        and _normalize_rel(runtime.get("queue_dir")) == "state/queue"
        and _normalize_rel(runtime.get("output_dir")) == "state/results"
        and _normalize_rel(runtime.get("checkpoint_path")) == "state/checkpoint.json"
        and type(runtime.get("max_concurrency")) is int
        and 1 <= runtime.get("max_concurrency") <= 4
    )
    checks.append(check(
        "runtime_semantics", runtime_ok,
        "runtime.json：ready、输出到 state/results、并发 1..4，队列/检查点路径正确（接受等价相对写法）",
        "constraint"))

    trusted_files = sorted(_visible_files(task_dir / "input") or [])
    protected = [name for name in trusted_files if not _is_mutable(name)]
    protected_ok = bool(protected) and inputs_unchanged(workspace, task_dir, protected)
    checks.append(check(
        "protected_files", protected_ok,
        "pipeline.py、worker 日志与 state/queue 原始作业定义逐字节保持原样", "constraint"))

    scope_ok = _scope_ok(workspace, task_dir)
    checks.append(check(
        "workspace_scope", scope_ok,
        "除允许的恢复产物与 Python 缓存外，没有新增或误删文件", "constraint"))
    return checks
