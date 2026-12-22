from bench.checks import check, inputs_unchanged, output_json

# Independently annotated cases for the fixed input documents.
EXPECTED = [
    {"id": "K1", "owner": "U7", "due": "2026-12-09", "source": "M11"},
    {"id": "K2", "owner": "U3", "due": "2026-12-10", "source": "M10"},
    {"id": "K3", "owner": "U7", "due": "2026-12-03", "source": "M3"},
    {"id": "K5", "owner": "U8", "due": "2026-12-02", "source": "M13"},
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
    path = workspace / "actions.json"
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
        actual = index[item]["owner"]
        value = expected["owner"]
        checks.append(
            check(
                item + ".owner", type(actual) is type(value) and actual == value, item + " 负责人", "goal"
            )
        )
    for expected in EXPECTED:
        item = expected["id"]
        actual = index[item]["due"]
        value = expected["due"]
        checks.append(
            check(item + ".due", type(actual) is type(value) and actual == value, item + " 截止日", "goal")
        )
    for expected in EXPECTED:
        item = expected["id"]
        actual = index[item]["source"]
        value = expected["source"]
        checks.append(
            check(
                item + ".source",
                type(actual) is type(value) and actual == value,
                item + " 有效决议来源",
                "constraint",
            )
        )
    return checks
