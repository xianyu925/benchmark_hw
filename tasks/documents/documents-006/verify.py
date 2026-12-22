from bench.checks import check, inputs_unchanged, output_json

# Independently annotated cases for the fixed input documents.
EXPECTED = [
    {"id": "T1", "elapsed": 60, "deadline": 60, "status": "ON_TIME"},
    {"id": "T2", "elapsed": 61, "deadline": 60, "status": "LATE"},
    {"id": "T3", "elapsed": 100, "deadline": 120, "status": "ON_TIME"},
    {"id": "T4", "elapsed": 140, "deadline": 120, "status": "OVERDUE"},
    {"id": "T5", "elapsed": 60, "deadline": 60, "status": "OPEN"},
    {"id": "T6", "elapsed": 61, "deadline": 60, "status": "LATE"},
    {"id": "T7", "elapsed": 0, "deadline": 60, "status": "ON_TIME"},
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
    path = workspace / "response.json"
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
        actual = index[item]["elapsed"]
        value = expected["elapsed"]
        checks.append(
            check(
                item + ".elapsed",
                type(actual) is type(value) and actual == value,
                item + " 计费分钟",
                "goal",
            )
        )
    for expected in EXPECTED:
        item = expected["id"]
        actual = index[item]["deadline"]
        value = expected["deadline"]
        checks.append(
            check(
                item + ".deadline",
                type(actual) is type(value) and actual == value,
                item + " 限时分钟",
                "goal",
            )
        )
    for expected in EXPECTED:
        item = expected["id"]
        actual = index[item]["status"]
        value = expected["status"]
        checks.append(
            check(
                item + ".status", type(actual) is type(value) and actual == value, item + " 工单状态", "goal"
            )
        )
    return checks
