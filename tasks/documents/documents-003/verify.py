from bench.checks import check, inputs_unchanged, output_json

# Independently annotated cases for the fixed input documents.
EXPECTED = [
    {"id": "b1", "pay": 6000, "reason": "ITEM"},
    {"id": "b2", "pay": 0, "reason": "TYPE"},
    {"id": "b3", "pay": 4000, "reason": "DAILY"},
    {"id": "b4", "pay": 0, "reason": "DAILY"},
    {"id": "b5", "pay": 0, "reason": "DUP"},
    {"id": "b6", "pay": 4500, "reason": "FULL"},
    {"id": "b7", "pay": 0, "reason": "DUP"},
    {"id": "b8", "pay": 5500, "reason": "FULL"},
    {"id": "b9", "pay": 4500, "reason": "DAILY"},
    {"id": "b10", "pay": 5500, "reason": "DAILY"},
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
    path = workspace / "payments.json"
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
        actual = index[item]["pay"]
        value = expected["pay"]
        checks.append(
            check(
                item + ".pay", type(actual) is type(value) and actual == value, item + " 实际支付额", "goal"
            )
        )
    for expected in EXPECTED:
        item = expected["id"]
        actual = index[item]["reason"]
        value = expected["reason"]
        checks.append(
            check(
                item + ".reason",
                type(actual) is type(value) and actual == value,
                item + " 原因代码",
                "constraint",
            )
        )
    return checks
