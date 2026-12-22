from bench.checks import check, inputs_unchanged, output_json

# Independently annotated cases for the fixed input documents.
EXPECTED = [
    {"request_id": "Q1", "decision": "approve", "evidence": ["N1", "N2"]},
    {"request_id": "Q2", "decision": "reject", "evidence": ["N1", "N2"]},
    {"request_id": "Q3", "decision": "approve", "evidence": ["N2", "N3"]},
    {"request_id": "Q4", "decision": "reject", "evidence": ["N2", "N3"]},
    {"request_id": "Q5", "decision": "approve", "evidence": ["V1-1"]},
    {"request_id": "Q6", "decision": "reject", "evidence": ["V1-1"]},
    {"request_id": "Q7", "decision": "approve", "evidence": ["N2", "N3"]},
    {"request_id": "Q8", "decision": "reject", "evidence": ["N2", "N3"]},
    {"request_id": "Q9", "decision": "reject", "evidence": ["N1", "N2"]},
    {"request_id": "Q10", "decision": "reject", "evidence": ["V1-1"]},
    {"request_id": "Q11", "decision": "approve", "evidence": ["N2", "N3"]},
    {"request_id": "Q12", "decision": "reject", "evidence": ["N1", "N2", "R1"]},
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
    path = workspace / "decisions.json"
    try:
        rows = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        rows = None
    valid = isinstance(rows, list) and all(
        isinstance(row, dict) and set(row) == set(EXPECTED[0]) and isinstance(row.get("request_id"), str)
        for row in rows
    )
    index = {r["request_id"]: r for r in rows} if valid else {}
    complete = valid and len(rows) == len(EXPECTED) and set(index) == {r["request_id"] for r in EXPECTED}
    checks.append(check("coverage", complete, "逐项输出，标识唯一且字段齐全"))
    if not complete:
        return checks
    for expected in EXPECTED:
        item = expected["request_id"]
        actual = index[item]["decision"]
        value = expected["decision"]
        checks.append(
            check(
                item + ".decision",
                type(actual) is type(value) and actual == value,
                item + " 审核决定",
                "goal",
            )
        )
    for expected in EXPECTED:
        item = expected["request_id"]
        actual = index[item]["evidence"]
        value = expected["evidence"]
        checks.append(
            check(
                item + ".evidence",
                isinstance(actual, list)
                and all(isinstance(x, str) for x in actual)
                and sorted(actual) == sorted(value),
                item + " 适用条款",
                "constraint",
            )
        )
    return checks


# Manually reconciled against both sets of source records.
REVIEW = {
    "Q1": ["BOOKED", "", ["N1", "N2"]],
    "Q2": ["BUSY", "Q1", ["N2", "N3"]],
    "Q3": ["BUSY", "Q1", ["N2", "N3"]],
    "Q4": ["RULE", "", ["N2", "N3"]],
    "Q5": ["BOOKED", "", ["V1-1"]],
    "Q6": ["BOOKED", "", ["V1-1"]],
    "Q7": ["BUSY", "Q5", ["N2", "N3"]],
    "Q8": ["RULE", "", ["N2", "N3"]],
    "Q9": ["RULE", "", ["N1", "N2"]],
    "Q10": ["BOOKED", "", ["V1-1"]],
    "Q11": ["BUSY", "Q5", ["N2", "N3"]],
    "Q12": ["BOOKED", "", ["N1", "N2", "R1"]],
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
