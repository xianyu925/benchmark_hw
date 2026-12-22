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


# Manually reconciled against both sets of source records.
REVIEW = {
    "F1": ["2026-12-01", "2026-12-11", 10],
    "F2": ["2026-12-02", "2026-12-15", 13],
    "F3": ["2026-12-07", "2026-12-07", 0],
    "F4": ["2027-02-18", "2027-02-18", 0],
    "F5": ["2026-12-01", "2026-12-09", 8],
    "F6": ["2026-12-02", "2026-12-14", 12],
    "F7": ["2026-12-01", "2026-12-12", 11],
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
