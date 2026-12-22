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


# Manually reconciled against both sets of source records.
REVIEW = {
    "T1": [202, 620, "LATE"],
    "T2": [66, -1, "ON_TIME"],
    "T3": [300, 2085, "LATE"],
    "T4": [245, 2287, "OVERDUE"],
    "T5": [90, -1, "ON_TIME"],
    "T6": [61, -1, "ON_TIME"],
    "T7": [0, -1, "ON_TIME"],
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
