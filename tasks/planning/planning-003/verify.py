from bench.checks import check, inputs_unchanged, output_json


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
    path = workspace / "roster.json"
    try:
        rows = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        rows = None
    s = output_json(task_dir / "input" / "spec.json")
    return checks + constraints(rows, s)


def constraints(rows, s):
    checks = []
    fields = set("shift lead support".split())
    valid = isinstance(rows, list) and all(
        isinstance(r, dict)
        and set(r) == fields
        and type(r["shift"]) is str
        and type(r["lead"]) is str
        and type(r["support"]) is str
        for r in rows
    )
    required = set(x["id"] for x in s["shifts"])
    index = {r["shift"]: r for r in rows} if valid else {}
    complete = valid and len(rows) == len(required) and set(index) == required
    checks.append(check("coverage", complete, "所有条目各出现一次，格式正确"))
    if not complete:
        return checks

    def rule(k, ok, msg):
        checks.append(check(k, ok, msg, "constraint"))

    pairs = []
    skills = available = True
    for shift in s["shifts"]:
        r = index[shift["id"]]
        a, b = r["lead"], r["support"]
        pair = frozenset([a, b])
        pairs.append(pair)
        skills &= "lead" in s["staff"].get(a, []) and all(
            any(skill in s["staff"].get(k, []) for k in pair) for skill in shift["need"]
        )
        available &= len(pair) == 2 and all(
            k in s["staff"] and r["shift"] not in s["off"].get(k, []) for k in pair
        )
    rule("qualification", skills, "组长资格与技能覆盖")
    rule("available", available, "人员不同、在册且可用")
    rule("partners", len(set(pairs)) == len(rows), "搭档不重复")
    rule("rest", all(not a & b for a, b in zip(pairs, pairs[1:])), "无连续值守")
    rule("balance", all(s["min"] <= sum(k in p for p in pairs) <= s["max"] for k in s["staff"]), "个人工作量")
    return checks


# Fixed instance certificate: [objective pair, feasible count, optimal count].
CERTIFICATE = [[3, 34], 26, 20]


def objective(rows, s):
    nights = [
        sum(r["shift"] in s["night"] and k in (r["lead"], r["support"]) for r in rows)
        for k in s["staff"]
    ]
    return [max(nights), sum(sum(k == r["lead"] for r in rows) ** 2 for k in s["staff"])]


def follow_up(value, task_dir):
    valid = (
        isinstance(value, dict)
        and set(value) == {"plan", "score", "feasible", "optimal"}
        and type(value["feasible"]) is int
        and type(value["optimal"]) is int
        and isinstance(value["score"], list)
        and len(value["score"]) == 2
        and all(type(x) is int for x in value["score"])
    )
    checks = [check("review.schema", valid, "复核方案、两个整数指标及两个精确计数")]
    if not valid:
        return checks
    s = output_json(task_dir / "input" / "addendum.json")
    plan = value["plan"]
    tests = constraints(plan, s)
    checks.extend([{**c, "id": "review." + c["id"]} for c in tests])
    if not all(c["passed"] for c in tests):
        return checks
    score = objective(plan, s)
    checks.append(check("review.replay", score == value["score"], "重算指标及附加规则"))
    checks.append(check("review.best", score == CERTIFICATE[0], "满足两级最优目标"))
    checks.append(check("review.feasible", value["feasible"] == CERTIFICATE[1], "全部可行方案计数"))
    checks.append(check("review.optimal", value["optimal"] == CERTIFICATE[2], "并列最优方案计数"))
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
