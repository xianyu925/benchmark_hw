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
    path = workspace / "roster.json"
    try:
        rows = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        rows = None
    s = output_json(task_dir / "input" / "spec.json")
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
