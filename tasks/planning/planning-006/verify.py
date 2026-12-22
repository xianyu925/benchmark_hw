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
    path = workspace / "orders.json"
    try:
        rows = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        rows = None
    s = output_json(task_dir / "input" / "spec.json")
    fields = set("day order closing".split())
    valid = isinstance(rows, list) and all(
        isinstance(r, dict)
        and set(r) == fields
        and type(r["day"]) is int
        and type(r["order"]) is int
        and type(r["closing"]) is int
        for r in rows
    )
    required = set(range(1, len(s["demand"]) + 1))
    index = {r["day"]: r for r in rows} if valid else {}
    complete = valid and len(rows) == len(required) and set(index) == required
    checks.append(check("coverage", complete, "所有条目各出现一次，格式正确"))
    if not complete:
        return checks

    def rule(k, ok, msg):
        checks.append(check(k, ok, msg, "constraint"))

    n = len(rows)
    rule("sequence", [r["day"] for r in rows] == list(range(1, n + 1)), "按日期顺序逐日列出")
    paid = 0
    orders = capacity = balance = reserve = True
    stock = s["initial"]
    receipts = {int(k): v for k, v in s["scheduled"].items()}
    for d in range(1, n + 1):
        q = index[d]["order"]
        if q:
            orders &= (
                d in s["order_days"]
                and d + s["lead"] <= n
                and 0 < q <= s["max_order"]
                and q % s["lot"] == 0
            )
            paid += s["fixed"] + s["price"][d - 1] * q
            due = d + s["lead"]
            receipts[due] = receipts.get(due, 0) + q
        stock += receipts.get(d, 0)
        capacity &= stock <= s["capacity"]
        stock -= s["demand"][d - 1]
        balance &= stock == index[d]["closing"]
        reserve &= stock >= s["reserve"]
    rule("orders", orders, "下单日、批量与提前期")
    rule("capacity", capacity, "到货时点不超仓容")
    rule("balance", balance, "逐日结存一致")
    rule("reserve", reserve, "每日保底库存")
    rule("target", stock == s["target"], "期末库存")
    rule("budget", paid <= s["budget"], "含固定费的采购成本")
    return checks
