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
    path = workspace / "rollout.json"
    try:
        rows = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        rows = None
    s = output_json(task_dir / "input" / "spec.json")
    fields = set("component wave".split())
    valid = isinstance(rows, list) and all(
        isinstance(r, dict)
        and set(r) == fields
        and type(r["component"]) is str
        and type(r["wave"]) is int
        for r in rows
    )
    required = set(s["components"])
    index = {r["component"]: r for r in rows} if valid else {}
    complete = valid and len(rows) == len(required) and set(index) == required
    checks.append(check("coverage", complete, "所有条目各出现一次，格式正确"))
    if not complete:
        return checks

    def rule(k, ok, msg):
        checks.append(check(k, ok, msg, "constraint"))

    assign = {k: r["wave"] for k, r in index.items()}
    parts = s["components"]
    rule("calendar", all(w in parts[k]["allowed"] for k, w in assign.items()), "允许的批次")
    rule("precedence", all(assign[k] > assign[p] for k, c in parts.items() for p in c["after"]), "依赖先行")
    rule("replica", all(assign[a] != assign[b] for a, b in s["replicas"]), "副本错峰")
    for w, limit in enumerate(s["waves"], 1):
        group = [parts[k] for k, v in assign.items() if v == w]
        spare = limit - sum(p["cost"] for p in group)
        rule("wave" + str(w), bool(group) and all(p["rollback"] <= spare for p in group), "批次有任务且预留回滚容量")
    return checks
