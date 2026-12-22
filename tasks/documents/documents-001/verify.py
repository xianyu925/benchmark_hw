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
