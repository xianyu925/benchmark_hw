import json


def check(check_id, passed, message, kind="goal"):
    return {"id": check_id, "passed": bool(passed), "kind": kind, "message": message}


def output_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, UnicodeError):
        return None


def inputs_unchanged(workspace, task_dir, names):
    try:
        return all((workspace / name).read_bytes() == (task_dir / "input" / name).read_bytes() for name in names)
    except OSError:
        return False
