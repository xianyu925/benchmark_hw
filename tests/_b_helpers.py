"""Small isolated helpers shared by the member-B regression tests."""
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")


def task_path(task_id):
    category = task_id.rsplit("-", 1)[0]
    return ROOT / "tasks" / category / task_id


def run_checker(workspace, task_dir, timeout=45):
    """Invoke the real checker subprocess contract without creating runs/ records."""
    try:
        completed = subprocess.run(
            [sys.executable, "-B", "-m", "bench.checker_runner", str(task_dir), str(workspace)],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=timeout, env=ENV,
        )
    except subprocess.TimeoutExpired:
        return {"checker_status": "error", "checker_success": False, "checks": [],
                "error": "checker process timed out"}
    try:
        result = json.loads(completed.stdout)
    except ValueError:
        return {"checker_status": "error", "checker_success": False, "checks": [],
                "error": completed.stderr[-2000:]}
    if completed.returncode != 0 or not isinstance(result, dict):
        return {"checker_status": "error", "checker_success": False, "checks": [],
                "error": completed.stderr[-2000:]}
    result["checker_status"] = "ok"
    return result


def run_reference(task_dir, workspace):
    completed = subprocess.run(
        [sys.executable, "-B", str(task_dir / "reference" / "solve.py"), str(workspace)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=60, env=ENV,
    )
    if completed.returncode != 0:
        raise AssertionError("reference solve failed: " + completed.stderr[-2000:])
    return completed


@contextlib.contextmanager
def workspace_copy(task_id, with_reference=False):
    task = task_path(task_id)
    with tempfile.TemporaryDirectory(prefix="verifyflow-b-" + task_id + "-") as tmp:
        workspace = Path(tmp) / "workspace"
        shutil.copytree(task / "input", workspace)
        if with_reference:
            run_reference(task, workspace)
        yield task, workspace


def checks_by_id(result):
    return {item["id"]: item for item in result.get("checks", [])}


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))
