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
    path = workspace / "packing.json"
    try:
        rows = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        rows = None
    s = output_json(task_dir / "input" / "spec.json")
    fields = set("item box".split())
    valid = isinstance(rows, list) and all(
        isinstance(r, dict) and set(r) == fields and type(r["item"]) is str and type(r["box"]) is str
        for r in rows
    )
    required = set(s["items"])
    index = {r["item"]: r for r in rows} if valid else {}
    complete = valid and len(rows) == len(required) and set(index) == required
    checks.append(check("coverage", complete, "所有条目各出现一次，格式正确"))
    if not complete:
        return checks

    def rule(k, ok, msg):
        checks.append(check(k, ok, msg, "constraint"))

    box = {k: r["box"] for k, r in index.items()}
    used = set(box.values())
    known = used <= s["boxes"].keys()
    rule("boxes", known, "箱号存在")
    if not known:
        return checks
    rule(
        "temperature",
        all(not t["cold"] or s["boxes"][box[k]]["cold"] for k, t in s["items"].items()),
        "冷链覆盖",
    )
    rule("pair", all(len({box[k] for k in group}) == 1 for group in s["together"]), "配套货同箱")
    rule("separate", all(box[a] != box[b] for a, b in s["apart"]), "隔离货分箱")
    for b in used:
        cargo = [t for k, t in s["items"].items() if box[k] == b]
        for dim in ("weight", "volume"):
            rule(
                b + "." + dim,
                sum(t[dim] for t in cargo) <= s["boxes"][b]["max_" + dim],
                b + " " + dim + " 上限",
            )
    rule("budget", sum(s["boxes"][b]["fee"] for b in used) <= s["budget"], "启用费用上限")
    return checks
