from bench.checks import check, inputs_unchanged, output_json

# Independently annotated cases for the fixed input documents.
EXPECTED = [
    {"id": "K1", "owner": "U7", "due": "2026-12-09", "source": "M11"},
    {"id": "K2", "owner": "U3", "due": "2026-12-10", "source": "M10"},
    {"id": "K3", "owner": "U7", "due": "2026-12-03", "source": "M3"},
    {"id": "K5", "owner": "U8", "due": "2026-12-02", "source": "M13"},
]


def original(workspace, task_dir):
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


# Manually reconciled against both sets of source records.
REVIEW = {
    "K1": ["U7", "2026-12-09", "M6", "M11"],
    "K2": ["U8", "2026-12-04", "M12", "M2"],
    "K4": ["U5", "2026-12-05", "M4", "M4"],
    "K5": ["U8", "2026-12-02", "M13", "M13"],
}


def equal(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(b, dict):
        return a.keys() == b.keys() and all(equal(a[k], v) for k, v in b.items())
    if isinstance(b, list):
        return len(a) == len(b) and all(equal(x, y) for x, y in zip(a, b))
    return a == b


def follow_up(value, task_dir):
    valid = isinstance(value, dict) and value.keys() == REVIEW.keys()
    checks = [check("review.coverage", valid, "复核记录键集合完整")]
    if valid:
        for key, expected in REVIEW.items():
            checks.append(check("review." + key, equal(value[key], expected), key + " 的复核结果和依据一致"))
    return checks


def evaluate(workspace, task_dir):
    checks = original(workspace, task_dir)
    path = workspace / "review.json"
    try:
        value = output_json(path) if path.is_file() and not path.is_symlink() else None
        checks.extend(follow_up(value, task_dir))
    except RecursionError:
        checks.append(check("review.depth", False, "结果嵌套过深"))
    return checks
