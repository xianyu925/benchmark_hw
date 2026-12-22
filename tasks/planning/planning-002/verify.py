from bench.checks import check, inputs_unchanged, output_json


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
    path = workspace / "route.json"
    try:
        rows = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        rows = None
    s = output_json(task_dir / "input" / "spec.json")
    fields = set("stop start".split())
    valid = isinstance(rows, list) and all(
        isinstance(r, dict) and set(r) == fields and type(r["stop"]) is str and type(r["start"]) is int
        for r in rows
    )
    required = set(s["stops"])
    index = {r["stop"]: r for r in rows} if valid else {}
    complete = valid and len(rows) == len(required) and set(index) == required
    checks.append(check("coverage", complete, "所有条目各出现一次，格式正确"))
    if not complete:
        return checks

    def rule(k, ok, msg):
        checks.append(check(k, ok, msg, "constraint"))

    points = s["stops"]
    order = [r["stop"] for r in rows]
    rule("pickup", all(order.index(a) < order.index(b) for a, b in s["pairs"]), "配对货物先取后送")
    load = 0
    capacity = times = travel = True
    x, y = s["H"]
    free = 0
    for r in rows:
        p = points[r["stop"]]
        a, b = p["xy"]
        travel &= r["start"] >= free + abs(x - a) + abs(y - b)
        times &= p["window"][0] <= r["start"] <= p["window"][1]
        load += p["delta"]
        capacity &= 0 <= load <= s["capacity"]
        x, y, free = a, b, r["start"] + s["service"]
    rule("capacity", capacity and not load, "载重及返站空载")
    rule("travel", travel, "路程与服务耗时")
    rule("windows", times, "服务时窗")
    rule("return", free + abs(x - s["H"][0]) + abs(y - s["H"][1]) <= s["return_by"], "准时返站")
    return checks
