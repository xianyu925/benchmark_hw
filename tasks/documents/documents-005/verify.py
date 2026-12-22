from bench.checks import check, inputs_unchanged, output_json

# Independently annotated cases for the fixed input documents.
EXPECTED = [
    {"lot": "A", "winner": "S2", "total": 600, "excluded": ["S3", "S4"]},
    {"lot": "B", "winner": "S1", "total": 1000, "excluded": ["S3"]},
    {"lot": "C", "winner": "S1", "total": 325, "excluded": ["S2", "S3"]},
    {"lot": "D", "winner": "NONE", "total": 0, "excluded": ["S1", "S4"]},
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


# Manually reconciled against both sets of source records.
REVIEW = {
    "allocation": {"A": "S2", "B": "S4", "C": "S1", "D": "S4", "E": "S2", "F": "S3", "G": "S3"},
    "gross": 4042,
    "net": 3875,
    "days": 28,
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
