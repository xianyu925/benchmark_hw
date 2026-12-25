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
    path = workspace / "route.json"
    try:
        rows = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        rows = None
    s = output_json(task_dir / "input" / "spec.json")
    return checks + constraints(rows, s)


def constraints(rows, s):
    checks = []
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


# Fixed instance certificate: [objective pair, feasible count, optimal count].
CERTIFICATE = [[50, 96], 18, 1]


def objective(rows, s):
    x, y = s["H"]
    clock = load = cost = 0
    for r in rows:
        p = s["stops"][r["stop"]]
        a, b = p["xy"]
        distance = abs(a - x) + abs(b - y)
        if r["start"] != max(clock + distance, p["window"][0]):
            return None
        cost += distance * load
        load += p["delta"]
        x, y, clock = a, b, r["start"] + s["service"]
    return [clock + abs(x - s["H"][0]) + abs(y - s["H"][1]), cost]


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


def first_two(workspace, task_dir):
    checks = original(workspace, task_dir)
    path = workspace / "review.json"
    try:
        value = output_json(path) if path.is_file() and not path.is_symlink() else None
        checks.extend(follow_up(value, task_dir))
    except RecursionError:
        checks.append(check("review.depth", False, "结果嵌套过深"))
    return checks


def through_three(workspace, task_dir):
    checks = first_two(workspace, task_dir)
    path = workspace / "field_result.json"
    try:
        data = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        data = None
    spec = output_json(task_dir / "input/field.json")
    gold = output_json(task_dir / "reference/certificate.json")
    valid = isinstance(data, dict) and set(data) == set(gold)
    checks.append(check("field.format", valid, "第三阶段文件对象和字段"))
    if not valid:
        return checks

    def counts(values, size):
        return (
            type(values) is list
            and len(values) == size
            and all(type(x) is int and x >= 0 for x in values)
        )

    h = data["histogram"]
    checks.append(
        check("field.histogram", counts(h, len(gold["histogram"])) and h == gold["histogram"], "逐档精确计数")
    )
    matrix = data["usage"]
    shaped = (
        type(matrix) is list
        and len(matrix) == spec["width"] * spec["height"]
        and all(counts(a, spec["alphabet"]) for a in matrix)
    )
    checks.append(check("field.usage", shaped and matrix == gold["usage"], "目标档位每个位置和编码的次数"))
    samples = data["samples"]
    complete = type(samples) is list and len(samples) == len(spec["quantiles"])
    for n, expected in enumerate(gold["samples"]):
        checks.append(
            check(
                "field.sample." + str(n),
                complete and samples[n] == expected,
                "第 " + str(n + 1) + " 份有序抽样",
            )
        )
    return checks


def through_four(workspace, task_dir):
    checks = through_three(workspace, task_dir)
    path = workspace / "joint_result.json"
    try:
        data = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        data = None
    valid = type(data) is dict and set(data) == {"total", "by_metrics", "usage", "draws"}
    checks.append(check("joint.schema", valid, "批次输出文件及字段"))
    if not valid:
        return checks
    expected = output_json(task_dir / "reference/joint_expected.json")

    def exact(a, b):
        if type(a) != type(b):
            return False
        if type(b) is list:
            return len(a) == len(b) and all(exact(x, y) for x, y in zip(a, b))
        if type(b) is dict:
            return set(a) == set(b) and all(exact(a[k], v) for k, v in b.items())
        return a == b

    for key in ("total", "by_metrics"):
        checks.append(check("joint." + key, exact(data[key], expected[key]), "按批次核对 " + key))
    for key in ("usage", "draws"):
        for i, part in enumerate(expected[key]):
            actual = data[key]
            ok = type(actual) is list and len(actual) == len(expected[key]) and exact(actual[i], part)
            checks.append(
                check("joint." + key + "." + str(i), ok, "联合调度 " + key + " 第 " + str(i + 1) + " 项")
            )
    return checks


def through_five(workspace, task_dir):
    checks = through_four(workspace, task_dir)
    path = workspace / "ring_result.json"
    try:
        value = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        value = None
    good = type(value) is dict and set(value) == {"sizes", "orbits"}
    checks.append(check("ring.format", good, "周期方案的对象与字段"))
    if not good:
        return checks
    expected = output_json(task_dir / "reference/ring_expected.json")

    def line(a, b):
        return a == b and type(a) is list and all(type(x) is int for x in a)

    checks.append(check("ring.sizes", line(value["sizes"], expected["sizes"]), "类别容量"))
    rows = value["orbits"]
    truth = expected["orbits"]
    valid = (
        type(rows) is list and len(rows) == len(truth) and all(line(a, b) for a, b in zip(rows, truth))
    )
    checks.append(check("ring.orbits", valid, "最短周期、切换次数与反射对称性联合分布"))
    return checks


def evaluate(workspace, task_dir):
    checks = through_five(workspace, task_dir)
    path = workspace / "duo_result.json"
    try:
        value = output_json(path) if path.is_file() and not path.is_symlink() else None
    except RecursionError:
        value = None
    good = type(value) is dict and set(value) == {"classes"} and type(value["classes"]) is list
    checks.append(check("duo.format", good, "双班排程文件和字段"))
    if good:
        rows = value["classes"]
        expected = output_json(task_dir / "reference/duo_expected.json")["classes"]
        valid = rows == expected and all(type(x) is int for row in rows for x in row)
        checks.append(check("duo.classes", valid, "双班排程的周期、交换边数与对称性"))
    return checks
