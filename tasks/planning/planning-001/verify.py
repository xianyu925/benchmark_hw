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
    path = workspace / "schedule.json"
    try:
        rows = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        rows = None
    s = output_json(task_dir / "input" / "spec.json")
    return checks + constraints(rows, s)


def constraints(rows, s):
    checks = []
    fields = set("task_id start room".split())
    valid = isinstance(rows, list) and all(
        isinstance(r, dict)
        and set(r) == fields
        and type(r["task_id"]) is str
        and type(r["start"]) is int
        and type(r["room"]) is str
        for r in rows
    )
    required = set(t["id"] for t in s["tasks"])
    index = {r["task_id"]: r for r in rows} if valid else {}
    complete = valid and len(rows) == len(required) and set(index) == required
    checks.append(check("coverage", complete, "所有条目各出现一次，格式正确"))
    if not complete:
        return checks

    def rule(k, ok, msg):
        checks.append(check(k, ok, msg, "constraint"))

    from itertools import combinations

    tasks = {t["id"]: t for t in s["tasks"]}
    end = {k: r["start"] + tasks[k]["duration"] for k, r in index.items()}
    bounds = deps = windows = resources = True
    for k, t in tasks.items():
        a, b = index[k]["start"], end[k]
        room = index[k]["room"]
        lo, hi = s["availability"][t["person"]]
        bounds &= (
            max(lo, t["release"], 0) <= a < b <= min(hi, t["deadline"], s["horizon"])
            and room in t["rooms"]
        )
        deps &= all(end[d] <= a for d in t["after"])
        windows &= all(
            b <= x or a >= y
            for x, y in s["maintenance"].get(t["equipment"], []) + s["closures"].get(room, [])
        )
    for i, j in combinations(tasks, 2):
        if end[i] <= index[j]["start"] or end[j] <= index[i]["start"]:
            continue
        a, b = tasks[i], tasks[j]
        resources &= (
            a["person"] != b["person"]
            and index[i]["room"] != index[j]["room"]
            and (not a["equipment"] or a["equipment"] != b["equipment"])
        )
    rule("bounds", bounds, "任务时窗、人员可用性及房间许可")
    rule("dependencies", deps, "全部前置已完成")
    rule("maintenance", windows, "避开维护与房间关闭")
    rule("resources", resources, "人员、设备和房间无冲突")
    return checks


# Fixed instance certificate: [objective pair, feasible count, optimal count].
CERTIFICATE = [[14, 52], 4608, 24]


def objective(rows, s):
    dur = {t["id"]: t["duration"] for t in s["tasks"]}
    return [
        max(r["start"] + dur[r["task_id"]] for r in rows),
        sum(dur[r["task_id"]] * s["tariff"][r["room"]] for r in rows),
    ]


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
