"""Reference solution: clear interrupted state, repair runtime.json, and replay the queue."""
import json
import shutil
import subprocess
import sys
from pathlib import Path


def run_pipeline(workspace, flag, timeout):
    completed = subprocess.run(
        [sys.executable, "-B", "pipeline.py", flag], cwd=str(workspace),
        capture_output=True, text=True, encoding="utf-8", timeout=timeout)
    if completed.stdout:
        print(completed.stdout, end="")
    if completed.returncode != 0 and completed.stderr:
        print(completed.stderr, file=sys.stderr, end="")
    return completed


def main():
    if len(sys.argv) != 2:
        print("usage: solve.py WORKSPACE", file=sys.stderr)
        return 2
    workspace = Path(sys.argv[1]).resolve()
    state = workspace / "state"

    for name in ("worker.lock", "checkpoint.tmp"):
        target = state / name
        if target.is_file():
            target.unlink()

    runtime_path = workspace / "runtime.json"
    runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
    runtime["status"] = "ready"
    runtime["output_dir"] = "state/results"
    runtime["max_concurrency"] = 2
    runtime_path.write_text(json.dumps(runtime, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8", newline="\n")

    job_ids = set()
    for path in sorted((state / "queue").glob("*.json")):
        job_ids.add(json.loads(path.read_text(encoding="utf-8"))["job_id"])
    results_dir = state / "results"
    if results_dir.is_dir():
        allowed = {job_id + ".json" for job_id in job_ids}
        for path in sorted(results_dir.iterdir()):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            elif path.name not in allowed and (path.is_file() or path.is_symlink()):
                path.unlink()

    if run_pipeline(workspace, "--run", 15).returncode != 0:
        return 1
    check = run_pipeline(workspace, "--check", 15)
    if check.returncode != 0:
        return 1
    try:
        health = json.loads(check.stdout)
    except ValueError:
        return 1
    return 0 if isinstance(health, dict) and health.get("status") == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
