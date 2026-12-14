"""Run a trusted checker in a separate process; emit a strict JSON result."""
import contextlib
import importlib.util
import io
import json
import sys
from pathlib import Path


def main():
    task_dir, workspace = (Path(p).resolve() for p in sys.argv[1:])
    spec = importlib.util.spec_from_file_location("task_checker", task_dir / "verify.py")
    module = importlib.util.module_from_spec(spec)
    captured = io.StringIO()
    with contextlib.redirect_stdout(captured):
        spec.loader.exec_module(module)
        checks = module.evaluate(workspace, task_dir)
    if not isinstance(checks, list) or not checks:
        raise ValueError("Checker must return a nonempty list of checks")
    seen = set()
    for check in checks:
        if not isinstance(check, dict):
            raise ValueError("Each check must be an object")
        if not isinstance(check.get("id"), str) or not check["id"] or check["id"] in seen:
            raise ValueError("Check IDs must be nonempty and unique")
        seen.add(check["id"])
        if type(check.get("passed")) is not bool:
            raise ValueError("passed must be a boolean, not a string or number")
        if check.get("kind") not in {"goal", "constraint"}:
            raise ValueError("Check kind must be goal or constraint")
        if not isinstance(check.get("message"), str):
            raise ValueError("Each check needs a human-readable message")
    if not any(c["kind"] == "goal" for c in checks):
        raise ValueError("At least one goal check is required")
    result = {"checker_success": all(c["passed"] for c in checks), "checks": checks}
    print(json.dumps(result, ensure_ascii=False))
    if captured.getvalue():
        print(captured.getvalue(), file=sys.stderr)


if __name__ == "__main__":
    main()
