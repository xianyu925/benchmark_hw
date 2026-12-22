from bench.checks import check, inputs_unchanged, output_json

# Independently annotated cases for the fixed input documents.
EXPECTED = [
    {"lot": "A", "winner": "S2", "total": 600, "excluded": ["S3", "S4"]},
    {"lot": "B", "winner": "S1", "total": 1000, "excluded": ["S3"]},
    {"lot": "C", "winner": "S1", "total": 325, "excluded": ["S2", "S3"]},
    {"lot": "D", "winner": "NONE", "total": 0, "excluded": ["S1", "S4"]},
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
    path = workspace / "awards.json"
    try:
        rows = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        rows = None
    valid = isinstance(rows, list) and all(
        isinstance(row, dict) and set(row) == set(EXPECTED[0]) and isinstance(row.get("lot"), str)
        for row in rows
    )
    index = {r["lot"]: r for r in rows} if valid else {}
    complete = valid and len(rows) == len(EXPECTED) and set(index) == {r["lot"] for r in EXPECTED}
    checks.append(check("coverage", complete, "逐项输出，标识唯一且字段齐全"))
    if not complete:
        return checks
    for expected in EXPECTED:
        item = expected["lot"]
        actual = index[item]["winner"]
        value = expected["winner"]
        checks.append(
            check(
                item + ".winner", type(actual) is type(value) and actual == value, item + " 中选方", "goal"
            )
        )
    for expected in EXPECTED:
        item = expected["lot"]
        actual = index[item]["total"]
        value = expected["total"]
        checks.append(
            check(
                item + ".total", type(actual) is type(value) and actual == value, item + " 报价合计", "goal"
            )
        )
    for expected in EXPECTED:
        item = expected["lot"]
        actual = index[item]["excluded"]
        value = expected["excluded"]
        checks.append(
            check(
                item + ".excluded",
                isinstance(actual, list)
                and all(isinstance(x, str) for x in actual)
                and sorted(actual) == sorted(value),
                item + " 淘汰名单",
                "constraint",
            )
        )
    return checks
