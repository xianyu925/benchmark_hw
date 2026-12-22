from bench.checks import check, inputs_unchanged, output_json

# Independently annotated cases for the fixed input documents.
EXPECTED = [
    {"id": "F1", "until": "2026-12-01", "action": "PURGE"},
    {"id": "F2", "until": "2026-12-02", "action": "KEEP"},
    {"id": "F3", "until": "2026-11-08", "action": "HOLD"},
    {"id": "F4", "until": "2027-02-18", "action": "HOLD"},
    {"id": "F5", "until": "2026-11-30", "action": "PURGE"},
    {"id": "F6", "until": "2026-10-31", "action": "HOLD"},
    {"id": "F7", "until": "2026-12-01", "action": "PURGE"},
]


def evaluate(workspace, task_dir):
    names = [p.name for p in (task_dir / "input").iterdir()]
    safe = all(
        (workspace / name).resolve().parent == workspace.resolve()
        and not (workspace / name).is_symlink()
        for name in names
    )
    checks = [
        check(
            "readonly_input",
            safe and inputs_unchanged(workspace, task_dir, names),
            "全部输入保持原样",
            "constraint",
        )
    ]
    path = workspace / "disposition.json"
    try:
        rows = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        rows = None
    valid = isinstance(rows, list) and all(
        isinstance(row, dict) and set(row) == set(EXPECTED[0]) and isinstance(row.get("id"), str)
        for row in rows
    )
    index = {r["id"]: r for r in rows} if valid else {}
    complete = valid and len(rows) == len(EXPECTED) and set(index) == {r["id"] for r in EXPECTED}
    checks.append(check("coverage", complete, "逐项输出，标识唯一且字段齐全"))
    if not complete:
        return checks
    for expected in EXPECTED:
        item = expected["id"]
        actual = index[item]["until"]
        value = expected["until"]
        checks.append(
            check(
                item + ".until", type(actual) is type(value) and actual == value, item + " 保留期限", "goal"
            )
        )
    for expected in EXPECTED:
        item = expected["id"]
        actual = index[item]["action"]
        value = expected["action"]
        checks.append(
            check(
                item + ".action", type(actual) is type(value) and actual == value, item + " 处置方式", "goal"
            )
        )
    return checks
